use crate::repositories::{channel_repo, video_repo};
use crate::scheduler::models::{
    ChannelScheduleProfile, CreateRecurringRuleInput, RecurringRuleRecord,
    ScheduleExecutionLogRecord, ScheduledPublicationRecord, ScheduledPublicationView,
    UpdateRecurringRuleInput,
};
use crate::scheduler::repo;
use crate::scheduler::timezone::{
    parse_hhmm, parse_iana_timezone, parse_ymd, resolve_local_to_utc, utc_to_local_parts,
    DstAmbiguousPolicy, DstNonexistentPolicy, ResolvedLocalTime,
};
use crate::scheduler::validation::{evaluate_candidate, CandidateScheduleCheck};
use crate::services::{AppContext, ServiceError};
use chrono::{DateTime, Datelike, Duration, NaiveDate, NaiveDateTime, Utc};
use serde_json::json;
use std::collections::{BTreeMap, HashSet};
use uuid::Uuid;

pub async fn list_recurring_rules(
    ctx: &AppContext,
    channel_id: Option<&str>,
) -> Result<Vec<RecurringRuleRecord>, ServiceError> {
    Ok(repo::list_recurring_rules(ctx.db.pool(), channel_id).await?)
}

pub async fn create_recurring_rule(
    ctx: &AppContext,
    input: CreateRecurringRuleInput,
) -> Result<RecurringRuleRecord, ServiceError> {
    let name = input.name.trim();
    if name.is_empty() {
        return Err(ServiceError::Validation(
            "Recurring rule name cannot be empty".to_string(),
        ));
    }
    if !matches!(
        input.pattern_type.as_str(),
        "daily" | "weekly" | "weekdays" | "weekends" | "monthly_first_day" | "custom_weekdays"
    ) {
        return Err(ServiceError::Validation(format!(
            "Unsupported recurrence pattern: '{}'",
            input.pattern_type
        )));
    }
    parse_iana_timezone(&input.timezone).map_err(ServiceError::Validation)?;
    let _start = parse_ymd(&input.start_date).map_err(ServiceError::Validation)?;
    if let Some(ref end) = input.end_date {
        if !end.trim().is_empty() {
            let e = parse_ymd(end).map_err(ServiceError::Validation)?;
            if e < _start {
                return Err(ServiceError::Validation(
                    "end_date must be on or after start_date".to_string(),
                ));
            }
        }
    }
    for t in &input.times {
        parse_hhmm(t).map_err(ServiceError::Validation)?;
    }

    let _ch = channel_repo::get_by_id(ctx.db.pool(), &input.channel_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Channel not found: {}", input.channel_id)))?;

    let id = Uuid::new_v4().to_string();
    let now = Utc::now().to_rfc3339();
    let horizon = input.planning_horizon_days.clamp(1, 365);

    let mut tx = ctx.db.pool().begin().await?;
    sqlx::query(
        "INSERT INTO schedule_rules (
            id, name, channel_id, pattern_type, weekdays_json, times_json, day_time_map_json,
            start_date, end_date, timezone, max_per_day, max_per_week, min_interval_minutes,
            planning_horizon_days, blackout_dates_json, is_enabled, last_generated_at,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)",
    )
    .bind(&id)
    .bind(name)
    .bind(&input.channel_id)
    .bind(&input.pattern_type)
    .bind(serde_json::to_string(&input.weekdays).unwrap_or_else(|_| "[1,3,5]".to_string()))
    .bind(serde_json::to_string(&input.times).unwrap_or_else(|_| r#"["12:00"]"#.to_string()))
    .bind(serde_json::to_string(&input.day_time_map).unwrap_or_else(|_| "{}".to_string()))
    .bind(&input.start_date)
    .bind(input.end_date.as_deref().filter(|s| !s.trim().is_empty()))
    .bind(input.timezone.trim())
    .bind(input.max_per_day.max(1))
    .bind(input.max_per_week.max(1))
    .bind(input.min_interval_minutes.max(0))
    .bind(horizon)
    .bind(serde_json::to_string(&input.blackout_dates).unwrap_or_else(|_| "[]".to_string()))
    .bind(if input.is_enabled { 1 } else { 0 })
    .bind(&now)
    .bind(&now)
    .execute(&mut *tx)
    .await?;

    for ex_date in input.exception_dates {
        let trimmed = ex_date.trim();
        if !trimmed.is_empty() {
            parse_ymd(trimmed).map_err(ServiceError::Validation)?;
            sqlx::query(
                "INSERT OR IGNORE INTO schedule_rule_exceptions (id, rule_id, exception_date, reason, created_at)
                 VALUES (?, ?, ?, 'User exception', ?)",
            )
            .bind(Uuid::new_v4().to_string())
            .bind(&id)
            .bind(trimmed)
            .bind(&now)
            .execute(&mut *tx)
            .await?;
        }
    }
    tx.commit().await?;

    repo::get_recurring_rule(ctx.db.pool(), &id)
        .await?
        .ok_or_else(|| ServiceError::NotFound("Recurring rule missing after insert".to_string()))
}

pub async fn update_recurring_rule(
    ctx: &AppContext,
    input: UpdateRecurringRuleInput,
) -> Result<RecurringRuleRecord, ServiceError> {
    let mut existing = repo::get_recurring_rule(ctx.db.pool(), &input.id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Recurring rule not found: {}", input.id)))?;

    if let Some(name) = input.name {
        let c = name.trim().to_string();
        if c.is_empty() {
            return Err(ServiceError::Validation("Rule name cannot be empty".to_string()));
        }
        existing.name = c;
    }
    if let Some(pt) = input.pattern_type {
        existing.pattern_type = pt;
    }
    if let Some(wd) = input.weekdays {
        existing.weekdays_json = serde_json::to_string(&wd).unwrap_or(existing.weekdays_json);
    }
    if let Some(ts) = input.times {
        for t in &ts {
            parse_hhmm(t).map_err(ServiceError::Validation)?;
        }
        existing.times_json = serde_json::to_string(&ts).unwrap_or(existing.times_json);
    }
    if let Some(dtm) = input.day_time_map {
        existing.day_time_map_json = serde_json::to_string(&dtm).unwrap_or(existing.day_time_map_json);
    }
    if let Some(sd) = input.start_date {
        parse_ymd(&sd).map_err(ServiceError::Validation)?;
        existing.start_date = sd;
    }
    if let Some(ed) = input.end_date {
        if let Some(ref s) = ed {
            if !s.trim().is_empty() {
                parse_ymd(s).map_err(ServiceError::Validation)?;
            }
        }
        existing.end_date = ed;
    }
    if let Some(tz) = input.timezone {
        parse_iana_timezone(&tz).map_err(ServiceError::Validation)?;
        existing.timezone = tz;
    }
    if let Some(d) = input.max_per_day {
        existing.max_per_day = d.max(1);
    }
    if let Some(w) = input.max_per_week {
        existing.max_per_week = w.max(1);
    }
    if let Some(m) = input.min_interval_minutes {
        existing.min_interval_minutes = m.max(0);
    }
    if let Some(h) = input.planning_horizon_days {
        existing.planning_horizon_days = h.clamp(1, 365);
    }
    if let Some(b) = input.blackout_dates {
        existing.blackout_dates_json = serde_json::to_string(&b).unwrap_or(existing.blackout_dates_json);
    }
    if let Some(en) = input.is_enabled {
        existing.is_enabled = en;
    }
    let now = Utc::now().to_rfc3339();
    sqlx::query(
        "UPDATE schedule_rules
         SET name = ?, pattern_type = ?, weekdays_json = ?, times_json = ?, day_time_map_json = ?,
             start_date = ?, end_date = ?, timezone = ?, max_per_day = ?, max_per_week = ?,
             min_interval_minutes = ?, planning_horizon_days = ?, blackout_dates_json = ?,
             is_enabled = ?, updated_at = ?
         WHERE id = ?",
    )
    .bind(&existing.name)
    .bind(&existing.pattern_type)
    .bind(&existing.weekdays_json)
    .bind(&existing.times_json)
    .bind(&existing.day_time_map_json)
    .bind(&existing.start_date)
    .bind(&existing.end_date)
    .bind(&existing.timezone)
    .bind(existing.max_per_day)
    .bind(existing.max_per_week)
    .bind(existing.min_interval_minutes)
    .bind(existing.planning_horizon_days)
    .bind(&existing.blackout_dates_json)
    .bind(if existing.is_enabled { 1 } else { 0 })
    .bind(&now)
    .bind(&existing.id)
    .execute(ctx.db.pool())
    .await?;

    repo::get_recurring_rule(ctx.db.pool(), &existing.id)
        .await?
        .ok_or_else(|| ServiceError::NotFound("Recurring rule missing".to_string()))
}

/// Deleting a recurring rule preserves already confirmed publication tasks by default
/// (FK ON DELETE SET NULL on `rule_id`). Only cancels unconfirmed future tasks if
/// `delete_future_generated_tasks == true` is explicitly requested by the user.
pub async fn delete_recurring_rule(
    ctx: &AppContext,
    id: &str,
    delete_future_generated_tasks: bool,
) -> Result<bool, ServiceError> {
    let mut tx = ctx.db.pool().begin().await?;
    if delete_future_generated_tasks {
        let now = Utc::now().to_rfc3339();
        sqlx::query(
            "DELETE FROM scheduled_publications
             WHERE rule_id = ? AND is_manually_modified = 0 AND status IN ('draft', 'scheduled')
               AND scheduled_at_utc > ?",
        )
        .bind(id)
        .bind(&now)
        .execute(&mut *tx)
        .await?;
    }
    let res = sqlx::query("DELETE FROM schedule_rules WHERE id = ?")
        .bind(id)
        .execute(&mut *tx)
        .await?;
    tx.commit().await?;
    Ok(res.rows_affected() > 0)
}

/// Computes bounded future occurrence timestamps for a recurring rule within `planning_horizon_days`,
/// properly handling IANA DST transitions (e.g., America/New_York spring forward / fall back).
pub fn expand_rule_occurrences(
    rule: &RecurringRuleRecord,
    profile: &ChannelScheduleProfile,
    exceptions: &[String],
    from_date: NaiveDate,
) -> Result<Vec<ResolvedLocalTime>, String> {
    let start_date = parse_ymd(&rule.start_date)?;
    let eff_start = start_date.max(from_date);
    let horizon_end = eff_start + Duration::days(rule.planning_horizon_days.clamp(1, 365));
    let eff_end = match rule.end_date.as_deref().filter(|s| !s.trim().is_empty()) {
        Some(ed) => parse_ymd(ed)?.min(horizon_end),
        None => horizon_end,
    };

    if eff_end < eff_start {
        return Ok(vec![]);
    }

    let weekdays: HashSet<u32> = serde_json::from_str::<Vec<u32>>(&rule.weekdays_json)
        .unwrap_or_else(|_| vec![1, 3, 5])
        .into_iter()
        .collect();
    let default_times: Vec<String> = serde_json::from_str(&rule.times_json)
        .unwrap_or_else(|_| vec!["12:00".to_string()]);
    let day_time_map: BTreeMap<String, Vec<String>> =
        serde_json::from_str(&rule.day_time_map_json).unwrap_or_default();

    let mut blackouts: HashSet<String> = serde_json::from_str::<Vec<String>>(&rule.blackout_dates_json)
        .unwrap_or_default()
        .into_iter()
        .collect();
    for b in profile.blackout_dates() {
        blackouts.insert(b);
    }
    for ex in exceptions {
        blackouts.insert(ex.clone());
    }

    let amb_policy = DstAmbiguousPolicy::parse(&profile.dst_ambiguous_policy);
    let nonex_policy = DstNonexistentPolicy::parse(&profile.dst_nonexistent_policy);

    let mut slots: Vec<ResolvedLocalTime> = Vec::new();
    let mut day_counts: BTreeMap<String, i64> = BTreeMap::new();
    let mut week_counts: BTreeMap<String, i64> = BTreeMap::new();

    let mut cur = eff_start;
    while cur <= eff_end {
        let date_key = cur.format("%Y-%m-%d").to_string();
        if blackouts.contains(&date_key) {
            cur += Duration::days(1);
            continue;
        }
        let wd = cur.weekday().number_from_monday();
        let day_matches = match rule.pattern_type.as_str() {
            "daily" => true,
            "weekdays" => (1..=5).contains(&wd),
            "weekends" => wd == 6 || wd == 7,
            "monthly_first_day" => cur.day() == 1,
            "weekly" | "custom_weekdays" => weekdays.contains(&wd),
            _ => false,
        };

        if day_matches {
            let times_for_day = day_time_map
                .get(&wd.to_string())
                .filter(|v| !v.is_empty())
                .cloned()
                .unwrap_or_else(|| default_times.clone());

            for t_str in times_for_day {
                let Ok(nt) = parse_hhmm(&t_str) else {
                    continue;
                };
                let local_dt = NaiveDateTime::new(cur, nt);
                let Ok(resolved) = resolve_local_to_utc(local_dt, &rule.timezone, amb_policy, nonex_policy) else {
                    continue;
                };
                let Ok((d_key, w_key, _, _)) = utc_to_local_parts(resolved.utc, &rule.timezone) else {
                    continue;
                };

                let dc = *day_counts.get(&d_key).unwrap_or(&0);
                let wc = *week_counts.get(&w_key).unwrap_or(&0);
                if dc + 1 > rule.max_per_day || wc + 1 > rule.max_per_week {
                    continue;
                }
                if let Some(prev) = slots.last() {
                    if rule.min_interval_minutes > 0
                        && (resolved.utc - prev.utc).num_minutes().abs() < rule.min_interval_minutes
                    {
                        continue;
                    }
                }
                day_counts.insert(d_key, dc + 1);
                week_counts.insert(w_key, wc + 1);
                slots.push(resolved);
            }
        }
        cur += Duration::days(1);
    }

    Ok(slots)
}

/// Generates bounded future scheduled publications from a recurring rule by pairing
/// available unscheduled videos with expanded rule slots inside a single transaction.
/// Preserves existing manually modified / confirmed tasks and prevents duplicates.
pub async fn generate_future_tasks_for_rule(
    ctx: &AppContext,
    rule_id: &str,
    video_ids: &[String],
) -> Result<Vec<ScheduledPublicationView>, ServiceError> {
    let rule = repo::get_recurring_rule(ctx.db.pool(), rule_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Recurring rule not found: {rule_id}")))?;
    if !rule.is_enabled {
        return Err(ServiceError::Validation(
            "Recurring rule is disabled; enable it before generating future tasks".to_string(),
        ));
    }

    let now = Utc::now();
    let now_str = now.to_rfc3339();
    let profile = repo::get_channel_profile(ctx.db.pool(), &rule.channel_id)
        .await?
        .unwrap_or_else(|| ChannelScheduleProfile::default_for_channel(&rule.channel_id, &now_str));
    let exceptions = repo::list_rule_exceptions(ctx.db.pool(), &rule.id).await?;
    let today_utc = now.date_naive();

    let slots = expand_rule_occurrences(&rule, &profile, &exceptions, today_utc)
        .map_err(ServiceError::Validation)?;

    // Gather existing active slot timestamps for this channel so we never duplicate or overwrite
    let existing = repo::list_active_for_channel(ctx.db.pool(), &rule.channel_id, None).await?;
    let existing_video_ids: HashSet<String> = existing.iter().map(|e| e.video_id.clone()).collect();
    let mut taken_times: Vec<DateTime<Utc>> = existing
        .iter()
        .filter_map(|e| DateTime::parse_from_rfc3339(&e.scheduled_at_utc).ok().map(|d| d.with_timezone(&Utc)))
        .collect();

    let eligible_videos: Vec<String> = video_ids
        .iter()
        .filter(|vid| !existing_video_ids.contains(*vid))
        .cloned()
        .collect();

    let mut created_ids = Vec::new();
    let mut slot_iter = slots.into_iter().filter(|s| s.utc > now);

    let mut tx = ctx.db.pool().begin().await?;
    for vid_id in eligible_videos {
        let Some(video) = video_repo::find_by_id(ctx.db.pool(), &vid_id).await? else {
            continue;
        };
        // Find next non-colliding slot from the expanded rule occurrences
        let mut chosen_slot = None;
        for slot in slot_iter.by_ref() {
            let collides = taken_times.iter().any(|t| {
                let diff = (slot.utc - *t).num_minutes().abs();
                diff == 0 || (rule.min_interval_minutes > 0 && diff < rule.min_interval_minutes)
            });
            if !collides {
                chosen_slot = Some(slot);
                break;
            }
        }
        let Some(slot) = chosen_slot else {
            break;
        };

        let pub_id = Uuid::new_v4().to_string();
        let outcome = evaluate_candidate(
            ctx,
            &CandidateScheduleCheck {
                publication_id: &pub_id,
                video_id: &vid_id,
                channel_id: &rule.channel_id,
                scheduled_at_utc: slot.utc,
                timezone: &slot.timezone,
                dst_resolution_note: slot.dst_resolution_note.as_deref(),
                exclude_publication_id: None,
                allow_duplicate: false,
                extra_channel_times_utc: &taken_times,
                skip_past_check: false,
            },
        )
        .await?;

        let status = if outcome.overall_status == "blocked" {
            "requires_attention"
        } else if outcome.overall_status == "pass" {
            "ready"
        } else {
            "scheduled"
        }
        .to_string();

        let rec = ScheduledPublicationRecord {
            id: pub_id.clone(),
            video_id: vid_id.clone(),
            channel_id: rule.channel_id.clone(),
            plan_id: None,
            rule_id: Some(rule.id.clone()),
            description_id: None,
            description_version_id: None,
            title: video.approved_title.unwrap_or(video.filename),
            visibility: profile.default_visibility.clone(),
            publishing_mode: profile.default_publishing_mode.clone(),
            scheduled_at_utc: slot.utc_rfc3339.clone(),
            timezone: slot.timezone.clone(),
            intended_local_datetime: slot.intended_local.clone(),
            dst_resolution_note: slot.dst_resolution_note.clone(),
            status: status.clone(),
            validation_status: outcome.overall_status.clone(),
            is_manually_modified: false,
            allow_duplicate_nonce: String::new(),
            lock_owner: None,
            locked_at: None,
            last_validated_at: Some(now_str.clone()),
            due_detected_at: None,
            notes: format!("Generated by recurring rule '{}'", rule.name),
            created_at: now_str.clone(),
            updated_at: now_str.clone(),
        };

        repo::insert_publication_tx(&mut tx, &rec).await?;
        repo::replace_validations_tx(&mut tx, &pub_id, &outcome.checks).await?;
        repo::replace_conflicts_tx(&mut tx, &pub_id, &outcome.conflicts).await?;
        repo::insert_log_tx(
            &mut tx,
            &ScheduleExecutionLogRecord {
                id: Uuid::new_v4().to_string(),
                publication_id: pub_id.clone(),
                event_type: "RULE_GENERATED".to_string(),
                from_status: None,
                to_status: Some(status),
                message: format!("Generated by recurring rule '{}'", rule.name),
                details_json: "{}".to_string(),
                created_at: now_str.clone(),
            },
        )
        .await?;

        taken_times.push(slot.utc);
        created_ids.push(pub_id);
    }

    sqlx::query("UPDATE schedule_rules SET last_generated_at = ?, updated_at = ? WHERE id = ?")
        .bind(&now_str)
        .bind(&now_str)
        .bind(&rule.id)
        .execute(&mut *tx)
        .await?;

    tx.commit().await?;

    let mut views = Vec::new();
    for id in created_ids {
        if let Some(v) = repo::get_publication_view(ctx.db.pool(), &id).await? {
            views.push(v);
        }
    }

    ctx.events.emit(
        "SCHEDULE_CREATED",
        json!({ "rule_id": rule.id, "generated_count": views.len() }),
    );
    Ok(views)
}
