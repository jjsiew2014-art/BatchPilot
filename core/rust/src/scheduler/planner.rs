use crate::repositories::{channel_repo, description_v2_repo, video_repo};
use crate::scheduler::conflicts::find_next_available_slot;
use crate::scheduler::models::{
    BulkConfirmResult, BulkPreviewItem, BulkSchedulePreview, BulkScheduleRequest,
    ChannelScheduleProfile, CustomChannelRuleOverride, PublishingPlanRecord,
    ScheduleConflictRecord, ScheduleExecutionLogRecord, ScheduledPublicationRecord,
    ScheduledPublicationView,
};
use crate::scheduler::repo;
use crate::scheduler::timezone::{parse_hhmm, parse_iana_timezone, parse_ymd, resolve_local_to_utc, DstAmbiguousPolicy, DstNonexistentPolicy};
use crate::scheduler::validation::{evaluate_candidate_with_profile, CandidateScheduleCheck};
use crate::services::{AppContext, ServiceError};
use chrono::{DateTime, NaiveDateTime, Utc};
use serde_json::json;
use std::collections::{HashMap, HashSet};
use uuid::Uuid;

/// Builds a deterministic `(video_id, channel_id)` ordering according to the selected strategy:
/// - `sequential`: preserves user's video order; schedules each video across selected channels
/// - `round_robin`: rotates across user-defined channel order while preserving video order
/// - `custom_rules`: preserves video/channel pairing using per-channel custom rule overrides
pub fn build_assignment_pairs(
    video_ids: &[String],
    channel_ids: &[String],
    strategy: &str,
) -> Vec<(String, String)> {
    let mut pairs = Vec::new();
    match strategy {
        "round_robin" => {
            // Distribute each video cleanly across the channel rotation in user-specified order
            if channel_ids.len() == 1 {
                for v in video_ids {
                    pairs.push((v.clone(), channel_ids[0].clone()));
                }
            } else {
                // Round-robin rotation: (v0, c0), (v1, c1), (v2, c0)... when channels > 1
                // and if user selected multiple videos, each video gets assigned in predictable rotation
                for (idx, v) in video_ids.iter().enumerate() {
                    let ch = &channel_ids[idx % channel_ids.len()];
                    pairs.push((v.clone(), ch.clone()));
                }
            }
        }
        _ => {
            // Sequential / Custom Rules: every (video, channel) combination in sorted order
            for v in video_ids {
                for c in channel_ids {
                    pairs.push((v.clone(), c.clone()));
                }
            }
        }
    }
    pairs
}

fn effective_profile_for_request(
    base: &ChannelScheduleProfile,
    req: &BulkScheduleRequest,
    override_opt: Option<&CustomChannelRuleOverride>,
) -> ChannelScheduleProfile {
    let mut p = base.clone();

    if req.strategy != "custom_rules" {
        if !req.timezone.trim().is_empty() && req.timezone != "CHANNEL_DEFAULT" {
            p.timezone = req.timezone.trim().to_string();
        }
        if let Some(ref days) = req.allowed_days {
            if !days.is_empty() {
                p.allowed_days_json = serde_json::to_string(days).unwrap_or(p.allowed_days_json);
            }
        }
        if let Some(ref times) = req.preferred_times {
            if !times.is_empty() {
                p.preferred_times_json = serde_json::to_string(times).unwrap_or(p.preferred_times_json);
            }
        } else if p.preferred_times().is_empty() && !req.start_time.trim().is_empty() {
            p.preferred_times_json = serde_json::to_string(&vec![req.start_time.trim()]).unwrap_or(p.preferred_times_json);
        }
        if let Some(d) = req.max_per_day {
            p.max_per_day = d.max(1);
        }
        if let Some(w) = req.max_per_week {
            p.max_per_week = w.max(1);
        }
        if let Some(m) = req.min_interval_minutes {
            p.min_interval_minutes = m.max(0);
        }
        // In standard Bulk Wizard modes (sequential / round_robin), treat unapproved descriptions as WARNING
        // rather than blocking the bulk plan.
        p.require_approved_description = false;
    }

    if let Some(ov) = override_opt {
        if let Some(ref tz) = ov.timezone {
            if !tz.trim().is_empty() {
                p.timezone = tz.trim().to_string();
            }
        }
        if let Some(ref days) = ov.allowed_days {
            if !days.is_empty() {
                p.allowed_days_json = serde_json::to_string(days).unwrap_or(p.allowed_days_json);
            }
        }
        if let Some(ref times) = ov.preferred_times {
            if !times.is_empty() {
                p.preferred_times_json = serde_json::to_string(times).unwrap_or(p.preferred_times_json);
            }
        }
        if let Some(d) = ov.max_per_day {
            p.max_per_day = d.max(1);
        }
        if let Some(w) = ov.max_per_week {
            p.max_per_week = w.max(1);
        }
        if let Some(m) = ov.min_interval_minutes {
            p.min_interval_minutes = m.max(0);
        }
    }
    p
}

