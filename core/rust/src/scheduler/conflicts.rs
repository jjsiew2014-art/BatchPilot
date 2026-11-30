use crate::scheduler::models::{
    ChannelScheduleProfile, ScheduleConflictRecord, ScheduledPublicationRecord,
};
use crate::scheduler::repo;
use crate::scheduler::timezone::{
    parse_hhmm, parse_ymd, resolve_local_to_utc, utc_to_local_parts, DstAmbiguousPolicy,
    DstNonexistentPolicy, ResolvedLocalTime,
};
use crate::scheduler::validation::{evaluate_candidate, CandidateScheduleCheck};
use crate::services::{AppContext, ServiceError};
use chrono::{DateTime, Datelike, Duration, NaiveDate, NaiveDateTime, Utc};
use serde::{Deserialize, Serialize};
use std::collections::HashSet;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SlotProposal {
    pub publication_id: String,
    pub channel_id: String,
    pub old_utc: String,
    pub new_utc: Option<String>,
    pub new_local: Option<String>,
    pub timezone: String,
    pub resolved: bool,
    pub reason: String,
}

/// Finds the next available valid slot for `channel_id` strictly within `[range_start, range_end]`,
/// respecting channel allowed weekdays, preferred times, blackout dates, daily/weekly limits,
/// minimum intervals, and not-in-past constraint.
/// NEVER shifts a slot outside `[range_start, range_end]`.
#[allow(clippy::too_many_arguments)]
pub fn find_next_available_slot(
    profile: &ChannelScheduleProfile,
    range_start: NaiveDate,
    range_end: NaiveDate,
    preferred_times_override: Option<&[String]>,
    allowed_days_override: Option<&[u32]>,
    extra_blackouts: &[String],
    priority_dates: &[String],
    existing_channel_times_utc: &[DateTime<Utc>],
    not_before_utc: DateTime<Utc>,
) -> Result<Option<ResolvedLocalTime>, String> {
    if range_end < range_start {
        return Ok(None);
    }

    let allowed_days: HashSet<u32> = allowed_days_override
        .map(|s| s.iter().copied().collect())
        .unwrap_or_else(|| profile.allowed_days().into_iter().collect());

    let mut blackouts: HashSet<String> = profile.blackout_dates().into_iter().collect();
    for b in extra_blackouts {
        blackouts.insert(b.trim().to_string());
    }

    let times_raw: Vec<String> = preferred_times_override
        .filter(|s| !s.is_empty())
        .map(|s| s.to_vec())
        .unwrap_or_else(|| profile.preferred_times());

    let mut parsed_times = Vec::new();
    for t in &times_raw {
        parsed_times.push(parse_hhmm(t)?);
    }
    parsed_times.sort();
    parsed_times.dedup();

    // Build ordered candidate dates: priority dates within range first, then chronological dates
    let priority_set: HashSet<String> = priority_dates
        .iter()
        .chain(profile.priority_dates().iter())
        .map(|s| s.trim().to_string())
        .collect();

    let mut ordered_dates: Vec<NaiveDate> = Vec::new();
    let mut normal_dates: Vec<NaiveDate> = Vec::new();
    let mut cur = range_start;
    while cur <= range_end {
        let key = cur.format("%Y-%m-%d").to_string();
        if priority_set.contains(&key) {
            ordered_dates.push(cur);
        } else {
            normal_dates.push(cur);
        }
        cur += Duration::days(1);
    }
    ordered_dates.extend(normal_dates);

    let amb_policy = DstAmbiguousPolicy::parse(&profile.dst_ambiguous_policy);
    let nonex_policy = DstNonexistentPolicy::parse(&profile.dst_nonexistent_policy);

    // Precompute existing day/week counts once (O(N)) instead of inside the candidate slot loop.
    let mut existing_day_counts: std::collections::HashMap<String, i64> =
        std::collections::HashMap::new();
    let mut existing_week_counts: std::collections::HashMap<String, i64> =
        std::collections::HashMap::new();
    for other in existing_channel_times_utc {
        if let Ok((o_day, o_week, _, _)) = utc_to_local_parts(*other, &profile.timezone) {
            *existing_day_counts.entry(o_day).or_insert(0) += 1;
            *existing_week_counts.entry(o_week).or_insert(0) += 1;
        }
    }

    for date in ordered_dates {
        let weekday = date.weekday().number_from_monday();
        if !allowed_days.contains(&weekday) {
            continue;
        }
        let date_key = date.format("%Y-%m-%d").to_string();
        if blackouts.contains(&date_key) {
            continue;
        }
        // Fast-path skip when this local date or ISO week is already at capacity.
        let iso = date.iso_week();
        let week_key = format!("{:04}-W{:02}", iso.year(), iso.week());
        if existing_day_counts.get(&date_key).copied().unwrap_or(0) >= profile.max_per_day {
            continue;
        }
        if existing_week_counts.get(&week_key).copied().unwrap_or(0) >= profile.max_per_week {
            continue;
        }

        for time in &parsed_times {
            let local_dt = NaiveDateTime::new(date, *time);
            let Ok(resolved) = resolve_local_to_utc(local_dt, &profile.timezone, amb_policy, nonex_policy) else {
                continue;
            };
            if resolved.utc < not_before_utc {
                continue;
            }

            let Ok((cand_day, cand_week, _, _)) = utc_to_local_parts(resolved.utc, &profile.timezone) else {
                continue;
            };
            if existing_day_counts.get(&cand_day).copied().unwrap_or(0) + 1 > profile.max_per_day {
                continue;
            }
            if existing_week_counts.get(&cand_week).copied().unwrap_or(0) + 1 > profile.max_per_week {
                continue;
            }

            let mut interval_bad = false;
            for other in existing_channel_times_utc {
                let diff = (resolved.utc - *other).num_minutes().abs();
                if diff == 0 || (profile.min_interval_minutes > 0 && diff < profile.min_interval_minutes) {
                    interval_bad = true;
                    break;
                }
            }
            if interval_bad {
                continue;
            }
            return Ok(Some(resolved));
        }
    }

    Ok(None)
}

