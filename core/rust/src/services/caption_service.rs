use crate::file_scanner::{self, is_caption_file};
use crate::models::{CaptionMatchReport, CaptionRecord};
use crate::repositories::{caption_repo, video_repo};
use crate::services::{AppContext, ServiceError};
use chrono::Utc;
use serde_json::json;
use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};
use uuid::Uuid;

pub async fn list_captions(
    ctx: &AppContext,
    status_filter: Option<&str>,
) -> Result<Vec<CaptionRecord>, ServiceError> {
    Ok(caption_repo::list_all(ctx.db.pool(), status_filter).await?)
}

/// Automatically matches `.txt` files against imported videos by exact normalized filename stem
/// within the same parent directory (or provided directory).
/// Never silently matches an unrelated TXT file to a video.
pub async fn match_captions_in_directory(
    ctx: &AppContext,
    directory: Option<&Path>,
    recursive: bool,
) -> Result<CaptionMatchReport, ServiceError> {
    let videos = video_repo::list_all_records(ctx.db.pool()).await?;
    let mut txt_files: Vec<PathBuf> = Vec::new();

    if let Some(dir) = directory {
        let (_, found_txt) = file_scanner::scan_directory(dir, recursive)
            .map_err(|e| ServiceError::Validation(e.to_string()))?;
        txt_files.extend(found_txt);
    } else {
        // Scan parent directories of all imported videos
        let mut parent_dirs: HashSet<PathBuf> = HashSet::new();
        for v in &videos {
            if let Some(parent) = Path::new(&v.file_path).parent() {
                if parent.exists() {
                    parent_dirs.insert(parent.to_path_buf());
                }
            }
        }
        for dir in parent_dirs {
            if let Ok((_, found_txt)) = file_scanner::scan_directory(&dir, false) {
                txt_files.extend(found_txt);
            }
        }
    }

    // Index videos by (canonical_parent_dir, normalized_stem) so same-stem files in different folders
    // never cross-match accidentally.
    let mut video_lookup: HashMap<(String, String), String> = HashMap::new();
    for v in &videos {
        let parent = Path::new(&v.file_path)
            .parent()
            .map(file_scanner::canonical_path_string)
            .unwrap_or_default();
        video_lookup.insert((parent, v.normalized_stem.clone()), v.id.clone());
    }

    let now = Utc::now().to_rfc3339();
    let mut matched_video_ids: HashSet<String> = HashSet::new();

    for txt_path in txt_files {
        let parsed = file_scanner::parse_caption_file(&txt_path);
        let parent = txt_path
            .parent()
            .map(file_scanner::canonical_path_string)
            .unwrap_or_default();
        let matched_video = video_lookup.get(&(parent, parsed.normalized_stem.clone())).cloned();

        let status = if parsed.is_invalid {
            "invalid_caption".to_string()
        } else if matched_video.is_none() {
            "orphan_caption".to_string()
        } else if parsed.is_empty {
            "empty_caption".to_string()
        } else {
            "matched".to_string()
        };

        if let Some(ref vid) = matched_video {
            // Respect manually assigned captions unless replaced explicitly
            if let Some(existing) = caption_repo::get_by_video_id(ctx.db.pool(), vid).await? {
                if existing.is_manual {
                    matched_video_ids.insert(vid.clone());
                    continue;
                }
            }
            caption_repo::clear_missing_markers_for_video(ctx.db.pool(), vid).await?;
            matched_video_ids.insert(vid.clone());
        }

        let rec = CaptionRecord {
            id: Uuid::new_v4().to_string(),
            video_id: matched_video.clone(),
            filename: parsed.filename,
            normalized_stem: parsed.normalized_stem,
            file_path: Some(parsed.file_path),
            encoding: parsed.encoding,
            line_ending: parsed.line_ending,
            content_preview: parsed.content_preview,
            full_content: parsed.full_content,
            status: status.clone(),
            is_manual: false,
            error_message: parsed.error_message,
            created_at: now.clone(),
            updated_at: now.clone(),
        };

        caption_repo::upsert_by_file_path(ctx.db.pool(), &rec).await?;

        if let Some(vid) = matched_video {
            ctx.events.emit(
                "CAPTION_MATCHED",
                json!({
                    "video_id": vid,
                    "caption_filename": rec.filename,
                    "status": status
                }),
            );
        }
    }

    // Record missing_caption markers for videos without any matched/manual caption
    for v in &videos {
        if matched_video_ids.contains(&v.id) {
            continue;
        }
        let existing = caption_repo::get_by_video_id(ctx.db.pool(), &v.id).await?;
        if existing.is_none() {
            let missing_rec = CaptionRecord {
                id: Uuid::new_v4().to_string(),
                video_id: Some(v.id.clone()),
                filename: format!("{}.txt", v.normalized_stem),
                normalized_stem: v.normalized_stem.clone(),
                file_path: None,
                encoding: "utf-8".to_string(),
                line_ending: "lf".to_string(),
                content_preview: String::new(),
                full_content: String::new(),
                status: "missing_caption".to_string(),
                is_manual: false,
                error_message: None,
                created_at: now.clone(),
                updated_at: now.clone(),
            };
            caption_repo::upsert_missing_for_video(ctx.db.pool(), &missing_rec).await?;
        }
    }

    build_match_report(ctx).await
}