/// Generates a complete, non-destructive bulk scheduling preview without writing to SQLite.
pub async fn preview_bulk_schedule(
    ctx: &AppContext,
    req: &BulkScheduleRequest,
) -> Result<BulkSchedulePreview, ServiceError> {
    if req.video_ids.is_empty() || req.channel_ids.is_empty() {
        return Err(ServiceError::Validation(
            "Select at least one video and one channel for bulk scheduling".to_string(),
        ));
    }
    if !matches!(
        req.strategy.as_str(),
        "sequential" | "round_robin" | "custom_rules"
    ) {
        return Err(ServiceError::Validation(format!(
            "Unsupported assignment strategy: '{}'",
            req.strategy
        )));
    }

    let range_start = parse_ymd(&req.start_date).map_err(ServiceError::Validation)?;
    let range_end = parse_ymd(&req.end_date).map_err(ServiceError::Validation)?;
    if range_end < range_start {
        return Err(ServiceError::Validation(
            "end_date must be on or after start_date".to_string(),
        ));
    }
    if !req.timezone.trim().is_empty() && req.timezone != "CHANNEL_DEFAULT" {
        parse_iana_timezone(&req.timezone).map_err(ServiceError::Validation)?;
    }

    let now = Utc::now();
    let now_str = now.to_rfc3339();
    let pairs = build_assignment_pairs(&req.video_ids, &req.channel_ids, &req.strategy);

    let override_map: HashMap<&str, &CustomChannelRuleOverride> = req
        .channel_overrides
        .iter()
        .map(|o| (o.channel_id.as_str(), o))
        .collect();

    // Preload per-channel profiles & existing active scheduled times
    let mut channel_profiles: HashMap<String, ChannelScheduleProfile> = HashMap::new();
    let mut channel_names: HashMap<String, String> = HashMap::new();
    let mut reserved_times: HashMap<String, Vec<DateTime<Utc>>> = HashMap::new();

    for cid in &req.channel_ids {
        let ch = channel_repo::get_by_id(ctx.db.pool(), cid)
            .await?
            .ok_or_else(|| ServiceError::NotFound(format!("Channel not found: {cid}")))?;
        channel_names.insert(cid.clone(), ch.name);

        let base_prof = match repo::get_channel_profile(ctx.db.pool(), cid).await? {
            Some(p) => p,
            None => ChannelScheduleProfile::default_for_channel(cid, &now_str),
        };
        let eff = effective_profile_for_request(&base_prof, req, override_map.get(cid.as_str()).copied());
        parse_iana_timezone(&eff.timezone).map_err(ServiceError::Validation)?;
        channel_profiles.insert(cid.clone(), eff);

        let existing: Vec<DateTime<Utc>> = repo::list_active_for_channel(ctx.db.pool(), cid, None)
            .await?
            .into_iter()
            .filter_map(|e| {
                DateTime::parse_from_rfc3339(&e.scheduled_at_utc)
                    .ok()
                    .map(|d| d.with_timezone(&Utc))
            })
            .collect();
        reserved_times.insert(cid.clone(), existing);
    }

    let mut preview_items: Vec<BulkPreviewItem> = Vec::with_capacity(pairs.len());
    let mut seen_batch_pairs: HashSet<(String, String)> = HashSet::new();
    let mut batch_only_reserved: HashMap<String, Vec<DateTime<Utc>>> = HashMap::new();

    for (idx, (vid_id, ch_id)) in pairs.into_iter().enumerate() {
        let video = video_repo::find_by_id(ctx.db.pool(), &vid_id)
            .await?
            .ok_or_else(|| ServiceError::NotFound(format!("Video not found: {vid_id}")))?;
        let ch_name = channel_names.get(&ch_id).cloned().unwrap_or_default();
        let profile = &channel_profiles[&ch_id];

        let mut extra_blackouts = req.blackout_dates.clone();
        let mut extra_priority = req.priority_dates.clone();
        if let Some(ov) = override_map.get(ch_id.as_str()) {
            if let Some(ref b) = ov.blackout_dates {
                extra_blackouts.extend(b.iter().cloned());
            }
            if let Some(ref pr) = ov.priority_dates {
                extra_priority.extend(pr.iter().cloned());
            }
        }

        let all_taken = reserved_times.get(&ch_id).map(Vec::as_slice).unwrap_or(&[]);
        let slot_opt = find_next_available_slot(
            profile,
            range_start,
            range_end,
            None,
            None,
            &extra_blackouts,
            &extra_priority,
            all_taken,
            now,
        )
        .map_err(ServiceError::Validation)?;

        let desc_status = description_v2_repo::get_view_by_video_channel(ctx.db.pool(), &vid_id, &ch_id)
            .await?
            .map(|d| d.status)
            .unwrap_or_else(|| "not_generated".to_string());

        let temp_pub_id = format!("preview-{idx}");

        if let Some(slot) = slot_opt {
            let batch_extras = batch_only_reserved.get(&ch_id).map(Vec::as_slice).unwrap_or(&[]);
            let mut outcome = evaluate_candidate_with_profile(
                ctx,
                &CandidateScheduleCheck {
                    publication_id: &temp_pub_id,
                    video_id: &vid_id,
                    channel_id: &ch_id,
                    scheduled_at_utc: slot.utc,
                    timezone: &slot.timezone,
                    dst_resolution_note: slot.dst_resolution_note.as_deref(),
                    exclude_publication_id: None,
                    allow_duplicate: req.allow_duplicate,
                    extra_channel_times_utc: batch_extras,
                    skip_past_check: false,
                },
                Some(profile),
            )
            .await?;

            if !req.allow_duplicate && !seen_batch_pairs.insert((vid_id.clone(), ch_id.clone())) {
                outcome.conflicts.push(ScheduleConflictRecord {
                    id: Uuid::new_v4().to_string(),
                    publication_id: temp_pub_id.clone(),
                    conflict_code: "BATCH_DUPLICATE_PAIR".to_string(),
                    severity: "BLOCKED".to_string(),
                    message: "Duplicate (video, channel) pair inside the same batch request".to_string(),
                    suggested_resolution: Some("Remove duplicate entry".to_string()),
                    is_resolved: false,
                    resolved_at: None,
                    created_at: now_str.clone(),
                });
                outcome.overall_status = "blocked".to_string();
            }

            // Reserve slot so subsequent items on the SAME channel respect daily/weekly/interval limits
            reserved_times.entry(ch_id.clone()).or_default().push(slot.utc);
            batch_only_reserved.entry(ch_id.clone()).or_default().push(slot.utc);

            let parts: Vec<&str> = slot.intended_local.split('T').collect();
            let s_date = parts.first().copied().unwrap_or(&req.start_date).to_string();
            let s_time = parts.get(1).copied().unwrap_or("12:00:00").chars().take(5).collect();

            let conflict_status = if outcome.conflicts.iter().any(|c| c.severity == "BLOCKED") {
                "blocked"
            } else if outcome.conflicts.iter().any(|c| c.severity == "WARNING") {
                "warning"
            } else {
                "clear"
            }
            .to_string();

            preview_items.push(BulkPreviewItem {
                index: idx,
                video_id: vid_id,
                video_filename: video.filename,
                channel_id: ch_id,
                channel_name: ch_name,
                scheduled_date: s_date,
                scheduled_time: s_time,
                scheduled_at_utc: slot.utc_rfc3339,
                intended_local_datetime: slot.intended_local,
                timezone: slot.timezone,
                dst_resolution_note: slot.dst_resolution_note,
                description_status: desc_status,
                validation_status: outcome.overall_status,
                conflict_status,
                conflicts: outcome.conflicts,
                validation_checks: outcome.checks,
            });
        } else {
            // No slot fits inside requested [start_date, end_date] -> NEVER shift outside date range!
            let fallback_time = parse_hhmm(&req.start_time).unwrap_or_else(|_| chrono::NaiveTime::from_hms_opt(12, 0, 0).unwrap());
            let fallback_local = NaiveDateTime::new(range_end, fallback_time);
            let fallback_utc = resolve_local_to_utc(
                fallback_local,
                &profile.timezone,
                DstAmbiguousPolicy::Earlier,
                DstNonexistentPolicy::ShiftForward,
            )
            .map(|r| r.utc_rfc3339)
            .unwrap_or_else(|_| now_str.clone());

            let conflict = ScheduleConflictRecord {
                id: Uuid::new_v4().to_string(),
                publication_id: temp_pub_id,
                conflict_code: "NO_SLOT_IN_DATE_RANGE".to_string(),
                severity: "BLOCKED".to_string(),
                message: format!(
                    "No available publishing slot for channel '{}' within {}..{} under current daily/weekly/interval/blackout rules",
                    ch_name, req.start_date, req.end_date
                ),
                suggested_resolution: Some("Expand date range, add more daily time slots, or raise channel daily/weekly limits".to_string()),
                is_resolved: false,
                resolved_at: None,
                created_at: now_str.clone(),
            };

            preview_items.push(BulkPreviewItem {
                index: idx,
                video_id: vid_id,
                video_filename: video.filename,
                channel_id: ch_id,
                channel_name: ch_name,
                scheduled_date: req.end_date.clone(),
                scheduled_time: req.start_time.clone(),
                scheduled_at_utc: fallback_utc,
                intended_local_datetime: fallback_local.format("%Y-%m-%dT%H:%M:%S").to_string(),
                timezone: profile.timezone.clone(),
                dst_resolution_note: None,
                description_status: desc_status,
                validation_status: "blocked".to_string(),
                conflict_status: "blocked".to_string(),
                conflicts: vec![conflict],
                validation_checks: vec![],
            });
        }
    }

    let first_utc = preview_items
        .iter()
        .filter(|i| i.validation_status != "blocked")
        .map(|i| i.scheduled_at_utc.clone())
        .min();
    let last_utc = preview_items
        .iter()
        .filter(|i| i.validation_status != "blocked")
        .map(|i| i.scheduled_at_utc.clone())
        .max();

    let unique_days: HashSet<&str> = preview_items
        .iter()
        .filter(|i| i.validation_status != "blocked")
        .map(|i| i.scheduled_date.as_str())
        .collect();

    let conflict_count = preview_items.iter().filter(|i| !i.conflicts.is_empty()).count();
    let warning_count = preview_items.iter().filter(|i| i.validation_status == "warning").count();
    let blocked_count = preview_items.iter().filter(|i| i.validation_status == "blocked").count();

    Ok(BulkSchedulePreview {
        plan_name: req.plan_name.clone(),
        strategy: req.strategy.clone(),
        start_date: req.start_date.clone(),
        end_date: req.end_date.clone(),
        timezone: req.timezone.clone(),
        total_videos: req.video_ids.len(),
        total_tasks: preview_items.len(),
        channel_count: req.channel_ids.len(),
        first_scheduled_utc: first_utc,
        last_scheduled_utc: last_utc,
        total_days_required: unique_days.len() as i64,
        conflict_count,
        warning_count,
        blocked_count,
        items: preview_items,
    })
}