/// Computes Auto-Resolve slot proposals for conflicted publications strictly within `[start_date, end_date]`
/// without mutating the database until `apply = true` is explicitly confirmed.
pub async fn resolve_conflicts(
    ctx: &AppContext,
    publication_ids: &[String],
    start_date: &str,
    end_date: &str,
    apply: bool,
) -> Result<Vec<SlotProposal>, ServiceError> {
    let range_start = parse_ymd(start_date).map_err(ServiceError::Validation)?;
    let range_end = parse_ymd(end_date).map_err(ServiceError::Validation)?;
    let now = Utc::now();
    let now_str = now.to_rfc3339();

    let mut proposals: Vec<SlotProposal> = Vec::new();
    let mut reserved_by_channel: std::collections::HashMap<String, Vec<DateTime<Utc>>> =
        std::collections::HashMap::new();

    for pub_id in publication_ids {
        let Some(rec) = repo::get_publication(ctx.db.pool(), pub_id).await? else {
            continue;
        };
        let profile = match repo::get_channel_profile(ctx.db.pool(), &rec.channel_id).await? {
            Some(p) => p,
            None => ChannelScheduleProfile::default_for_channel(&rec.channel_id, &now_str),
        };

        let mut existing_times: Vec<DateTime<Utc>> =
            repo::list_active_for_channel(ctx.db.pool(), &rec.channel_id, Some(&rec.id))
                .await?
                .into_iter()
                .filter_map(|e| {
                    DateTime::parse_from_rfc3339(&e.scheduled_at_utc)
                        .ok()
                        .map(|d| d.with_timezone(&Utc))
                })
                .collect();
        if let Some(extra) = reserved_by_channel.get(&rec.channel_id) {
            existing_times.extend_from_slice(extra);
        }

        let found = find_next_available_slot(
            &profile,
            range_start,
            range_end,
            None,
            None,
            &[],
            &[],
            &existing_times,
            now,
        )
        .map_err(ServiceError::Validation)?;

        if let Some(slot) = found {
            // Re-run full validation on proposed slot
            let check = evaluate_candidate(
                ctx,
                &CandidateScheduleCheck {
                    publication_id: &rec.id,
                    video_id: &rec.video_id,
                    channel_id: &rec.channel_id,
                    scheduled_at_utc: slot.utc,
                    timezone: &slot.timezone,
                    dst_resolution_note: slot.dst_resolution_note.as_deref(),
                    exclude_publication_id: Some(&rec.id),
                    allow_duplicate: !rec.allow_duplicate_nonce.is_empty(),
                    extra_channel_times_utc: reserved_by_channel
                        .get(&rec.channel_id)
                        .map(Vec::as_slice)
                        .unwrap_or(&[]),
                    skip_past_check: false,
                },
            )
            .await?;

            reserved_by_channel
                .entry(rec.channel_id.clone())
                .or_default()
                .push(slot.utc);

            if apply {
                apply_resolved_slot(ctx, &rec, &slot, &check.overall_status, &check.checks, &check.conflicts).await?;
            }

            proposals.push(SlotProposal {
                publication_id: rec.id,
                channel_id: rec.channel_id,
                old_utc: rec.scheduled_at_utc,
                new_utc: Some(slot.utc_rfc3339),
                new_local: Some(slot.intended_local),
                timezone: slot.timezone,
                resolved: check.overall_status != "blocked",
                reason: if check.overall_status == "blocked" {
                    "Moved to next valid time slot; non-time validation blockers remain".to_string()
                } else {
                    "Moved to next available conflict-free slot within requested date range".to_string()
                },
            });
        } else {
            proposals.push(SlotProposal {
                publication_id: rec.id,
                channel_id: rec.channel_id,
                old_utc: rec.scheduled_at_utc,
                new_utc: None,
                new_local: None,
                timezone: profile.timezone,
                resolved: false,
                reason: format!(
                    "No valid conflict-free slot exists within {start_date}..{end_date}; expand range or adjust channel limits"
                ),
            });
        }
    }

    Ok(proposals)
}

