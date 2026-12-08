use crate::file_scanner::{self, is_supported_video_file};
use crate::hashing;
use crate::models::{DuplicateWarning, ImportFailure, ImportSummary, VideoRecord, VideoView};
use crate::repositories::video_repo;
use crate::services::{caption_service, AppContext, ServiceError};
use chrono::Utc;
use serde_json::json;
use std::path::{Path, PathBuf};
use uuid::Uuid;

pub async fn list_videos(
    ctx: &AppContext,
    search: Option<&str>,
    caption_status_filter: Option<&str>,
) -> Result<Vec<VideoView>, ServiceError> {
    Ok(video_repo::list_views(ctx.db.pool(), search, caption_status_filter).await?)
}

pub async fn list_videos_paginated(
    ctx: &AppContext,
    search: Option<&str>,
    caption_status_filter: Option<&str>,
    channel_id: Option<&str>,
    limit: Option<i64>,
    offset: Option<i64>,
) -> Result<(Vec<VideoView>, i64), ServiceError> {
    Ok(video_repo::list_views_paginated(
        ctx.db.pool(),
        search,
        caption_status_filter,
        channel_id,
        limit,
        offset,
    )
    .await?)
}

pub async fn get_video(ctx: &AppContext, id: &str) -> Result<VideoRecord, ServiceError> {
    video_repo::find_by_id(ctx.db.pool(), id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Video not found: {id}")))
}

pub async fn delete_video(ctx: &AppContext, id: &str) -> Result<bool, ServiceError> {
    let affected = video_repo::delete_by_id(ctx.db.pool(), id).await?;
    Ok(affected > 0)
}

/// Checks all imported videos on disk and updates `is_missing` status cleanly.
pub async fn verify_video_files(ctx: &AppContext) -> Result<usize, ServiceError> {
    let all = video_repo::list_all_records(ctx.db.pool()).await?;
    let now = Utc::now().to_rfc3339();
    let mut missing_count = 0usize;
    for v in all {
        let missing = !Path::new(&v.file_path).is_file();
        if missing {
            missing_count += 1;
        }
        if missing != v.is_missing {
            video_repo::set_missing_flag(ctx.db.pool(), &v.id, missing, &now).await?;
        }
    }
    Ok(missing_count)
}

/// Imports a list of video file paths with streaming SHA-256 hashing, duplicate detection,
/// optional FFprobe metadata extraction, and automatic TXT caption matching.
pub async fn import_video_files(
    ctx: &AppContext,
    file_paths: Vec<PathBuf>,
    source_label: &str,
    auto_match_captions: bool,
    check_stability: bool,
) -> Result<ImportSummary, ServiceError> {
    let batch_id = Uuid::new_v4().to_string();
    let batch_time = Utc::now().to_rfc3339();
    video_repo::insert_batch(
        ctx.db.pool(),
        &batch_id,
        source_label,
        source_label,
        file_paths.len() as i64,
        &batch_time,
    )
    .await?;

    let mut imported = Vec::new();
    let mut duplicates_skipped = Vec::new();
    let mut duplicate_content_warnings = Vec::new();
    let mut failures = Vec::new();
    let total = file_paths.len();

    for (idx, raw_path) in file_paths.into_iter().enumerate() {
        let display_path = raw_path.to_string_lossy().to_string();

        ctx.events.emit(
            "IMPORT_PROGRESS",
            json!({
                "batch_id": batch_id,
                "current": idx + 1,
                "total": total,
                "file_path": display_path
            }),
        );

        if !raw_path.exists() {
            failures.push(ImportFailure {
                file_path: display_path,
                code: "FILE_NOT_FOUND".to_string(),
                message: "File does not exist".to_string(),
            });
            continue;
        }

        if !raw_path.is_file() {
            failures.push(ImportFailure {
                file_path: display_path,
                code: "INVALID_PATH".to_string(),
                message: "Path is not a regular file".to_string(),
            });
            continue;
        }

        if !is_supported_video_file(&raw_path) {
            let ext = raw_path
                .extension()
                .and_then(|e| e.to_str())
                .unwrap_or("")
                .to_string();
            failures.push(ImportFailure {
                file_path: display_path,
                code: "UNSUPPORTED_FORMAT".to_string(),
                message: format!("Unsupported video extension '.{ext}'"),
            });
            continue;
        }

        let abs_path = file_scanner::canonical_path_string(&raw_path);

        // 1. Exact path check: skip if unchanged on disk, or refresh in-place if overwritten with new content
        if let Some(mut existing) = video_repo::find_by_file_path(ctx.db.pool(), &abs_path).await? {
            let disk_len = std::fs::metadata(&raw_path).map(|m| m.len() as i64).unwrap_or(-1);
            let maybe_rehash = hashing::compute_sha256_async(raw_path.clone(), check_stability).await;
            match maybe_rehash {
                Ok(h) if h.sha256 == existing.sha256 && disk_len == existing.file_size => {
                    duplicates_skipped.push(DuplicateWarning {
                        file_path: abs_path,
                        reason: "exact_path_duplicate".to_string(),
                        existing_video_id: existing.id,
                        existing_file_path: existing.file_path,
                    });
                    continue;
                }
                Ok(h) => {
                    // File at the same path was replaced/re-exported on disk -> refresh metadata & hash in place
                    let meta_path = raw_path.clone();
                    let meta = tokio::task::spawn_blocking(move || {
                        file_scanner::extract_video_metadata_optional(&meta_path)
                    })
                    .await
                    .unwrap_or_default();
                    let now = Utc::now().to_rfc3339();
                    video_repo::update_file_content_metadata(
                        ctx.db.pool(),
                        &existing.id,
                        h.bytes_read as i64,
                        &h.sha256,
                        meta.duration_seconds,
                        meta.width,
                        meta.height,
                        meta.format_name.as_deref(),
                        &now,
                    )
                    .await?;
                    existing.file_size = h.bytes_read as i64;
                    existing.sha256 = h.sha256;
                    existing.duration_seconds = meta.duration_seconds;
                    existing.width = meta.width;
                    existing.height = meta.height;
                    existing.format_name = meta.format_name;
                    existing.is_missing = false;
                    existing.updated_at = now;
                    imported.push(existing);
                    continue;
                }
                Err(e) => {
                    failures.push(ImportFailure {
                        file_path: abs_path,
                        code: "HASH_FAILED".to_string(),
                        message: e.to_string(),
                    });
                    continue;
                }
            }
        }

        // 2. Streaming SHA-256 hash (does not load file into RAM)
        let hash_res = match hashing::compute_sha256_async(raw_path.clone(), check_stability).await {
            Ok(h) => h,
            Err(e) => {
                failures.push(ImportFailure {
                    file_path: abs_path,
                    code: "HASH_FAILED".to_string(),
                    message: e.to_string(),
                });
                continue;
            }
        };

        // 3. Content duplicate detection (same SHA-256 in different folder or different filename)
        let same_hash = video_repo::find_by_sha256(ctx.db.pool(), &hash_res.sha256).await?;
        for existing in &same_hash {
            duplicate_content_warnings.push(DuplicateWarning {
                file_path: abs_path.clone(),
                reason: "identical_content_sha256".to_string(),
                existing_video_id: existing.id.clone(),
                existing_file_path: existing.file_path.clone(),
            });
        }

        // 4. Optional FFprobe metadata (non-blocking thread pool, never blocks or fails import)
        let meta_path = raw_path.clone();
        let meta = tokio::task::spawn_blocking(move || {
            file_scanner::extract_video_metadata_optional(&meta_path)
        })
        .await
        .unwrap_or_default();

        let filename = raw_path
            .file_name()
            .and_then(|n| n.to_str())
            .unwrap_or_default()
            .to_string();
        let normalized_stem = file_scanner::normalize_stem(&raw_path);
        let extension = raw_path
            .extension()
            .and_then(|e| e.to_str())
            .unwrap_or_default()
            .to_ascii_lowercase();
        let now = Utc::now().to_rfc3339();

        let record = VideoRecord {
            id: Uuid::new_v4().to_string(),
            filename,
            normalized_stem,
            file_path: abs_path,
            file_size: hash_res.bytes_read as i64,
            sha256: hash_res.sha256,
            extension,
            duration_seconds: meta.duration_seconds,
            width: meta.width,
            height: meta.height,
            format_name: meta.format_name,
            status: "imported".to_string(),
            is_missing: false,
            approved_description: None,
            approved_title: None,
            imported_at: now.clone(),
            updated_at: now,
        };

        if let Err(e) = video_repo::insert(ctx.db.pool(), &record).await {
            failures.push(ImportFailure {
                file_path: record.file_path,
                code: "DB_INSERT_FAILED".to_string(),
                message: e.to_string(),
            });
            continue;
        }

        ctx.events.emit(
            "VIDEO_IMPORTED",
            json!({
                "video_id": record.id,
                "filename": record.filename,
                "sha256": record.sha256,
                "file_size": record.file_size
            }),
        );
        imported.push(record);
    }

    let (captions_matched, captions_missing, captions_orphan) = if auto_match_captions {
        let report = caption_service::match_captions_in_directory(ctx, None, false).await?;
        (
            report.matched + report.manually_assigned,
            report.missing_caption,
            report.orphan_caption,
        )
    } else {
        (0, 0, 0)
    };

    let summary = ImportSummary {
        batch_id: batch_id.clone(),
        imported,
        duplicates_skipped,
        duplicate_content_warnings,
        failures,
        captions_matched,
        captions_missing,
        captions_orphan,
    };

    ctx.events.emit(
        "IMPORT_COMPLETED",
        json!({
            "batch_id": batch_id,
            "imported_count": summary.imported.len(),
            "duplicates_skipped": summary.duplicates_skipped.len(),
            "failures": summary.failures.len()
        }),
    );

    Ok(summary)
}

/// Scans a folder for videos (and sidecar captions) and imports them cleanly.
pub async fn import_folder(
    ctx: &AppContext,
    folder_path: &Path,
    recursive: bool,
    auto_match_captions: bool,
) -> Result<ImportSummary, ServiceError> {
    let (video_paths, _txt_paths) = file_scanner::scan_directory(folder_path, recursive)
        .map_err(|e| ServiceError::Validation(e.to_string()))?;

    let mut summary = import_video_files(
        ctx,
        video_paths,
        &folder_path.to_string_lossy(),
        false,
        false,
    )
    .await?;

    if auto_match_captions {
        let report =
            caption_service::match_captions_in_directory(ctx, Some(folder_path), recursive).await?;
        summary.captions_matched = report.matched + report.manually_assigned;
        summary.captions_missing = report.missing_caption;
        summary.captions_orphan = report.orphan_caption;
    }

    Ok(summary)
}
