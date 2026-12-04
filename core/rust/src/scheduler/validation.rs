use crate::repositories::{caption_repo, channel_repo, description_v2_repo, video_repo};
use crate::scheduler::models::{
    ChannelScheduleProfile, ScheduleConflictRecord, ScheduleValidationRecord, ValidationOutcome,
};
use crate::scheduler::repo;
use crate::scheduler::timezone::{parse_iana_timezone, utc_to_local_parts};
use crate::services::{AppContext, ServiceError};
use chrono::{DateTime, Utc};
use std::collections::HashSet;
use std::fs::File;
use std::io::Read;
use std::path::Path;
use uuid::Uuid;

#[derive(Debug, Clone)]
pub struct CandidateScheduleCheck<'a> {
    pub publication_id: &'a str,
    pub video_id: &'a str,
    pub channel_id: &'a str,
    pub scheduled_at_utc: DateTime<Utc>,
    pub timezone: &'a str,
    pub dst_resolution_note: Option<&'a str>,
    pub exclude_publication_id: Option<&'a str>,
    pub allow_duplicate: bool,
    pub extra_channel_times_utc: &'a [DateTime<Utc>],
    pub skip_past_check: bool,
}

/// Evaluates all Pre-Publishing Validation checks (VIDEO, CAPTION, DESCRIPTION, CHANNEL, SCHEDULE)
/// and all 14 Conflict Detection checks for a single candidate `(video_id, channel_id, time)` slot.
/// Safe and repeatable; never mutates the database.
pub async fn evaluate_candidate(
    ctx: &AppContext,
    cand: &CandidateScheduleCheck<'_>,
) -> Result<ValidationOutcome, ServiceError> {
    evaluate_candidate_with_profile(ctx, cand, None).await
}