/// Commits a bulk schedule inside a single SQLite database transaction.
/// - If `allow_partial == false` and ANY item is `blocked`, rolls back cleanly without saving partial rows!
/// - If `allow_partial == true`, saves all non-blocked items atomically and returns both `created` and `rejected`.
pub async fn confirm_bulk_schedule(
    ctx: &AppContext,
    req: &BulkScheduleRequest,
) -> Result<BulkConfirmResult, ServiceError> {
    ctx.events.emit(
        "BULK_SCHEDULE_STARTED",
        json!({
            "plan_name": req.plan_name,
            "videos": req.video_ids.len(),
            "channels": req.channel_ids.len()
        }),
    );

    let preview = preview_bulk_schedule(ctx, req).await?;

    if preview.blocked_count > 0 && !req.allow_partial {
        let details: Vec<String> = preview
            .items
            .iter()
            .filter(|i| i.validation_status == "blocked")
            .take(3)
            .map(|i| {
                let reasons: Vec<String> = i
                    .conflicts
                    .iter()
                    .filter(|c| c.severity == "BLOCKED")
                    .map(|c| format!("{}: {}", c.conflict_code, c.message))
                    .collect();
                format!(
                    "{} -> {} ({})",
                    i.video_filename,
                    i.channel_name,
                    if reasons.is_empty() {
                        "Blocked by validation".to_string()
                    } else {
                        reasons.join("; ")
                    }
                )
            })
            .collect();
        return Err(ServiceError::Conflict(format!(
            "Bulk schedule has {} blocked item(s) [{}]. Resolve conflicts first, check 'Allow duplicate' if rescheduling existing items, or enable partial scheduling.",
            preview.blocked_count,
            details.join(" | ")
        )));
    }

    let now = Utc::now().to_rfc3339();
    let plan_id = Uuid::new_v4().to_string();

    let mut valid_items = Vec::new();
    let mut rejected_items = Vec::new();
    for item in preview.items {
        if item.validation_status == "blocked" {
            rejected_items.push(item);
        } else {
            valid_items.push(item);
        }
    }

    let plan = PublishingPlanRecord {
        id: plan_id.clone(),
        name: req.plan_name.trim().to_string(),
        strategy: req.strategy.clone(),
        start_date: req.start_date.clone(),
        end_date: req.end_date.clone(),
        timezone: req.timezone.clone(),
        total_items: (valid_items.len() + rejected_items.len()) as i64,
        created_items: valid_items.len() as i64,
        rejected_items: rejected_items.len() as i64,
        status: if rejected_items.is_empty() {
            "confirmed".to_string()
        } else {
            "partial".to_string()
        },
        notes: req.notes.clone(),
        created_at: now.clone(),
        updated_at: now.clone(),
    };

    let mut tx = ctx.db.pool().begin().await?;
    repo::insert_plan_tx(&mut tx, &plan).await?;

    let mut created_ids = Vec::with_capacity(valid_items.len());
    for item in &valid_items {
        let pub_id = Uuid::new_v4().to_string();
        let desc_opt = description_v2_repo::get_view_by_video_channel(
            ctx.db.pool(),
            &item.video_id,
            &item.channel_id,
        )
        .await?;
        let prof = repo::get_channel_profile(ctx.db.pool(), &item.channel_id)
            .await?
            .unwrap_or_else(|| ChannelScheduleProfile::default_for_channel(&item.channel_id, &now));

        let title = desc_opt
            .as_ref()
            .and_then(|d| if d.title_input.trim().is_empty() { None } else { Some(d.title_input.clone()) })
            .unwrap_or_else(|| item.video_filename.clone());

        let status = if item.validation_status == "pass" {
            "ready"
        } else {
            "scheduled"
        }
        .to_string();

        let rec = ScheduledPublicationRecord {
            id: pub_id.clone(),
            video_id: item.video_id.clone(),
            channel_id: item.channel_id.clone(),
            plan_id: Some(plan_id.clone()),
            rule_id: None,
            description_id: desc_opt.as_ref().map(|d| d.id.clone()),
            description_version_id: desc_opt
                .as_ref()
                .and_then(|d| d.approved_version_id.clone().or_else(|| d.current_version_id.clone())),
            title,
            visibility: prof.default_visibility,
            publishing_mode: prof.default_publishing_mode,
            scheduled_at_utc: item.scheduled_at_utc.clone(),
            timezone: item.timezone.clone(),
            intended_local_datetime: item.intended_local_datetime.clone(),
            dst_resolution_note: item.dst_resolution_note.clone(),
            status: status.clone(),
            validation_status: item.validation_status.clone(),
            is_manually_modified: false,
            allow_duplicate_nonce: if req.allow_duplicate {
                Uuid::new_v4().to_string()
            } else {
                String::new()
            },
            lock_owner: None,
            locked_at: None,
            last_validated_at: Some(now.clone()),
            due_detected_at: None,
            notes: req.notes.clone(),
            created_at: now.clone(),
            updated_at: now.clone(),
        };

        repo::insert_publication_tx(&mut tx, &rec).await?;

        let mut checks = item.validation_checks.clone();
        for c in &mut checks {
            c.publication_id = pub_id.clone();
        }
        repo::replace_validations_tx(&mut tx, &pub_id, &checks).await?;

        let mut conflicts = item.conflicts.clone();
        for c in &mut conflicts {
            c.publication_id = pub_id.clone();
        }
        repo::replace_conflicts_tx(&mut tx, &pub_id, &conflicts).await?;

        repo::insert_log_tx(
            &mut tx,
            &ScheduleExecutionLogRecord {
                id: Uuid::new_v4().to_string(),
                publication_id: pub_id.clone(),
                event_type: "BULK_CREATED".to_string(),
                from_status: None,
                to_status: Some(status),
                message: format!("Created via bulk plan '{}'", plan.name),
                details_json: "{}".to_string(),
                created_at: now.clone(),
            },
        )
        .await?;

        created_ids.push(pub_id);
    }

    tx.commit().await?;

    let mut created_views: Vec<ScheduledPublicationView> = Vec::with_capacity(created_ids.len());
    for id in created_ids {
        if let Some(v) = repo::get_publication_view(ctx.db.pool(), &id).await? {
            created_views.push(v);
        }
    }

    ctx.events.emit(
        "BULK_SCHEDULE_COMPLETED",
        json!({
            "plan_id": plan.id,
            "created_count": created_views.len(),
            "rejected_count": rejected_items.len()
        }),
    );

    Ok(BulkConfirmResult {
        plan,
        created: created_views,
        rejected: rejected_items,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sequential_and_round_robin_ordering_is_deterministic() {
        let vids = vec!["v1".into(), "v2".into(), "v3".into(), "v4".into()];
        let chs = vec!["cA".into(), "cB".into()];

        let seq = build_assignment_pairs(&vids, &chs, "sequential");
        assert_eq!(seq.len(), 8);
        assert_eq!(seq[0], ("v1".into(), "cA".into()));
        assert_eq!(seq[1], ("v1".into(), "cB".into()));
        assert_eq!(seq[2], ("v2".into(), "cA".into()));

        let rr = build_assignment_pairs(&vids, &chs, "round_robin");
        assert_eq!(rr.len(), 4);
        assert_eq!(
            rr,
            vec![
                ("v1".into(), "cA".into()),
                ("v2".into(), "cB".into()),
                ("v3".into(), "cA".into()),
                ("v4".into(), "cB".into()),
            ]
        );
    }
}
