use crate::models::{
    ApproveDescriptionInput, BatchApproveItem, DescriptionVersionRecord, RestoreVersionInput,
    SaveDescriptionVersionInput, SetDescriptionStatusInput, VideoDescriptionRecord,
    VideoDescriptionView,
};
use crate::repositories::{channel_repo, description_v2_repo, video_repo};
use crate::services::{AppContext, ServiceError};
use crate::state_machine::{validate_description_transition, DescriptionStatus};
use chrono::Utc;
use serde_json::json;
use std::str::FromStr;
use uuid::Uuid;

async fn ensure_video_and_channel(
    ctx: &AppContext,
    video_id: &str,
    channel_id: &str,
) -> Result<(), ServiceError> {
    video_repo::find_by_id(ctx.db.pool(), video_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Video not found: {video_id}")))?;
    channel_repo::get_by_id(ctx.db.pool(), channel_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Channel not found: {channel_id}")))?;
    Ok(())
}

async fn get_or_create_record(
    ctx: &AppContext,
    video_id: &str,
    channel_id: &str,
) -> Result<VideoDescriptionRecord, ServiceError> {
    if let Some(rec) =
        description_v2_repo::get_by_video_channel(ctx.db.pool(), video_id, channel_id).await?
    {
        return Ok(rec);
    }
    ensure_video_and_channel(ctx, video_id, channel_id).await?;
    let now = Utc::now().to_rfc3339();
    let rec = VideoDescriptionRecord {
        id: Uuid::new_v4().to_string(),
        video_id: video_id.to_string(),
        channel_id: channel_id.to_string(),
        status: DescriptionStatus::NotGenerated.as_str().to_string(),
        current_version_id: None,
        approved_version_id: None,
        title_input: String::new(),
        artist_input: String::new(),
        album_input: String::new(),
        year_input: String::new(),
        custom_text: String::new(),
        last_error: None,
        created_at: now.clone(),
        updated_at: now,
    };
    description_v2_repo::insert_description(ctx.db.pool(), &rec).await?;
    Ok(rec)
}

pub async fn list_video_descriptions(
    ctx: &AppContext,
    channel_id: Option<&str>,
    status_filter: Option<&str>,
    search: Option<&str>,
    limit: i64,
    offset: i64,
) -> Result<Vec<VideoDescriptionView>, ServiceError> {
    Ok(description_v2_repo::list_views(
        ctx.db.pool(),
        channel_id,
        status_filter,
        search,
        limit,
        offset,
    )
    .await?)
}

pub async fn get_video_description(
    ctx: &AppContext,
    video_id: &str,
    channel_id: &str,
) -> Result<Option<VideoDescriptionView>, ServiceError> {
    Ok(description_v2_repo::get_view_by_video_channel(ctx.db.pool(), video_id, channel_id).await?)
}

/// Validates and updates the Description Status (e.g. `generating` or `failed`) with
/// strict protection against silently overwriting an `approved` description.
pub async fn set_status(
    ctx: &AppContext,
    input: SetDescriptionStatusInput,
) -> Result<VideoDescriptionView, ServiceError> {
    let mut rec = get_or_create_record(ctx, &input.video_id, &input.channel_id).await?;
    let from = DescriptionStatus::from_str(&rec.status)?;
    let to = DescriptionStatus::from_str(&input.status)?;

    validate_description_transition(from, to, input.confirm_overwrite_approved)
        .map_err(ServiceError::Conflict)?;

    rec.status = to.as_str().to_string();
    rec.last_error = input.last_error;
    rec.updated_at = Utc::now().to_rfc3339();
    description_v2_repo::update_description(ctx.db.pool(), &rec).await?;

    ctx.events.emit(
        "DESCRIPTION_STATUS_CHANGED",
        json!({
            "description_id": rec.id,
            "video_id": rec.video_id,
            "channel_id": rec.channel_id,
            "from_status": from.as_str(),
            "to_status": to.as_str()
        }),
    );

    description_v2_repo::get_view_by_video_channel(ctx.db.pool(), &rec.video_id, &rec.channel_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound("Description record missing after update".to_string()))
}

/// Saves a new immutable `description_versions` record and updates `video_descriptions`.
/// AI/Template generations ALWAYS land as `draft` (never auto-approved).
/// Manual edits land as `edited`. Restored versions land as `draft`.
/// Never silently overwrites an `approved` description without `confirm_overwrite_approved=true`.
pub async fn save_version(
    ctx: &AppContext,
    input: SaveDescriptionVersionInput,
) -> Result<(VideoDescriptionView, DescriptionVersionRecord), ServiceError> {
    if input.content.trim().is_empty() {
        return Err(ServiceError::Validation(
            "Description content cannot be empty".to_string(),
        ));
    }

    if !matches!(
        input.source_type.as_str(),
        "TEMPLATE_GENERATED" | "AI_GENERATED" | "MANUAL_EDIT" | "RESTORED_VERSION"
    ) {
        return Err(ServiceError::Validation(format!(
            "Invalid source_type '{}'. Expected TEMPLATE_GENERATED, AI_GENERATED, MANUAL_EDIT, or RESTORED_VERSION",
            input.source_type
        )));
    }

    let mut rec = get_or_create_record(ctx, &input.video_id, &input.channel_id).await?;
    let from = DescriptionStatus::from_str(&rec.status)?;
    let target_status = match input.source_type.as_str() {
        "MANUAL_EDIT" => DescriptionStatus::Edited,
        _ => DescriptionStatus::Draft,
    };

    validate_description_transition(from, target_status, input.confirm_overwrite_approved)
        .map_err(ServiceError::Conflict)?;

    let next_ver = description_v2_repo::next_version_number(ctx.db.pool(), &rec.id).await?;
    let now = Utc::now().to_rfc3339();
    let version = DescriptionVersionRecord {
        id: Uuid::new_v4().to_string(),
        description_id: rec.id.clone(),
        video_id: rec.video_id.clone(),
        channel_id: rec.channel_id.clone(),
        version_number: next_ver,
        content: input.content,
        source_type: input.source_type.clone(),
        provider_id: input.provider_id,
        provider_name: input.provider_name,
        model_name: input.model_name,
        prompt_preset_id: input.prompt_preset_id,
        template_id: input.template_id,
        prompt_resolved: input.prompt_resolved,
        is_approved: false, // NEVER auto-approve generated content
        duration_ms: input.duration_ms,
        prompt_tokens: input.prompt_tokens,
        completion_tokens: input.completion_tokens,
        total_tokens: input.total_tokens,
        finish_reason: input.finish_reason,
        created_at: now.clone(),
    };

    description_v2_repo::insert_version(ctx.db.pool(), &version).await?;

    rec.status = target_status.as_str().to_string();
    rec.current_version_id = Some(version.id.clone());
    rec.last_error = None;
    if let Some(t) = input.title_input {
        rec.title_input = t;
    }
    if let Some(a) = input.artist_input {
        rec.artist_input = a;
    }
    if let Some(al) = input.album_input {
        rec.album_input = al;
    }
    if let Some(y) = input.year_input {
        rec.year_input = y;
    }
    if let Some(ct) = input.custom_text {
        rec.custom_text = ct;
    }
    rec.updated_at = now;
    description_v2_repo::update_description(ctx.db.pool(), &rec).await?;

    ctx.events.emit(
        "DESCRIPTION_VERSION_SAVED",
        json!({
            "description_id": rec.id,
            "version_id": version.id,
            "version_number": version.version_number,
            "video_id": rec.video_id,
            "channel_id": rec.channel_id,
            "source_type": version.source_type,
            "status": rec.status
        }),
    );

    let view = description_v2_repo::get_view_by_video_channel(
        ctx.db.pool(),
        &rec.video_id,
        &rec.channel_id,
    )
    .await?
    .ok_or_else(|| ServiceError::NotFound("Description view missing".to_string()))?;

    Ok((view, version))
}

/// Explicitly approves a version for `(video_id, channel_id)`, preserving all prior approved
/// versions in `description_versions`.
pub async fn approve_description(
    ctx: &AppContext,
    input: ApproveDescriptionInput,
) -> Result<VideoDescriptionView, ServiceError> {
    let mut rec = description_v2_repo::get_by_video_channel(
        ctx.db.pool(),
        &input.video_id,
        &input.channel_id,
    )
    .await?
    .ok_or_else(|| {
        ServiceError::NotFound(format!(
            "No description exists for video '{}' and channel '{}'",
            input.video_id, input.channel_id
        ))
    })?;

    let target_ver_id = input
        .version_id
        .or_else(|| rec.current_version_id.clone())
        .ok_or_else(|| {
            ServiceError::Validation("Cannot approve a description with no saved version".to_string())
        })?;

    let ver = description_v2_repo::get_version(ctx.db.pool(), &target_ver_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Version not found: {target_ver_id}")))?;
    if ver.description_id != rec.id {
        return Err(ServiceError::Validation(
            "Version does not belong to the specified video/channel description".to_string(),
        ));
    }

    let from = DescriptionStatus::from_str(&rec.status)?;
    validate_description_transition(from, DescriptionStatus::Approved, true)
        .map_err(ServiceError::Conflict)?;

    let now = Utc::now().to_rfc3339();
    description_v2_repo::mark_version_approved(ctx.db.pool(), &ver.id).await?;
    rec.status = DescriptionStatus::Approved.as_str().to_string();
    rec.current_version_id = Some(ver.id.clone());
    rec.approved_version_id = Some(ver.id.clone());
    rec.last_error = None;
    rec.updated_at = now.clone();
    description_v2_repo::update_description(ctx.db.pool(), &rec).await?;

    // Also update Phase 1 fallback column on videos for backward compatibility
    let title_opt = if rec.title_input.trim().is_empty() {
        None
    } else {
        Some(rec.title_input.as_str())
    };
    let _ = video_repo::set_approved_description(
        ctx.db.pool(),
        &rec.video_id,
        title_opt,
        &ver.content,
        &now,
    )
    .await;

    ctx.events.emit(
        "DESCRIPTION_APPROVED",
        json!({
            "description_id": rec.id,
            "version_id": ver.id,
            "version_number": ver.version_number,
            "video_id": rec.video_id,
            "channel_id": rec.channel_id
        }),
    );

    description_v2_repo::get_view_by_video_channel(ctx.db.pool(), &rec.video_id, &rec.channel_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound("Description view missing".to_string()))
}

pub async fn batch_approve(
    ctx: &AppContext,
    items: Vec<BatchApproveItem>,
    confirmed: bool,
) -> Result<Vec<VideoDescriptionView>, ServiceError> {
    if !confirmed {
        return Err(ServiceError::Validation(
            "Batch approval requires explicit user confirmation (confirmed=true)".to_string(),
        ));
    }
    let mut approved = Vec::new();
    for item in items {
        let view = approve_description(
            ctx,
            ApproveDescriptionInput {
                video_id: item.video_id,
                channel_id: item.channel_id,
                version_id: None,
            },
        )
        .await?;
        approved.push(view);
    }
    Ok(approved)
}

pub async fn reject_draft(
    ctx: &AppContext,
    video_id: &str,
    channel_id: &str,
    reason: Option<String>,
) -> Result<VideoDescriptionView, ServiceError> {
    let mut rec = description_v2_repo::get_by_video_channel(ctx.db.pool(), video_id, channel_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound("Description not found".to_string()))?;

    let from = DescriptionStatus::from_str(&rec.status)?;
    if from == DescriptionStatus::Approved {
        return Err(ServiceError::Conflict(
            "Cannot reject an already approved description".to_string(),
        ));
    }

    // If a previous approved version exists, fall back cleanly to `approved`; otherwise `not_generated`
    if let Some(prev_approved) = rec.approved_version_id.clone() {
        rec.current_version_id = Some(prev_approved);
        rec.status = DescriptionStatus::Approved.as_str().to_string();
    } else {
        rec.status = DescriptionStatus::NotGenerated.as_str().to_string();
    }
    rec.last_error = reason;
    rec.updated_at = Utc::now().to_rfc3339();
    description_v2_repo::update_description(ctx.db.pool(), &rec).await?;

    ctx.events.emit(
        "DESCRIPTION_STATUS_CHANGED",
        json!({
            "description_id": rec.id,
            "video_id": rec.video_id,
            "channel_id": rec.channel_id,
            "to_status": rec.status
        }),
    );

    description_v2_repo::get_view_by_video_channel(ctx.db.pool(), video_id, channel_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound("Description view missing".to_string()))
}

pub async fn list_versions(
    ctx: &AppContext,
    video_id: &str,
    channel_id: &str,
) -> Result<Vec<DescriptionVersionRecord>, ServiceError> {
    Ok(description_v2_repo::list_versions(ctx.db.pool(), video_id, channel_id).await?)
}

/// Restores a historical version non-destructively by creating a NEW version record
/// with `source_type = "RESTORED_VERSION"`.
pub async fn restore_version(
    ctx: &AppContext,
    input: RestoreVersionInput,
) -> Result<(VideoDescriptionView, DescriptionVersionRecord), ServiceError> {
    let old = description_v2_repo::get_version(ctx.db.pool(), &input.version_id)
        .await?
        .ok_or_else(|| {
            ServiceError::NotFound(format!("Description version not found: {}", input.version_id))
        })?;

    if old.video_id != input.video_id || old.channel_id != input.channel_id {
        return Err(ServiceError::Validation(
            "Target version does not belong to the specified video and channel".to_string(),
        ));
    }

    save_version(
        ctx,
        SaveDescriptionVersionInput {
            video_id: input.video_id,
            channel_id: input.channel_id,
            content: old.content,
            source_type: "RESTORED_VERSION".to_string(),
            provider_id: old.provider_id,
            provider_name: old.provider_name,
            model_name: old.model_name,
            prompt_preset_id: old.prompt_preset_id,
            template_id: old.template_id,
            prompt_resolved: old.prompt_resolved,
            duration_ms: None,
            prompt_tokens: None,
            completion_tokens: None,
            total_tokens: None,
            finish_reason: Some(format!("restored_from_v{}", old.version_number)),
            title_input: None,
            artist_input: None,
            album_input: None,
            year_input: None,
            custom_text: None,
            confirm_overwrite_approved: true,
        },
    )
    .await
}