/// Explicitly assigns or replaces a `.txt` caption file for a specific video.
pub async fn assign_caption_manually(
    ctx: &AppContext,
    video_id: &str,
    caption_path: &Path,
) -> Result<CaptionRecord, ServiceError> {
    let _video = video_repo::find_by_id(ctx.db.pool(), video_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Video not found: {video_id}")))?;

    if !caption_path.exists() || !caption_path.is_file() {
        return Err(ServiceError::Validation(format!(
            "Caption file does not exist: {}",
            caption_path.display()
        )));
    }
    if !is_caption_file(caption_path) {
        return Err(ServiceError::Validation(
            "Caption file must have a .txt extension".to_string(),
        ));
    }

    let parsed = file_scanner::parse_caption_file(caption_path);
    let status = if parsed.is_invalid {
        "invalid_caption".to_string()
    } else if parsed.is_empty {
        "empty_caption".to_string()
    } else {
        "manually_assigned".to_string()
    };

    let now = Utc::now().to_rfc3339();
    caption_repo::detach_video_captions(ctx.db.pool(), video_id).await?;

    let rec = CaptionRecord {
        id: Uuid::new_v4().to_string(),
        video_id: Some(video_id.to_string()),
        filename: parsed.filename,
        normalized_stem: parsed.normalized_stem,
        file_path: Some(parsed.file_path),
        encoding: parsed.encoding,
        line_ending: parsed.line_ending,
        content_preview: parsed.content_preview,
        full_content: parsed.full_content,
        status: status.clone(),
        is_manual: true,
        error_message: parsed.error_message,
        created_at: now.clone(),
        updated_at: now,
    };

    caption_repo::upsert_by_file_path(ctx.db.pool(), &rec).await?;

    ctx.events.emit(
        "CAPTION_MATCHED",
        json!({
            "video_id": video_id,
            "caption_filename": rec.filename,
            "status": status,
            "is_manual": true
        }),
    );

    Ok(rec)
}

async fn build_match_report(ctx: &AppContext) -> Result<CaptionMatchReport, ServiceError> {
    let captions = caption_repo::list_all(ctx.db.pool(), None).await?;
    let mut report = CaptionMatchReport {
        matched: 0,
        missing_caption: 0,
        empty_caption: 0,
        invalid_caption: 0,
        orphan_caption: 0,
        manually_assigned: 0,
        captions,
    };
    for c in &report.captions {
        match c.status.as_str() {
            "matched" => report.matched += 1,
            "missing_caption" => report.missing_caption += 1,
            "empty_caption" => report.empty_caption += 1,
            "invalid_caption" => report.invalid_caption += 1,
            "orphan_caption" => report.orphan_caption += 1,
            "manually_assigned" => report.manually_assigned += 1,
            _ => {}
        }
    }
    Ok(report)
}
