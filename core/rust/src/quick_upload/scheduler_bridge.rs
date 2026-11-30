use crate::quick_upload::models::{
    PreviewQuickBatchScheduleInput, QuickSchedulePreviewResult, QuickSchedulePreviewRow,
};
use crate::repositories::channel_repo;
use crate::scheduler::repo as sched_repo;
use crate::scheduler::timezone::{
    parse_hhmm, parse_iana_timezone, parse_ymd, resolve_local_to_utc, DstAmbiguousPolicy,
    DstNonexistentPolicy,
};
use crate::services::{AppContext, ServiceError};
use chrono::{DateTime, Duration, NaiveDate, NaiveDateTime, Timelike, Utc};
use std::collections::{BTreeSet, HashSet};

pub async fn preview_quick_batch_schedule(
    ctx: &AppContext,
    input: PreviewQuickBatchScheduleInput,
) -> Result<QuickSchedulePreviewResult, ServiceError> {
    let channel = channel_repo::get_by_id(ctx.db.pool(), &input.channel_id)
        .await?
        .ok_or_else(|| {
            ServiceError::NotFound(format!("Channel not found: {}", input.channel_id))
        })?;

    let now_utc = Utc::now();
    let now_str = now_utc.to_rfc3339();
    let profile = sched_repo::get_channel_profile(ctx.db.pool(), &input.channel_id).await?;
    let tz_name = input
        .timezone
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty() && *s != "CHANNEL_DEFAULT")
        .map(ToString::to_string)
        .or_else(|| profile.as_ref().map(|p| p.timezone.clone()))
        .unwrap_or_else(|| "UTC".to_string());
    parse_iana_timezone(&tz_name).map_err(ServiceError::Validation)?;

    let amb_policy = profile
        .as_ref()
        .map(|p| DstAmbiguousPolicy::parse(&p.dst_ambiguous_policy))
        .unwrap_or(DstAmbiguousPolicy::Earlier);
    let non_policy = profile
        .as_ref()
        .map(|p| DstNonexistentPolicy::parse(&p.dst_nonexistent_policy))
        .unwrap_or(DstNonexistentPolicy::ShiftForward);

    let first_time = parse_hhmm(&input.first_time).map_err(ServiceError::Validation)?;
    let window_start = parse_hhmm(&input.window_start).map_err(ServiceError::Validation)?;
    let window_end = parse_hhmm(&input.window_end).map_err(ServiceError::Validation)?;
    if window_end < window_start {
        return Err(ServiceError::Validation(
            "Daily publishing end time must be on or after daily publishing start time"
                .to_string(),
        ));
    }
    if input.interval_minutes < 1 {
        return Err(ServiceError::Validation(
            "Interval between videos must be at least 1 minute".to_string(),
        ));
    }
    if input.max_per_day < 1 {
        return Err(ServiceError::Validation(
            "Maximum videos per day must be at least 1".to_string(),
        ));
    }

    // Build sorted deduplicated list of eligible publishing dates
    let mut dates_set: BTreeSet<NaiveDate> = BTreeSet::new();
    if !input.publishing_dates.is_empty() {
        for raw in &input.publishing_dates {
            dates_set.insert(parse_ymd(raw).map_err(ServiceError::Validation)?);
        }
    } else if let Some(ref sd_raw) = input.start_date {
        let start = parse_ymd(sd_raw).map_err(ServiceError::Validation)?;
        let end = match input.end_date.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
            Some(ed_raw) => parse_ymd(ed_raw).map_err(ServiceError::Validation)?,
            None => start,
        };
        if end < start {
            return Err(ServiceError::Validation(
                "End date must be on or after start date".to_string(),
            ));
        }
        let span = (end - start).num_days().clamp(0, 365);
        for d in 0..=span {
            dates_set.insert(start + Duration::days(d));
        }
    }
    let dates: Vec<NaiveDate> = dates_set.into_iter().collect();

    // Load active existing publications on this channel to detect slot duplicates
    let active_pubs = sched_repo::list_active_for_channel(ctx.db.pool(), &input.channel_id, None)
        .await?;
    let mut occupied_utc_minutes: HashSet<i64> = active_pubs
        .iter()
        .filter_map(|p| {
            DateTime::parse_from_rfc3339(&p.scheduled_at_utc)
                .ok()
                .map(|d| d.timestamp() / 60)
        })
        .collect();

    let mut errors: Vec<String> = Vec::new();
    let mut warnings: Vec<String> = Vec::new();
    let mut rows: Vec<QuickSchedulePreviewRow> = Vec::new();
    let mut unscheduled_items: Vec<String> = Vec::new();
    let mut days_used_set: HashSet<String> = HashSet::new();
    let mut valid_count = 0usize;
    let mut conflict_count = 0usize;

    // Track per-day count used by BOTH manual overrides and automatic assignments
    let mut day_counts: std::collections::HashMap<NaiveDate, i64> =
        std::collections::HashMap::new();
    let mut batch_occupied_minutes: HashSet<i64> = HashSet::new();

    // Pre-pass: register manual overrides so auto-assignment never collides or exceeds daily max
    let mut manual_resolved: Vec<Option<Result<QuickSchedulePreviewRow, String>>> =
        vec![None; input.items.len()];
    for (idx, item) in input.items.iter().enumerate() {
        let md = item.manual_date.as_deref().map(str::trim).unwrap_or("");
        let mt = item.manual_time.as_deref().map(str::trim).unwrap_or("");
        if !md.is_empty() && !mt.is_empty() {
            let parsed = (|| -> Result<(NaiveDate, chrono::NaiveTime), String> {
                Ok((parse_ymd(md)?, parse_hhmm(mt)?))
            })();
            match parsed {
                Ok((d, t)) => {
                    let local_dt = NaiveDateTime::new(d, t);
                    match resolve_local_to_utc(local_dt, &tz_name, amb_policy, non_policy) {
                        Ok(res) => {
                            let mut row_warnings: Vec<String> = Vec::new();
                            let mut status = "READY".to_string();
                            let slot_min = res.utc.timestamp() / 60;
                            if res.utc <= now_utc && !input.allow_past {
                                status = "PAST_TIME".to_string();
                                row_warnings.push("Selected time is in the past.".to_string());
                                errors.push(format!("'{}': scheduled time {} is in the past.", item.title, res.intended_local));
                            } else if occupied_utc_minutes.contains(&slot_min)
                                || !batch_occupied_minutes.insert(slot_min)
                            {
                                status = "CONFLICT".to_string();
                                row_warnings.push("Duplicate publication slot on this channel.".to_string());
                                errors.push(format!("'{}': duplicate slot at {}.", item.title, res.intended_local));
                            }
                            if let Some(ref note) = res.dst_resolution_note {
                                row_warnings.push(note.clone());
                                if status == "READY" {
                                    status = "WARNING".to_string();
                                }
                            }
                            let c = day_counts.entry(d).or_insert(0);
                            *c += 1;
                            if *c > input.max_per_day && status == "READY" {
                                status = "WARNING".to_string();
                                row_warnings.push(format!(
                                    "Manual override brings {} to {}/{} daily maximum.",
                                    d, c, input.max_per_day
                                ));
                            }
                            days_used_set.insert(d.format("%Y-%m-%d").to_string());
                            if status == "READY" || status == "WARNING" {
                                valid_count += 1;
                            } else {
                                conflict_count += 1;
                            }
                            let _ = occupied_utc_minutes.insert(slot_min);
                            manual_resolved[idx] = Some(Ok(QuickSchedulePreviewRow {
                                item_key: item.item_key.clone(),
                                title: item.title.clone(),
                                channel_id: channel.id.clone(),
                                channel_name: channel.name.clone(),
                                publication_date: d.format("%Y-%m-%d").to_string(),
                                publication_time: t.format("%H:%M").to_string(),
                                local_datetime: format!(
                                    "{}T{}",
                                    d.format("%Y-%m-%d"),
                                    t.format("%H:%M")
                                ),
                                utc_rfc3339: res.utc_rfc3339,
                                timezone: res.timezone,
                                visibility: "scheduled".to_string(),
                                schedule_status: status,
                                is_manual_override: true,
                                dst_note: res.dst_resolution_note,
                                warnings: row_warnings,
                            }));
                        }
                        Err(e) => {
                            conflict_count += 1;
                            errors.push(format!("'{}': {e}", item.title));
                            manual_resolved[idx] = Some(Err(e));
                        }
                    }
                }
                Err(e) => {
                    conflict_count += 1;
                    errors.push(format!("'{}': {e}", item.title));
                    manual_resolved[idx] = Some(Err(e));
                }
            }
        }
    }

    // Deterministic cursor across eligible publishing dates respecting first_time, interval, window & daily max
    let mut date_idx = 0usize;
    let effective_start = if first_time > window_start {
        first_time
    } else {
        window_start
    };
    let mut cursor_time = effective_start;

    for (idx, item) in input.items.iter().enumerate() {
        if let Some(mres) = &manual_resolved[idx] {
            match mres {
                Ok(row) => rows.push(row.clone()),
                Err(err_msg) => {
                    rows.push(QuickSchedulePreviewRow {
                        item_key: item.item_key.clone(),
                        title: item.title.clone(),
                        channel_id: channel.id.clone(),
                        channel_name: channel.name.clone(),
                        publication_date: item.manual_date.clone().unwrap_or_default(),
                        publication_time: item.manual_time.clone().unwrap_or_default(),
                        local_datetime: String::new(),
                        utc_rfc3339: String::new(),
                        timezone: tz_name.clone(),
                        visibility: "scheduled".to_string(),
                        schedule_status: "CONFLICT".to_string(),
                        is_manual_override: true,
                        dst_note: None,
                        warnings: vec![err_msg.clone()],
                    });
                }
            }
            continue;
        }

        let mut assigned: Option<QuickSchedulePreviewRow> = None;
        while date_idx < dates.len() {
            let d = dates[date_idx];
            let count_today = day_counts.get(&d).copied().unwrap_or(0);
            if count_today >= input.max_per_day || cursor_time > window_end {
                date_idx += 1;
                cursor_time = effective_start;
                continue;
            }

            let local_dt = NaiveDateTime::new(d, cursor_time);
            let next_mins = i64::from(cursor_time.num_seconds_from_midnight() / 60) + input.interval_minutes;
            let current_time_used = cursor_time;
            if next_mins >= 24 * 60 {
                // Midnight crossed -> exhaust rest of day cleanly
                date_idx += 1;
                cursor_time = effective_start;
            } else {
                cursor_time = NaiveDateTime::new(
                    d,
                    chrono::NaiveTime::from_num_seconds_from_midnight_opt(
                        (next_mins * 60) as u32,
                        0,
                    )
                    .unwrap(),
                )
                .time();
            }

            match resolve_local_to_utc(local_dt, &tz_name, amb_policy, non_policy) {
                Ok(res) => {
                    let slot_min = res.utc.timestamp() / 60;
                    if occupied_utc_minutes.contains(&slot_min)
                        || batch_occupied_minutes.contains(&slot_min)
                    {
                        // Slot occupied by active publication or manual override; advance to next slot cleanly
                        continue;
                    }
                    let mut row_warnings: Vec<String> = Vec::new();
                    let mut status = "READY".to_string();
                    if res.utc <= now_utc && !input.allow_past {
                        status = "PAST_TIME".to_string();
                        row_warnings.push(format!(
                            "Generated slot {} is in the past.",
                            local_dt.format("%Y-%m-%d %H:%M")
                        ));
                        errors.push(format!(
                            "'{}': slot {} is in the past.",
                            item.title,
                            local_dt.format("%Y-%m-%d %H:%M")
                        ));
                        conflict_count += 1;
                    } else {
                        valid_count += 1;
                    }
                    if let Some(ref note) = res.dst_resolution_note {
                        row_warnings.push(note.clone());
                        if status == "READY" {
                            status = "WARNING".to_string();
                        }
                    }

                    *day_counts.entry(d).or_insert(0) += 1;
                    batch_occupied_minutes.insert(slot_min);
                    days_used_set.insert(d.format("%Y-%m-%d").to_string());
                    let resolved_hhmm = current_time_used.format("%H:%M").to_string();
                    assigned = Some(QuickSchedulePreviewRow {
                        item_key: item.item_key.clone(),
                        title: item.title.clone(),
                        channel_id: channel.id.clone(),
                        channel_name: channel.name.clone(),
                        publication_date: d.format("%Y-%m-%d").to_string(),
                        publication_time: resolved_hhmm.clone(),
                        local_datetime: format!(
                            "{}T{}",
                            d.format("%Y-%m-%d"),
                            resolved_hhmm
                        ),
                        utc_rfc3339: res.utc_rfc3339,
                        timezone: res.timezone,
                        visibility: "scheduled".to_string(),
                        schedule_status: status,
                        is_manual_override: false,
                        dst_note: res.dst_resolution_note,
                        warnings: row_warnings,
                    });
                    break;
                }
                Err(e) => {
                    // Rejected DST slot -> report clearly
                    conflict_count += 1;
                    errors.push(format!("'{}' at {}: {e}", item.title, local_dt));
                    assigned = Some(QuickSchedulePreviewRow {
                        item_key: item.item_key.clone(),
                        title: item.title.clone(),
                        channel_id: channel.id.clone(),
                        channel_name: channel.name.clone(),
                        publication_date: d.format("%Y-%m-%d").to_string(),
                        publication_time: current_time_used.format("%H:%M").to_string(),
                        local_datetime: local_dt.format("%Y-%m-%dT%H:%M").to_string(),
                        utc_rfc3339: String::new(),
                        timezone: tz_name.clone(),
                        visibility: "scheduled".to_string(),
                        schedule_status: "CONFLICT".to_string(),
                        is_manual_override: false,
                        dst_note: None,
                        warnings: vec![e],
                    });
                    break;
                }
            }
        }

        if let Some(row) = assigned {
            rows.push(row);
        } else {
            unscheduled_items.push(item.title.clone());
            conflict_count += 1;
            rows.push(QuickSchedulePreviewRow {
                item_key: item.item_key.clone(),
                title: item.title.clone(),
                channel_id: channel.id.clone(),
                channel_name: channel.name.clone(),
                publication_date: String::new(),
                publication_time: String::new(),
                local_datetime: String::new(),
                utc_rfc3339: String::new(),
                timezone: tz_name.clone(),
                visibility: "scheduled".to_string(),
                schedule_status: "UNSCHEDULED".to_string(),
                is_manual_override: false,
                dst_note: None,
                warnings: vec![
                    "No remaining slots in the selected publishing dates/daily limits.".to_string(),
                ],
            });
        }
    }

    if !unscheduled_items.is_empty() {
        warnings.push(format!(
            "{} video(s) could not fit inside the configured publishing dates/window/daily limit.",
            unscheduled_items.len()
        ));
    }
    let _ = now_str;

    Ok(QuickSchedulePreviewResult {
        valid_count,
        conflict_count,
        unscheduled_count: unscheduled_items.len(),
        days_used: days_used_set.len(),
        timezone: tz_name,
        rows,
        unscheduled_items,
        errors,
        warnings,
    })
}
