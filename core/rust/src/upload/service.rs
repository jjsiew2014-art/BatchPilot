use crate::file_scanner;
use crate::hashing::compute_sha256_streaming;
use crate::models::{UploadLogRecord, UploadSessionRecord};
use crate::repositories::{channel_repo, description_v2_repo, task_repo, video_repo};
use crate::scheduler::repo as sched_repo;
use crate::scheduler::timezone::parse_iana_timezone;
use crate::services::{AppContext, ServiceError};
use crate::upload::models::{
    AssignThumbnailInput, BrowserProfileV4Record, BulkUpdateUploadTasksV4Input,
    ChannelUploadSettingsRecord, CreateUploadTaskV4Input, RecordArtifactInput,
    RecordVerificationInput, RecoveryAssessment, ThumbnailAssetRecord,
    UpdateBrowserProfileAuthInput, UpdateTasksAutoUploadInput, UpdateUploadStageInput,
    UpdateUploadTaskV4Input, UploadArtifactRecord, UploadAttemptRecord, UploadReportSummary,
    UploadTaskV4View, UploadVerificationRecord, UpsertChannelUploadSettingsInput,
};
use crate::upload::repo;
use crate::upload::state_machine::{
    validate_stage_transition, BrowserAuthStatus, UploadStage, VerificationStatus,
};
use chrono::{DateTime, Duration, Utc};
use serde_json::json;
use std::path::Path;
use std::str::FromStr;
use uuid::Uuid;

const MAX_THUMBNAIL_BYTES: u64 = 2 * 1024 * 1024; // YouTube 2 MiB thumbnail limit

fn compute_dir_bytes(path: &Path) -> i64 {
    if !path.is_dir() {
        return 0;
    }
    let mut total: u64 = 0;
    for entry in walkdir::WalkDir::new(path).into_iter().filter_map(Result::ok) {
        if entry.file_type().is_file() {
            total = total.saturating_add(entry.metadata().map(|m| m.len()).unwrap_or(0));
        }
    }
    total as i64
}

pub async fn get_browser_profile_info(
    ctx: &AppContext,
    channel_id: &str,
) -> Result<BrowserProfileV4Record, ServiceError> {
    let mut rec = repo::get_browser_profile_v4(ctx.db.pool(), channel_id)
        .await?
        .ok_or_else(|| {
            ServiceError::NotFound(format!("Browser profile not found for channel: {channel_id}"))
        })?;
    let p = Path::new(&rec.profile_dir);
    let storage = compute_dir_bytes(p);
    let now = Utc::now().to_rfc3339();
    if !p.exists() && rec.auth_status != "not_configured" {
        rec.auth_status = "requires_user_attention".to_string();
        rec.status = "profile_missing".to_string();
        rec.auth_message = "Browser profile directory is missing on disk.".to_string();
    }
    rec.storage_bytes = storage;
    sqlx::query(
        "UPDATE browser_profiles SET storage_bytes = ?, status = ?, auth_status = ?, auth_message = ?, last_checked_at = ?, updated_at = ? WHERE id = ?",
    )
    .bind(rec.storage_bytes)
    .bind(&rec.status)
    .bind(&rec.auth_status)
    .bind(&rec.auth_message)
    .bind(&now)
    .bind(&now)
    .bind(&rec.id)
    .execute(ctx.db.pool())
    .await?;
    Ok(rec)
}

pub async fn list_browser_profiles_v4(
    ctx: &AppContext,
) -> Result<Vec<BrowserProfileV4Record>, ServiceError> {
    let mut list = repo::list_browser_profiles_v4(ctx.db.pool()).await?;
    for rec in &mut list {
        rec.storage_bytes = compute_dir_bytes(Path::new(&rec.profile_dir));
    }
    Ok(list)
}