async fn apply_resolved_slot(
    ctx: &AppContext,
    rec: &ScheduledPublicationRecord,
    slot: &ResolvedLocalTime,
    validation_status: &str,
    checks: &[crate::scheduler::models::ScheduleValidationRecord],
    conflicts: &[ScheduleConflictRecord],
) -> Result<(), ServiceError> {
    let now = Utc::now().to_rfc3339();
    let mut updated = rec.clone();
    updated.scheduled_at_utc = slot.utc_rfc3339.clone();
    updated.timezone = slot.timezone.clone();
    updated.intended_local_datetime = slot.intended_local.clone();
    updated.dst_resolution_note = slot.dst_resolution_note.clone();
    updated.validation_status = validation_status.to_string();
    updated.is_manually_modified = true;
    updated.last_validated_at = Some(now.clone());
    if validation_status == "blocked" {
        updated.status = "requires_attention".to_string();
    } else if updated.status == "requires_attention" {
        updated.status = "scheduled".to_string();
    }
    updated.updated_at = now.clone();

    let mut tx = ctx.db.pool().begin().await?;
    repo::update_publication_tx(&mut tx, &updated).await?;
    repo::replace_validations_tx(&mut tx, &updated.id, checks).await?;
    repo::replace_conflicts_tx(&mut tx, &updated.id, conflicts).await?;
    repo::insert_log_tx(
        &mut tx,
        &crate::scheduler::models::ScheduleExecutionLogRecord {
            id: uuid::Uuid::new_v4().to_string(),
            publication_id: updated.id.clone(),
            event_type: "CONFLICT_RESOLVED".to_string(),
            from_status: Some(rec.status.clone()),
            to_status: Some(updated.status.clone()),
            message: format!("Auto-resolved slot from {} to {}", rec.scheduled_at_utc, updated.scheduled_at_utc),
            details_json: "{}".to_string(),
            created_at: now,
        },
    )
    .await?;
    tx.commit().await?;

    ctx.events.emit(
        "SCHEDULE_CONFLICT_RESOLVED",
        serde_json::json!({
            "publication_id": updated.id,
            "new_utc": updated.scheduled_at_utc
        }),
    );
    Ok(())
}
