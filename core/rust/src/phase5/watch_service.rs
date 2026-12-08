use crate::file_scanner;
use crate::hashing::compute_sha256_async;
use crate::models::VideoRecord;
use crate::phase5::models::{
    CreateWatchFolderInput, UpdateWatchFolderInput, WatchFolderRecord, WatchedFileEventRecord,
};
use crate::phase5::repo as p5_repo;
use crate::repositories::{channel_repo, task_repo, video_repo};
use crate::services::{caption_service, AppContext, ServiceError};
use crate::upload::models::{AssignThumbnailInput, CreateUploadTaskV4Input};
use crate::upload::service as u_service;
use chrono::Utc;
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use uuid::Uuid;

const DEFAULT_THUMB_EXTS: &[&str] = &["jpg", "jpeg", "png", "webp"];

fn sanitize_exts(exts: Vec<String>) -> Vec<String> {
    let mut cleaned: Vec<String> = exts
        .into_iter()
        .map(|s| s.trim().trim_start_matches('.').to_ascii_lowercase())
        .filter(|s| !s.is_empty())
        .collect();
    cleaned.sort();
    cleaned.dedup();
    cleaned
}

fn canonical_folder_string(raw: &str) -> String {
    let p = Path::new(raw.trim());
    file_scanner::canonical_path_string(p)
}

pub async fn create_watch_folder(
    ctx: &AppContext,
    input: CreateWatchFolderInput,
) -> Result<WatchFolderRecord, ServiceError> {
    let name = input.name.trim();
    if name.is_empty() {
        return Err(ServiceError::Validation(
            "Watch folder name cannot be empty".to_string(),
        ));
    }
    let ch = channel_repo::get_by_id(ctx.db.pool(), &input.channel_id)
        .await?
        .ok_or_else(|| {
            ServiceError::NotFound(format!("Channel not found: {}", input.channel_id))
        })?;
    if !matches!(
        input.automation_policy.as_str(),
        "watch_import_review" | "auto_queue"
    ) {
        return Err(ServiceError::Validation(format!(
            "Invalid automation_policy: '{}'",
            input.automation_policy
        )));
    }
    if !matches!(
        input.default_visibility.as_str(),
        "public" | "unlisted" | "private" | "scheduled"
    ) {
        return Err(ServiceError::Validation(format!(
            "Invalid default_visibility: '{}'",
            input.default_visibility
        )));
    }
    let folder_str = canonical_folder_string(&input.folder_path);
    if folder_str.is_empty() {
        return Err(ServiceError::Validation(
            "folder_path cannot be empty".to_string(),
        ));
    }
    if p5_repo::find_watch_folder_by_path(ctx.db.pool(), &folder_str)
        .await?
        .is_some()
    {
        return Err(ServiceError::Conflict(format!(
            "Watch folder already configured for path: {folder_str}"
        )));
    }

    let path_exists = Path::new(&folder_str).is_dir();
    let status = if !input.is_enabled {
        "disabled"
    } else if input.is_paused {
        "paused"
    } else if !path_exists {
        "disconnected"
    } else {
        "watching"
    };

    let now = Utc::now().to_rfc3339();
    let v_exts = sanitize_exts(input.video_extensions);
    let t_exts = sanitize_exts(input.thumbnail_extensions);
    let rec = WatchFolderRecord {
        id: Uuid::new_v4().to_string(),
        name: name.to_string(),
        folder_path: folder_str,
        channel_id: ch.id,
        channel_name: ch.name,
        is_enabled: input.is_enabled,
        is_paused: input.is_paused,
        recursive: input.recursive,
        video_extensions_json: serde_json::to_string(&v_exts)
            .unwrap_or_else(|_| "[\"mp4\",\"mov\",\"mkv\",\"avi\",\"webm\"]".to_string()),
        thumbnail_extensions_json: serde_json::to_string(&t_exts)
            .unwrap_or_else(|_| "[\"jpg\",\"jpeg\",\"png\",\"webp\"]".to_string()),
        auto_match_txt: input.auto_match_txt,
        auto_match_thumbnail: input.auto_match_thumbnail,
        stability_seconds: input.stability_seconds.clamp(0.2, 120.0),
        automation_policy: input.automation_policy,
        default_visibility: input.default_visibility,
        status: status.to_string(),
        last_error: if path_exists {
            None
        } else {
            Some("Folder does not exist on disk yet".to_string())
        },
        last_scan_at: None,
        created_at: now.clone(),
        updated_at: now,
    };
    p5_repo::insert_watch_folder(ctx.db.pool(), &rec).await?;
    ctx.events.emit(
        "WATCH_FOLDER_UPDATED",
        json!({ "watch_folder_id": rec.id, "channel_id": rec.channel_id, "status": rec.status }),
    );
    Ok(rec)
}