pub async fn evaluate_candidate_with_profile(
    ctx: &AppContext,
    cand: &CandidateScheduleCheck<'_>,
    profile_override: Option<&ChannelScheduleProfile>,
) -> Result<ValidationOutcome, ServiceError> {
    let pool = ctx.db.pool();
    let now = Utc::now();
    let now_str = now.to_rfc3339();
    let mut checks: Vec<ScheduleValidationRecord> = Vec::new();
    let mut conflicts: Vec<ScheduleConflictRecord> = Vec::new();

    let push_check = |checks: &mut Vec<ScheduleValidationRecord>,
                      group: &str,
                      code: &str,
                      sev: &str,
                      msg: String,
                      hint: Option<&str>| {
        checks.push(ScheduleValidationRecord {
            id: Uuid::new_v4().to_string(),
            publication_id: cand.publication_id.to_string(),
            check_group: group.to_string(),
            validation_code: code.to_string(),
            severity: sev.to_string(),
            message: msg,
            video_id: cand.video_id.to_string(),
            channel_id: cand.channel_id.to_string(),
            suggested_resolution: hint.map(ToString::to_string),
            checked_at: now_str.clone(),
        });
    };

    let push_conflict = |conflicts: &mut Vec<ScheduleConflictRecord>,
                         code: &str,
                         sev: &str,
                         msg: String,
                         hint: Option<&str>| {
        conflicts.push(ScheduleConflictRecord {
            id: Uuid::new_v4().to_string(),
            publication_id: cand.publication_id.to_string(),
            conflict_code: code.to_string(),
            severity: sev.to_string(),
            message: msg,
            suggested_resolution: hint.map(ToString::to_string),
            is_resolved: false,
            resolved_at: None,
            created_at: now_str.clone(),
        });
    };

    // 1. CHANNEL & PROFILE CHECKS
    let channel_opt = channel_repo::get_by_id(pool, cand.channel_id).await?;
    let profile = match profile_override {
        Some(p) => p.clone(),
        None => match repo::get_channel_profile(pool, cand.channel_id).await? {
            Some(p) => p,
            None => ChannelScheduleProfile::default_for_channel(cand.channel_id, &now_str),
        },
    };

    if let Some(ref ch) = channel_opt {
        if !ch.is_enabled {
            let msg = format!("Target channel '{}' is disabled", ch.name);
            push_check(&mut checks, "CHANNEL", "CHANNEL_DISABLED", "BLOCKED", msg.clone(), Some("Enable the channel in Channel Manager or choose another channel"));
            push_conflict(&mut conflicts, "CHANNEL_DISABLED", "BLOCKED", msg, Some("Enable the target channel"));
        } else {
            push_check(&mut checks, "CHANNEL", "CHANNEL_OK", "PASS", format!("Channel '{}' is enabled", ch.name), None);
        }
    } else {
        let msg = format!("Target channel '{}' does not exist", cand.channel_id);
        push_check(&mut checks, "CHANNEL", "CHANNEL_NOT_FOUND", "BLOCKED", msg.clone(), Some("Select an existing channel"));
        push_conflict(&mut conflicts, "CHANNEL_NOT_FOUND", "BLOCKED", msg, Some("Select a valid channel"));
    }

    let tz_valid = parse_iana_timezone(cand.timezone).is_ok() && parse_iana_timezone(&profile.timezone).is_ok();
    if !tz_valid {
        let msg = format!("Invalid IANA timezone configuration ('{}' / profile '{}')", cand.timezone, profile.timezone);
        push_check(&mut checks, "CHANNEL", "INVALID_TIMEZONE", "BLOCKED", msg.clone(), Some("Configure a valid IANA timezone such as Asia/Kuala_Lumpur or UTC"));
        push_conflict(&mut conflicts, "INVALID_TIMEZONE", "BLOCKED", msg, Some("Fix channel timezone in Scheduling Profile"));
    } else {
        push_check(&mut checks, "CHANNEL", "TIMEZONE_OK", "PASS", format!("Valid IANA timezone '{}'", cand.timezone), None);
    }

    if let Some(note) = cand.dst_resolution_note {
        push_conflict(
            &mut conflicts,
            "DST_TRANSITION_APPLIED",
            "WARNING",
            note.to_string(),
            Some("Review resolved local time across daylight saving transition"),
        );
    }

    // 2. VIDEO FILE CHECKS
    if let Some(video) = video_repo::find_by_id(pool, cand.video_id).await? {
        let p = Path::new(&video.file_path);
        if !p.exists() || !p.is_file() {
            let msg = format!("Missing video file on disk: {}", video.file_path);
            push_check(&mut checks, "VIDEO", "VIDEO_FILE_MISSING", "BLOCKED", msg.clone(), Some("Restore the video file or re-import from its new path"));
            push_conflict(&mut conflicts, "VIDEO_FILE_MISSING", "BLOCKED", msg, Some("Locate or replace the missing video file"));
        } else {
            match std::fs::metadata(p) {
                Ok(meta) => {
                    let len1 = meta.len();
                    if len1 == 0 {
                        let msg = format!("Video file is empty (0 bytes): {}", video.filename);
                        push_check(&mut checks, "VIDEO", "VIDEO_FILE_INVALID", "BLOCKED", msg.clone(), Some("Replace with a valid non-empty video file"));
                        push_conflict(&mut conflicts, "VIDEO_FILE_INVALID", "BLOCKED", msg, Some("Replace invalid 0-byte video file"));
                    } else {
                        // Verify readable (read 1 byte) and size stability
                        let readable = File::open(p).and_then(|mut f| {
                            let mut b = [0u8; 1];
                            f.read(&mut b).map(|n| n > 0)
                        });
                        match readable {
                            Ok(true) => {
                                let len2 = std::fs::metadata(p).map(|m| m.len()).unwrap_or(len1);
                                if len2 != len1 {
                                    let msg = format!("Video file is currently being written/copied: {}", video.filename);
                                    push_check(&mut checks, "VIDEO", "VIDEO_FILE_WRITING", "BLOCKED", msg.clone(), Some("Wait until file copy finishes and re-validate"));
                                    push_conflict(&mut conflicts, "VIDEO_FILE_INVALID", "BLOCKED", msg, Some("Wait for file write to complete"));
                                } else {
                                    push_check(&mut checks, "VIDEO", "VIDEO_FILE_OK", "PASS", format!("Video '{}' verified ({} bytes)", video.filename, len1), None);
                                }
                            }
                            _ => {
                                let msg = format!("Video file is unreadable: {}", video.file_path);
                                push_check(&mut checks, "VIDEO", "VIDEO_FILE_UNREADABLE", "BLOCKED", msg.clone(), Some("Check file permissions"));
                                push_conflict(&mut conflicts, "VIDEO_FILE_INVALID", "BLOCKED", msg, Some("Fix file permissions"));
                            }
                        }
                    }
                }
                Err(e) => {
                    let msg = format!("Cannot inspect video metadata ({}): {e}", video.filename);
                    push_check(&mut checks, "VIDEO", "VIDEO_FILE_INVALID", "BLOCKED", msg.clone(), Some("Verify file exists and is readable"));
                    push_conflict(&mut conflicts, "VIDEO_FILE_INVALID", "BLOCKED", msg, Some("Verify video file"));
                }
            }
        }
    } else {
        let msg = format!("Video record '{}' not found", cand.video_id);
        push_check(&mut checks, "VIDEO", "VIDEO_NOT_FOUND", "BLOCKED", msg.clone(), Some("Select an imported video"));
        push_conflict(&mut conflicts, "VIDEO_FILE_MISSING", "BLOCKED", msg, Some("Select a valid video"));
    }

    // 3. CAPTION & PER-CHANNEL DESCRIPTION CHECKS
    let desc_opt = description_v2_repo::get_view_by_video_channel(pool, cand.video_id, cand.channel_id).await?;
    let has_approved_desc = desc_opt
        .as_ref()
        .map(|d| {
            d.status == "approved"
                && d.approved_content
                    .as_deref()
                    .map(|s| !s.trim().is_empty())
                    .unwrap_or(false)
        })
        .unwrap_or(false);

    let cap_opt = caption_repo::get_by_video_id(pool, cand.video_id).await?;
    match cap_opt.as_ref().map(|c| c.status.as_str()) {
        None | Some("missing_caption") => {
            if has_approved_desc {
                push_check(
                    &mut checks,
                    "CAPTION",
                    "CAPTION_NOT_REQUIRED",
                    "PASS",
                    "Approved channel description present; separate TXT caption not required".to_string(),
                    None,
                );
            } else if profile.missing_caption_policy != "ignore" {
                let sev = if profile.missing_caption_policy == "blocked" { "BLOCKED" } else { "WARNING" };
                push_check(
                    &mut checks,
                    "CAPTION",
                    "CAPTION_MISSING",
                    sev,
                    "Video has no matched TXT caption file".to_string(),
                    Some("Match or assign a TXT caption in Video Library, or adjust channel caption policy"),
                );
            } else {
                push_check(&mut checks, "CAPTION", "CAPTION_IGNORED", "PASS", "Missing caption allowed by channel policy".to_string(), None);
            }
        }
        Some("empty_caption") => {
            if profile.empty_caption_policy != "ignore" {
                let sev = if profile.empty_caption_policy == "blocked" { "BLOCKED" } else { "WARNING" };
                push_check(
                    &mut checks,
                    "CAPTION",
                    "CAPTION_EMPTY",
                    sev,
                    "Matched TXT caption file is empty".to_string(),
                    Some("Populate or replace the caption file"),
                );
            } else {
                push_check(&mut checks, "CAPTION", "CAPTION_EMPTY_IGNORED", "PASS", "Empty caption allowed by channel policy".to_string(), None);
            }
        }
        Some("invalid_caption") => {
            push_check(&mut checks, "CAPTION", "CAPTION_INVALID", "WARNING", "Matched caption file has invalid encoding".to_string(), Some("Save caption file as UTF-8"));
        }
        _ => {
            push_check(&mut checks, "CAPTION", "CAPTION_OK", "PASS", "Caption matched and valid".to_string(), None);
        }
    }

    // 4. PER-CHANNEL DESCRIPTION APPROVAL CHECKS
    let req_sev = if profile.require_approved_description { "BLOCKED" } else { "WARNING" };
    match desc_opt {
        None => {
            let msg = "No Description exists for this video on the target channel".to_string();
            push_check(&mut checks, "DESCRIPTION", "DESCRIPTION_MISSING", req_sev, msg.clone(), Some("Generate and approve a Description in Description Studio for this channel"));
            push_conflict(&mut conflicts, "DESCRIPTION_UNAPPROVED", req_sev, msg, Some("Open Description Studio to generate and approve a description"));
        }
        Some(ref d) if d.status != "approved" => {
            let msg = format!("Description for this channel is '{}' (not approved)", d.status);
            push_check(&mut checks, "DESCRIPTION", "DESCRIPTION_UNAPPROVED", req_sev, msg.clone(), Some("Approve the Description in Description Studio -> Review & Approval"));
            push_conflict(&mut conflicts, "DESCRIPTION_UNAPPROVED", req_sev, msg, Some("Review and approve the description"));
        }
        Some(ref d) if d.approved_content.as_deref().map(|s| s.trim().is_empty()).unwrap_or(true) => {
            let msg = "Approved description content is empty".to_string();
            push_check(&mut checks, "DESCRIPTION", "DESCRIPTION_EMPTY", "BLOCKED", msg.clone(), Some("Edit and approve non-empty description text"));
            push_conflict(&mut conflicts, "DESCRIPTION_UNAPPROVED", "BLOCKED", msg, Some("Provide non-empty description text"));
        }
        Some(_) => {
            push_check(&mut checks, "DESCRIPTION", "DESCRIPTION_APPROVED", "PASS", "Approved channel-specific description present".to_string(), None);
        }
    }

    // 5. SCHEDULE RULES & CONFLICT CHECKS (scoped strictly to this channel!)
    if !cand.skip_past_check && cand.scheduled_at_utc < now {
        let msg = format!("Scheduled time {} is in the past", cand.scheduled_at_utc.to_rfc3339());
        push_check(&mut checks, "SCHEDULE", "TIME_IN_PAST", "BLOCKED", msg.clone(), Some("Choose a future date and time"));
        push_conflict(&mut conflicts, "TIME_IN_PAST", "BLOCKED", msg, Some("Reschedule to a future slot"));
    }

    if !cand.allow_duplicate
        && repo::has_active_duplicate(pool, cand.video_id, cand.channel_id, cand.exclude_publication_id).await?
    {
        let msg = "Duplicate active schedule exists for this video and channel".to_string();
        push_check(&mut checks, "SCHEDULE", "DUPLICATE_VIDEO_CHANNEL", "BLOCKED", msg.clone(), Some("Skip duplicate or cancel the existing schedule first"));
        push_conflict(&mut conflicts, "DUPLICATE_VIDEO_CHANNEL", "BLOCKED", msg, Some("Skip or replace the existing scheduled publication"));
    }

    if tz_valid {
        let (date_key, week_key, weekday, _disp) =
            utc_to_local_parts(cand.scheduled_at_utc, &profile.timezone)
                .map_err(ServiceError::Validation)?;

        // Weekday check
        let allowed_days: HashSet<u32> = profile.allowed_days().into_iter().collect();
        if !allowed_days.contains(&weekday) {
            let msg = format!("Local date {date_key} (ISO weekday {weekday}) is outside channel's allowed publishing days");
            push_check(&mut checks, "SCHEDULE", "DISALLOWED_WEEKDAY", "BLOCKED", msg.clone(), Some("Move to an allowed publishing weekday or update Channel Scheduling Profile"));
            push_conflict(&mut conflicts, "DISALLOWED_WEEKDAY", "BLOCKED", msg, Some("Move to next allowed weekday"));
        }

        // Blackout date check
        let blackouts: HashSet<String> = profile.blackout_dates().into_iter().collect();
        if blackouts.contains(&date_key) {
            let msg = format!("Local date {date_key} is a channel blackout date");
            push_check(&mut checks, "SCHEDULE", "BLACKOUT_DATE", "BLOCKED", msg.clone(), Some("Move to a non-blackout date"));
            push_conflict(&mut conflicts, "BLACKOUT_DATE", "BLOCKED", msg, Some("Move to next available slot"));
        }

        // Existing active schedules on THIS channel + any in-flight batch slots on THIS channel
        let existing = repo::list_active_for_channel(pool, cand.channel_id, cand.exclude_publication_id).await?;
        let mut channel_times: Vec<DateTime<Utc>> = existing
            .iter()
            .filter_map(|e| DateTime::parse_from_rfc3339(&e.scheduled_at_utc).ok().map(|d| d.with_timezone(&Utc)))
            .collect();
        channel_times.extend_from_slice(cand.extra_channel_times_utc);

        let mut same_day_count: i64 = 0;
        let mut same_week_count: i64 = 0;
        let mut min_gap_violated = false;
        let mut exact_collision = false;

        for other_utc in &channel_times {
            let diff_mins = (cand.scheduled_at_utc - *other_utc).num_minutes().abs();
            if diff_mins == 0 {
                exact_collision = true;
            }
            if profile.min_interval_minutes > 0 && diff_mins < profile.min_interval_minutes {
                min_gap_violated = true;
            }
            if let Ok((other_day, other_week, _, _)) = utc_to_local_parts(*other_utc, &profile.timezone) {
                if other_day == date_key {
                    same_day_count += 1;
                }
                if other_week == week_key {
                    same_week_count += 1;
                }
            }
        }

        if exact_collision {
            let msg = format!("Another publication on this channel is already scheduled at {}", cand.scheduled_at_utc.to_rfc3339());
            push_check(&mut checks, "SCHEDULE", "SLOT_COLLISION", "BLOCKED", msg.clone(), Some("Move to next available slot"));
            push_conflict(&mut conflicts, "SLOT_COLLISION", "BLOCKED", msg, Some("Auto-resolve to next available slot"));
        }

        if same_day_count + 1 > profile.max_per_day {
            let msg = format!("Channel daily limit ({}) exceeded on {date_key} (already {same_day_count})", profile.max_per_day);
            push_check(&mut checks, "SCHEDULE", "DAILY_LIMIT_EXCEEDED", "BLOCKED", msg.clone(), Some("Move to next day within range"));
            push_conflict(&mut conflicts, "DAILY_LIMIT_EXCEEDED", "BLOCKED", msg, Some("Auto-resolve to next day"));
        }

        if same_week_count + 1 > profile.max_per_week {
            let msg = format!("Channel weekly limit ({}) exceeded in {week_key} (already {same_week_count})", profile.max_per_week);
            push_check(&mut checks, "SCHEDULE", "WEEKLY_LIMIT_EXCEEDED", "BLOCKED", msg.clone(), Some("Move to next week within range"));
            push_conflict(&mut conflicts, "WEEKLY_LIMIT_EXCEEDED", "BLOCKED", msg, Some("Auto-resolve to next week"));
        }

        if min_gap_violated {
            let msg = format!(
                "Minimum interval ({} min) violated between publications on this channel",
                profile.min_interval_minutes
            );
            push_check(&mut checks, "SCHEDULE", "MIN_INTERVAL_VIOLATED", "BLOCKED", msg.clone(), Some("Space out scheduled time to satisfy minimum interval"));
            push_conflict(&mut conflicts, "MIN_INTERVAL_VIOLATED", "BLOCKED", msg, Some("Auto-resolve to next eligible slot"));
        }
    }

    let has_blocked = checks.iter().any(|c| c.severity == "BLOCKED")
        || conflicts.iter().any(|c| c.severity == "BLOCKED");
    let has_warning = checks.iter().any(|c| c.severity == "WARNING")
        || conflicts.iter().any(|c| c.severity == "WARNING");

    let overall_status = if has_blocked {
        "blocked"
    } else if has_warning {
        "warning"
    } else {
        "pass"
    }
    .to_string();

    Ok(ValidationOutcome {
        overall_status,
        checks,
        conflicts,
    })
}