pub async fn assign_browser_profile(
    ctx: &AppContext,
    channel_id: &str,
    profile_dir: &str,
) -> Result<BrowserProfileV4Record, ServiceError> {
    let cleaned = profile_dir.trim();
    if cleaned.is_empty() {
        return Err(ServiceError::Validation(
            "profile_dir cannot be empty".to_string(),
        ));
    }
    let ch = channel_repo::get_by_id(ctx.db.pool(), channel_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Channel not found: {channel_id}")))?;
    let now = Utc::now().to_rfc3339();
    std::fs::create_dir_all(cleaned)?;
    let storage = compute_dir_bytes(Path::new(cleaned));

    if ch.account_group.trim().is_empty() {
        if channel_repo::profile_dir_in_use(ctx.db.pool(), cleaned, Some(channel_id)).await? {
            return Err(ServiceError::Conflict(format!(
                "Browser profile directory is already assigned to another channel: {cleaned}"
            )));
        }
        sqlx::query(
            "UPDATE browser_profiles
             SET profile_dir = ?, status = 'profile_available', auth_status = 'profile_available',
                 verified_channel_id = NULL, verified_channel_name = NULL, verified_channel_handle = NULL,
                 verified_at = NULL, auth_message = 'Profile directory reassigned; manual authentication required.',
                 storage_bytes = ?, last_checked_at = ?, updated_at = ?
             WHERE channel_id = ?",
        )
        .bind(cleaned)
        .bind(storage)
        .bind(&now)
        .bind(&now)
        .bind(channel_id)
        .execute(ctx.db.pool())
        .await?;
    } else {
        let grp = ch.account_group.trim();
        if channel_repo::profile_dir_used_outside_group(ctx.db.pool(), cleaned, grp).await? {
            return Err(ServiceError::Conflict(format!(
                "Browser profile directory is already used by another account or isolated channel: {cleaned}"
            )));
        }
        channel_repo::upsert_shared_account_profile(ctx.db.pool(), grp, cleaned, &now).await?;
        sqlx::query(
            "UPDATE browser_profiles
             SET status = 'profile_available', auth_status = 'profile_available',
                 verified_channel_id = NULL, verified_channel_name = NULL, verified_channel_handle = NULL,
                 verified_at = NULL, auth_message = 'Shared account profile reassigned; manual authentication required.',
                 storage_bytes = ?, last_checked_at = ?, updated_at = ?
             WHERE channel_id IN (SELECT id FROM channels WHERE account_group = ?)",
        )
        .bind(storage)
        .bind(&now)
        .bind(&now)
        .bind(grp)
        .execute(ctx.db.pool())
        .await?;
    }

    ctx.events.emit(
        "CHANNEL_UPDATED",
        json!({ "channel_id": channel_id, "profile_dir": cleaned }),
    );
    get_browser_profile_info(ctx, channel_id).await
}

pub async fn update_browser_profile_auth(
    ctx: &AppContext,
    input: UpdateBrowserProfileAuthInput,
) -> Result<BrowserProfileV4Record, ServiceError> {
    let auth = BrowserAuthStatus::from_str(&input.auth_status).map_err(ServiceError::Validation)?;
    let legacy_status = auth.to_legacy_profile_status();
    let now = Utc::now().to_rfc3339();
    let verified_at = if auth == BrowserAuthStatus::Authenticated {
        Some(now.clone())
    } else {
        None
    };

    let res = sqlx::query(
        "UPDATE browser_profiles
         SET status = ?,
             auth_status = ?,
             verified_channel_id = COALESCE(?, verified_channel_id),
             verified_channel_name = COALESCE(?, verified_channel_name),
             verified_channel_handle = COALESCE(?, verified_channel_handle),
             verified_at = COALESCE(?, verified_at),
             avatar_cache_path = COALESCE(?, avatar_cache_path),
             subscriber_count = COALESCE(?, subscriber_count),
             video_count = COALESCE(?, video_count),
             total_views = COALESCE(?, total_views),
             channel_description = COALESCE(?, channel_description),
             metadata_synced_at = COALESCE(?, metadata_synced_at),
             auth_message = ?,
             browser_version = COALESCE(?, browser_version),
             playwright_version = COALESCE(?, playwright_version),
             last_checked_at = ?,
             updated_at = ?
         WHERE channel_id = ?",
    )
    .bind(legacy_status)
    .bind(auth.as_str())
    .bind(&input.verified_channel_id)
    .bind(&input.verified_channel_name)
    .bind(&input.verified_channel_handle)
    .bind(&verified_at)
    .bind(&input.avatar_cache_path)
    .bind(input.subscriber_count)
    .bind(input.video_count)
    .bind(input.total_views)
    .bind(&input.channel_description)
    .bind(&input.metadata_synced_at)
    .bind(input.auth_message.trim())
    .bind(&input.browser_version)
    .bind(&input.playwright_version)
    .bind(&now)
    .bind(&now)
    .bind(&input.channel_id)
    .execute(ctx.db.pool())
    .await?;

    if res.rows_affected() == 0 {
        return Err(ServiceError::NotFound(format!(
            "Browser profile not found for channel: {}",
            input.channel_id
        )));
    }

    if auth == BrowserAuthStatus::Authenticated {
        ctx.events.emit(
            "CHANNEL_VERIFIED",
            json!({
                "channel_id": input.channel_id,
                "verified_channel_id": input.verified_channel_id,
                "verified_channel_name": input.verified_channel_name,
                "verified_channel_handle": input.verified_channel_handle,
                "verified_at": verified_at
            }),
        );
    } else if matches!(
        auth,
        BrowserAuthStatus::SessionExpired
            | BrowserAuthStatus::ChannelMismatch
            | BrowserAuthStatus::RequiresUserAttention
    ) {
        ctx.events.emit(
            "AUTHENTICATION_REQUIRED",
            json!({
                "channel_id": input.channel_id,
                "auth_status": auth.as_str(),
                "message": input.auth_message
            }),
        );
    }

    get_browser_profile_info(ctx, &input.channel_id).await
}

pub async fn get_channel_upload_settings(
    ctx: &AppContext,
    channel_id: &str,
) -> Result<ChannelUploadSettingsRecord, ServiceError> {
    let _ch = channel_repo::get_by_id(ctx.db.pool(), channel_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Channel not found: {channel_id}")))?;
    let now = Utc::now().to_rfc3339();
    Ok(repo::get_channel_upload_settings(ctx.db.pool(), channel_id)
        .await?
        .unwrap_or_else(|| ChannelUploadSettingsRecord::default_for_channel(channel_id, &now)))
}

pub async fn upsert_channel_upload_settings(
    ctx: &AppContext,
    input: UpsertChannelUploadSettingsInput,
) -> Result<ChannelUploadSettingsRecord, ServiceError> {
    let _ch = channel_repo::get_by_id(ctx.db.pool(), &input.channel_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Channel not found: {}", input.channel_id)))?;

    if !matches!(
        input.default_visibility.as_str(),
        "public" | "unlisted" | "private" | "scheduled"
    ) {
        return Err(ServiceError::Validation(format!(
            "Invalid default_visibility: '{}'",
            input.default_visibility
        )));
    }
    if !matches!(
        input.default_audience.as_str(),
        "unset" | "not_made_for_kids" | "made_for_kids"
    ) {
        return Err(ServiceError::Validation(format!(
            "Invalid default_audience: '{}'",
            input.default_audience
        )));
    }
    if !matches!(input.thumbnail_policy.as_str(), "optional" | "required") {
        return Err(ServiceError::Validation(format!(
            "Invalid thumbnail_policy: '{}'",
            input.thumbnail_policy
        )));
    }
    if !matches!(
        input.confirmation_mode.as_str(),
        "manual_confirmation" | "automated_after_explicit_opt_in"
    ) {
        return Err(ServiceError::Validation(format!(
            "Invalid confirmation_mode: '{}'",
            input.confirmation_mode
        )));
    }

    let existing = repo::get_channel_upload_settings(ctx.db.pool(), &input.channel_id).await?;
    let now = Utc::now().to_rfc3339();

    if input.confirmation_mode == "automated_after_explicit_opt_in"
        && !input.confirm_unattended_opt_in
        && existing
            .as_ref()
            .and_then(|e| e.unattended_opt_in_at.as_ref())
            .is_none()
    {
        return Err(ServiceError::Validation(
            "Unattended automated publishing requires explicit user opt-in (confirm_unattended_opt_in = true).".to_string(),
        ));
    }

    let opt_in_at = if input.confirmation_mode == "automated_after_explicit_opt_in" {
        existing
            .as_ref()
            .and_then(|e| e.unattended_opt_in_at.clone())
            .or_else(|| Some(now.clone()))
    } else {
        None
    };

    let rec = ChannelUploadSettingsRecord {
        id: existing
            .as_ref()
            .map(|e| e.id.clone())
            .unwrap_or_else(|| Uuid::new_v4().to_string()),
        channel_id: input.channel_id.clone(),
        default_visibility: input.default_visibility,
        default_audience: input.default_audience,
        default_tags_json: serde_json::to_string(&input.default_tags).unwrap_or_else(|_| "[]".to_string()),
        default_playlist: input.default_playlist.trim().to_string(),
        thumbnail_policy: input.thumbnail_policy,
        confirmation_mode: input.confirmation_mode,
        unattended_opt_in_at: opt_in_at,
        expected_youtube_channel_id: input
            .expected_youtube_channel_id
            .map(|s| s.trim().to_string())
            .filter(|s| !s.is_empty()),
        expected_youtube_channel_handle: input
            .expected_youtube_channel_handle
            .map(|s| s.trim().to_string())
            .filter(|s| !s.is_empty()),
        upload_concurrency: input.upload_concurrency.clamp(1, 4),
        created_at: existing
            .as_ref()
            .map(|e| e.created_at.clone())
            .unwrap_or_else(|| now.clone()),
        updated_at: now.clone(),
    };
    repo::upsert_channel_upload_settings(ctx.db.pool(), &rec).await?;

    if let Some(ref exp_id) = rec.expected_youtube_channel_id {
        let _ = sqlx::query(
            "UPDATE browser_profiles SET expected_youtube_channel_id = ?, updated_at = ? WHERE channel_id = ?",
        )
        .bind(exp_id)
        .bind(&now)
        .bind(&rec.channel_id)
        .execute(ctx.db.pool())
        .await;
    }

    ctx.events.emit(
        "CHANNEL_UPDATED",
        json!({ "channel_id": rec.channel_id, "confirmation_mode": rec.confirmation_mode }),
    );
    Ok(rec)
}

pub async fn assign_thumbnail(
    ctx: &AppContext,
    input: AssignThumbnailInput,
) -> Result<ThumbnailAssetRecord, ServiceError> {
    let _video = video_repo::find_by_id(ctx.db.pool(), &input.video_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Video not found: {}", input.video_id)))?;

    let path = Path::new(input.file_path.trim());
    if !path.is_file() {
        return Err(ServiceError::Validation(format!(
            "Thumbnail image file not found: {}",
            input.file_path
        )));
    }
    let ext = path
        .extension()
        .and_then(|e| e.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    let mime = input.mime_type.unwrap_or_else(|| match ext.as_str() {
        "jpg" | "jpeg" => "image/jpeg".to_string(),
        "png" => "image/png".to_string(),
        "webp" => "image/webp".to_string(),
        "gif" => "image/gif".to_string(),
        _ => "application/octet-stream".to_string(),
    });
    let hash_res = compute_sha256_streaming(path)
        .map_err(|e| ServiceError::Validation(format!("Failed reading thumbnail: {e}")))?;

    let mut is_valid = input.is_valid.unwrap_or(true);
    let mut msg = input.validation_message.unwrap_or_default();
    if !matches!(ext.as_str(), "jpg" | "jpeg" | "png" | "webp") {
        is_valid = false;
        msg = format!("Unsupported thumbnail extension '.{ext}' (use JPG, PNG, or WEBP).");
    } else if hash_res.bytes_read == 0 {
        is_valid = false;
        msg = "Thumbnail file is empty (0 bytes).".to_string();
    } else if hash_res.bytes_read > MAX_THUMBNAIL_BYTES {
        is_valid = false;
        msg = format!(
            "Thumbnail exceeds 2 MiB YouTube limit ({} bytes).",
            hash_res.bytes_read
        );
    }

    let now = Utc::now().to_rfc3339();
    let rec = ThumbnailAssetRecord {
        id: Uuid::new_v4().to_string(),
        video_id: input.video_id,
        file_path: file_scanner::canonical_path_string(path),
        filename: path
            .file_name()
            .and_then(|n| n.to_str())
            .unwrap_or_default()
            .to_string(),
        sha256: hash_res.sha256,
        mime_type: mime,
        width: input.width,
        height: input.height,
        file_size: hash_res.bytes_read as i64,
        is_valid,
        validation_message: msg,
        is_manual: input.is_manual,
        created_at: now.clone(),
        updated_at: now,
    };
    repo::insert_thumbnail(ctx.db.pool(), &rec).await?;
    Ok(rec)
}

pub async fn match_thumbnails_in_directory(
    ctx: &AppContext,
    directory: &Path,
) -> Result<Vec<ThumbnailAssetRecord>, ServiceError> {
    if !directory.is_dir() {
        return Err(ServiceError::Validation(format!(
            "Thumbnail directory not found: {}",
            directory.display()
        )));
    }
    let videos = video_repo::list_all_records(ctx.db.pool()).await?;
    let mut matched = Vec::new();
    for entry in std::fs::read_dir(directory)? {
        let entry = entry?;
        let p = entry.path();
        if !p.is_file() {
            continue;
        }
        let ext = p
            .extension()
            .and_then(|e| e.to_str())
            .unwrap_or("")
            .to_ascii_lowercase();
        if !matches!(ext.as_str(), "jpg" | "jpeg" | "png" | "webp") {
            continue;
        }
        let stem = file_scanner::normalize_stem(&p);
        if let Some(vid) = videos.iter().find(|v| v.normalized_stem == stem) {
            let rec = assign_thumbnail(
                ctx,
                AssignThumbnailInput {
                    video_id: vid.id.clone(),
                    file_path: p.to_string_lossy().to_string(),
                    mime_type: None,
                    width: None,
                    height: None,
                    is_valid: None,
                    validation_message: None,
                    is_manual: false,
                },
            )
            .await?;
            matched.push(rec);
        }
    }
    Ok(matched)
}

/// Creates a Phase 4 real (or simulated) upload task bound to exact `(video_id, channel_id)`,
/// approved Description version, browser profile, thumbnail asset, and channel upload settings.
pub async fn create_upload_task_v4(
    ctx: &AppContext,
    input: CreateUploadTaskV4Input,
) -> Result<UploadTaskV4View, ServiceError> {
    // Idempotency for Phase 3 scheduled publication handoff
    if let Some(ref pub_id) = input.scheduled_publication_id {
        if let Some(existing) =
            repo::find_task_by_scheduled_publication(ctx.db.pool(), pub_id).await?
        {
            return Ok(existing);
        }
    }
    // Idempotency for Quick Upload batch re-submissions / double-clicks
    if let Some(ref qbid) = input.quick_batch_id.as_deref().map(str::trim).filter(|s| !s.is_empty()) {
        if let Some(existing) =
            repo::find_task_by_quick_batch(ctx.db.pool(), qbid, &input.video_id, &input.channel_id)
                .await?
        {
            return Ok(existing);
        }
    }

    let video = video_repo::find_by_id(ctx.db.pool(), &input.video_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Video not found: {}", input.video_id)))?;
    if !Path::new(&video.file_path).is_file() {
        return Err(ServiceError::Validation(format!(
            "Video file missing on disk: {}",
            video.file_path
        )));
    }

    let channel = channel_repo::get_by_id(ctx.db.pool(), &input.channel_id)
        .await?
        .ok_or_else(|| {
            ServiceError::NotFound(format!("Channel not found: {}", input.channel_id))
        })?;
    if !channel.is_enabled {
        return Err(ServiceError::Validation(format!(
            "Target channel '{}' is disabled",
            channel.name
        )));
    }

    if !input.allow_reupload {
        if let Some(existing) = task_repo::find_active_duplicate(
            ctx.db.pool(),
            &input.video_id,
            &input.channel_id,
            input.is_simulated,
        )
        .await?
        {
            return Err(ServiceError::Conflict(format!(
                "Upload task already exists for video '{}' on channel '{}' (task {}). Enable explicit re-upload to create another task.",
                video.filename, channel.name, existing.id
            )));
        }
    }

    let settings = get_channel_upload_settings(ctx, &input.channel_id).await?;
    let sched_profile = sched_repo::get_channel_profile(ctx.db.pool(), &input.channel_id).await?;
    let require_approved_desc = sched_profile
        .as_ref()
        .map(|p| p.require_approved_description)
        .unwrap_or(true);

    // Resolve per-(video, channel) Description & exact version ID (never substitute another channel's description!)
    let desc_view = description_v2_repo::get_view_by_video_channel(
        ctx.db.pool(),
        &input.video_id,
        &input.channel_id,
    )
    .await?;

    let explicit_none_quick_desc = input
        .quick_batch_id
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .is_some()
        && input.description.as_deref() == Some("")
        && input.description_version_id.is_none();

    let mut description_version_id = input.description_version_id.clone();
    let description_text = if explicit_none_quick_desc {
        String::new()
    } else if let Some(ref dv) = desc_view {
        if dv.status == "approved" {
            if description_version_id.is_none() {
                description_version_id = dv.approved_version_id.clone().or(dv.current_version_id.clone());
            }
            input
                .description
                .clone()
                .filter(|s| !s.trim().is_empty())
                .or_else(|| dv.approved_content.clone())
                .or_else(|| dv.current_content.clone())
                .unwrap_or_default()
        } else if require_approved_desc && !input.is_simulated {
            return Err(ServiceError::Validation(format!(
                "Approved description required for video '{}' on channel '{}' (current status: '{}')",
                video.filename, channel.name, dv.status
            )));
        } else {
            if description_version_id.is_none() {
                description_version_id = dv.current_version_id.clone();
            }
            input
                .description
                .clone()
                .or_else(|| dv.current_content.clone())
                .unwrap_or_default()
        }
    } else if require_approved_desc && !input.is_simulated {
        return Err(ServiceError::Validation(format!(
            "No approved Description exists for video '{}' on channel '{}'. Approve one in Description Studio or adjust the channel policy.",
            video.filename, channel.name
        )));
    } else {
        input.description.clone().unwrap_or_default()
    };

    // Resolve thumbnail asset & enforce channel thumbnail_policy
    let thumb_rec = if let Some(ref tid) = input.thumbnail_asset_id {
        repo::list_thumbnails(ctx.db.pool(), Some(&input.video_id))
            .await?
            .into_iter()
            .find(|t| &t.id == tid)
    } else {
        repo::get_latest_thumbnail_for_video(ctx.db.pool(), &input.video_id).await?
    };

    if settings.thumbnail_policy == "required" && !input.is_simulated {
        match &thumb_rec {
            None => {
                return Err(ServiceError::Validation(format!(
                    "Channel '{}' requires a valid custom thumbnail for video '{}'",
                    channel.name, video.filename
                )));
            }
            Some(t) if !t.is_valid || !Path::new(&t.file_path).is_file() => {
                return Err(ServiceError::Validation(format!(
                    "Assigned thumbnail for video '{}' is invalid or missing: {}",
                    video.filename, t.validation_message
                )));
            }
            _ => {}
        }
    }

    let visibility = input
        .visibility
        .clone()
        .unwrap_or_else(|| settings.default_visibility.clone());
    if !matches!(
        visibility.as_str(),
        "public" | "unlisted" | "private" | "scheduled"
    ) {
        return Err(ServiceError::Validation(format!(
            "Invalid visibility '{visibility}'"
        )));
    }
    if visibility == "scheduled"
        && input
            .scheduled_publish_utc
            .as_deref()
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .is_none()
    {
        return Err(ServiceError::Validation(
            "Visibility 'scheduled' requires 'scheduled_publish_utc'".to_string(),
        ));
    }

    let confirmation_mode = input
        .confirmation_mode
        .clone()
        .unwrap_or_else(|| settings.confirmation_mode.clone());
    if confirmation_mode == "automated_after_explicit_opt_in"
        && settings.unattended_opt_in_at.is_none()
        && !input.is_simulated
        && input.quick_batch_id.as_deref().map(str::trim).filter(|s| !s.is_empty()).is_none()
    {
        return Err(ServiceError::Validation(format!(
            "Channel '{}' has not explicitly opted in to unattended publishing",
            channel.name
        )));
    }

    let title = input
        .title
        .clone()
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .or_else(|| {
            desc_view
                .as_ref()
                .map(|d| d.title_input.trim().to_string())
                .filter(|s| !s.is_empty())
        })
        .unwrap_or_else(|| video.normalized_stem.clone());

    let tags_json = match input.tags {
        Some(tags) => serde_json::to_string(&tags).unwrap_or_else(|_| "[]".to_string()),
        None => settings.default_tags_json,
    };
    let mut normalized_playlists: Vec<String> = Vec::new();
    let mut seen_pl: std::collections::HashSet<String> = std::collections::HashSet::new();
    if let Some(ref raw_list) = input.playlist_names {
        for raw in raw_list {
            let trimmed = raw.trim();
            if !trimmed.is_empty() && seen_pl.insert(trimmed.to_lowercase()) {
                normalized_playlists.push(trimmed.to_string());
            }
        }
    }
    if normalized_playlists.is_empty() {
        let fallback_pl = input
            .playlist_name
            .unwrap_or(settings.default_playlist)
            .trim()
            .to_string();
        if !fallback_pl.is_empty() {
            normalized_playlists.push(fallback_pl);
        }
    }
    let playlist = normalized_playlists.first().cloned().unwrap_or_default();
    let playlist_names_json =
        serde_json::to_string(&normalized_playlists).unwrap_or_else(|_| "[]".to_string());
    let audience = input.audience_setting.unwrap_or(settings.default_audience);
    let tz = input
        .scheduled_timezone
        .or_else(|| sched_profile.as_ref().map(|p| p.timezone.clone()))
        .unwrap_or_else(|| "UTC".to_string());

    let now = Utc::now().to_rfc3339();
    let task_id = Uuid::new_v4().to_string();
    let reupload_nonce = if input.allow_reupload {
        Uuid::new_v4().to_string()
    } else {
        // Release any stale empty nonce on failed/cancelled (and simulated for real uploads) rows
        // so re-uploading after a failure or cancellation never triggers UNIQUE constraint error.
        task_repo::release_inactive_reupload_nonces(
            ctx.db.pool(),
            &video.id,
            &channel.id,
            !input.is_simulated,
        )
        .await?;
        String::new()
    };

    let sub_path = input
        .subtitle_file_path
        .clone()
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty());
    let sub_lang = input.subtitle_language.unwrap_or_default().trim().to_string();
    let sub_enabled = input.subtitle_enabled && sub_path.is_some();
    let set_as_premiere = visibility == "scheduled" && input.set_as_premiere;
    let altered_content = match input.altered_content.trim().to_ascii_lowercase().as_str() {
        "yes" => "yes".to_string(),
        "no" => "no".to_string(),
        _ => "unset".to_string(),
    };
    let qb_id = input
        .quick_batch_id
        .clone()
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty());

    let (auto_enabled, auto_at_utc, auto_tz) = if input.auto_upload_enabled {
        let raw = input
            .auto_upload_at_utc
            .as_deref()
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .ok_or_else(|| {
                ServiceError::Validation(
                    "auto_upload_at_utc is required when auto_upload_enabled is true".to_string(),
                )
            })?;
        let parsed = DateTime::parse_from_rfc3339(raw).map_err(|e| {
            ServiceError::Validation(format!("Invalid auto_upload_at_utc RFC3339 timestamp: {e}"))
        })?;
        let tz_str = input
            .auto_upload_timezone
            .as_deref()
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .unwrap_or(&tz)
            .to_string();
        (true, Some(parsed.with_timezone(&Utc).to_rfc3339()), tz_str)
    } else {
        (false, None, String::new())
    };
    let auto_cd_min = input.auto_upload_cooldown_min_sec.map(|v| v.max(0.0));
    let auto_cd_max = input
        .auto_upload_cooldown_max_sec
        .map(|v| v.max(auto_cd_min.unwrap_or(0.0)));

    sqlx::query(
        "INSERT INTO upload_tasks (
            id, video_id, channel_id, batch_id, state, title, description, description_history_id,
            is_simulated, allow_reupload, reupload_nonce, progress_percent,
            scheduled_at, started_at, completed_at, error_code, error_message, created_at, updated_at,
            scheduled_publication_id, description_version_id, browser_profile_id, thumbnail_asset_id,
            upload_stage, verification_status, visibility, scheduled_publish_utc, scheduled_timezone,
            audience_setting, tags_json, playlist_name, playlist_names_json, confirmation_mode,
            retry_count, max_retries, progress_indeterminate,
            subtitle_file_path, subtitle_language, subtitle_enabled, subtitle_verified, set_as_premiere, altered_content,
            auto_upload_enabled, auto_upload_at_utc, auto_upload_timezone, auto_upload_triggered_at_utc, auto_upload_misfired_at_utc, auto_upload_cooldown_min_sec, auto_upload_cooldown_max_sec,
            quick_batch_id
        ) VALUES (
            ?, ?, ?, NULL, 'pending', ?, ?, NULL,
            ?, ?, ?, 0,
            ?, NULL, NULL, NULL, NULL, ?, ?,
            ?, ?, ?, ?,
            'queued', 'not_verified', ?, ?, ?,
            ?, ?, ?, ?, ?,
            0, ?, 0,
            ?, ?, ?, 0, ?, ?,
            ?, ?, ?, NULL, NULL, ?, ?,
            ?
        )",
    )
    .bind(&task_id)
    .bind(&video.id)
    .bind(&channel.id)
    .bind(&title)
    .bind(&description_text)
    .bind(if input.is_simulated { 1 } else { 0 })
    .bind(if input.allow_reupload { 1 } else { 0 })
    .bind(&reupload_nonce)
    .bind(&input.scheduled_publish_utc)
    .bind(&now)
    .bind(&now)
    .bind(&input.scheduled_publication_id)
    .bind(&description_version_id)
    .bind(&channel.profile_id)
    .bind(thumb_rec.as_ref().map(|t| t.id.as_str()))
    .bind(&visibility)
    .bind(&input.scheduled_publish_utc)
    .bind(&tz)
    .bind(&audience)
    .bind(&tags_json)
    .bind(&playlist)
    .bind(&playlist_names_json)
    .bind(&confirmation_mode)
    .bind(input.max_retries.clamp(0, 10))
    .bind(&sub_path)
    .bind(&sub_lang)
    .bind(if sub_enabled { 1 } else { 0 })
    .bind(if set_as_premiere { 1 } else { 0 })
    .bind(&altered_content)
    .bind(if auto_enabled { 1 } else { 0 })
    .bind(&auto_at_utc)
    .bind(&auto_tz)
    .bind(auto_cd_min)
    .bind(auto_cd_max)
    .bind(&qb_id)
    .execute(ctx.db.pool())
    .await?;

    task_repo::insert_log(
        ctx.db.pool(),
        &UploadLogRecord {
            id: Uuid::new_v4().to_string(),
            task_id: task_id.clone(),
            session_id: None,
            level: "info".to_string(),
            message: format!(
                "Upload task created for '{}' targeting '{}' (visibility: {}, confirmation: {})",
                video.filename, channel.name, visibility, confirmation_mode
            ),
            from_state: None,
            to_state: Some("queued".to_string()),
            created_at: now,
        },
    )
    .await?;

    ctx.events.emit(
        "UPLOAD_TASK_CREATED",
        json!({
            "task_id": task_id,
            "video_id": video.id,
            "channel_id": channel.id,
            "scheduled_publication_id": input.scheduled_publication_id,
            "visibility": visibility,
            "is_simulated": input.is_simulated
        }),
    );

    repo::get_task_v4_view(ctx.db.pool(), &task_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Upload task not found: {task_id}")))
}

/// Acquires atomic task lock, creates an upload_session & upload_attempt, and moves stage to `preparing`.
pub async fn start_upload_task(
    ctx: &AppContext,
    task_id: &str,
    worker_owner: &str,
    adapter_name: &str,
    browser_version: Option<String>,
    playwright_version: Option<String>,
) -> Result<(UploadTaskV4View, UploadSessionRecord, UploadAttemptRecord), ServiceError> {
    let task = repo::get_task_v4_view(ctx.db.pool(), task_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Upload task not found: {task_id}")))?;
    let current_stage = UploadStage::from_str(&task.upload_stage).map_err(ServiceError::Validation)?;
    if current_stage.is_terminal() {
        return Err(ServiceError::Conflict(format!(
            "Cannot start terminal upload task in stage '{}'",
            current_stage.as_str()
        )));
    }
    validate_stage_transition(current_stage, UploadStage::Preparing).map_err(ServiceError::Conflict)?;

    // Enforce configured per-channel upload concurrency safety limit
    let ch_settings = get_channel_upload_settings(ctx, &task.channel_id).await?;
    let active_for_ch = repo::count_active_channel_uploads(ctx.db.pool(), &task.channel_id).await?;
    if active_for_ch >= ch_settings.upload_concurrency.clamp(1, 4) {
        return Err(ServiceError::Conflict(format!(
            "Channel '{}' already has {} active upload(s) (configured concurrency limit: {})",
            task.channel_name, active_for_ch, ch_settings.upload_concurrency
        )));
    }

    let now = Utc::now().to_rfc3339();
    if !repo::try_acquire_upload_lock(ctx.db.pool(), task_id, worker_owner, &now).await? {
        return Err(ServiceError::Conflict(format!(
            "Upload task '{}' is already locked by another worker",
            task_id
        )));
    }

    let attempts = repo::list_attempts(ctx.db.pool(), task_id).await?;
    let attempt_num = attempts.first().map(|a| a.attempt_number + 1).unwrap_or(1);

    let session_id = Uuid::new_v4().to_string();
    let session = UploadSessionRecord {
        id: session_id.clone(),
        task_id: task.id.clone(),
        channel_id: task.channel_id.clone(),
        adapter_name: adapter_name.to_string(),
        is_simulated: task.is_simulated,
        status: "running".to_string(),
        started_at: now.clone(),
        ended_at: None,
        summary: format!("Attempt #{attempt_num} started via {adapter_name}"),
    };
    sqlx::query(
        "INSERT INTO upload_sessions (
            id, task_id, channel_id, adapter_name, is_simulated, status, started_at, ended_at, summary,
            attempt_number, browser_version, playwright_version
        ) VALUES (?, ?, ?, ?, ?, 'running', ?, NULL, ?, ?, ?, ?)",
    )
    .bind(&session.id)
    .bind(&session.task_id)
    .bind(&session.channel_id)
    .bind(&session.adapter_name)
    .bind(if session.is_simulated { 1 } else { 0 })
    .bind(&session.started_at)
    .bind(&session.summary)
    .bind(attempt_num)
    .bind(&browser_version)
    .bind(&playwright_version)
    .execute(ctx.db.pool())
    .await?;

    let attempt = UploadAttemptRecord {
        id: Uuid::new_v4().to_string(),
        task_id: task.id.clone(),
        session_id: Some(session_id.clone()),
        attempt_number: attempt_num,
        started_stage: "preparing".to_string(),
        ended_stage: "preparing".to_string(),
        outcome: "running".to_string(),
        error_code: None,
        error_message: None,
        youtube_video_id: task.youtube_video_id.clone(),
        remote_checked: attempt_num > 1,
        started_at: now.clone(),
        ended_at: None,
    };
    repo::insert_attempt(ctx.db.pool(), &attempt).await?;

    sqlx::query(
        "UPDATE upload_tasks
         SET state = 'validating',
             upload_stage = 'preparing',
             started_at = COALESCE(started_at, ?),
             last_session_id = ?,
             error_code = NULL,
             error_message = NULL,
             updated_at = ?
         WHERE id = ?",
    )
    .bind(&now)
    .bind(&session_id)
    .bind(&now)
    .bind(task_id)
    .execute(ctx.db.pool())
    .await?;

    task_repo::insert_log(
        ctx.db.pool(),
        &UploadLogRecord {
            id: Uuid::new_v4().to_string(),
            task_id: task.id.clone(),
            session_id: Some(session_id.clone()),
            level: "info".to_string(),
            message: format!("Started upload attempt #{attempt_num} ({adapter_name})"),
            from_state: Some(current_stage.as_str().to_string()),
            to_state: Some("preparing".to_string()),
            created_at: now,
        },
    )
    .await?;

    ctx.events.emit(
        "UPLOAD_STARTED",
        json!({
            "task_id": task.id,
            "session_id": session_id,
            "attempt_number": attempt_num,
            "channel_id": task.channel_id
        }),
    );

    let updated = repo::get_task_v4_view(ctx.db.pool(), task_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Upload task not found: {task_id}")))?;
    Ok((updated, session, attempt))
}

/// Persists a validated Phase 4 stage transition, progress, YouTube ID/URL checkpoint, and structured IPC event.
pub async fn update_upload_stage(
    ctx: &AppContext,
    input: UpdateUploadStageInput,
) -> Result<UploadTaskV4View, ServiceError> {
    let task = repo::get_task_v4_view(ctx.db.pool(), &input.task_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Upload task not found: {}", input.task_id)))?;
    let from = UploadStage::from_str(&task.upload_stage).map_err(ServiceError::Validation)?;
    let to = UploadStage::from_str(&input.stage).map_err(ServiceError::Validation)?;
    validate_stage_transition(from, to).map_err(ServiceError::Conflict)?;

    // Enforce verification gate: real upload cannot enter `completed` unless verified
    if to == UploadStage::Completed
        && !task.is_simulated
        && task.verification_status != "verified"
    {
        return Err(ServiceError::Conflict(
            "Cannot mark real YouTube upload as 'completed' until Upload Verification Engine records status 'verified'.".to_string(),
        ));
    }

    let now = Utc::now().to_rfc3339();
    let coarse_state = to.to_coarse_task_state();
    let progress = input
        .progress_percent
        .map(|p| p.clamp(0, 100))
        .unwrap_or(task.progress_percent);
    let indeterminate = input
        .progress_indeterminate
        .unwrap_or(task.progress_indeterminate);
    let completed_at = if matches!(to, UploadStage::Completed | UploadStage::Cancelled) {
        Some(now.clone())
    } else {
        None
    };

    let release_lock = !to.is_active();
    let clear_auto_upload = matches!(
        to,
        UploadStage::Preparing | UploadStage::Completed | UploadStage::Cancelled
    );
    sqlx::query(
        "UPDATE upload_tasks
         SET state = ?,
             upload_stage = ?,
             progress_percent = ?,
             progress_indeterminate = ?,
             youtube_video_id = COALESCE(?, youtube_video_id),
             youtube_video_url = COALESCE(?, youtube_video_url),
             error_code = COALESCE(?, error_code),
             error_message = COALESCE(?, error_message),
             completed_at = COALESCE(?, completed_at),
             auto_upload_enabled = CASE WHEN ? = 1 THEN 0 ELSE auto_upload_enabled END,
             lock_owner = CASE WHEN ? = 1 THEN NULL ELSE lock_owner END,
             locked_at = CASE WHEN ? = 1 THEN NULL ELSE locked_at END,
             updated_at = ?
         WHERE id = ?",
    )
    .bind(coarse_state)
    .bind(to.as_str())
    .bind(progress)
    .bind(if indeterminate { 1 } else { 0 })
    .bind(&input.youtube_video_id)
    .bind(&input.youtube_video_url)
    .bind(&input.error_code)
    .bind(&input.error_message)
    .bind(&completed_at)
    .bind(if clear_auto_upload { 1 } else { 0 })
    .bind(if release_lock { 1 } else { 0 })
    .bind(if release_lock { 1 } else { 0 })
    .bind(&now)
    .bind(&task.id)
    .execute(ctx.db.pool())
    .await?;

    // Sync session & active attempt checkpoints
    if let Some(ref sid) = input.session_id.as_ref().or(task.last_session_id.as_ref()) {
        let sess_status = match to {
            UploadStage::Completed => Some("completed"),
            UploadStage::Failed => Some("failed"),
            UploadStage::RequiresAttention => Some("requires_attention"),
            UploadStage::Cancelled => Some("cancelled"),
            _ => None,
        };
        sqlx::query(
            "UPDATE upload_sessions
             SET youtube_video_id = COALESCE(?, youtube_video_id),
                 youtube_video_url = COALESCE(?, youtube_video_url),
                 remote_stage_checkpoint = ?,
                 status = COALESCE(?, status),
                 ended_at = CASE WHEN ? IS NOT NULL THEN COALESCE(ended_at, ?) ELSE ended_at END
             WHERE id = ?",
        )
        .bind(&input.youtube_video_id)
        .bind(&input.youtube_video_url)
        .bind(to.as_str())
        .bind(sess_status)
        .bind(sess_status)
        .bind(&now)
        .bind(sid)
        .execute(ctx.db.pool())
        .await?;

        sqlx::query(
            "UPDATE upload_attempts
             SET ended_stage = ?,
                 youtube_video_id = COALESCE(?, youtube_video_id),
                 error_code = COALESCE(?, error_code),
                 error_message = COALESCE(?, error_message),
                 outcome = COALESCE(?, outcome),
                 ended_at = CASE WHEN ? IS NOT NULL THEN COALESCE(ended_at, ?) ELSE ended_at END
             WHERE session_id = ?",
        )
        .bind(to.as_str())
        .bind(&input.youtube_video_id)
        .bind(&input.error_code)
        .bind(&input.error_message)
        .bind(sess_status)
        .bind(sess_status)
        .bind(&now)
        .bind(sid)
        .execute(ctx.db.pool())
        .await?;
    }

    // Sync back to linked Phase 3 scheduled_publication if terminal/attention
    if let Some(ref pub_id) = task.scheduled_publication_id {
        if to == UploadStage::Completed {
            if let Ok(Some(pub_rec)) = crate::scheduler::repo::get_publication(ctx.db.pool(), pub_id).await {
                if pub_rec.publishing_mode == "immediate_handoff" {
                    let now_utc = Utc::now();
                    let tz = crate::scheduler::timezone::parse_iana_timezone(&pub_rec.timezone)
                        .unwrap_or(chrono_tz::UTC);
                    let local_dt = now_utc.with_timezone(&tz).format("%Y-%m-%dT%H:%M").to_string();
                    let _ = sqlx::query(
                        "UPDATE scheduled_publications
                         SET status = 'handed_off',
                             validation_status = 'pass',
                             scheduled_at_utc = ?,
                             intended_local_datetime = ?,
                             updated_at = ?
                         WHERE id = ?",
                    )
                    .bind(&now)
                    .bind(&local_dt)
                    .bind(&now)
                    .bind(pub_id)
                    .execute(ctx.db.pool())
                    .await;
                } else {
                    let _ = sqlx::query(
                        "UPDATE scheduled_publications
                         SET status = 'handed_off', validation_status = 'pass', updated_at = ?
                         WHERE id = ?",
                    )
                    .bind(&now)
                    .bind(pub_id)
                    .execute(ctx.db.pool())
                    .await;
                }
            } else {
                let _ = sqlx::query(
                    "UPDATE scheduled_publications
                     SET status = 'handed_off', validation_status = 'pass', updated_at = ?
                     WHERE id = ?",
                )
                .bind(&now)
                .bind(pub_id)
                .execute(ctx.db.pool())
                .await;
            }
            let _ = sqlx::query("DELETE FROM schedule_conflicts WHERE publication_id = ?")
                .bind(pub_id)
                .execute(ctx.db.pool())
                .await;
            let _ = sqlx::query("DELETE FROM schedule_validation_results WHERE publication_id = ?")
                .bind(pub_id)
                .execute(ctx.db.pool())
                .await;
        } else {
            let sched_target = match to {
                UploadStage::Failed => Some("execution_failed"),
                UploadStage::Cancelled => Some("cancelled"),
                UploadStage::RequiresAttention => Some("requires_attention"),
                _ => None,
            };
            if let Some(st) = sched_target {
                let _ = sqlx::query(
                    "UPDATE scheduled_publications SET status = ?, updated_at = ? WHERE id = ?",
                )
                .bind(st)
                .bind(&now)
                .bind(pub_id)
                .execute(ctx.db.pool())
                .await;
            }
        }
    }

    if matches!(to, UploadStage::Failed | UploadStage::Cancelled) {
        let _ = task_repo::release_task_reupload_nonce(ctx.db.pool(), &task.id).await;
    }

    let level = match to {
        UploadStage::Failed => "error",
        UploadStage::RequiresAttention | UploadStage::AwaitingConfirmation => "warn",
        _ => "info",
    };
    let msg = input
        .message
        .clone()
        .unwrap_or_else(|| format!("Stage transition {} -> {}", from.as_str(), to.as_str()));

    task_repo::insert_log(
        ctx.db.pool(),
        &UploadLogRecord {
            id: Uuid::new_v4().to_string(),
            task_id: task.id.clone(),
            session_id: input.session_id.or(task.last_session_id),
            level: level.to_string(),
            message: msg.clone(),
            from_state: Some(from.as_str().to_string()),
            to_state: Some(to.as_str().to_string()),
            created_at: now,
        },
    )
    .await?;

    let ev_name = input.event_name.as_deref().unwrap_or(match to {
        UploadStage::BrowserStarting => "BROWSER_STARTED",
        UploadStage::Uploading => "UPLOAD_PROGRESS",
        UploadStage::DetailsSaving => "METADATA_SAVED",
        UploadStage::ThumbnailSaving => "THUMBNAIL_SAVED",
        UploadStage::VisibilityConfiguring => "VISIBILITY_CONFIGURED",
        UploadStage::Verifying => "UPLOAD_VERIFICATION_STARTED",
        UploadStage::Completed => "UPLOAD_COMPLETED",
        UploadStage::Failed => "UPLOAD_FAILED",
        UploadStage::RequiresAttention => "UPLOAD_REQUIRES_ATTENTION",
        _ => "UPLOAD_PROGRESS",
    });

    ctx.events.emit(
        ev_name,
        json!({
            "task_id": task.id,
            "stage": to.as_str(),
            "progress_percent": progress,
            "progress_indeterminate": indeterminate,
            "youtube_video_id": input.youtube_video_id,
            "message": msg
        }),
    );

    repo::get_task_v4_view(ctx.db.pool(), &task.id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Upload task not found: {}", task.id)))
}

/// Persists 5-axis observable Upload Verification results and updates task & scheduled publication state.
pub async fn record_upload_verification(
    ctx: &AppContext,
    input: RecordVerificationInput,
) -> Result<(UploadTaskV4View, UploadVerificationRecord), ServiceError> {
    let task = repo::get_task_v4_view(ctx.db.pool(), &input.task_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Upload task not found: {}", input.task_id)))?;
    let requested_status =
        VerificationStatus::from_str(&input.overall_status).map_err(ServiceError::Validation)?;
    let mut v_status = requested_status;
    let mut limitations = input.limitations.clone();

    if v_status == VerificationStatus::Verified {
        let mut failed_axes: Vec<&str> = Vec::new();
        if !input.file_upload_verified {
            failed_axes.push("file_upload_verified");
        }
        if !input.video_record_verified {
            failed_axes.push("video_record_verified");
        }
        if !input.metadata_verified {
            failed_axes.push("metadata_verified");
        }
        if !input.visibility_verified {
            failed_axes.push("visibility_verified");
        }
        if task.visibility == "scheduled" && !input.schedule_verified {
            failed_axes.push("schedule_verified");
        }
        let thumb_required = task.thumbnail_asset_id.is_some()
            || repo::get_channel_upload_settings(ctx.db.pool(), &task.channel_id)
                .await?
                .map(|s| s.thumbnail_policy == "required")
                .unwrap_or(false);
        if thumb_required && !input.thumbnail_verified {
            failed_axes.push("thumbnail_verified");
        }
        let has_video_id = input
            .observed_video_id
            .as_deref()
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .is_some()
            || task
                .youtube_video_id
                .as_deref()
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .is_some();
        if !task.is_simulated && !has_video_id {
            failed_axes.push("observed_video_id");
        }
        if !failed_axes.is_empty() {
            v_status = VerificationStatus::PartiallyVerified;
            limitations.push(format!(
                "Core verification gate downgraded 'verified' to 'partially_verified' because required evidence was missing: {}",
                failed_axes.join(", ")
            ));
        }
    }

    let target_stage = match v_status {
        VerificationStatus::Verified => "completed",
        VerificationStatus::PartiallyVerified | VerificationStatus::RequiresManualConfirmation => {
            "requires_attention"
        }
        VerificationStatus::VerificationFailed => "failed",
        VerificationStatus::NotVerified => &task.upload_stage,
    };
    if target_stage != task.upload_stage {
        let from = UploadStage::from_str(&task.upload_stage).map_err(ServiceError::Validation)?;
        let to = UploadStage::from_str(target_stage).map_err(ServiceError::Validation)?;
        validate_stage_transition(from, to).map_err(ServiceError::Conflict)?;
    }

    let now = Utc::now().to_rfc3339();

    let rec = UploadVerificationRecord {
        id: Uuid::new_v4().to_string(),
        task_id: task.id.clone(),
        session_id: input.session_id.clone().or(task.last_session_id.clone()),
        overall_status: v_status.as_str().to_string(),
        file_upload_verified: input.file_upload_verified,
        video_record_verified: input.video_record_verified,
        metadata_verified: input.metadata_verified,
        thumbnail_verified: input.thumbnail_verified,
        visibility_verified: input.visibility_verified,
        schedule_verified: input.schedule_verified,
        observed_video_id: input.observed_video_id.clone(),
        observed_video_url: input.observed_video_url.clone(),
        observed_title: input.observed_title.clone(),
        observed_visibility: input.observed_visibility.clone(),
        observed_schedule_text: input.observed_schedule_text.clone(),
        limitations_json: serde_json::to_string(&limitations).unwrap_or_else(|_| "[]".to_string()),
        details_json: if input.details_json.trim().is_empty() {
            "{}".to_string()
        } else {
            input.details_json
        },
        verified_at: now.clone(),
    };
    repo::insert_verification(ctx.db.pool(), &rec).await?;

    sqlx::query(
        "UPDATE upload_tasks
         SET verification_status = ?,
             recovery_status = CASE WHEN ? = 'verified' AND recovery_status != 'none' THEN 'recovered' ELSE recovery_status END,
             subtitle_verified = CASE WHEN ? = 1 THEN 1 ELSE subtitle_verified END,
             youtube_video_id = COALESCE(?, youtube_video_id),
             youtube_video_url = COALESCE(?, youtube_video_url),
             verified_at = ?,
             updated_at = ?
         WHERE id = ?",
    )
    .bind(v_status.as_str())
    .bind(v_status.as_str())
    .bind(if input.subtitle_verified { 1 } else { 0 })
    .bind(&rec.observed_video_id)
    .bind(&rec.observed_video_url)
    .bind(&now)
    .bind(&now)
    .bind(&task.id)
    .execute(ctx.db.pool())
    .await?;

    // Ensure direct-publish tasks (public/unlisted/private created outside Quick Upload)
    // are also recorded in Publishing Calendar once verified.
    if v_status == VerificationStatus::Verified
        && task.scheduled_publication_id.is_none()
        && task.visibility != "scheduled"
    {
        if let Ok(pub_view) = crate::scheduler::service::create_immediate_publication(
            ctx,
            &task.video_id,
            &task.channel_id,
            Some(&task.title),
            &task.visibility,
            Some(&task.scheduled_timezone),
            "Direct publish via Upload Task",
            true,
            "handed_off",
        )
        .await
        {
            let _ = sqlx::query(
                "UPDATE upload_tasks SET scheduled_publication_id = ?, updated_at = ? WHERE id = ?",
            )
            .bind(&pub_view.id)
            .bind(&now)
            .bind(&task.id)
            .execute(ctx.db.pool())
            .await;
        }
    }

    let updated = if target_stage != task.upload_stage {
        update_upload_stage(
            ctx,
            UpdateUploadStageInput {
                task_id: task.id.clone(),
                stage: target_stage.to_string(),
                progress_percent: if v_status == VerificationStatus::Verified {
                    Some(100)
                } else {
                    None
                },
                progress_indeterminate: Some(false),
                session_id: rec.session_id.clone(),
                youtube_video_id: rec.observed_video_id.clone(),
                youtube_video_url: rec.observed_video_url.clone(),
                error_code: if v_status == VerificationStatus::VerificationFailed {
                    Some("VERIFICATION_FAILED".to_string())
                } else {
                    None
                },
                error_message: if v_status != VerificationStatus::Verified {
                    Some(format!(
                        "Upload verification ended with status '{}'",
                        v_status.as_str()
                    ))
                } else {
                    None
                },
                message: Some(format!(
                    "Verification recorded: {} (Video ID: {})",
                    v_status.as_str(),
                    rec.observed_video_id.as_deref().unwrap_or("unavailable")
                )),
                event_name: Some("UPLOAD_VERIFIED".to_string()),
            },
        )
        .await?
    } else {
        repo::get_task_v4_view(ctx.db.pool(), &task.id)
            .await?
            .ok_or_else(|| ServiceError::NotFound(format!("Upload task not found: {}", task.id)))?
    };

    if v_status == VerificationStatus::Verified {
        ctx.events.emit(
            "UPLOAD_COMPLETED",
            json!({
                "task_id": task.id,
                "channel_id": task.channel_id,
                "youtube_video_id": rec.observed_video_id,
                "youtube_video_url": rec.observed_video_url,
                "message": format!("Upload completed and verified (Video ID: {})", rec.observed_video_id.as_deref().unwrap_or("N/A"))
            }),
        );
    }

    Ok((updated, rec))
}

pub async fn record_upload_artifact(
    ctx: &AppContext,
    input: RecordArtifactInput,
) -> Result<UploadArtifactRecord, ServiceError> {
    if !matches!(
        input.artifact_type.as_str(),
        "screenshot" | "page_snapshot" | "selector_diagnostic"
    ) {
        return Err(ServiceError::Validation(format!(
            "Invalid artifact_type: '{}'",
            input.artifact_type
        )));
    }
    let rec = UploadArtifactRecord {
        id: Uuid::new_v4().to_string(),
        task_id: input.task_id,
        session_id: input.session_id,
        artifact_type: input.artifact_type,
        file_path: input.file_path,
        stage: input.stage,
        note: input.note,
        created_at: Utc::now().to_rfc3339(),
    };
    repo::insert_artifact(ctx.db.pool(), &rec).await?;
    Ok(rec)
}

/// Evaluates all prior sessions & attempts for an interrupted/failed task to prevent duplicate uploads.
pub async fn inspect_interrupted_upload(
    ctx: &AppContext,
    task_id: &str,
) -> Result<RecoveryAssessment, ServiceError> {
    let task = repo::get_task_v4_view(ctx.db.pool(), task_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Upload task not found: {task_id}")))?;
    let attempts = repo::list_attempts(ctx.db.pool(), task_id).await?;

    let known_vid = task.youtube_video_id.clone().or_else(|| {
        attempts
            .iter()
            .find_map(|a| a.youtube_video_id.clone())
    });

    let log_states: Vec<(Option<String>, Option<String>)> = sqlx::query_as(
        "SELECT from_state, to_state FROM upload_logs WHERE task_id = ?",
    )
    .bind(task_id)
    .fetch_all(ctx.db.pool())
    .await?;

    let any_past_file_pick = attempts.iter().any(|a| {
        UploadStage::from_str(&a.ended_stage)
            .map(|s| s.may_have_remote_upload())
            .unwrap_or(false)
    }) || log_states.iter().any(|(fs, ts)| {
        [fs.as_deref(), ts.as_deref()]
            .into_iter()
            .flatten()
            .any(|st| {
                UploadStage::from_str(st)
                    .map(|s| s.may_have_remote_upload())
                    .unwrap_or(false)
            })
    });

    let (recommendation, explanation) = if let Some(ref vid) = known_vid {
        (
            "resume_existing_video_id",
            format!(
                "YouTube Video ID '{vid}' was already recorded. Do NOT re-upload the video file; resume metadata/visibility/verification directly on this Studio video."
            ),
        )
    } else if any_past_file_pick {
        (
            "inspect_remote_studio_required",
            "Previous attempt reached file upload/processing without confirming a YouTube Video ID. Inspect YouTube Studio Content for an existing draft before retrying to prevent duplicate uploads.".to_string(),
        )
    } else {
        (
            "safe_fresh_retry",
            "Previous attempt stopped before video file selection. Safe to retry from beginning."
                .to_string(),
        )
    };

    ctx.events.emit(
        "UPLOAD_RECOVERY_STARTED",
        json!({ "task_id": task_id, "recommendation": recommendation }),
    );

    Ok(RecoveryAssessment {
        task_id: task.id,
        current_stage: task.upload_stage,
        known_youtube_video_id: known_vid,
        known_youtube_video_url: task.youtube_video_url,
        attempt_count: attempts.len(),
        recommendation: recommendation.to_string(),
        explanation,
        attempts,
    })
}

/// Safely queues a retry ONLY when recovery assessment confirms no duplicate risk (or user explicitly resolved remote check).
pub async fn retry_upload_task(
    ctx: &AppContext,
    task_id: &str,
    remote_check_confirmed: bool,
    resolved_video_id: Option<String>,
    resolved_video_url: Option<String>,
) -> Result<UploadTaskV4View, ServiceError> {
    let task = repo::get_task_v4_view(ctx.db.pool(), task_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Upload task not found: {task_id}")))?;
    if task.upload_stage == "completed" {
        return Err(ServiceError::Conflict(
            "Cannot retry an already completed upload task. Create a new upload task to re-upload.".to_string(),
        ));
    }

    let assessment = inspect_interrupted_upload(ctx, task_id).await?;
    if assessment.recommendation == "inspect_remote_studio_required" && !remote_check_confirmed {
        return Err(ServiceError::Conflict(
            "Duplicate-upload safety guard: previous attempt reached upload stage without a confirmed YouTube Video ID. Inspect YouTube Studio first or pass remote_check_confirmed=true after verifying no duplicate draft exists.".to_string(),
        ));
    }

    let now = Utc::now().to_rfc3339();
    sqlx::query(
        "UPDATE upload_tasks
         SET state = 'pending',
             upload_stage = 'queued',
             verification_status = 'not_verified',
             verified_at = NULL,
             completed_at = NULL,
             progress_percent = 0,
             retry_count = retry_count + 1,
             youtube_video_id = COALESCE(?, youtube_video_id),
             youtube_video_url = COALESCE(?, youtube_video_url),
             lock_owner = NULL,
             locked_at = NULL,
             error_code = NULL,
             error_message = NULL,
             updated_at = ?
         WHERE id = ?",
    )
    .bind(&resolved_video_id)
    .bind(&resolved_video_url)
    .bind(&now)
    .bind(task_id)
    .execute(ctx.db.pool())
    .await?;

    ctx.events.emit(
        "UPLOAD_RECOVERY_COMPLETED",
        json!({
            "task_id": task_id,
            "new_stage": "queued",
            "resolved_video_id": resolved_video_id
        }),
    );

    repo::get_task_v4_view(ctx.db.pool(), task_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Upload task not found: {task_id}")))
}

/// Resolves an attention-required upload task (`retry_queued`, `attach_existing_video`, `cancel`).
pub async fn resolve_upload_attention_item(
    ctx: &AppContext,
    task_id: &str,
    action: &str,
    youtube_video_id: Option<String>,
    youtube_video_url: Option<String>,
    note: Option<String>,
) -> Result<UploadTaskV4View, ServiceError> {
    match action {
        "retry_queued" => {
            retry_upload_task(ctx, task_id, true, youtube_video_id, youtube_video_url).await
        }
        "cancel" => {
            update_upload_stage(
                ctx,
                UpdateUploadStageInput {
                    task_id: task_id.to_string(),
                    stage: "cancelled".to_string(),
                    progress_percent: None,
                    progress_indeterminate: Some(false),
                    session_id: None,
                    youtube_video_id: None,
                    youtube_video_url: None,
                    error_code: None,
                    error_message: note,
                    message: Some("Cancelled by user while resolving attention item".to_string()),
                    event_name: None,
                },
            )
            .await
        }
        "mark_verified_manual" => {
            let (updated, _) = record_upload_verification(
                ctx,
                RecordVerificationInput {
                    task_id: task_id.to_string(),
                    session_id: None,
                    overall_status: "verified".to_string(),
                    file_upload_verified: true,
                    video_record_verified: youtube_video_id.is_some(),
                    metadata_verified: true,
                    thumbnail_verified: true,
                    visibility_verified: true,
                    schedule_verified: true,
                    observed_video_id: youtube_video_id,
                    observed_video_url: youtube_video_url,
                    observed_title: None,
                    observed_visibility: None,
                    observed_schedule_text: None,
                    limitations: vec!["Manually confirmed by user".to_string()],
                    details_json: json!({ "manual_note": note }).to_string(),
                    ..Default::default()
                },
            )
            .await?;
            Ok(updated)
        }
        other => Err(ServiceError::Validation(format!(
            "Unsupported attention resolution action: '{other}'"
        ))),
    }
}

/// Phase 3 -> Phase 4 Bridge (Module O):
/// Converts due `execution_pending` scheduled publications into idempotent Phase 4 upload tasks.
pub async fn dispatch_due_scheduled_publications(
    ctx: &AppContext,
    limit: i64,
) -> Result<serde_json::Value, ServiceError> {
    let (due_pubs, _) = sched_repo::list_publication_views(
        ctx.db.pool(),
        None,
        Some("execution_pending"),
        None,
        None,
        None,
        None,
        limit.clamp(1, 100),
        0,
    )
    .await?;

    let mut dispatched: Vec<UploadTaskV4View> = Vec::new();
    let mut blocked: Vec<serde_json::Value> = Vec::new();
    let now = Utc::now().to_rfc3339();

    for pub_view in due_pubs {
        // Idempotency check: if upload task already exists for this scheduled_publication_id, do not duplicate
        if let Some(existing) =
            repo::find_task_by_scheduled_publication(ctx.db.pool(), &pub_view.id).await?
        {
            dispatched.push(existing);
            continue;
        }

        let vis = if pub_view.publishing_mode == "scheduled" {
            "scheduled".to_string()
        } else {
            pub_view.visibility.clone()
        };

        match create_upload_task_v4(
            ctx,
            CreateUploadTaskV4Input {
                video_id: pub_view.video_id.clone(),
                channel_id: pub_view.channel_id.clone(),
                scheduled_publication_id: Some(pub_view.id.clone()),
                description_version_id: pub_view.description_version_id.clone(),
                thumbnail_asset_id: None,
                title: Some(pub_view.title.clone()),
                description: None,
                visibility: Some(vis),
                scheduled_publish_utc: Some(pub_view.scheduled_at_utc.clone()),
                scheduled_timezone: Some(pub_view.timezone.clone()),
                audience_setting: None,
                tags: None,
                playlist_name: None,
                confirmation_mode: None,
                is_simulated: false,
                allow_reupload: true,
                max_retries: 3,
                ..Default::default()
            },
        )
        .await
        {
            Ok(task) => {
                let _ = sqlx::query(
                    "UPDATE scheduled_publications SET status = 'executing', updated_at = ? WHERE id = ?",
                )
                .bind(&now)
                .bind(&pub_view.id)
                .execute(ctx.db.pool())
                .await;
                dispatched.push(task);
            }
            Err(err) => {
                let _ = sqlx::query(
                    "UPDATE scheduled_publications SET status = 'requires_attention', updated_at = ? WHERE id = ?",
                )
                .bind(&now)
                .bind(&pub_view.id)
                .execute(ctx.db.pool())
                .await;
                blocked.push(json!({
                    "publication_id": pub_view.id,
                    "error": err.to_string()
                }));
            }
        }
    }

    Ok(json!({
        "dispatched": dispatched,
        "blocked": blocked
    }))
}

pub async fn get_upload_report_summary(
    ctx: &AppContext,
) -> Result<UploadReportSummary, ServiceError> {
    let pool = ctx.db.pool();
    let (all_tasks, total) =
        repo::list_tasks_v4(pool, None, None, None, None, None, None, None, true, 500, 0).await?;

    let real_uploads = all_tasks.iter().filter(|t| !t.is_simulated).count() as i64;
    let simulated_uploads = all_tasks.iter().filter(|t| t.is_simulated).count() as i64;
    let completed_verified = all_tasks
        .iter()
        .filter(|t| t.upload_stage == "completed" && (t.verification_status == "verified" || t.is_simulated))
        .count() as i64;
    let scheduled_verified = all_tasks
        .iter()
        .filter(|t| t.upload_stage == "completed" && t.visibility == "scheduled")
        .count() as i64;
    let failed_uploads = all_tasks
        .iter()
        .filter(|t| t.upload_stage == "failed")
        .count() as i64;
    let requires_attention = all_tasks
        .iter()
        .filter(|t| t.upload_stage == "requires_attention")
        .count() as i64;
    let cancelled_uploads = all_tasks
        .iter()
        .filter(|t| t.upload_stage == "cancelled")
        .count() as i64;
    let total_retries: i64 = all_tasks.iter().map(|t| t.retry_count).sum();

    let by_channel = repo::channel_upload_report_rows(pool).await?;
    let by_day = repo::daily_upload_report_rows(pool).await?;

    Ok(UploadReportSummary {
        generated_at: Utc::now().to_rfc3339(),
        total_uploads: total,
        real_uploads,
        simulated_uploads,
        completed_verified,
        scheduled_verified,
        failed_uploads,
        requires_attention,
        cancelled_uploads,
        total_retries,
        by_channel,
        by_day,
        recent_uploads: all_tasks.into_iter().take(100).collect(),
    })
}

/// Bulk set, update, or clear local Auto-Upload Start Time on one or more tasks atomically.
pub async fn update_tasks_auto_upload_schedule(
    ctx: &AppContext,
    input: UpdateTasksAutoUploadInput,
) -> Result<Vec<UploadTaskV4View>, ServiceError> {
    if input.task_ids.is_empty() {
        return Err(ServiceError::Validation("task_ids cannot be empty".to_string()));
    }

    let base_dt = if input.enabled {
        let raw = input
            .auto_upload_at_utc
            .as_deref()
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .ok_or_else(|| {
                ServiceError::Validation(
                    "auto_upload_at_utc is required when enabled is true".to_string(),
                )
            })?;
        let parsed = DateTime::parse_from_rfc3339(raw).map_err(|e| {
            ServiceError::Validation(format!("Invalid auto_upload_at_utc RFC3339 timestamp: {e}"))
        })?;
        Some(parsed.with_timezone(&Utc))
    } else {
        None
    };

    let now = Utc::now().to_rfc3339();
    let stagger = input.stagger_minutes.max(0);
    let mut tx = ctx.db.pool().begin_with("BEGIN IMMEDIATE").await?;
    let mut updated_ids: Vec<String> = Vec::new();

    for (idx, raw_id) in input.task_ids.iter().enumerate() {
        let tid = raw_id.trim();
        if tid.is_empty() {
            continue;
        }
        let row: Option<(String, String)> = sqlx::query_as(
            "SELECT upload_stage, scheduled_timezone FROM upload_tasks WHERE id = ?",
        )
        .bind(tid)
        .fetch_optional(&mut *tx)
        .await?;
        let Some((cur_stage, task_tz)) = row else {
            return Err(ServiceError::NotFound(format!("Upload task not found: {tid}")));
        };
        let stage_enum = UploadStage::from_str(&cur_stage).map_err(ServiceError::Validation)?;
        if stage_enum.is_active() || stage_enum == UploadStage::Completed {
            return Err(ServiceError::Conflict(format!(
                "Cannot modify Auto-Upload Start Time for task '{tid}' in stage '{cur_stage}'."
            )));
        }

        if input.enabled {
            let eff_dt = base_dt.unwrap() + Duration::minutes(stagger * idx as i64);
            let eff_utc = eff_dt.to_rfc3339();
            let tz_val = input
                .auto_upload_timezone
                .as_deref()
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .unwrap_or(&task_tz)
                .to_string();
            let should_reset = input.reset_failed_to_queued
                && matches!(
                    stage_enum,
                    UploadStage::Failed | UploadStage::RequiresAttention | UploadStage::Cancelled
                );
            sqlx::query(
                "UPDATE upload_tasks
                 SET auto_upload_enabled = 1,
                     auto_upload_at_utc = ?,
                     auto_upload_timezone = ?,
                     auto_upload_triggered_at_utc = NULL,
                     auto_upload_misfired_at_utc = NULL,
                     confirmation_mode = CASE WHEN ? = 1 THEN 'automated_after_explicit_opt_in' ELSE confirmation_mode END,
                     upload_stage = CASE WHEN ? = 1 THEN 'queued' ELSE upload_stage END,
                     state = CASE WHEN ? = 1 THEN 'pending' ELSE state END,
                     error_code = CASE WHEN ? = 1 THEN NULL ELSE error_code END,
                     error_message = CASE WHEN ? = 1 THEN NULL ELSE error_message END,
                     updated_at = ?
                 WHERE id = ?",
            )
            .bind(&eff_utc)
            .bind(&tz_val)
            .bind(if input.switch_to_automatic_confirmation { 1 } else { 0 })
            .bind(if should_reset { 1 } else { 0 })
            .bind(if should_reset { 1 } else { 0 })
            .bind(if should_reset { 1 } else { 0 })
            .bind(if should_reset { 1 } else { 0 })
            .bind(&now)
            .bind(tid)
            .execute(&mut *tx)
            .await?;
        } else {
            sqlx::query(
                "UPDATE upload_tasks
                 SET auto_upload_enabled = 0,
                     auto_upload_at_utc = NULL,
                     auto_upload_triggered_at_utc = NULL,
                     auto_upload_misfired_at_utc = NULL,
                     error_code = CASE WHEN error_code = 'AUTO_UPLOAD_MISFIRED' THEN NULL ELSE error_code END,
                     error_message = CASE WHEN error_code = 'AUTO_UPLOAD_MISFIRED' THEN NULL ELSE error_message END,
                     updated_at = ?
                 WHERE id = ?",
            )
            .bind(&now)
            .bind(tid)
            .execute(&mut *tx)
            .await?;
        }
        updated_ids.push(tid.to_string());
    }
    tx.commit().await?;

    let mut views: Vec<UploadTaskV4View> = Vec::with_capacity(updated_ids.len());
    for tid in &updated_ids {
        if let Some(v) = repo::get_task_v4_view(ctx.db.pool(), tid).await? {
            ctx.events.emit(
                "TASK_UPDATED",
                json!({
                    "task_id": v.id,
                    "channel_id": v.channel_id,
                    "auto_upload_enabled": v.auto_upload_enabled,
                    "auto_upload_at_utc": v.auto_upload_at_utc,
                }),
            );
            views.push(v);
        }
    }
    Ok(views)
}

/// Atomically claims due Auto-Upload tasks and marks overdue tasks past `grace_minutes` as misfired.
/// `grace_minutes`: >0 = grace window, 0 = skip any task overdue >= 1m, <0 = always auto-run missed tasks.
pub async fn claim_due_auto_upload_tasks(
    ctx: &AppContext,
    grace_minutes: i64,
) -> Result<serde_json::Value, ServiceError> {
    let now = Utc::now();
    let now_rfc = now.to_rfc3339();
    let mut tx = ctx.db.pool().begin_with("BEGIN IMMEDIATE").await?;

    let due_rows: Vec<(String, String)> = sqlx::query_as(
        "SELECT id, auto_upload_at_utc
         FROM upload_tasks
         WHERE auto_upload_enabled = 1
           AND upload_stage = 'queued'
           AND auto_upload_triggered_at_utc IS NULL
           AND auto_upload_misfired_at_utc IS NULL
           AND auto_upload_at_utc IS NOT NULL
         ORDER BY auto_upload_at_utc ASC, created_at ASC",
    )
    .fetch_all(&mut *tx)
    .await?;

    let mut claimed_ids: Vec<String> = Vec::new();
    let mut misfired_ids: Vec<String> = Vec::new();

    for (tid, at_raw) in due_rows {
        let Ok(parsed) = DateTime::parse_from_rfc3339(&at_raw) else {
            continue;
        };
        let sched_dt = parsed.with_timezone(&Utc);
        if sched_dt > now {
            continue;
        }
        let overdue_mins = (now - sched_dt).num_minutes();
        let is_misfired = (grace_minutes == 0 && overdue_mins >= 1)
            || (grace_minutes > 0 && overdue_mins > grace_minutes);
        if is_misfired {
            sqlx::query(
                "UPDATE upload_tasks
                 SET auto_upload_misfired_at_utc = ?,
                     auto_upload_enabled = 0,
                     error_code = 'AUTO_UPLOAD_MISFIRED',
                     error_message = 'Missed scheduled Auto-Upload Start Time while offline or app closed.',
                     updated_at = ?
                 WHERE id = ?",
            )
            .bind(&now_rfc)
            .bind(&now_rfc)
            .bind(&tid)
            .execute(&mut *tx)
            .await?;
            misfired_ids.push(tid);
        } else {
            sqlx::query(
                "UPDATE upload_tasks
                 SET auto_upload_triggered_at_utc = ?,
                     updated_at = ?
                 WHERE id = ? AND auto_upload_triggered_at_utc IS NULL",
            )
            .bind(&now_rfc)
            .bind(&now_rfc)
            .bind(&tid)
            .execute(&mut *tx)
            .await?;
            claimed_ids.push(tid);
        }
    }

    let (pending_count, next_at): (i64, Option<String>) = sqlx::query_as(
        "SELECT COUNT(*), MIN(auto_upload_at_utc)
         FROM upload_tasks
         WHERE auto_upload_enabled = 1
           AND upload_stage = 'queued'
           AND auto_upload_triggered_at_utc IS NULL
           AND auto_upload_misfired_at_utc IS NULL
           AND auto_upload_at_utc IS NOT NULL",
    )
    .fetch_one(&mut *tx)
    .await?;

    tx.commit().await?;

    let mut claimed_tasks: Vec<UploadTaskV4View> = Vec::with_capacity(claimed_ids.len());
    for tid in &claimed_ids {
        if let Some(v) = repo::get_task_v4_view(ctx.db.pool(), tid).await? {
            ctx.events.emit(
                "TASK_UPDATED",
                json!({ "task_id": v.id, "channel_id": v.channel_id, "auto_upload_claimed": true }),
            );
            claimed_tasks.push(v);
        }
    }
    let mut misfired_tasks: Vec<UploadTaskV4View> = Vec::with_capacity(misfired_ids.len());
    for tid in &misfired_ids {
        if let Some(v) = repo::get_task_v4_view(ctx.db.pool(), tid).await? {
            ctx.events.emit(
                "AUTO_UPLOAD_MISFIRED",
                json!({
                    "task_id": v.id,
                    "channel_id": v.channel_id,
                    "title": v.title,
                    "auto_upload_at_utc": v.auto_upload_at_utc,
                }),
            );
            ctx.events.emit(
                "TASK_UPDATED",
                json!({ "task_id": v.id, "channel_id": v.channel_id, "auto_upload_misfired": true }),
            );
            misfired_tasks.push(v);
        }
    }

    Ok(json!({
        "claimed_tasks": claimed_tasks,
        "misfired_tasks": misfired_tasks,
        "pending_count": pending_count,
        "next_auto_upload_at_utc": next_at,
    }))
}

/// Returns lightweight pending/next/misfired summary for WakeLock and system tray tooltip.
pub async fn get_auto_upload_summary(ctx: &AppContext) -> Result<serde_json::Value, ServiceError> {
    let (pending_count, next_at): (i64, Option<String>) = sqlx::query_as(
        "SELECT COUNT(*), MIN(auto_upload_at_utc)
         FROM upload_tasks
         WHERE auto_upload_enabled = 1
           AND upload_stage = 'queued'
           AND auto_upload_triggered_at_utc IS NULL
           AND auto_upload_misfired_at_utc IS NULL
           AND auto_upload_at_utc IS NOT NULL",
    )
    .fetch_one(ctx.db.pool())
    .await?;

    let (misfired_count,): (i64,) = sqlx::query_as(
        "SELECT COUNT(*)
         FROM upload_tasks
         WHERE auto_upload_misfired_at_utc IS NOT NULL
           AND upload_stage = 'queued'",
    )
    .fetch_one(ctx.db.pool())
    .await?;

    Ok(json!({
        "pending_count": pending_count,
        "next_auto_upload_at_utc": next_at,
        "misfired_count": misfired_count,
    }))
}

/// Releases previously claimed Auto-Upload tasks still in `queued` so scheduler can retry later (e.g., after brief offline period).
pub async fn release_claimed_auto_upload_tasks(
    ctx: &AppContext,
    task_ids: Vec<String>,
) -> Result<u64, ServiceError> {
    if task_ids.is_empty() {
        return Ok(0);
    }
    let now = Utc::now().to_rfc3339();
    let mut tx = ctx.db.pool().begin_with("BEGIN IMMEDIATE").await?;
    let mut released = 0u64;
    for raw_id in task_ids {
        let tid = raw_id.trim();
        if tid.is_empty() {
            continue;
        }
        let res = sqlx::query(
            "UPDATE upload_tasks
             SET auto_upload_triggered_at_utc = NULL,
                 updated_at = ?
             WHERE id = ?
               AND upload_stage = 'queued'
               AND auto_upload_enabled = 1",
        )
        .bind(&now)
        .bind(tid)
        .execute(&mut *tx)
        .await?;
        released += res.rows_affected();
    }
    tx.commit().await?;
    Ok(released)
}

const MAX_YOUTUBE_TITLE_CHARS: usize = 100;
const MAX_YOUTUBE_DESCRIPTION_CHARS: usize = 5000;
const MAX_YOUTUBE_TAGS_CHARS: usize = 500;

fn is_stage_editable(stage: UploadStage) -> bool {
    matches!(
        stage,
        UploadStage::Queued
            | UploadStage::Failed
            | UploadStage::RequiresAttention
            | UploadStage::Cancelled
    )
}

fn normalize_tags_checked(raw: &[String]) -> Result<Vec<String>, ServiceError> {
    let mut out: Vec<String> = Vec::new();
    let mut seen: std::collections::HashSet<String> = std::collections::HashSet::new();
    for item in raw {
        let trimmed = item.trim();
        if trimmed.is_empty() {
            continue;
        }
        if seen.insert(trimmed.to_lowercase()) {
            out.push(trimmed.to_string());
        }
    }
    let joined_len = out.join(",").chars().count();
    if joined_len > MAX_YOUTUBE_TAGS_CHARS {
        return Err(ServiceError::Validation(format!(
            "Tags exceed YouTube's {MAX_YOUTUBE_TAGS_CHARS}-character limit ({joined_len} chars)."
        )));
    }
    Ok(out)
}

fn normalize_playlist_names(raw: &[String]) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    let mut seen: std::collections::HashSet<String> = std::collections::HashSet::new();
    for item in raw {
        let trimmed = item.trim();
        if trimmed.is_empty() {
            continue;
        }
        if seen.insert(trimmed.to_lowercase()) {
            out.push(trimmed.to_string());
        }
    }
    out
}

fn parse_existing_string_list(raw_json: &str) -> Vec<String> {
    serde_json::from_str::<Vec<String>>(raw_json).unwrap_or_default()
}

/// Validates and edits a single queued/failed/attention/cancelled upload task before batch upload,
/// transactionally updating `upload_tasks`, linked `scheduled_publications`, and `upload_logs`.
pub async fn update_upload_task_v4(
    ctx: &AppContext,
    input: UpdateUploadTaskV4Input,
) -> Result<UploadTaskV4View, ServiceError> {
    let tid = input.task_id.trim();
    if tid.is_empty() {
        return Err(ServiceError::Validation("task_id cannot be empty".to_string()));
    }

    let task = repo::get_task_v4_view(ctx.db.pool(), tid)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Upload task not found: {tid}")))?;

    let stage_enum = UploadStage::from_str(&task.upload_stage).map_err(ServiceError::Validation)?;
    if !is_stage_editable(stage_enum) || task.lock_owner.is_some() {
        return Err(ServiceError::Conflict(format!(
            "Cannot edit upload task '{}' in stage '{}'. Only queued, failed, attention, or cancelled tasks can be edited.",
            task.id, task.upload_stage
        )));
    }

    let mut changed_fields: Vec<&'static str> = Vec::new();

    // 1. Target Channel
    let mut eff_channel_id = task.channel_id.clone();
    let mut eff_browser_profile_id = task.browser_profile_id.clone();
    let mut eff_desc_version_id = task.description_version_id.clone();
    let mut channel_changed = false;
    if let Some(ref raw_ch) = input.channel_id {
        let new_ch_id = raw_ch.trim();
        if !new_ch_id.is_empty() && new_ch_id != task.channel_id {
            if task
                .youtube_video_id
                .as_deref()
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .is_some()
            {
                return Err(ServiceError::Conflict(
                    "Cannot change target channel after a YouTube Studio draft has already been created for this task.".to_string(),
                ));
            }
            let new_ch = channel_repo::get_by_id(ctx.db.pool(), new_ch_id)
                .await?
                .ok_or_else(|| ServiceError::NotFound(format!("Channel not found: {new_ch_id}")))?;
            if !new_ch.is_enabled {
                return Err(ServiceError::Validation(format!(
                    "Target channel '{}' is disabled.",
                    new_ch.name
                )));
            }
            if !task.allow_reupload {
                if let Some(dup) = task_repo::find_active_duplicate(
                    ctx.db.pool(),
                    &task.video_id,
                    new_ch_id,
                    task.is_simulated,
                )
                .await?
                {
                    if dup.id != task.id {
                        return Err(ServiceError::Conflict(format!(
                            "An active upload task already exists for '{}' on channel '{}' (task {}).",
                            task.video_filename, new_ch.name, dup.id
                        )));
                    }
                }
                task_repo::release_inactive_reupload_nonces(
                    ctx.db.pool(),
                    &task.video_id,
                    new_ch_id,
                    !task.is_simulated,
                )
                .await?;
            }
            eff_channel_id = new_ch.id;
            eff_browser_profile_id = new_ch.profile_id;
            eff_desc_version_id = None;
            channel_changed = true;
            changed_fields.push("channel");
        }
    }

    let target_settings = get_channel_upload_settings(ctx, &eff_channel_id).await?;

    // 2. Title & Description
    let eff_title = if let Some(ref raw_title) = input.title {
        let cleaned = raw_title.trim().to_string();
        if cleaned.is_empty() {
            return Err(ServiceError::Validation("Video title cannot be empty.".to_string()));
        }
        let len = cleaned.chars().count();
        if len > MAX_YOUTUBE_TITLE_CHARS {
            return Err(ServiceError::Validation(format!(
                "Title exceeds YouTube's {MAX_YOUTUBE_TITLE_CHARS}-character limit ({len} chars)."
            )));
        }
        if cleaned != task.title {
            changed_fields.push("title");
        }
        cleaned
    } else {
        task.title.clone()
    };

    let eff_description = if let Some(ref raw_desc) = input.description {
        let len = raw_desc.chars().count();
        if len > MAX_YOUTUBE_DESCRIPTION_CHARS {
            return Err(ServiceError::Validation(format!(
                "Description exceeds YouTube's {MAX_YOUTUBE_DESCRIPTION_CHARS}-character limit ({len} chars)."
            )));
        }
        if raw_desc != &task.description {
            changed_fields.push("description");
            eff_desc_version_id = None;
        }
        raw_desc.clone()
    } else {
        task.description.clone()
    };

    // 3. Visibility, Schedule, Timezone & Premiere
    let eff_visibility = if let Some(ref raw_vis) = input.visibility {
        let v = raw_vis.trim().to_ascii_lowercase();
        if !matches!(v.as_str(), "public" | "unlisted" | "private" | "scheduled") {
            return Err(ServiceError::Validation(format!("Invalid visibility '{v}'.")));
        }
        if v != task.visibility {
            changed_fields.push("visibility");
        }
        v
    } else {
        task.visibility.clone()
    };

    let eff_tz = if let Some(ref raw_tz) = input.scheduled_timezone {
        let t = raw_tz.trim().to_string();
        if t.is_empty() {
            "UTC".to_string()
        } else {
            parse_iana_timezone(&t).map_err(ServiceError::Validation)?;
            if t != task.scheduled_timezone {
                changed_fields.push("timezone");
            }
            t
        }
    } else if task.scheduled_timezone.trim().is_empty() {
        "UTC".to_string()
    } else {
        task.scheduled_timezone.clone()
    };

    let (eff_sched_utc, eff_sched_dt, eff_premiere) = if eff_visibility == "scheduled" {
        let candidate_raw = match input.scheduled_publish_utc.as_deref() {
            Some(s) if !s.trim().is_empty() => Some(s.trim().to_string()),
            Some(_) => None,
            None => task
                .scheduled_publish_utc
                .as_deref()
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .map(ToString::to_string),
        };
        let raw_utc = candidate_raw.ok_or_else(|| {
            ServiceError::Validation(
                "Visibility 'scheduled' requires a valid 'scheduled_publish_utc' timestamp.".to_string(),
            )
        })?;
        let parsed = DateTime::parse_from_rfc3339(&raw_utc).map_err(|e| {
            ServiceError::Validation(format!("Invalid scheduled_publish_utc RFC3339 timestamp: {e}"))
        })?;
        let utc_dt = parsed.with_timezone(&Utc);
        let normalized = utc_dt.to_rfc3339();
        if task.scheduled_publish_utc.as_deref() != Some(normalized.as_str()) {
            changed_fields.push("schedule");
        }
        if task.auto_upload_enabled {
            if let Some(ref auto_raw) = task.auto_upload_at_utc {
                if let Ok(auto_parsed) = DateTime::parse_from_rfc3339(auto_raw) {
                    let auto_dt = auto_parsed.with_timezone(&Utc);
                    if utc_dt < auto_dt + Duration::minutes(15) {
                        return Err(ServiceError::Validation(
                            "YouTube scheduled publish time must be at least 15 minutes after the task's Auto-Upload Start Time.".to_string(),
                        ));
                    }
                }
            }
        }
        let prem = input.set_as_premiere.unwrap_or(task.set_as_premiere);
        if prem != task.set_as_premiere {
            changed_fields.push("premiere");
        }
        (Some(normalized), Some(utc_dt), prem)
    } else {
        if task.scheduled_publish_utc.is_some() {
            changed_fields.push("schedule");
        }
        if task.set_as_premiere {
            changed_fields.push("premiere");
        }
        (None, None, false)
    };

    // 4. Audience, Altered Content & Confirmation Mode
    let eff_audience = if let Some(ref raw_aud) = input.audience_setting {
        let a = raw_aud.trim().to_ascii_lowercase();
        if !matches!(a.as_str(), "unset" | "not_made_for_kids" | "made_for_kids") {
            return Err(ServiceError::Validation(format!("Invalid audience_setting '{a}'.")));
        }
        if a != task.audience_setting {
            changed_fields.push("audience");
        }
        a
    } else {
        task.audience_setting.clone()
    };

    let eff_altered = if let Some(ref raw_alt) = input.altered_content {
        let alt = raw_alt.trim().to_ascii_lowercase();
        if !matches!(alt.as_str(), "unset" | "yes" | "no") {
            return Err(ServiceError::Validation(format!("Invalid altered_content '{alt}'.")));
        }
        if alt != task.altered_content {
            changed_fields.push("altered_content");
        }
        alt
    } else {
        task.altered_content.clone()
    };

    let eff_confirm = if let Some(ref raw_cm) = input.confirmation_mode {
        let cm = raw_cm.trim().to_string();
        if !matches!(
            cm.as_str(),
            "manual_confirmation" | "automated_after_explicit_opt_in"
        ) {
            return Err(ServiceError::Validation(format!(
                "Invalid confirmation_mode '{cm}'."
            )));
        }
        if cm != task.confirmation_mode {
            changed_fields.push("confirmation_mode");
        }
        cm
    } else {
        task.confirmation_mode.clone()
    };

    // 5. Tags & Playlists
    let eff_tags_json = if let Some(ref raw_tags) = input.tags {
        let norm = normalize_tags_checked(raw_tags)?;
        let serialized = serde_json::to_string(&norm).unwrap_or_else(|_| "[]".to_string());
        if serialized != task.tags_json {
            changed_fields.push("tags");
        }
        serialized
    } else {
        task.tags_json.clone()
    };

    let (eff_playlist_name, eff_playlist_names_json) = if let Some(ref raw_pls) = input.playlist_names {
        let norm = normalize_playlist_names(raw_pls);
        let first = norm.first().cloned().unwrap_or_default();
        let serialized = serde_json::to_string(&norm).unwrap_or_else(|_| "[]".to_string());
        if serialized != task.playlist_names_json || first != task.playlist_name {
            changed_fields.push("playlists");
        }
        (first, serialized)
    } else {
        (task.playlist_name.clone(), task.playlist_names_json.clone())
    };

    // 6. Thumbnail Asset
    let eff_thumb_id = if let Some(ref raw_tp) = input.thumbnail_file_path {
        let trimmed = raw_tp.trim();
        if trimmed.is_empty() {
            if target_settings.thumbnail_policy == "required" && !task.is_simulated {
                return Err(ServiceError::Validation(
                    "Target channel requires a custom thumbnail; cannot clear thumbnail.".to_string(),
                ));
            }
            if task.thumbnail_asset_id.is_some() {
                changed_fields.push("thumbnail");
            }
            None
        } else if task.thumbnail_file_path.as_deref().map(str::trim) == Some(trimmed)
            && task.thumbnail_asset_id.is_some()
            && Path::new(trimmed).is_file()
        {
            task.thumbnail_asset_id.clone()
        } else {
            let rec = assign_thumbnail(
                ctx,
                AssignThumbnailInput {
                    video_id: task.video_id.clone(),
                    file_path: trimmed.to_string(),
                    mime_type: None,
                    width: None,
                    height: None,
                    is_valid: None,
                    validation_message: None,
                    is_manual: true,
                },
            )
            .await?;
            if !rec.is_valid {
                return Err(ServiceError::Validation(format!(
                    "Invalid thumbnail image: {}",
                    rec.validation_message
                )));
            }
            changed_fields.push("thumbnail");
            Some(rec.id)
        }
    } else {
        task.thumbnail_asset_id.clone()
    };

    // 7. Subtitles (.srt)
    let eff_sub_path: Option<String> = match input.subtitle_file_path {
        Some(ref s) => {
            let t = s.trim();
            if t.is_empty() {
                None
            } else {
                Some(t.to_string())
            }
        }
        None => task.subtitle_file_path.clone(),
    };
    let eff_sub_lang = input
        .subtitle_language
        .as_deref()
        .map(|s| s.trim().to_string())
        .unwrap_or_else(|| task.subtitle_language.clone());
    let eff_sub_enabled = if eff_sub_path.is_none() {
        false
    } else {
        input.subtitle_enabled.unwrap_or(task.subtitle_enabled)
    };
    if eff_sub_enabled {
        if let Some(ref sp) = eff_sub_path {
            let p = Path::new(sp);
            if !p.is_file() {
                return Err(ServiceError::Validation(format!(
                    "Subtitle file not found on disk: {sp}"
                )));
            }
            let ext = p
                .extension()
                .and_then(|e| e.to_str())
                .unwrap_or("")
                .to_ascii_lowercase();
            if ext != "srt" {
                return Err(ServiceError::Validation(format!(
                    "Unsupported subtitle format '.{ext}'; please choose an .srt file."
                )));
            }
        }
    }
    if eff_sub_path != task.subtitle_file_path
        || eff_sub_lang != task.subtitle_language
        || eff_sub_enabled != task.subtitle_enabled
    {
        changed_fields.push("subtitles");
    }

    // 8. Optional Reset to Queued
    let should_reset = input.reset_to_queued
        && matches!(
            stage_enum,
            UploadStage::Failed | UploadStage::RequiresAttention | UploadStage::Cancelled
        );
    if should_reset {
        changed_fields.push("stage_reset");
    }

    let now = Utc::now().to_rfc3339();
    let mut tx = ctx.db.pool().begin_with("BEGIN IMMEDIATE").await?;

    // Re-check stage and lock inside transaction to prevent races with worker startup
    let cur_row: Option<(String, Option<String>)> =
        sqlx::query_as("SELECT upload_stage, lock_owner FROM upload_tasks WHERE id = ?")
            .bind(tid)
            .fetch_optional(&mut *tx)
            .await?;
    let Some((cur_stage_str, cur_lock)) = cur_row else {
        return Err(ServiceError::NotFound(format!("Upload task not found: {tid}")));
    };
    let cur_stage_enum = UploadStage::from_str(&cur_stage_str).map_err(ServiceError::Validation)?;
    if !is_stage_editable(cur_stage_enum) || cur_lock.is_some() {
        return Err(ServiceError::Conflict(format!(
            "Upload task '{tid}' is no longer editable (stage: '{cur_stage_str}')."
        )));
    }

    sqlx::query(
        "UPDATE upload_tasks
         SET channel_id = ?,
             browser_profile_id = ?,
             description_version_id = ?,
             thumbnail_asset_id = ?,
             title = ?,
             description = ?,
             visibility = ?,
             scheduled_publish_utc = ?,
             scheduled_at = ?,
             scheduled_timezone = ?,
             set_as_premiere = ?,
             audience_setting = ?,
             altered_content = ?,
             tags_json = ?,
             playlist_name = ?,
             playlist_names_json = ?,
             confirmation_mode = ?,
             subtitle_file_path = ?,
             subtitle_language = ?,
             subtitle_enabled = ?,
             upload_stage = CASE WHEN ? = 1 THEN 'queued' ELSE upload_stage END,
             state = CASE WHEN ? = 1 THEN 'pending' ELSE state END,
             progress_percent = CASE WHEN ? = 1 THEN 0 ELSE progress_percent END,
             progress_indeterminate = CASE WHEN ? = 1 THEN 0 ELSE progress_indeterminate END,
             error_code = CASE WHEN ? = 1 THEN NULL ELSE error_code END,
             error_message = CASE WHEN ? = 1 THEN NULL ELSE error_message END,
             updated_at = ?
         WHERE id = ?",
    )
    .bind(&eff_channel_id)
    .bind(&eff_browser_profile_id)
    .bind(&eff_desc_version_id)
    .bind(&eff_thumb_id)
    .bind(&eff_title)
    .bind(&eff_description)
    .bind(&eff_visibility)
    .bind(&eff_sched_utc)
    .bind(&eff_sched_utc)
    .bind(&eff_tz)
    .bind(if eff_premiere { 1 } else { 0 })
    .bind(&eff_audience)
    .bind(&eff_altered)
    .bind(&eff_tags_json)
    .bind(&eff_playlist_name)
    .bind(&eff_playlist_names_json)
    .bind(&eff_confirm)
    .bind(&eff_sub_path)
    .bind(&eff_sub_lang)
    .bind(if eff_sub_enabled { 1 } else { 0 })
    .bind(if should_reset { 1 } else { 0 })
    .bind(if should_reset { 1 } else { 0 })
    .bind(if should_reset { 1 } else { 0 })
    .bind(if should_reset { 1 } else { 0 })
    .bind(if should_reset { 1 } else { 0 })
    .bind(if should_reset { 1 } else { 0 })
    .bind(&now)
    .bind(tid)
    .execute(&mut *tx)
    .await?;

    // Sync linked Publishing Calendar entry if present
    let mut synced_pub_id: Option<String> = None;
    if let Some(ref pub_id) = task
        .scheduled_publication_id
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
    {
        if channel_changed {
            // Avoid UNIQUE(video_id, channel_id, allow_duplicate_nonce) collision when reassigning channel
            let dup_pub: Option<(String,)> = sqlx::query_as(
                "SELECT id FROM scheduled_publications
                 WHERE video_id = ? AND channel_id = ? AND id != ? AND status NOT IN ('cancelled')
                 LIMIT 1",
            )
            .bind(&task.video_id)
            .bind(&eff_channel_id)
            .bind(pub_id)
            .fetch_optional(&mut *tx)
            .await?;
            if dup_pub.is_some() {
                sqlx::query(
                    "UPDATE scheduled_publications SET allow_duplicate_nonce = ? WHERE id = ?",
                )
                .bind(Uuid::new_v4().to_string())
                .bind(pub_id)
                .execute(&mut *tx)
                .await?;
            }
        }

        if eff_visibility == "scheduled" {
            let dt_utc = eff_sched_dt.unwrap();
            let tz_parsed = parse_iana_timezone(&eff_tz).unwrap_or(chrono_tz::UTC);
            let intended_local = dt_utc
                .with_timezone(&tz_parsed)
                .format("%Y-%m-%dT%H:%M:%S")
                .to_string();
            let res = sqlx::query(
                "UPDATE scheduled_publications
                 SET channel_id = ?,
                     title = ?,
                     visibility = 'public',
                     publishing_mode = 'scheduled',
                     scheduled_at_utc = ?,
                     timezone = ?,
                     intended_local_datetime = ?,
                     is_manually_modified = 1,
                     status = CASE WHEN ? = 1 AND status IN ('execution_failed', 'requires_attention', 'cancelled') THEN 'ready' ELSE status END,
                     updated_at = ?
                 WHERE id = ?",
            )
            .bind(&eff_channel_id)
            .bind(&eff_title)
            .bind(eff_sched_utc.as_deref().unwrap_or(""))
            .bind(&eff_tz)
            .bind(&intended_local)
            .bind(if should_reset { 1 } else { 0 })
            .bind(&now)
            .bind(pub_id)
            .execute(&mut *tx)
            .await?;
            if res.rows_affected() > 0 {
                synced_pub_id = Some((*pub_id).to_string());
            }
        } else {
            let res = sqlx::query(
                "UPDATE scheduled_publications
                 SET channel_id = ?,
                     title = ?,
                     visibility = ?,
                     publishing_mode = 'immediate_handoff',
                     timezone = ?,
                     is_manually_modified = 1,
                     status = CASE WHEN ? = 1 AND status IN ('execution_failed', 'requires_attention', 'cancelled') THEN 'execution_pending' ELSE status END,
                     updated_at = ?
                 WHERE id = ?",
            )
            .bind(&eff_channel_id)
            .bind(&eff_title)
            .bind(&eff_visibility)
            .bind(&eff_tz)
            .bind(if should_reset { 1 } else { 0 })
            .bind(&now)
            .bind(pub_id)
            .execute(&mut *tx)
            .await?;
            if res.rows_affected() > 0 {
                synced_pub_id = Some((*pub_id).to_string());
            }
        }
    }

    tx.commit().await?;

    let fields_summary = if changed_fields.is_empty() {
        "no changes".to_string()
    } else {
        changed_fields.join(", ")
    };
    let _ = task_repo::insert_log(
        ctx.db.pool(),
        &UploadLogRecord {
            id: Uuid::new_v4().to_string(),
            task_id: task.id.clone(),
            session_id: None,
            level: "info".to_string(),
            message: format!("Upload task edited before upload ({fields_summary})"),
            from_state: Some(task.upload_stage.clone()),
            to_state: Some(if should_reset {
                "queued".to_string()
            } else {
                task.upload_stage.clone()
            }),
            created_at: now,
        },
    )
    .await;

    let updated = repo::get_task_v4_view(ctx.db.pool(), tid)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Upload task not found after update: {tid}")))?;

    ctx.events.emit(
        "TASK_UPDATED",
        json!({
            "task_id": updated.id,
            "channel_id": updated.channel_id,
            "upload_stage": updated.upload_stage,
            "edited_fields": changed_fields,
        }),
    );
    if let Some(ref pub_id) = synced_pub_id {
        ctx.events.emit(
            "SCHEDULE_UPDATED",
            json!({
                "publication_id": pub_id,
                "task_id": updated.id,
            }),
        );
    }

    Ok(updated)
}

/// Atomically updates selected fields across multiple editable upload tasks in the queue.
/// If any task is actively executing, completed, locked, or fails validation, no tasks are modified.
pub async fn bulk_update_upload_tasks_v4(
    ctx: &AppContext,
    input: BulkUpdateUploadTasksV4Input,
) -> Result<Vec<UploadTaskV4View>, ServiceError> {
    let clean_ids: Vec<String> = {
        let mut seen = std::collections::HashSet::new();
        input
            .task_ids
            .iter()
            .map(|s| s.trim().to_string())
            .filter(|s| !s.is_empty() && seen.insert(s.clone()))
            .collect()
    };
    if clean_ids.is_empty() {
        return Err(ServiceError::Validation("task_ids cannot be empty".to_string()));
    }

    let tags_mode = input.tags_mode.trim().to_ascii_lowercase();
    if !matches!(tags_mode.as_str(), "replace" | "append") {
        return Err(ServiceError::Validation(format!(
            "Invalid tags_mode '{tags_mode}' (use 'replace' or 'append')."
        )));
    }
    let playlists_mode = input.playlists_mode.trim().to_ascii_lowercase();
    if !matches!(playlists_mode.as_str(), "replace" | "append") {
        return Err(ServiceError::Validation(format!(
            "Invalid playlists_mode '{playlists_mode}' (use 'replace' or 'append')."
        )));
    }

    if let Some(ref desc) = input.description {
        let len = desc.chars().count();
        if len > MAX_YOUTUBE_DESCRIPTION_CHARS {
            return Err(ServiceError::Validation(format!(
                "Description exceeds YouTube's {MAX_YOUTUBE_DESCRIPTION_CHARS}-character limit ({len} chars)."
            )));
        }
    }
    if let Some(ref vis) = input.visibility {
        let v = vis.trim().to_ascii_lowercase();
        if !matches!(v.as_str(), "public" | "unlisted" | "private" | "scheduled") {
            return Err(ServiceError::Validation(format!("Invalid visibility '{v}'.")));
        }
    }
    if let Some(ref aud) = input.audience_setting {
        let a = aud.trim().to_ascii_lowercase();
        if !matches!(a.as_str(), "unset" | "not_made_for_kids" | "made_for_kids") {
            return Err(ServiceError::Validation(format!("Invalid audience_setting '{a}'.")));
        }
    }
    if let Some(ref alt) = input.altered_content {
        let a = alt.trim().to_ascii_lowercase();
        if !matches!(a.as_str(), "unset" | "yes" | "no") {
            return Err(ServiceError::Validation(format!("Invalid altered_content '{a}'.")));
        }
    }
    if let Some(ref cm) = input.confirmation_mode {
        if !matches!(
            cm.trim(),
            "manual_confirmation" | "automated_after_explicit_opt_in"
        ) {
            return Err(ServiceError::Validation(format!(
                "Invalid confirmation_mode '{cm}'."
            )));
        }
    }
    if let Some(ref raw_tz) = input.scheduled_timezone {
        if !raw_tz.trim().is_empty() {
            parse_iana_timezone(raw_tz).map_err(ServiceError::Validation)?;
        }
    }

    let target_channel = if let Some(ref raw_ch) = input.channel_id {
        let cid = raw_ch.trim();
        if cid.is_empty() {
            None
        } else {
            let ch = channel_repo::get_by_id(ctx.db.pool(), cid)
                .await?
                .ok_or_else(|| ServiceError::NotFound(format!("Channel not found: {cid}")))?;
            if !ch.is_enabled {
                return Err(ServiceError::Validation(format!(
                    "Target channel '{}' is disabled.",
                    ch.name
                )));
            }
            Some(ch)
        }
    } else {
        None
    };

    // Pre-load and validate every task before opening the write transaction
    struct PreparedTaskUpdate {
        task: UploadTaskV4View,
        eff_channel_id: String,
        eff_browser_profile_id: Option<String>,
        eff_desc_version_id: Option<String>,
        channel_changed: bool,
        eff_description: String,
        eff_visibility: String,
        eff_sched_utc: Option<String>,
        eff_sched_dt: Option<DateTime<Utc>>,
        eff_tz: String,
        eff_premiere: bool,
        eff_audience: String,
        eff_altered: String,
        eff_tags_json: String,
        eff_playlist_name: String,
        eff_playlist_names_json: String,
        eff_confirm: String,
        should_reset: bool,
    }

    let mut prepared: Vec<PreparedTaskUpdate> = Vec::with_capacity(clean_ids.len());
    for tid in &clean_ids {
        let task = repo::get_task_v4_view(ctx.db.pool(), tid)
            .await?
            .ok_or_else(|| ServiceError::NotFound(format!("Upload task not found: {tid}")))?;
        let stage_enum = UploadStage::from_str(&task.upload_stage).map_err(ServiceError::Validation)?;
        if !is_stage_editable(stage_enum) || task.lock_owner.is_some() {
            return Err(ServiceError::Conflict(format!(
                "Cannot batch edit task '{}' in stage '{}'. Deselect active or completed tasks first.",
                task.title, task.upload_stage
            )));
        }

        let mut eff_channel_id = task.channel_id.clone();
        let mut eff_browser_profile_id = task.browser_profile_id.clone();
        let mut eff_desc_version_id = task.description_version_id.clone();
        let mut channel_changed = false;
        if let Some(ref ch) = target_channel {
            if ch.id != task.channel_id {
                if task
                    .youtube_video_id
                    .as_deref()
                    .map(str::trim)
                    .filter(|s| !s.is_empty())
                    .is_some()
                {
                    return Err(ServiceError::Conflict(format!(
                        "Cannot change channel for '{}' because a YouTube Studio draft already exists.",
                        task.title
                    )));
                }
                if !task.allow_reupload {
                    if let Some(dup) = task_repo::find_active_duplicate(
                        ctx.db.pool(),
                        &task.video_id,
                        &ch.id,
                        task.is_simulated,
                    )
                    .await?
                    {
                        if dup.id != task.id {
                            return Err(ServiceError::Conflict(format!(
                                "An active upload task already exists for '{}' on channel '{}'.",
                                task.video_filename, ch.name
                            )));
                        }
                    }
                }
                eff_channel_id = ch.id.clone();
                eff_browser_profile_id = ch.profile_id.clone();
                eff_desc_version_id = None;
                channel_changed = true;
            }
        }

        let eff_description = if let Some(ref desc) = input.description {
            if desc != &task.description {
                eff_desc_version_id = None;
            }
            desc.clone()
        } else {
            task.description.clone()
        };

        let eff_visibility = input
            .visibility
            .as_deref()
            .map(|s| s.trim().to_ascii_lowercase())
            .unwrap_or_else(|| task.visibility.clone());

        let eff_tz = input
            .scheduled_timezone
            .as_deref()
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .map(ToString::to_string)
            .unwrap_or_else(|| {
                if task.scheduled_timezone.trim().is_empty() {
                    "UTC".to_string()
                } else {
                    task.scheduled_timezone.clone()
                }
            });

        let (eff_sched_utc, eff_sched_dt, eff_premiere) = if eff_visibility == "scheduled" {
            let candidate_raw = match input.scheduled_publish_utc.as_deref() {
                Some(s) if !s.trim().is_empty() => Some(s.trim().to_string()),
                _ => task
                    .scheduled_publish_utc
                    .as_deref()
                    .map(str::trim)
                    .filter(|s| !s.is_empty())
                    .map(ToString::to_string),
            };
            let raw_utc = candidate_raw.ok_or_else(|| {
                ServiceError::Validation(format!(
                    "Task '{}' requires a scheduled_publish_utc timestamp when visibility is 'scheduled'.",
                    task.title
                ))
            })?;
            let parsed = DateTime::parse_from_rfc3339(&raw_utc).map_err(|e| {
                ServiceError::Validation(format!(
                    "Invalid scheduled_publish_utc RFC3339 timestamp: {e}"
                ))
            })?;
            let utc_dt = parsed.with_timezone(&Utc);
            if task.auto_upload_enabled {
                if let Some(ref auto_raw) = task.auto_upload_at_utc {
                    if let Ok(auto_parsed) = DateTime::parse_from_rfc3339(auto_raw) {
                        let auto_dt = auto_parsed.with_timezone(&Utc);
                        if utc_dt < auto_dt + Duration::minutes(15) {
                            return Err(ServiceError::Validation(format!(
                                "Scheduled publish time for '{}' must be at least 15 minutes after its Auto-Upload Start Time.",
                                task.title
                            )));
                        }
                    }
                }
            }
            let prem = input.set_as_premiere.unwrap_or(task.set_as_premiere);
            (Some(utc_dt.to_rfc3339()), Some(utc_dt), prem)
        } else {
            (None, None, false)
        };

        let eff_audience = input
            .audience_setting
            .as_deref()
            .map(|s| s.trim().to_ascii_lowercase())
            .unwrap_or_else(|| task.audience_setting.clone());

        let eff_altered = input
            .altered_content
            .as_deref()
            .map(|s| s.trim().to_ascii_lowercase())
            .unwrap_or_else(|| task.altered_content.clone());

        let eff_confirm = input
            .confirmation_mode
            .as_deref()
            .map(|s| s.trim().to_string())
            .unwrap_or_else(|| task.confirmation_mode.clone());

        let eff_tags_json = if let Some(ref new_tags) = input.tags {
            let combined = if tags_mode == "append" {
                let mut cur = parse_existing_string_list(&task.tags_json);
                cur.extend(new_tags.iter().cloned());
                cur
            } else {
                new_tags.clone()
            };
            let norm = normalize_tags_checked(&combined)?;
            serde_json::to_string(&norm).unwrap_or_else(|_| "[]".to_string())
        } else {
            task.tags_json.clone()
        };

        let (eff_playlist_name, eff_playlist_names_json) = if let Some(ref new_pls) = input.playlist_names {
            let combined = if playlists_mode == "append" {
                let mut cur = parse_existing_string_list(&task.playlist_names_json);
                if cur.is_empty() && !task.playlist_name.trim().is_empty() {
                    cur.push(task.playlist_name.clone());
                }
                cur.extend(new_pls.iter().cloned());
                cur
            } else {
                new_pls.clone()
            };
            let norm = normalize_playlist_names(&combined);
            let first = norm.first().cloned().unwrap_or_default();
            let serialized = serde_json::to_string(&norm).unwrap_or_else(|_| "[]".to_string());
            (first, serialized)
        } else {
            (task.playlist_name.clone(), task.playlist_names_json.clone())
        };

        let should_reset = input.reset_to_queued
            && matches!(
                stage_enum,
                UploadStage::Failed | UploadStage::RequiresAttention | UploadStage::Cancelled
            );

        prepared.push(PreparedTaskUpdate {
            task,
            eff_channel_id,
            eff_browser_profile_id,
            eff_desc_version_id,
            channel_changed,
            eff_description,
            eff_visibility,
            eff_sched_utc,
            eff_sched_dt,
            eff_tz,
            eff_premiere,
            eff_audience,
            eff_altered,
            eff_tags_json,
            eff_playlist_name,
            eff_playlist_names_json,
            eff_confirm,
            should_reset,
        });
    }

    // Release inactive nonces if channel changed
    for item in &prepared {
        if item.channel_changed && !item.task.allow_reupload {
            task_repo::release_inactive_reupload_nonces(
                ctx.db.pool(),
                &item.task.video_id,
                &item.eff_channel_id,
                !item.task.is_simulated,
            )
            .await?;
        }
    }

    let now = Utc::now().to_rfc3339();
    let mut tx = ctx.db.pool().begin_with("BEGIN IMMEDIATE").await?;
    let mut synced_pubs: Vec<(String, String)> = Vec::new();

    for item in &prepared {
        let cur_row: Option<(String, Option<String>)> =
            sqlx::query_as("SELECT upload_stage, lock_owner FROM upload_tasks WHERE id = ?")
                .bind(&item.task.id)
                .fetch_optional(&mut *tx)
                .await?;
        let Some((cur_stage_str, cur_lock)) = cur_row else {
            return Err(ServiceError::NotFound(format!(
                "Upload task not found: {}",
                item.task.id
            )));
        };
        let cur_stage_enum =
            UploadStage::from_str(&cur_stage_str).map_err(ServiceError::Validation)?;
        if !is_stage_editable(cur_stage_enum) || cur_lock.is_some() {
            return Err(ServiceError::Conflict(format!(
                "Upload task '{}' is no longer editable (stage: '{cur_stage_str}').",
                item.task.id
            )));
        }

        sqlx::query(
            "UPDATE upload_tasks
             SET channel_id = ?,
                 browser_profile_id = ?,
                 description_version_id = ?,
                 description = ?,
                 visibility = ?,
                 scheduled_publish_utc = ?,
                 scheduled_at = ?,
                 scheduled_timezone = ?,
                 set_as_premiere = ?,
                 audience_setting = ?,
                 altered_content = ?,
                 tags_json = ?,
                 playlist_name = ?,
                 playlist_names_json = ?,
                 confirmation_mode = ?,
                 upload_stage = CASE WHEN ? = 1 THEN 'queued' ELSE upload_stage END,
                 state = CASE WHEN ? = 1 THEN 'pending' ELSE state END,
                 progress_percent = CASE WHEN ? = 1 THEN 0 ELSE progress_percent END,
                 progress_indeterminate = CASE WHEN ? = 1 THEN 0 ELSE progress_indeterminate END,
                 error_code = CASE WHEN ? = 1 THEN NULL ELSE error_code END,
                 error_message = CASE WHEN ? = 1 THEN NULL ELSE error_message END,
                 updated_at = ?
             WHERE id = ?",
        )
        .bind(&item.eff_channel_id)
        .bind(&item.eff_browser_profile_id)
        .bind(&item.eff_desc_version_id)
        .bind(&item.eff_description)
        .bind(&item.eff_visibility)
        .bind(&item.eff_sched_utc)
        .bind(&item.eff_sched_utc)
        .bind(&item.eff_tz)
        .bind(if item.eff_premiere { 1 } else { 0 })
        .bind(&item.eff_audience)
        .bind(&item.eff_altered)
        .bind(&item.eff_tags_json)
        .bind(&item.eff_playlist_name)
        .bind(&item.eff_playlist_names_json)
        .bind(&item.eff_confirm)
        .bind(if item.should_reset { 1 } else { 0 })
        .bind(if item.should_reset { 1 } else { 0 })
        .bind(if item.should_reset { 1 } else { 0 })
        .bind(if item.should_reset { 1 } else { 0 })
        .bind(if item.should_reset { 1 } else { 0 })
        .bind(if item.should_reset { 1 } else { 0 })
        .bind(&now)
        .bind(&item.task.id)
        .execute(&mut *tx)
        .await?;

        if let Some(ref pub_id) = item
            .task
            .scheduled_publication_id
            .as_deref()
            .map(str::trim)
            .filter(|s| !s.is_empty())
        {
            if item.channel_changed {
                let dup_pub: Option<(String,)> = sqlx::query_as(
                    "SELECT id FROM scheduled_publications
                     WHERE video_id = ? AND channel_id = ? AND id != ? AND status NOT IN ('cancelled')
                     LIMIT 1",
                )
                .bind(&item.task.video_id)
                .bind(&item.eff_channel_id)
                .bind(pub_id)
                .fetch_optional(&mut *tx)
                .await?;
                if dup_pub.is_some() {
                    sqlx::query(
                        "UPDATE scheduled_publications SET allow_duplicate_nonce = ? WHERE id = ?",
                    )
                    .bind(Uuid::new_v4().to_string())
                    .bind(pub_id)
                    .execute(&mut *tx)
                    .await?;
                }
            }

            if item.eff_visibility == "scheduled" {
                let dt_utc = item.eff_sched_dt.unwrap();
                let tz_parsed = parse_iana_timezone(&item.eff_tz).unwrap_or(chrono_tz::UTC);
                let intended_local = dt_utc
                    .with_timezone(&tz_parsed)
                    .format("%Y-%m-%dT%H:%M:%S")
                    .to_string();
                let res = sqlx::query(
                    "UPDATE scheduled_publications
                     SET channel_id = ?,
                         visibility = 'public',
                         publishing_mode = 'scheduled',
                         scheduled_at_utc = ?,
                         timezone = ?,
                         intended_local_datetime = ?,
                         is_manually_modified = 1,
                         status = CASE WHEN ? = 1 AND status IN ('execution_failed', 'requires_attention', 'cancelled') THEN 'ready' ELSE status END,
                         updated_at = ?
                     WHERE id = ?",
                )
                .bind(&item.eff_channel_id)
                .bind(item.eff_sched_utc.as_deref().unwrap_or(""))
                .bind(&item.eff_tz)
                .bind(&intended_local)
                .bind(if item.should_reset { 1 } else { 0 })
                .bind(&now)
                .bind(pub_id)
                .execute(&mut *tx)
                .await?;
                if res.rows_affected() > 0 {
                    synced_pubs.push(((*pub_id).to_string(), item.task.id.clone()));
                }
            } else {
                let res = sqlx::query(
                    "UPDATE scheduled_publications
                     SET channel_id = ?,
                         visibility = ?,
                         publishing_mode = 'immediate_handoff',
                         timezone = ?,
                         is_manually_modified = 1,
                         status = CASE WHEN ? = 1 AND status IN ('execution_failed', 'requires_attention', 'cancelled') THEN 'execution_pending' ELSE status END,
                         updated_at = ?
                     WHERE id = ?",
                )
                .bind(&item.eff_channel_id)
                .bind(&item.eff_visibility)
                .bind(&item.eff_tz)
                .bind(if item.should_reset { 1 } else { 0 })
                .bind(&now)
                .bind(pub_id)
                .execute(&mut *tx)
                .await?;
                if res.rows_affected() > 0 {
                    synced_pubs.push(((*pub_id).to_string(), item.task.id.clone()));
                }
            }
        }
    }

    tx.commit().await?;

    let mut views: Vec<UploadTaskV4View> = Vec::with_capacity(prepared.len());
    for item in &prepared {
        let _ = task_repo::insert_log(
            ctx.db.pool(),
            &UploadLogRecord {
                id: Uuid::new_v4().to_string(),
                task_id: item.task.id.clone(),
                session_id: None,
                level: "info".to_string(),
                message: format!("Upload task batch-edited before upload ({} task(s))", prepared.len()),
                from_state: Some(item.task.upload_stage.clone()),
                to_state: Some(if item.should_reset {
                    "queued".to_string()
                } else {
                    item.task.upload_stage.clone()
                }),
                created_at: now.clone(),
            },
        )
        .await;
        if let Some(v) = repo::get_task_v4_view(ctx.db.pool(), &item.task.id).await? {
            ctx.events.emit(
                "TASK_UPDATED",
                json!({
                    "task_id": v.id,
                    "channel_id": v.channel_id,
                    "upload_stage": v.upload_stage,
                    "batch_edited": true,
                }),
            );
            views.push(v);
        }
    }
    for (pub_id, tid) in synced_pubs {
        ctx.events.emit(
            "SCHEDULE_UPDATED",
            json!({
                "publication_id": pub_id,
                "task_id": tid,
            }),
        );
    }

    Ok(views)
}