pub async fn update_watch_folder(
    ctx: &AppContext,
    input: UpdateWatchFolderInput,
) -> Result<WatchFolderRecord, ServiceError> {
    let mut rec = p5_repo::get_watch_folder(ctx.db.pool(), &input.id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Watch folder not found: {}", input.id)))?;

    if let Some(n) = input.name {
        let t = n.trim();
        if t.is_empty() {
            return Err(ServiceError::Validation("Name cannot be empty".to_string()));
        }
        rec.name = t.to_string();
    }
    if let Some(fp) = input.folder_path {
        let cand = canonical_folder_string(&fp);
        if let Some(other) = p5_repo::find_watch_folder_by_path(ctx.db.pool(), &cand).await? {
            if other.id != rec.id {
                return Err(ServiceError::Conflict(format!(
                    "Watch folder path already assigned: {cand}"
                )));
            }
        }
        rec.folder_path = cand;
    }
    if let Some(cid) = input.channel_id {
        let ch = channel_repo::get_by_id(ctx.db.pool(), &cid)
            .await?
            .ok_or_else(|| ServiceError::NotFound(format!("Channel not found: {cid}")))?;
        rec.channel_id = ch.id;
        rec.channel_name = ch.name;
    }
    if let Some(en) = input.is_enabled {
        rec.is_enabled = en;
    }
    if let Some(pa) = input.is_paused {
        rec.is_paused = pa;
    }
    if let Some(rc) = input.recursive {
        rec.recursive = rc;
    }
    if let Some(ve) = input.video_extensions {
        rec.video_extensions_json =
            serde_json::to_string(&sanitize_exts(ve)).unwrap_or(rec.video_extensions_json);
    }
    if let Some(te) = input.thumbnail_extensions {
        rec.thumbnail_extensions_json =
            serde_json::to_string(&sanitize_exts(te)).unwrap_or(rec.thumbnail_extensions_json);
    }
    if let Some(txt) = input.auto_match_txt {
        rec.auto_match_txt = txt;
    }
    if let Some(th) = input.auto_match_thumbnail {
        rec.auto_match_thumbnail = th;
    }
    if let Some(st) = input.stability_seconds {
        rec.stability_seconds = st.clamp(0.2, 120.0);
    }
    if let Some(pol) = input.automation_policy {
        if !matches!(pol.as_str(), "watch_import_review" | "auto_queue") {
            return Err(ServiceError::Validation(format!(
                "Invalid automation_policy: '{pol}'"
            )));
        }
        rec.automation_policy = pol;
    }
    if let Some(vis) = input.default_visibility {
        if !matches!(vis.as_str(), "public" | "unlisted" | "private" | "scheduled") {
            return Err(ServiceError::Validation(format!(
                "Invalid default_visibility: '{vis}'"
            )));
        }
        rec.default_visibility = vis;
    }

    let path_exists = Path::new(&rec.folder_path).is_dir();
    rec.status = if !rec.is_enabled {
        "disabled".to_string()
    } else if rec.is_paused {
        "paused".to_string()
    } else if !path_exists {
        "disconnected".to_string()
    } else {
        "watching".to_string()
    };
    if path_exists && rec.status == "watching" {
        rec.last_error = None;
    }
    rec.updated_at = Utc::now().to_rfc3339();
    p5_repo::update_watch_folder(ctx.db.pool(), &rec).await?;
    ctx.events.emit(
        "WATCH_FOLDER_UPDATED",
        json!({ "watch_folder_id": rec.id, "channel_id": rec.channel_id, "status": rec.status }),
    );
    Ok(rec)
}

pub async fn set_watch_folder_paused(
    ctx: &AppContext,
    id: &str,
    paused: bool,
) -> Result<WatchFolderRecord, ServiceError> {
    update_watch_folder(
        ctx,
        UpdateWatchFolderInput {
            id: id.to_string(),
            name: None,
            folder_path: None,
            channel_id: None,
            is_enabled: None,
            is_paused: Some(paused),
            recursive: None,
            video_extensions: None,
            thumbnail_extensions: None,
            auto_match_txt: None,
            auto_match_thumbnail: None,
            stability_seconds: None,
            automation_policy: None,
            default_visibility: None,
        },
    )
    .await
}

pub async fn set_all_watchers_paused(
    ctx: &AppContext,
    paused: bool,
) -> Result<Vec<WatchFolderRecord>, ServiceError> {
    let folders = p5_repo::list_watch_folders(ctx.db.pool()).await?;
    let mut updated = Vec::with_capacity(folders.len());
    for f in folders {
        updated.push(set_watch_folder_paused(ctx, &f.id, paused).await?);
    }
    Ok(updated)
}

pub async fn update_watch_folder_status(
    ctx: &AppContext,
    id: &str,
    status: &str,
    last_error: Option<String>,
) -> Result<WatchFolderRecord, ServiceError> {
    if !matches!(
        status,
        "watching" | "paused" | "disabled" | "disconnected" | "permission_error" | "error"
    ) {
        return Err(ServiceError::Validation(format!(
            "Invalid watch folder status: '{status}'"
        )));
    }
    let mut rec = p5_repo::get_watch_folder(ctx.db.pool(), id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Watch folder not found: {id}")))?;
    let now = Utc::now().to_rfc3339();
    rec.status = status.to_string();
    rec.last_error = last_error;
    rec.last_scan_at = Some(now.clone());
    rec.updated_at = now;
    p5_repo::update_watch_folder(ctx.db.pool(), &rec).await?;
    Ok(rec)
}

pub async fn record_watch_event(
    ctx: &AppContext,
    watch_folder_id: &str,
    file_path: &str,
    event_type: &str,
    status: &str,
    message: &str,
    video_id: Option<String>,
    task_id: Option<String>,
    sha256: Option<String>,
    file_size: i64,
) -> Result<WatchedFileEventRecord, ServiceError> {
    let wf = p5_repo::get_watch_folder(ctx.db.pool(), watch_folder_id)
        .await?
        .ok_or_else(|| {
            ServiceError::NotFound(format!("Watch folder not found: {watch_folder_id}"))
        })?;
    let p = Path::new(file_path);
    let filename = p
        .file_name()
        .and_then(|n| n.to_str())
        .unwrap_or(file_path)
        .to_string();
    let rec = WatchedFileEventRecord {
        id: Uuid::new_v4().to_string(),
        watch_folder_id: wf.id,
        channel_id: wf.channel_id,
        file_path: file_path.to_string(),
        filename,
        file_size,
        sha256,
        event_type: event_type.to_string(),
        video_id,
        task_id,
        status: status.to_string(),
        message: message.to_string(),
        created_at: Utc::now().to_rfc3339(),
    };
    p5_repo::insert_watched_file_event(ctx.db.pool(), &rec).await?;
    ctx.events.emit(
        "WATCH_EVENT_RECORDED",
        json!({
            "watch_folder_id": rec.watch_folder_id,
            "channel_id": rec.channel_id,
            "event_type": rec.event_type,
            "filename": rec.filename,
            "status": rec.status
        }),
    );
    Ok(rec)
}

/// Authoritative Rust Core ingestion for a stabilized file detected by the Folder Watcher.
/// Reuses streaming SHA-256, duplicate checking, TXT matching, and thumbnail validation.
pub async fn ingest_watched_file(
    ctx: &AppContext,
    watch_folder_id: &str,
    raw_file_path: &str,
) -> Result<Value, ServiceError> {
    let mut wf = p5_repo::get_watch_folder(ctx.db.pool(), watch_folder_id)
        .await?
        .ok_or_else(|| {
            ServiceError::NotFound(format!("Watch folder not found: {watch_folder_id}"))
        })?;
    if !wf.is_enabled || wf.is_paused {
        return Err(ServiceError::Conflict(
            "Watch folder is disabled or paused".to_string(),
        ));
    }
    let ch = channel_repo::get_by_id(ctx.db.pool(), &wf.channel_id)
        .await?
        .ok_or_else(|| {
            ServiceError::NotFound(format!("Assigned channel not found: {}", wf.channel_id))
        })?;
    if !ch.is_enabled {
        return Err(ServiceError::Validation(format!(
            "Assigned channel '{}' is disabled",
            ch.name
        )));
    }

    let path = PathBuf::from(raw_file_path.trim());
    let abs_path = file_scanner::canonical_path_string(&path);
    let now = Utc::now().to_rfc3339();
    wf.last_scan_at = Some(now.clone());
    wf.status = "watching".to_string();
    wf.last_error = None;
    wf.updated_at = now.clone();
    let _ = p5_repo::update_watch_folder(ctx.db.pool(), &wf).await;

    if !path.is_file() {
        let ev = record_watch_event(
            ctx,
            watch_folder_id,
            &abs_path,
            "error",
            "missing_file",
            "Watched file no longer exists on disk",
            None,
            None,
            None,
            0,
        )
        .await?;
        return Ok(json!({ "status": "missing_file", "event": ev }));
    }

    // Validate allowed extension per watch folder configuration
    let allowed_video_exts: Vec<String> =
        serde_json::from_str(&wf.video_extensions_json).unwrap_or_default();
    let ext = path
        .extension()
        .and_then(|e| e.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    if !allowed_video_exts.iter().any(|e| e == &ext) {
        let ev = record_watch_event(
            ctx,
            watch_folder_id,
            &abs_path,
            "error",
            "unsupported_extension",
            &format!("Extension '.{ext}' is not configured for watch folder '{}'", wf.name),
            None,
            None,
            None,
            0,
        )
        .await?;
        return Ok(json!({ "status": "unsupported_extension", "event": ev }));
    }

    // Exact path check: skip only if file content is unchanged on disk; if overwritten, refresh in place
    let existing_by_path = video_repo::find_by_file_path(ctx.db.pool(), &abs_path).await?;
    if let Some(ref existing) = existing_by_path {
        let disk_len = std::fs::metadata(&path).map(|m| m.len() as i64).unwrap_or(-1);
        if disk_len == existing.file_size {
            let ev = record_watch_event(
                ctx,
                watch_folder_id,
                &abs_path,
                "duplicate_skipped",
                "duplicate_path",
                &format!("Video path already imported (video_id={})", existing.id),
                Some(existing.id.clone()),
                None,
                Some(existing.sha256.clone()),
                existing.file_size,
            )
            .await?;
            return Ok(json!({ "status": "duplicate_skipped", "event": ev }));
        }
    }

    // Streaming SHA-256 (never loads file into RAM)
    let hash_res = compute_sha256_async(path.clone(), false)
        .await
        .map_err(|e| ServiceError::Validation(format!("File read/hash failed: {e}")))?;

    if hash_res.bytes_read == 0 {
        let ev = record_watch_event(
            ctx,
            watch_folder_id,
            &abs_path,
            "error",
            "invalid_empty_file",
            "Detected 0-byte video file; skipping import",
            None,
            None,
            Some(hash_res.sha256),
            0,
        )
        .await?;
        return Ok(json!({ "status": "invalid_empty_file", "event": ev }));
    }

    if let Some(existing) = existing_by_path {
        if existing.sha256 == hash_res.sha256 {
            let ev = record_watch_event(
                ctx,
                watch_folder_id,
                &abs_path,
                "duplicate_skipped",
                "duplicate_path",
                &format!("Video path already imported (video_id={})", existing.id),
                Some(existing.id),
                None,
                Some(existing.sha256),
                existing.file_size,
            )
            .await?;
            return Ok(json!({ "status": "duplicate_skipped", "event": ev }));
        }
        // Content at same path changed -> update metadata in place
        let meta_path = path.clone();
        let meta = tokio::task::spawn_blocking(move || {
            file_scanner::extract_video_metadata_optional(&meta_path)
        })
        .await
        .unwrap_or_default();
        video_repo::update_file_content_metadata(
            ctx.db.pool(),
            &existing.id,
            hash_res.bytes_read as i64,
            &hash_res.sha256,
            meta.duration_seconds,
            meta.width,
            meta.height,
            meta.format_name.as_deref(),
            &now,
        )
        .await?;
        let refreshed = video_repo::find_by_id(ctx.db.pool(), &existing.id)
            .await?
            .unwrap_or(existing);
        let ev = record_watch_event(
            ctx,
            watch_folder_id,
            &abs_path,
            "review_required",
            "updated_existing_path",
            &format!("Updated replaced video '{}' at watched path", refreshed.filename),
            Some(refreshed.id.clone()),
            None,
            Some(refreshed.sha256.clone()),
            refreshed.file_size,
        )
        .await?;
        return Ok(json!({ "status": "review_required", "video": refreshed, "event": ev }));
    }

    let dup_by_hash = video_repo::find_by_sha256(ctx.db.pool(), &hash_res.sha256).await?;
    if let Some(existing) = dup_by_hash.first() {
        // Check whether this content is already uploaded/queued on the watch folder's target channel.
        // If another channel imported it and this watch folder uses `auto_queue`, reuse the video for this channel!
        let active_on_ch =
            task_repo::find_active_duplicate(ctx.db.pool(), &existing.id, &ch.id, false).await?;
        if active_on_ch.is_some() || wf.automation_policy != "auto_queue" {
            let ev = record_watch_event(
                ctx,
                watch_folder_id,
                &abs_path,
                "duplicate_skipped",
                "duplicate_sha256",
                &format!(
                    "Duplicate video SHA-256 matches existing library record '{}' ({})",
                    existing.filename, existing.id
                ),
                Some(existing.id.clone()),
                None,
                Some(hash_res.sha256),
                hash_res.bytes_read as i64,
            )
            .await?;
            return Ok(json!({ "status": "duplicate_skipped", "event": ev }));
        }
        // Re-use existing video record to queue for this distinct channel
        let mut queued_task = None;
        let event_type: String;
        let final_msg: String;
        match u_service::create_upload_task_v4(
            ctx,
            CreateUploadTaskV4Input {
                video_id: existing.id.clone(),
                channel_id: ch.id.clone(),
                scheduled_publication_id: None,
                description_version_id: None,
                thumbnail_asset_id: None,
                title: None,
                description: None,
                visibility: Some(wf.default_visibility.clone()),
                scheduled_publish_utc: None,
                scheduled_timezone: None,
                audience_setting: None,
                tags: None,
                playlist_name: None,
                confirmation_mode: None,
                is_simulated: false,
                allow_reupload: false,
                max_retries: 3,
                ..Default::default()
            },
        )
        .await
        {
            Ok(task) => {
                event_type = "queued".to_string();
                final_msg = format!(
                    "Auto-queued existing library video '{}' for channel '{}' (task {}).",
                    existing.filename, ch.name, task.id
                );
                queued_task = Some(task);
            }
            Err(err) => {
                event_type = "review_required".to_string();
                final_msg = format!(
                    "Existing video '{}' for channel '{}' requires review before queueing: {err}",
                    existing.filename, ch.name
                );
            }
        }
        let ev = record_watch_event(
            ctx,
            watch_folder_id,
            &abs_path,
            &event_type,
            "ok",
            &final_msg,
            Some(existing.id.clone()),
            queued_task.as_ref().map(|t| t.id.clone()),
            Some(hash_res.sha256),
            hash_res.bytes_read as i64,
        )
        .await?;
        return Ok(json!({
            "status": event_type,
            "video": existing,
            "task": queued_task,
            "event": ev
        }));
    }

    // Extract optional metadata non-blockingly
    let meta_path = path.clone();
    let meta = tokio::task::spawn_blocking(move || {
        file_scanner::extract_video_metadata_optional(&meta_path)
    })
    .await
    .unwrap_or_default();

    let filename = path
        .file_name()
        .and_then(|n| n.to_str())
        .unwrap_or_default()
        .to_string();
    let stem = file_scanner::normalize_stem(&path);
    let record = VideoRecord {
        id: Uuid::new_v4().to_string(),
        filename: filename.clone(),
        normalized_stem: stem.clone(),
        file_path: abs_path.clone(),
        file_size: hash_res.bytes_read as i64,
        sha256: hash_res.sha256.clone(),
        extension: ext,
        duration_seconds: meta.duration_seconds,
        width: meta.width,
        height: meta.height,
        format_name: meta.format_name,
        status: "imported".to_string(),
        is_missing: false,
        approved_description: None,
        approved_title: None,
        imported_at: now.clone(),
        updated_at: now.clone(),
    };
    video_repo::insert(ctx.db.pool(), &record).await?;

    ctx.events.emit(
        "VIDEO_IMPORTED",
        json!({
            "video_id": record.id,
            "filename": record.filename,
            "sha256": record.sha256,
            "file_size": record.file_size,
            "channel_id": ch.id,
            "watch_folder_id": wf.id
        }),
    );

    // Match same-basename TXT caption file in same directory
    let parent_dir = path.parent().unwrap_or_else(|| Path::new("."));
    let mut matched_caption = None;
    if wf.auto_match_txt {
        if let Ok(rd) = std::fs::read_dir(parent_dir) {
            for entry in rd.filter_map(Result::ok) {
                let cp = entry.path();
                if cp.is_file()
                    && file_scanner::is_caption_file(&cp)
                    && file_scanner::normalize_stem(&cp) == stem
                {
                    if let Ok(cap_rec) =
                        caption_service::assign_caption_manually(ctx, &record.id, &cp).await
                    {
                        matched_caption = Some(cap_rec);
                        break;
                    }
                }
            }
        }
    }

    // Match same-basename Thumbnail in same directory
    let allowed_thumb_exts: Vec<String> = serde_json::from_str(&wf.thumbnail_extensions_json)
        .unwrap_or_else(|_| DEFAULT_THUMB_EXTS.iter().map(|s| s.to_string()).collect());
    let mut matched_thumbnail = None;
    if wf.auto_match_thumbnail {
        if let Ok(rd) = std::fs::read_dir(parent_dir) {
            for entry in rd.filter_map(Result::ok) {
                let tp = entry.path();
                if !tp.is_file() {
                    continue;
                }
                let text = tp
                    .extension()
                    .and_then(|e| e.to_str())
                    .unwrap_or("")
                    .to_ascii_lowercase();
                if allowed_thumb_exts.iter().any(|e| e == &text)
                    && file_scanner::normalize_stem(&tp) == stem
                {
                    if let Ok(t_rec) = u_service::assign_thumbnail(
                        ctx,
                        AssignThumbnailInput {
                            video_id: record.id.clone(),
                            file_path: tp.to_string_lossy().to_string(),
                            mime_type: None,
                            width: None,
                            height: None,
                            is_valid: None,
                            validation_message: None,
                            is_manual: false,
                        },
                    )
                    .await
                    {
                        matched_thumbnail = Some(t_rec);
                        break;
                    }
                }
            }
        }
    }

    // Apply automation policy: WATCH -> IMPORT -> REVIEW -> QUEUE (default), or auto_queue when opted-in
    let mut queued_task = None;
    let mut event_type = "review_required".to_string();
    let mut final_msg = format!(
        "Imported '{}' for channel '{}' (review required before queueing per WATCH->IMPORT->REVIEW->QUEUE).",
        record.filename, ch.name
    );

    if wf.automation_policy == "auto_queue" {
        match u_service::create_upload_task_v4(
            ctx,
            CreateUploadTaskV4Input {
                video_id: record.id.clone(),
                channel_id: ch.id.clone(),
                scheduled_publication_id: None,
                description_version_id: None,
                thumbnail_asset_id: matched_thumbnail.as_ref().map(|t| t.id.clone()),
                title: None,
                description: None,
                visibility: Some(wf.default_visibility.clone()),
                scheduled_publish_utc: None,
                scheduled_timezone: None,
                audience_setting: None,
                tags: None,
                playlist_name: None,
                confirmation_mode: None,
                is_simulated: false,
                allow_reupload: false,
                max_retries: 3,
                ..Default::default()
            },
        )
        .await
        {
            Ok(task) => {
                event_type = "queued".to_string();
                final_msg = format!(
                    "Imported and auto-queued '{}' for channel '{}' (task {}).",
                    record.filename, ch.name, task.id
                );
                queued_task = Some(task);
            }
            Err(err) => {
                event_type = "review_required".to_string();
                final_msg = format!(
                    "Imported '{}' for channel '{}' but requires review before queueing: {err}",
                    record.filename, ch.name
                );
            }
        }
    }

    let ev = record_watch_event(
        ctx,
        watch_folder_id,
        &abs_path,
        &event_type,
        "ok",
        &final_msg,
        Some(record.id.clone()),
        queued_task.as_ref().map(|t| t.id.clone()),
        Some(record.sha256.clone()),
        record.file_size,
    )
    .await?;

    ctx.events.emit(
        "WATCH_FILE_IMPORTED",
        json!({
            "watch_folder_id": wf.id,
            "channel_id": ch.id,
            "video_id": record.id,
            "task_id": queued_task.as_ref().map(|t| t.id.clone()),
            "caption_matched": matched_caption.is_some(),
            "thumbnail_matched": matched_thumbnail.is_some(),
            "policy": wf.automation_policy,
            "event_type": event_type
        }),
    );

    Ok(json!({
        "status": event_type,
        "video": record,
        "caption": matched_caption,
        "thumbnail": matched_thumbnail,
        "task": queued_task,
        "event": ev
    }))
}
