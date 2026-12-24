use crate::repositories::{channel_repo, description_v2_repo, video_repo};
use crate::scheduler::models::{
    BucketCount, ChannelScheduleProfile, ChannelScheduleSummary, CreatePublicationInput,
    ScheduleConflictRecord, ScheduleExecutionLogRecord, ScheduleReportSummary,
    ScheduleTemplateRecord, ScheduledPublicationRecord, ScheduledPublicationView,
    UpdatePublicationInput, UpsertChannelScheduleProfileInput, ValidationOutcome,
};
use crate::scheduler::repo;
use crate::scheduler::state_machine::{validate_schedule_transition, ScheduleStatus};
use crate::scheduler::timezone::{
    parse_hhmm, parse_iana_timezone, parse_ymd, resolve_local_to_utc, utc_to_local_parts,
    DstAmbiguousPolicy, DstNonexistentPolicy,
};
use crate::scheduler::validation::{evaluate_candidate, CandidateScheduleCheck};
use crate::services::{AppContext, ServiceError};
use crate::state_machine::TaskState;
use chrono::{DateTime, NaiveDateTime, Utc};
use serde_json::json;
use std::collections::BTreeMap;
use std::str::FromStr;
use uuid::Uuid;

// --- Channel Scheduling Profiles ---

pub async fn get_channel_schedule_profile(
    ctx: &AppContext,
    channel_id: &str,
) -> Result<ChannelScheduleProfile, ServiceError> {
    channel_repo::get_by_id(ctx.db.pool(), channel_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Channel not found: {channel_id}")))?;
    let now = Utc::now().to_rfc3339();
    Ok(repo::get_channel_profile(ctx.db.pool(), channel_id)
        .await?
        .unwrap_or_else(|| ChannelScheduleProfile::default_for_channel(channel_id, &now)))
}

pub async fn list_channel_schedule_profiles(
    ctx: &AppContext,
) -> Result<Vec<ChannelScheduleProfile>, ServiceError> {
    Ok(repo::list_channel_profiles(ctx.db.pool()).await?)
}

pub async fn upsert_channel_schedule_profile(
    ctx: &AppContext,
    input: UpsertChannelScheduleProfileInput,
) -> Result<ChannelScheduleProfile, ServiceError> {
    channel_repo::get_by_id(ctx.db.pool(), &input.channel_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Channel not found: {}", input.channel_id)))?;

    parse_iana_timezone(&input.timezone).map_err(ServiceError::Validation)?;
    if input.allowed_days.is_empty() || input.allowed_days.iter().any(|d| *d < 1 || *d > 7) {
        return Err(ServiceError::Validation(
            "allowed_days must contain ISO weekday numbers 1..7".to_string(),
        ));
    }
    if input.preferred_times.is_empty() {
        return Err(ServiceError::Validation(
            "At least one preferred publishing time (HH:MM) is required".to_string(),
        ));
    }
    for t in &input.preferred_times {
        parse_hhmm(t).map_err(ServiceError::Validation)?;
    }
    for d in input.blackout_dates.iter().chain(input.priority_dates.iter()) {
        parse_ymd(d).map_err(ServiceError::Validation)?;
    }

    let now = Utc::now().to_rfc3339();
    let existing = repo::get_channel_profile(ctx.db.pool(), &input.channel_id).await?;
    let profile = ChannelScheduleProfile {
        id: existing
            .as_ref()
            .map(|p| p.id.clone())
            .unwrap_or_else(|| Uuid::new_v4().to_string()),
        channel_id: input.channel_id,
        timezone: input.timezone.trim().to_string(),
        allowed_days_json: serde_json::to_string(&input.allowed_days).unwrap(),
        preferred_times_json: serde_json::to_string(&input.preferred_times).unwrap(),
        max_per_day: input.max_per_day.max(1),
        max_per_week: input.max_per_week.max(1),
        min_interval_minutes: input.min_interval_minutes.max(0),
        blackout_dates_json: serde_json::to_string(&input.blackout_dates).unwrap(),
        priority_dates_json: serde_json::to_string(&input.priority_dates).unwrap(),
        default_visibility: input.default_visibility,
        default_publishing_mode: input.default_publishing_mode,
        dst_ambiguous_policy: input.dst_ambiguous_policy,
        dst_nonexistent_policy: input.dst_nonexistent_policy,
        require_approved_description: input.require_approved_description,
        missing_caption_policy: input.missing_caption_policy,
        empty_caption_policy: input.empty_caption_policy,
        created_at: existing.map(|p| p.created_at).unwrap_or_else(|| now.clone()),
        updated_at: now,
    };

    repo::upsert_channel_profile(ctx.db.pool(), &profile).await?;
    ctx.events.emit(
        "CHANNEL_UPDATED",
        json!({ "channel_id": profile.channel_id, "schedule_profile_updated": true }),
    );
    Ok(profile)
}

// --- Helper: parse local datetime or UTC timestamp ---

fn resolve_input_time(
    local_datetime: Option<&str>,
    scheduled_at_utc: Option<&str>,
    timezone: &str,
    profile: &ChannelScheduleProfile,
) -> Result<(DateTime<Utc>, String, String, Option<String>), ServiceError> {
    parse_iana_timezone(timezone).map_err(ServiceError::Validation)?;
    if let Some(raw_local) = local_datetime.map(str::trim).filter(|s| !s.is_empty()) {
        let naive = NaiveDateTime::parse_from_str(raw_local, "%Y-%m-%dT%H:%M:%S")
            .or_else(|_| NaiveDateTime::parse_from_str(raw_local, "%Y-%m-%dT%H:%M"))
            .or_else(|_| NaiveDateTime::parse_from_str(raw_local, "%Y-%m-%d %H:%M:%S"))
            .or_else(|_| NaiveDateTime::parse_from_str(raw_local, "%Y-%m-%d %H:%M"))
            .map_err(|_| {
                ServiceError::Validation(format!(
                    "Invalid local_datetime '{raw_local}'; expected YYYY-MM-DDTHH:MM[:SS]"
                ))
            })?;
        let res = resolve_local_to_utc(
            naive,
            timezone,
            DstAmbiguousPolicy::parse(&profile.dst_ambiguous_policy),
            DstNonexistentPolicy::parse(&profile.dst_nonexistent_policy),
        )
        .map_err(ServiceError::Validation)?;
        return Ok((res.utc, res.timezone, res.intended_local, res.dst_resolution_note));
    }

    if let Some(raw_utc) = scheduled_at_utc.map(str::trim).filter(|s| !s.is_empty()) {
        let dt = DateTime::parse_from_rfc3339(raw_utc)
            .map_err(|_| ServiceError::Validation(format!("Invalid RFC3339 UTC timestamp '{raw_utc}'")))?
            .with_timezone(&Utc);
        let tz = parse_iana_timezone(timezone).map_err(ServiceError::Validation)?;
        let local_str = dt.with_timezone(&tz).format("%Y-%m-%dT%H:%M:%S").to_string();
        return Ok((dt, tz.name().to_string(), local_str, None));
    }

    Err(ServiceError::Validation(
        "Either 'local_datetime' or 'scheduled_at_utc' is required".to_string(),
    ))
}

// --- Calendar Events & Publication CRUD / Move / Queue Actions ---

#[allow(clippy::too_many_arguments)]
pub async fn get_calendar_events(
    ctx: &AppContext,
    channel_id: Option<&str>,
    status_filter: Option<&str>,
    description_status_filter: Option<&str>,
    search: Option<&str>,
    start_utc: Option<&str>,
    end_utc: Option<&str>,
    limit: i64,
    offset: i64,
) -> Result<(Vec<ScheduledPublicationView>, i64), ServiceError> {
    Ok(repo::list_publication_views(
        ctx.db.pool(),
        channel_id,
        status_filter,
        description_status_filter,
        search,
        start_utc,
        end_utc,
        limit,
        offset,
    )
    .await?)
}

pub async fn create_publication(
    ctx: &AppContext,
    input: CreatePublicationInput,
) -> Result<(ScheduledPublicationView, ValidationOutcome), ServiceError> {
    let video = video_repo::find_by_id(ctx.db.pool(), &input.video_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Video not found: {}", input.video_id)))?;
    let _ch = channel_repo::get_by_id(ctx.db.pool(), &input.channel_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Channel not found: {}", input.channel_id)))?;

    let now = Utc::now().to_rfc3339();
    let profile = repo::get_channel_profile(ctx.db.pool(), &input.channel_id)
        .await?
        .unwrap_or_else(|| ChannelScheduleProfile::default_for_channel(&input.channel_id, &now));

    let tz = input
        .timezone
        .as_deref()
        .filter(|s| !s.trim().is_empty())
        .unwrap_or(&profile.timezone);
    let (utc_dt, resolved_tz, intended_local, dst_note) = resolve_input_time(
        input.local_datetime.as_deref(),
        input.scheduled_at_utc.as_deref(),
        tz,
        &profile,
    )?;

    let pub_id = Uuid::new_v4().to_string();
    let outcome = evaluate_candidate(
        ctx,
        &CandidateScheduleCheck {
            publication_id: &pub_id,
            video_id: &input.video_id,
            channel_id: &input.channel_id,
            scheduled_at_utc: utc_dt,
            timezone: &resolved_tz,
            dst_resolution_note: dst_note.as_deref(),
            exclude_publication_id: None,
            allow_duplicate: input.allow_duplicate,
            extra_channel_times_utc: &[],
            skip_past_check: false,
        },
    )
    .await?;

    // Always reject hard active duplicate (video_id, channel_id) unless allow_duplicate is explicitly enabled;
    // otherwise SQLite's partial UNIQUE index (code 2067) would abort the insert.
    let has_dup = outcome
        .conflicts
        .iter()
        .any(|c| c.conflict_code == "DUPLICATE_VIDEO_CHANNEL");
    if has_dup {
        return Err(ServiceError::Conflict(
            "Duplicate active schedule already exists for this video and channel".to_string(),
        ));
    }

    let desc_opt = description_v2_repo::get_view_by_video_channel(
        ctx.db.pool(),
        &input.video_id,
        &input.channel_id,
    )
    .await?;
    let title = input
        .title
        .filter(|s| !s.trim().is_empty())
        .or_else(|| {
            desc_opt
                .as_ref()
                .and_then(|d| if d.title_input.trim().is_empty() { None } else { Some(d.title_input.clone()) })
        })
        .unwrap_or(video.filename);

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
        video_id: input.video_id,
        channel_id: input.channel_id,
        plan_id: None,
        rule_id: None,
        description_id: desc_opt.as_ref().map(|d| d.id.clone()),
        description_version_id: desc_opt
            .as_ref()
            .and_then(|d| d.approved_version_id.clone().or_else(|| d.current_version_id.clone())),
        title,
        visibility: input.visibility.unwrap_or(profile.default_visibility),
        publishing_mode: input.publishing_mode.unwrap_or(profile.default_publishing_mode),
        scheduled_at_utc: utc_dt.to_rfc3339(),
        timezone: resolved_tz,
        intended_local_datetime: intended_local,
        dst_resolution_note: dst_note,
        status: status.clone(),
        validation_status: outcome.overall_status.clone(),
        is_manually_modified: true,
        allow_duplicate_nonce: if input.allow_duplicate {
            Uuid::new_v4().to_string()
        } else {
            String::new()
        },
        lock_owner: None,
        locked_at: None,
        last_validated_at: Some(now.clone()),
        due_detected_at: None,
        notes: input.notes,
        created_at: now.clone(),
        updated_at: now.clone(),
    };

    let mut tx = ctx.db.pool().begin_with("BEGIN IMMEDIATE").await?;
    repo::insert_publication_tx(&mut tx, &rec).await?;
    repo::replace_validations_tx(&mut tx, &pub_id, &outcome.checks).await?;
    repo::replace_conflicts_tx(&mut tx, &pub_id, &outcome.conflicts).await?;
    repo::insert_log_tx(
        &mut tx,
        &ScheduleExecutionLogRecord {
            id: Uuid::new_v4().to_string(),
            publication_id: pub_id.clone(),
            event_type: "CREATED".to_string(),
            from_status: None,
            to_status: Some(status),
            message: format!("Scheduled publication created for {}", rec.scheduled_at_utc),
            details_json: "{}".to_string(),
            created_at: now,
        },
    )
    .await?;
    tx.commit().await?;

    ctx.events.emit(
        "SCHEDULE_CREATED",
        json!({ "publication_id": pub_id, "scheduled_at_utc": rec.scheduled_at_utc }),
    );
    if !outcome.conflicts.is_empty() {
        ctx.events.emit(
            "SCHEDULE_CONFLICT_DETECTED",
            json!({ "publication_id": pub_id, "count": outcome.conflicts.len() }),
        );
    }

    let view = repo::get_publication_view(ctx.db.pool(), &pub_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound("Publication view missing".to_string()))?;
    Ok((view, outcome))
}

/// Records a direct/immediate publication (`public`, `unlisted`, or `private`, non-scheduled)
/// in `scheduled_publications` with `publishing_mode = 'immediate_handoff'` so Publishing
/// Calendar tracks every published video without applying future-slot scheduling constraints.
#[allow(clippy::too_many_arguments)]
pub async fn create_immediate_publication(
    ctx: &AppContext,
    video_id: &str,
    channel_id: &str,
    title: Option<&str>,
    visibility: &str,
    timezone: Option<&str>,
    notes: &str,
    allow_duplicate: bool,
    initial_status: &str,
) -> Result<ScheduledPublicationView, ServiceError> {
    let video = video_repo::find_by_id(ctx.db.pool(), video_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Video not found: {video_id}")))?;
    let _ch = channel_repo::get_by_id(ctx.db.pool(), channel_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Channel not found: {channel_id}")))?;

    if !allow_duplicate
        && repo::has_active_duplicate(ctx.db.pool(), video_id, channel_id, None).await?
    {
        return Err(ServiceError::Conflict(
            "Duplicate active publication already exists for this video and channel".to_string(),
        ));
    }

    let now_utc = Utc::now();
    let now = now_utc.to_rfc3339();
    let profile = repo::get_channel_profile(ctx.db.pool(), channel_id)
        .await?
        .unwrap_or_else(|| ChannelScheduleProfile::default_for_channel(channel_id, &now));

    let tz_candidate = timezone
        .map(str::trim)
        .filter(|s| !s.is_empty() && *s != "CHANNEL_DEFAULT")
        .unwrap_or(&profile.timezone);
    let (resolved_tz, tz_parsed) = match parse_iana_timezone(tz_candidate) {
        Ok(tz) => (tz.name().to_string(), tz),
        Err(_) => match parse_iana_timezone(&profile.timezone) {
            Ok(tz) => (tz.name().to_string(), tz),
            Err(_) => ("UTC".to_string(), chrono_tz::UTC),
        },
    };
    let intended_local = now_utc
        .with_timezone(&tz_parsed)
        .format("%Y-%m-%dT%H:%M")
        .to_string();

    let desc_opt = description_v2_repo::get_view_by_video_channel(
        ctx.db.pool(),
        video_id,
        channel_id,
    )
    .await?;
    let resolved_title = title
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(ToString::to_string)
        .or_else(|| {
            desc_opt
                .as_ref()
                .and_then(|d| if d.title_input.trim().is_empty() { None } else { Some(d.title_input.clone()) })
        })
        .unwrap_or(video.filename);

    let clean_vis = match visibility.trim().to_ascii_lowercase().as_str() {
        "public" => "public",
        "unlisted" => "unlisted",
        _ => "private",
    }
    .to_string();
    let clean_status = match initial_status.trim().to_ascii_lowercase().as_str() {
        "handed_off" => "handed_off",
        "ready" => "ready",
        "scheduled" => "scheduled",
        _ => "execution_pending",
    }
    .to_string();

    let pub_id = Uuid::new_v4().to_string();
    let rec = ScheduledPublicationRecord {
        id: pub_id.clone(),
        video_id: video_id.to_string(),
        channel_id: channel_id.to_string(),
        plan_id: None,
        rule_id: None,
        description_id: desc_opt.as_ref().map(|d| d.id.clone()),
        description_version_id: desc_opt
            .as_ref()
            .and_then(|d| d.approved_version_id.clone().or_else(|| d.current_version_id.clone())),
        title: resolved_title,
        visibility: clean_vis,
        publishing_mode: "immediate_handoff".to_string(),
        scheduled_at_utc: now.clone(),
        timezone: resolved_tz,
        intended_local_datetime: intended_local,
        dst_resolution_note: None,
        status: clean_status.clone(),
        validation_status: "pass".to_string(),
        is_manually_modified: false,
        allow_duplicate_nonce: if allow_duplicate {
            Uuid::new_v4().to_string()
        } else {
            String::new()
        },
        lock_owner: None,
        locked_at: None,
        last_validated_at: Some(now.clone()),
        due_detected_at: None,
        notes: notes.to_string(),
        created_at: now.clone(),
        updated_at: now.clone(),
    };

    let mut tx = ctx.db.pool().begin_with("BEGIN IMMEDIATE").await?;
    repo::insert_publication_tx(&mut tx, &rec).await?;
    repo::insert_log_tx(
        &mut tx,
        &ScheduleExecutionLogRecord {
            id: Uuid::new_v4().to_string(),
            publication_id: pub_id.clone(),
            event_type: "CREATED".to_string(),
            from_status: None,
            to_status: Some(clean_status),
            message: format!("Direct publication ({}) recorded for {}", rec.visibility, rec.scheduled_at_utc),
            details_json: "{}".to_string(),
            created_at: now,
        },
    )
    .await?;
    tx.commit().await?;

    ctx.events.emit(
        "SCHEDULE_CREATED",
        json!({ "publication_id": pub_id, "scheduled_at_utc": rec.scheduled_at_utc }),
    );

    repo::get_publication_view(ctx.db.pool(), &pub_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound("Publication view missing".to_string()))
}

/// Updates or moves (calendar drag-and-drop or channel transfer) a scheduled publication
/// transactionally after recalculating UTC, running conflict detection, and validating rules.
/// Never silently reuses a Description approved for a different channel when channel changes.
pub async fn update_or_move_publication(
    ctx: &AppContext,
    input: UpdatePublicationInput,
) -> Result<(ScheduledPublicationView, ValidationOutcome), ServiceError> {
    let existing = repo::get_publication(ctx.db.pool(), &input.id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Scheduled publication not found: {}", input.id)))?;

    let target_channel_id = input.channel_id.clone().unwrap_or_else(|| existing.channel_id.clone());
    let channel_changed = target_channel_id != existing.channel_id;

    let now = Utc::now().to_rfc3339();
    let profile = repo::get_channel_profile(ctx.db.pool(), &target_channel_id)
        .await?
        .unwrap_or_else(|| ChannelScheduleProfile::default_for_channel(&target_channel_id, &now));

    let target_tz = input
        .timezone
        .as_deref()
        .filter(|s| !s.trim().is_empty())
        .unwrap_or(if channel_changed {
            &profile.timezone
        } else {
            &existing.timezone
        });

    let (utc_dt, resolved_tz, intended_local, dst_note) = if input.local_datetime.is_some()
        || input.scheduled_at_utc.is_some()
    {
        resolve_input_time(
            input.local_datetime.as_deref(),
            input.scheduled_at_utc.as_deref(),
            target_tz,
            &profile,
        )?
    } else {
        let dt = DateTime::parse_from_rfc3339(&existing.scheduled_at_utc)
            .map_err(|e| ServiceError::Validation(e.to_string()))?
            .with_timezone(&Utc);
        (
            dt,
            target_tz.to_string(),
            existing.intended_local_datetime.clone(),
            existing.dst_resolution_note.clone(),
        )
    };

    let outcome = evaluate_candidate(
        ctx,
        &CandidateScheduleCheck {
            publication_id: &existing.id,
            video_id: &existing.video_id,
            channel_id: &target_channel_id,
            scheduled_at_utc: utc_dt,
            timezone: &resolved_tz,
            dst_resolution_note: dst_note.as_deref(),
            exclude_publication_id: Some(&existing.id),
            allow_duplicate: !existing.allow_duplicate_nonce.is_empty(),
            extra_channel_times_utc: &[],
            skip_past_check: false,
        },
    )
    .await?;

    // For drag-and-drop / move operations, reject blocked schedule rule violations unless explicitly overridden
    let has_schedule_block = outcome.conflicts.iter().any(|c| {
        c.severity == "BLOCKED"
            && matches!(
                c.conflict_code.as_str(),
                "DUPLICATE_VIDEO_CHANNEL"
                    | "DAILY_LIMIT_EXCEEDED"
                    | "WEEKLY_LIMIT_EXCEEDED"
                    | "MIN_INTERVAL_VIOLATED"
                    | "DISALLOWED_WEEKDAY"
                    | "BLACKOUT_DATE"
                    | "TIME_IN_PAST"
                    | "SLOT_COLLISION"
                    | "CHANNEL_DISABLED"
            )
    });
    if has_schedule_block && !input.allow_blocked_override {
        let reasons: Vec<String> = outcome
            .conflicts
            .iter()
            .filter(|c| c.severity == "BLOCKED")
            .map(|c| c.message.clone())
            .collect();
        return Err(ServiceError::Conflict(format!(
            "Schedule move blocked by conflict(s): {}",
            reasons.join("; ")
        )));
    }

    // Re-bind description strictly to the TARGET channel (never silently reuse old channel's description!)
    let target_desc = description_v2_repo::get_view_by_video_channel(
        ctx.db.pool(),
        &existing.video_id,
        &target_channel_id,
    )
    .await?;

    let mut updated = existing.clone();
    updated.channel_id = target_channel_id;
    updated.description_id = target_desc.as_ref().map(|d| d.id.clone());
    updated.description_version_id = target_desc
        .as_ref()
        .and_then(|d| d.approved_version_id.clone().or_else(|| d.current_version_id.clone()));
    if let Some(t) = input.title {
        if !t.trim().is_empty() {
            updated.title = t.trim().to_string();
        }
    }
    if let Some(v) = input.visibility {
        updated.visibility = v;
    }
    if let Some(m) = input.publishing_mode {
        updated.publishing_mode = m;
    }
    if let Some(n) = input.notes {
        updated.notes = n;
    }
    updated.scheduled_at_utc = utc_dt.to_rfc3339();
    updated.timezone = resolved_tz;
    updated.intended_local_datetime = intended_local;
    updated.dst_resolution_note = dst_note;
    updated.validation_status = outcome.overall_status.clone();
    updated.is_manually_modified = true;
    updated.last_validated_at = Some(now.clone());
    if outcome.overall_status == "blocked" {
        updated.status = "requires_attention".to_string();
    } else if outcome.overall_status == "pass" && matches!(updated.status.as_str(), "scheduled" | "requires_attention" | "draft") {
        updated.status = "ready".to_string();
    } else if updated.status == "requires_attention" {
        updated.status = "scheduled".to_string();
    }
    updated.updated_at = now.clone();

    let mut tx = ctx.db.pool().begin_with("BEGIN IMMEDIATE").await?;
    repo::update_publication_tx(&mut tx, &updated).await?;
    repo::replace_validations_tx(&mut tx, &updated.id, &outcome.checks).await?;
    repo::replace_conflicts_tx(&mut tx, &updated.id, &outcome.conflicts).await?;
    repo::insert_log_tx(
        &mut tx,
        &ScheduleExecutionLogRecord {
            id: Uuid::new_v4().to_string(),
            publication_id: updated.id.clone(),
            event_type: if channel_changed { "CHANNEL_MOVED" } else { "UPDATED" }.to_string(),
            from_status: Some(existing.status.clone()),
            to_status: Some(updated.status.clone()),
            message: format!(
                "Updated schedule to {} ({})",
                updated.scheduled_at_utc, updated.timezone
            ),
            details_json: "{}".to_string(),
            created_at: now,
        },
    )
    .await?;
    tx.commit().await?;

    ctx.events.emit(
        "SCHEDULE_UPDATED",
        json!({ "publication_id": updated.id, "scheduled_at_utc": updated.scheduled_at_utc }),
    );
    ctx.events.emit(
        "SCHEDULE_VALIDATED",
        json!({ "publication_id": updated.id, "validation_status": updated.validation_status }),
    );

    let view = repo::get_publication_view(ctx.db.pool(), &updated.id)
        .await?
        .ok_or_else(|| ServiceError::NotFound("Publication view missing".to_string()))?;
    Ok((view, outcome))
}

pub async fn validate_publication(
    ctx: &AppContext,
    id: &str,
) -> Result<(ScheduledPublicationView, ValidationOutcome), ServiceError> {
    let existing = repo::get_publication(ctx.db.pool(), id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Scheduled publication not found: {id}")))?;

    if existing.status == "handed_off" {
        let now = Utc::now().to_rfc3339();
        let mut updated = existing.clone();
        updated.validation_status = "pass".to_string();
        updated.last_validated_at = Some(now.clone());
        updated.updated_at = now.clone();

        let outcome = ValidationOutcome {
            overall_status: "pass".to_string(),
            checks: vec![],
            conflicts: vec![],
        };
        let mut tx = ctx.db.pool().begin_with("BEGIN IMMEDIATE").await?;
        repo::update_publication_tx(&mut tx, &updated).await?;
        repo::replace_validations_tx(&mut tx, &updated.id, &outcome.checks).await?;
        repo::replace_conflicts_tx(&mut tx, &updated.id, &outcome.conflicts).await?;
        tx.commit().await?;

        ctx.events.emit(
            "SCHEDULE_VALIDATED",
            json!({ "publication_id": updated.id, "validation_status": updated.validation_status }),
        );
        let view = repo::get_publication_view(ctx.db.pool(), &updated.id)
            .await?
            .ok_or_else(|| ServiceError::NotFound("Publication view missing".to_string()))?;
        return Ok((view, outcome));
    }

    let utc_dt = DateTime::parse_from_rfc3339(&existing.scheduled_at_utc)
        .map_err(|e| ServiceError::Validation(e.to_string()))?
        .with_timezone(&Utc);

    let outcome = evaluate_candidate(
        ctx,
        &CandidateScheduleCheck {
            publication_id: &existing.id,
            video_id: &existing.video_id,
            channel_id: &existing.channel_id,
            scheduled_at_utc: utc_dt,
            timezone: &existing.timezone,
            dst_resolution_note: existing.dst_resolution_note.as_deref(),
            exclude_publication_id: Some(&existing.id),
            allow_duplicate: !existing.allow_duplicate_nonce.is_empty(),
            extra_channel_times_utc: &[],
            skip_past_check: false,
        },
    )
    .await?;

    let now = Utc::now().to_rfc3339();
    let mut updated = existing.clone();
    updated.validation_status = outcome.overall_status.clone();
    updated.last_validated_at = Some(now.clone());
    if outcome.overall_status == "blocked" && !matches!(updated.status.as_str(), "cancelled" | "paused") {
        updated.status = "requires_attention".to_string();
    } else if outcome.overall_status == "pass" && matches!(updated.status.as_str(), "draft" | "scheduled" | "requires_attention") {
        updated.status = "ready".to_string();
    }
    updated.updated_at = now.clone();

    let mut tx = ctx.db.pool().begin_with("BEGIN IMMEDIATE").await?;
    repo::update_publication_tx(&mut tx, &updated).await?;
    repo::replace_validations_tx(&mut tx, &updated.id, &outcome.checks).await?;
    repo::replace_conflicts_tx(&mut tx, &updated.id, &outcome.conflicts).await?;
    tx.commit().await?;

    ctx.events.emit(
        "SCHEDULE_VALIDATED",
        json!({ "publication_id": updated.id, "validation_status": updated.validation_status }),
    );
    let view = repo::get_publication_view(ctx.db.pool(), &updated.id)
        .await?
        .ok_or_else(|| ServiceError::NotFound("Publication view missing".to_string()))?;
    Ok((view, outcome))
}

pub async fn transition_publication_status(
    ctx: &AppContext,
    id: &str,
    target_status: &str,
    reason: Option<String>,
) -> Result<ScheduledPublicationView, ServiceError> {
    let existing = repo::get_publication(ctx.db.pool(), id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Scheduled publication not found: {id}")))?;
    let from = ScheduleStatus::from_str(&existing.status).map_err(ServiceError::Validation)?;
    let to = ScheduleStatus::from_str(target_status).map_err(ServiceError::Validation)?;
    validate_schedule_transition(from, to).map_err(ServiceError::Conflict)?;

    let now = Utc::now().to_rfc3339();
    let mut updated = existing.clone();
    updated.status = to.as_str().to_string();
    updated.updated_at = now.clone();

    let mut tx = ctx.db.pool().begin_with("BEGIN IMMEDIATE").await?;
    repo::update_publication_tx(&mut tx, &updated).await?;
    repo::insert_log_tx(
        &mut tx,
        &ScheduleExecutionLogRecord {
            id: Uuid::new_v4().to_string(),
            publication_id: updated.id.clone(),
            event_type: format!("STATUS_{}", to.as_str().to_uppercase()),
            from_status: Some(from.as_str().to_string()),
            to_status: Some(to.as_str().to_string()),
            message: reason.unwrap_or_else(|| format!("Transitioned {} -> {}", from.as_str(), to.as_str())),
            details_json: "{}".to_string(),
            created_at: now,
        },
    )
    .await?;
    tx.commit().await?;

    let evt = match to {
        ScheduleStatus::Paused => "SCHEDULE_PAUSED",
        ScheduleStatus::Cancelled => "SCHEDULE_CANCELLED",
        ScheduleStatus::Scheduled | ScheduleStatus::Ready if from == ScheduleStatus::Paused => "SCHEDULE_RESUMED",
        _ => "SCHEDULE_UPDATED",
    };
    ctx.events.emit(
        evt,
        json!({ "publication_id": updated.id, "from": from.as_str(), "to": to.as_str() }),
    );

    repo::get_publication_view(ctx.db.pool(), &updated.id)
        .await?
        .ok_or_else(|| ServiceError::NotFound("Publication view missing".to_string()))
}

/// Manually confirms an uploaded publication currently in `requires_attention` as completed (`handed_off`),
/// atomically syncing its linked `upload_tasks` record (and session/attempt checkpoints) to `completed`.
pub async fn mark_publication_completed(
    ctx: &AppContext,
    id: &str,
    note: Option<String>,
) -> Result<ScheduledPublicationView, ServiceError> {
    let existing = repo::get_publication(ctx.db.pool(), id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Scheduled publication not found: {id}")))?;

    if existing.status == "handed_off" {
        return repo::get_publication_view(ctx.db.pool(), &existing.id)
            .await?
            .ok_or_else(|| ServiceError::NotFound("Publication view missing".to_string()));
    }

    if existing.status != "requires_attention" {
        return Err(ServiceError::Conflict(format!(
            "Only publications in 'requires_attention' status can be manually marked as completed (current: '{}').",
            existing.status
        )));
    }

    let linked_task: Option<(String, String, Option<String>, Option<String>, Option<String>)> =
        sqlx::query_as(
            "SELECT id, upload_stage, last_session_id, youtube_video_id, youtube_video_url
             FROM upload_tasks
             WHERE scheduled_publication_id = ?
             ORDER BY created_at DESC
             LIMIT 1",
        )
        .bind(&existing.id)
        .fetch_optional(ctx.db.pool())
        .await?;

    let (task_id, task_stage, session_id, yt_vid_id, yt_vid_url) = linked_task.ok_or_else(|| {
        ServiceError::Validation(
            "Only uploaded publications with a linked upload task can be manually marked as completed."
                .to_string(),
        )
    })?;

    let now = Utc::now().to_rfc3339();
    let msg = note
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .unwrap_or("Manually confirmed as completed by user in Publishing Calendar.")
        .to_string();

    let mut tx = ctx.db.pool().begin_with("BEGIN IMMEDIATE").await?;

    sqlx::query(
        "UPDATE scheduled_publications
         SET status = 'handed_off',
             validation_status = 'pass',
             updated_at = ?
         WHERE id = ?",
    )
    .bind(&now)
    .bind(&existing.id)
    .execute(&mut *tx)
    .await?;

    sqlx::query("DELETE FROM schedule_conflicts WHERE publication_id = ?")
        .bind(&existing.id)
        .execute(&mut *tx)
        .await?;

    sqlx::query("DELETE FROM schedule_validation_results WHERE publication_id = ?")
        .bind(&existing.id)
        .execute(&mut *tx)
        .await?;

    repo::insert_log_tx(
        &mut tx,
        &ScheduleExecutionLogRecord {
            id: Uuid::new_v4().to_string(),
            publication_id: existing.id.clone(),
            event_type: "MANUAL_CONFIRMED_COMPLETED".to_string(),
            from_status: Some(existing.status.clone()),
            to_status: Some("handed_off".to_string()),
            message: msg.clone(),
            details_json: json!({ "upload_task_id": task_id, "previous_upload_stage": task_stage })
                .to_string(),
            created_at: now.clone(),
        },
    )
    .await?;

    if task_stage != "completed" {
        sqlx::query(
            "UPDATE upload_tasks
             SET state = 'completed',
                 upload_stage = 'completed',
                 progress_percent = 100,
                 progress_indeterminate = 0,
                 verification_status = 'verified',
                 error_code = NULL,
                 error_message = NULL,
                 completed_at = COALESCE(completed_at, ?),
                 lock_owner = NULL,
                 locked_at = NULL,
                 updated_at = ?
             WHERE id = ?",
        )
        .bind(&now)
        .bind(&now)
        .bind(&task_id)
        .execute(&mut *tx)
        .await?;

        if let Some(ref sid) = session_id {
            sqlx::query(
                "UPDATE upload_sessions
                 SET remote_stage_checkpoint = 'completed',
                     status = 'completed',
                     ended_at = COALESCE(ended_at, ?)
                 WHERE id = ?",
            )
            .bind(&now)
            .bind(sid)
            .execute(&mut *tx)
            .await?;

            sqlx::query(
                "UPDATE upload_attempts
                 SET ended_stage = 'completed',
                     error_code = NULL,
                     error_message = NULL,
                     outcome = 'completed',
                     ended_at = COALESCE(ended_at, ?)
                 WHERE session_id = ?",
            )
            .bind(&now)
            .bind(sid)
            .execute(&mut *tx)
            .await?;
        }

        sqlx::query(
            "INSERT INTO upload_logs (id, task_id, session_id, level, message, from_state, to_state, created_at)
             VALUES (?, ?, ?, 'info', ?, ?, 'completed', ?)",
        )
        .bind(Uuid::new_v4().to_string())
        .bind(&task_id)
        .bind(&session_id)
        .bind(&msg)
        .bind(&task_stage)
        .bind(&now)
        .execute(&mut *tx)
        .await?;
    }

    tx.commit().await?;

    ctx.events.emit(
        "SCHEDULE_UPDATED",
        json!({
            "publication_id": existing.id,
            "from": existing.status,
            "to": "handed_off",
            "manual_confirmation": true
        }),
    );
    ctx.events.emit(
        "UPLOAD_COMPLETED",
        json!({
            "task_id": task_id,
            "channel_id": existing.channel_id,
            "youtube_video_id": yt_vid_id,
            "youtube_video_url": yt_vid_url,
            "message": msg
        }),
    );

    repo::get_publication_view(ctx.db.pool(), &existing.id)
        .await?
        .ok_or_else(|| ServiceError::NotFound("Publication view missing".to_string()))
}

pub async fn bulk_reschedule_publications(
    ctx: &AppContext,
    publication_ids: &[String],
    shift_minutes: i64,
) -> Result<Vec<ScheduledPublicationView>, ServiceError> {
    if publication_ids.is_empty() || shift_minutes == 0 {
        return Err(ServiceError::Validation(
            "Provide publication_ids and a non-zero shift_minutes".to_string(),
        ));
    }
    let mut updated_views = Vec::new();
    for id in publication_ids {
        let Some(rec) = repo::get_publication(ctx.db.pool(), id).await? else {
            continue;
        };
        let old_dt = DateTime::parse_from_rfc3339(&rec.scheduled_at_utc)
            .map_err(|e| ServiceError::Validation(e.to_string()))?
            .with_timezone(&Utc);
        let new_dt = old_dt + chrono::Duration::minutes(shift_minutes);
        let (view, _) = update_or_move_publication(
            ctx,
            UpdatePublicationInput {
                id: rec.id,
                channel_id: None,
                title: None,
                local_datetime: None,
                scheduled_at_utc: Some(new_dt.to_rfc3339()),
                timezone: Some(rec.timezone),
                visibility: None,
                publishing_mode: None,
                notes: None,
                allow_blocked_override: true,
            },
        )
        .await?;
        updated_views.push(view);
    }
    Ok(updated_views)
}

pub async fn duplicate_publication(
    ctx: &AppContext,
    id: &str,
    new_local_datetime: Option<String>,
    new_channel_id: Option<String>,
) -> Result<(ScheduledPublicationView, ValidationOutcome), ServiceError> {
    let src = repo::get_publication(ctx.db.pool(), id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Scheduled publication not found: {id}")))?;
    let target_ch = new_channel_id.unwrap_or_else(|| src.channel_id.clone());
    let old_utc = DateTime::parse_from_rfc3339(&src.scheduled_at_utc)
        .map(|d| d.with_timezone(&Utc))
        .unwrap_or_else(|_| Utc::now());
    let fallback_utc = (old_utc + chrono::Duration::days(1)).to_rfc3339();

    create_publication(
        ctx,
        CreatePublicationInput {
            video_id: src.video_id,
            channel_id: target_ch.clone(),
            title: Some(src.title),
            local_datetime: new_local_datetime,
            scheduled_at_utc: Some(fallback_utc),
            timezone: Some(src.timezone),
            visibility: Some(src.visibility),
            publishing_mode: Some(src.publishing_mode),
            notes: src.notes,
            allow_duplicate: target_ch == src.channel_id,
            force_save_with_warnings: true,
        },
    )
    .await
}

pub async fn delete_publication(
    ctx: &AppContext,
    id: &str,
) -> Result<(bool, Vec<String>), ServiceError> {
    let mut tx = ctx.db.pool().begin_with("BEGIN IMMEDIATE").await?;
    let linked_tasks: Vec<(String, String)> = sqlx::query_as(
        "SELECT id, state FROM upload_tasks WHERE scheduled_publication_id = ?",
    )
    .bind(id)
    .fetch_all(&mut *tx)
    .await?;
    for (_tid, st) in &linked_tasks {
        let is_active = TaskState::from_str(st)
            .map(|s| s.is_active_execution())
            .unwrap_or(false);
        if is_active {
            return Err(ServiceError::Conflict(
                "Cannot delete a publication while its upload task is actively executing; cancel or pause the upload first".to_string(),
            ));
        }
    }
    let deleted_task_ids: Vec<String> = linked_tasks.into_iter().map(|(tid, _)| tid).collect();
    if !deleted_task_ids.is_empty() {
        sqlx::query("DELETE FROM upload_tasks WHERE scheduled_publication_id = ?")
            .bind(id)
            .execute(&mut *tx)
            .await?;
    }
    let sp_res = sqlx::query("DELETE FROM scheduled_publications WHERE id = ?")
        .bind(id)
        .execute(&mut *tx)
        .await?;
    let deleted = sp_res.rows_affected() > 0;
    tx.commit().await?;
    if deleted {
        ctx.events.emit(
            "SCHEDULE_DELETED",
            json!({
                "publication_id": id,
                "deleted_task_ids": deleted_task_ids,
            }),
        );
        for tid in &deleted_task_ids {
            ctx.events.emit(
                "TASK_DELETED",
                json!({
                    "task_id": tid,
                    "deleted_publication_id": id,
                }),
            );
        }
    }
    Ok((deleted, deleted_task_ids))
}

// --- Schedule Templates ---

pub async fn list_schedule_templates(
    ctx: &AppContext,
) -> Result<Vec<ScheduleTemplateRecord>, ServiceError> {
    Ok(repo::list_schedule_templates(ctx.db.pool()).await?)
}

pub async fn create_schedule_template(
    ctx: &AppContext,
    name: &str,
    description: &str,
    config_json: &str,
) -> Result<ScheduleTemplateRecord, ServiceError> {
    let clean = name.trim();
    if clean.is_empty() {
        return Err(ServiceError::Validation("Template name cannot be empty".to_string()));
    }
    let _: serde_json::Value = serde_json::from_str(config_json)
        .map_err(|e| ServiceError::Validation(format!("Invalid schedule template config_json: {e}")))?;
    let now = Utc::now().to_rfc3339();
    let rec = ScheduleTemplateRecord {
        id: Uuid::new_v4().to_string(),
        name: clean.to_string(),
        description: description.trim().to_string(),
        config_json: config_json.to_string(),
        created_at: now.clone(),
        updated_at: now,
    };
    repo::insert_schedule_template(ctx.db.pool(), &rec)
        .await
        .map_err(|e| {
            if e.to_string().contains("UNIQUE") {
                ServiceError::Conflict(format!("Schedule template name already exists: {clean}"))
            } else {
                ServiceError::Database(e)
            }
        })?;
    Ok(rec)
}

pub async fn update_schedule_template(
    ctx: &AppContext,
    id: &str,
    name: Option<&str>,
    description: Option<&str>,
    config_json: Option<&str>,
) -> Result<ScheduleTemplateRecord, ServiceError> {
    let mut existing = repo::get_schedule_template(ctx.db.pool(), id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Schedule template not found: {id}")))?;
    if let Some(n) = name {
        let c = n.trim();
        if c.is_empty() {
            return Err(ServiceError::Validation("Template name cannot be empty".to_string()));
        }
        existing.name = c.to_string();
    }
    if let Some(d) = description {
        existing.description = d.trim().to_string();
    }
    if let Some(cfg) = config_json {
        let _: serde_json::Value = serde_json::from_str(cfg)
            .map_err(|e| ServiceError::Validation(format!("Invalid config_json: {e}")))?;
        existing.config_json = cfg.to_string();
    }
    existing.updated_at = Utc::now().to_rfc3339();
    repo::update_schedule_template(ctx.db.pool(), &existing).await?;
    Ok(existing)
}

pub async fn duplicate_schedule_template(
    ctx: &AppContext,
    id: &str,
) -> Result<ScheduleTemplateRecord, ServiceError> {
    let src = repo::get_schedule_template(ctx.db.pool(), id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Schedule template not found: {id}")))?;
    let copy_name = format!("{} (Copy {})", src.name, &Uuid::new_v4().to_string()[..4]);
    create_schedule_template(ctx, &copy_name, &src.description, &src.config_json).await
}

pub async fn delete_schedule_template(ctx: &AppContext, id: &str) -> Result<bool, ServiceError> {
    Ok(repo::delete_schedule_template(ctx.db.pool(), id).await? > 0)
}

// --- Schedule Reporting Summary (Real SQLite Data) ---

pub async fn get_schedule_report_summary(
    ctx: &AppContext,
) -> Result<ScheduleReportSummary, ServiceError> {
    let (all_pubs, total) = repo::list_publication_views(
        ctx.db.pool(),
        None,
        None,
        None,
        None,
        None,
        None,
        2000,
        0,
    )
    .await?;
    let conflicts: Vec<ScheduleConflictRecord> = repo::list_conflicts(ctx.db.pool(), None).await?;

    let mut upcoming_count = 0i64;
    let mut ready_count = 0i64;
    let mut execution_pending_count = 0i64;
    let mut requires_attention_count = 0i64;
    let mut paused_count = 0i64;
    let mut cancelled_count = 0i64;
    let mut failed_validations = 0i64;

    let mut day_map: BTreeMap<String, i64> = BTreeMap::new();
    let mut week_map: BTreeMap<String, i64> = BTreeMap::new();
    let mut month_map: BTreeMap<String, i64> = BTreeMap::new();
    let mut ch_map: BTreeMap<String, ChannelScheduleSummary> = BTreeMap::new();

    let mut upcoming = Vec::new();
    let mut failed_items = Vec::new();
    let mut cancelled_items = Vec::new();

    for p in &all_pubs {
        match p.status.as_str() {
            "scheduled" => {
                upcoming_count += 1;
                upcoming.push(p.clone());
            }
            "ready" => {
                ready_count += 1;
                upcoming_count += 1;
                upcoming.push(p.clone());
            }
            "execution_pending" => execution_pending_count += 1,
            "requires_attention" | "execution_failed" => {
                requires_attention_count += 1;
                failed_items.push(p.clone());
            }
            "paused" => paused_count += 1,
            "cancelled" => {
                cancelled_count += 1;
                cancelled_items.push(p.clone());
            }
            _ => {}
        }
        if p.validation_status == "blocked" {
            failed_validations += 1;
        }

        if let Ok(dt) = DateTime::parse_from_rfc3339(&p.scheduled_at_utc) {
            let utc = dt.with_timezone(&Utc);
            if let Ok((d_key, w_key, _, _)) = utc_to_local_parts(utc, &p.timezone) {
                let m_key = d_key.chars().take(7).collect::<String>();
                *day_map.entry(d_key).or_insert(0) += 1;
                *week_map.entry(w_key).or_insert(0) += 1;
                *month_map.entry(m_key).or_insert(0) += 1;
            }
        }

        let entry = ch_map
            .entry(p.channel_id.clone())
            .or_insert_with(|| ChannelScheduleSummary {
                channel_id: p.channel_id.clone(),
                channel_name: p.channel_name.clone(),
                total: 0,
                scheduled: 0,
                ready: 0,
                attention: 0,
                cancelled: 0,
            });
        entry.total += 1;
        match p.status.as_str() {
            "scheduled" => entry.scheduled += 1,
            "ready" => entry.ready += 1,
            "requires_attention" | "execution_failed" => entry.attention += 1,
            "cancelled" => entry.cancelled += 1,
            _ => {}
        }
    }

    Ok(ScheduleReportSummary {
        generated_at: Utc::now().to_rfc3339(),
        total_publications: total,
        upcoming_count,
        ready_count,
        execution_pending_count,
        requires_attention_count,
        paused_count,
        cancelled_count,
        unresolved_conflicts: conflicts.len() as i64,
        failed_validations,
        by_day: day_map.into_iter().map(|(b, c)| BucketCount { bucket: b, count: c }).collect(),
        by_week: week_map.into_iter().map(|(b, c)| BucketCount { bucket: b, count: c }).collect(),
        by_month: month_map.into_iter().map(|(b, c)| BucketCount { bucket: b, count: c }).collect(),
        by_channel: ch_map.into_values().collect(),
        upcoming,
        conflicts,
        failed_items,
        cancelled_items,
    })
}
