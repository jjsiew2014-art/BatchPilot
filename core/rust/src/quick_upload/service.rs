use crate::file_scanner::canonical_path_string;
use crate::models::{ApproveDescriptionInput, SaveDescriptionVersionInput};
use crate::quick_upload::models::{
    ChannelPlaylistRecord, CreateTagTemplateInput, QuickUploadDraftRecord,
    SaveQuickUploadDraftInput, SubmitQuickBatchInput, TagTemplateRecord, UpdateTagTemplateInput,
    UpsertChannelPlaylistsInput,
};
use crate::quick_upload::repo;
use crate::repositories::{
    channel_repo, description_repo, description_v2_repo, video_repo, writing_profile_repo,
};
use crate::scheduler::models::{ChannelScheduleProfile, CreatePublicationInput};
use crate::scheduler::{repo as sched_repo, service as sched_service};
use crate::services::{
    channel_service, description_v2_service, video_service, AppContext, ServiceError,
};
use crate::upload::models::{AssignThumbnailInput, CreateUploadTaskV4Input, UploadTaskV4View};
use crate::upload::service as upload_service;
use chrono::Utc;
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use uuid::Uuid;

pub async fn get_channel_quick_context(
    ctx: &AppContext,
    channel_id: &str,
) -> Result<Value, ServiceError> {
    let channel = channel_service::get_channel(ctx, channel_id).await?;
    let now = Utc::now().to_rfc3339();
    let upload_settings = upload_service::get_channel_upload_settings(ctx, channel_id).await?;
    let schedule_profile = sched_repo::get_channel_profile(ctx.db.pool(), channel_id)
        .await?
        .unwrap_or_else(|| ChannelScheduleProfile::default_for_channel(channel_id, &now));
    let writing_profile = writing_profile_repo::get_by_channel(ctx.db.pool(), channel_id).await?;
    let browser_profile = upload_service::get_browser_profile_info(ctx, channel_id).await?;

    // Channel-specific templates + global templates (strictly exclude other channels' private templates)
    let all_tpls = description_repo::list_templates(ctx.db.pool(), None).await?;
    let description_templates: Vec<_> = all_tpls
        .into_iter()
        .filter(|t| {
            t.channel_id
                .as_deref()
                .map(|cid| cid == channel_id)
                .unwrap_or(true)
        })
        .collect();

    let tag_templates = repo::list_tag_templates(ctx.db.pool(), Some(channel_id)).await?;
    let playlists = repo::list_channel_playlists(ctx.db.pool(), channel_id).await?;

    Ok(json!({
        "channel": channel,
        "browser_profile": browser_profile,
        "upload_settings": upload_settings,
        "schedule_profile": schedule_profile,
        "writing_profile": writing_profile,
        "description_templates": description_templates,
        "tag_templates": tag_templates,
        "playlists": playlists
    }))
}

pub async fn create_tag_template(
    ctx: &AppContext,
    input: CreateTagTemplateInput,
) -> Result<TagTemplateRecord, ServiceError> {
    let name = input.name.trim().to_string();
    if name.is_empty() {
        return Err(ServiceError::Validation(
            "Tag template name cannot be empty".to_string(),
        ));
    }
    let cleaned_tags: Vec<String> = input
        .tags
        .into_iter()
        .map(|t| t.trim().to_string())
        .filter(|t| !t.is_empty())
        .collect();
    if cleaned_tags.is_empty() {
        return Err(ServiceError::Validation(
            "Tag template must contain at least one tag".to_string(),
        ));
    }
    if let Some(ref cid) = input.channel_id {
        let _ = channel_repo::get_by_id(ctx.db.pool(), cid)
            .await?
            .ok_or_else(|| ServiceError::NotFound(format!("Channel not found: {cid}")))?;
    }

    let now = Utc::now().to_rfc3339();
    let rec = TagTemplateRecord {
        id: Uuid::new_v4().to_string(),
        name,
        channel_id: input.channel_id,
        tags_json: serde_json::to_string(&cleaned_tags).unwrap_or_else(|_| "[]".to_string()),
        notes: input.notes,
        created_at: now.clone(),
        updated_at: now,
    };
    repo::insert_tag_template(ctx.db.pool(), &rec).await?;
    Ok(rec)
}

pub async fn update_tag_template(
    ctx: &AppContext,
    input: UpdateTagTemplateInput,
) -> Result<TagTemplateRecord, ServiceError> {
    let mut rec = repo::get_tag_template(ctx.db.pool(), &input.id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Tag template not found: {}", input.id)))?;

    if let Some(n) = input.name {
        let tr = n.trim().to_string();
        if !tr.is_empty() {
            rec.name = tr;
        }
    }
    if let Some(tags) = input.tags {
        let cleaned: Vec<String> = tags
            .into_iter()
            .map(|t| t.trim().to_string())
            .filter(|t| !t.is_empty())
            .collect();
        rec.tags_json = serde_json::to_string(&cleaned).unwrap_or_else(|_| "[]".to_string());
    }
    if input.channel_id.is_some() {
        rec.channel_id = input.channel_id;
    }
    if let Some(notes) = input.notes {
        rec.notes = notes;
    }
    rec.updated_at = Utc::now().to_rfc3339();
    repo::update_tag_template(ctx.db.pool(), &rec).await?;
    Ok(rec)
}

pub async fn upsert_channel_playlists(
    ctx: &AppContext,
    input: UpsertChannelPlaylistsInput,
) -> Result<Vec<ChannelPlaylistRecord>, ServiceError> {
    let _ = channel_repo::get_by_id(ctx.db.pool(), &input.channel_id)
        .await?
        .ok_or_else(|| {
            ServiceError::NotFound(format!("Channel not found: {}", input.channel_id))
        })?;
    let now = Utc::now().to_rfc3339();

    let valid_entries: Vec<_> = input
        .playlists
        .into_iter()
        .filter(|e| !e.title.trim().is_empty())
        .collect();

    if input.replace_synced {
        sqlx::query("DELETE FROM channel_playlists WHERE channel_id = ?")
            .bind(&input.channel_id)
            .execute(ctx.db.pool())
            .await?;
    } else if input.prepend && !valid_entries.is_empty() {
        repo::shift_channel_playlist_sort_orders(
            ctx.db.pool(),
            &input.channel_id,
            valid_entries.len() as i64,
        )
        .await?;
    }

    for (idx, entry) in valid_entries.into_iter().enumerate() {
        let title = entry.title.trim().to_string();
        let sort_order = if input.replace_synced || input.prepend {
            idx as i64
        } else {
            entry.sort_order.unwrap_or(idx as i64)
        };
        let rec = ChannelPlaylistRecord {
            id: Uuid::new_v4().to_string(),
            channel_id: input.channel_id.clone(),
            youtube_playlist_id: entry.youtube_playlist_id,
            title,
            visibility: entry.visibility,
            source: if entry.source == "studio_created" {
                "studio_created".to_string()
            } else {
                "studio_synced".to_string()
            },
            sort_order,
            last_synced_at: now.clone(),
            created_at: now.clone(),
            updated_at: now.clone(),
        };
        repo::upsert_channel_playlist(ctx.db.pool(), &rec).await?;
    }

    Ok(repo::list_channel_playlists(ctx.db.pool(), &input.channel_id).await?)
}

pub async fn save_draft(
    ctx: &AppContext,
    input: SaveQuickUploadDraftInput,
) -> Result<QuickUploadDraftRecord, ServiceError> {
    let now = Utc::now().to_rfc3339();
    let existing = if let Some(ref did) = input.id {
        repo::get_draft(ctx.db.pool(), did).await?
    } else {
        None
    };
    let kind = match input.kind.trim().to_ascii_lowercase().as_str() {
        "preset" => "preset".to_string(),
        _ => "draft".to_string(),
    };
    let status = if kind == "preset" {
        "draft".to_string()
    } else {
        match input.status.as_str() {
            "submitted" => "submitted".to_string(),
            "archived" => "archived".to_string(),
            _ => "draft".to_string(),
        }
    };
    let is_pinned = input
        .is_pinned
        .unwrap_or_else(|| existing.as_ref().map(|d| d.is_pinned).unwrap_or(false));
    let use_count = existing.as_ref().map(|d| d.use_count).unwrap_or(0);
    let last_used_at = existing.as_ref().and_then(|d| d.last_used_at.clone());
    let rec = QuickUploadDraftRecord {
        id: existing
            .as_ref()
            .map(|d| d.id.clone())
            .or_else(|| input.id.filter(|s| !s.trim().is_empty()))
            .unwrap_or_else(|| Uuid::new_v4().to_string()),
        name: if input.name.trim().is_empty() {
            format!("Quick Upload Batch {}", &now[..10])
        } else {
            input.name.trim().to_string()
        },
        folder_path: input.folder_path,
        channel_id: input.channel_id,
        config_json: input.config_json.to_string(),
        items_json: input.items_json.to_string(),
        status,
        kind,
        category: input.category.trim().to_string(),
        notes: input.notes.trim().to_string(),
        is_pinned,
        use_count,
        last_used_at,
        created_at: existing.map(|d| d.created_at).unwrap_or_else(|| now.clone()),
        updated_at: now,
    };
    repo::upsert_draft(ctx.db.pool(), &rec).await?;
    Ok(rec)
}

pub async fn submit_quick_upload_batch(
    ctx: &AppContext,
    input: SubmitQuickBatchInput,
) -> Result<Value, ServiceError> {
    if input.quick_batch_id.trim().is_empty() {
        return Err(ServiceError::Validation(
            "quick_batch_id is required for idempotent batch submission".to_string(),
        ));
    }
    if input.items.is_empty() {
        return Err(ServiceError::Validation(
            "At least one video item is required to submit a batch".to_string(),
        ));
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

    let mut created_tasks: Vec<UploadTaskV4View> = Vec::with_capacity(input.items.len());
    let mut created_schedules: Vec<Value> = Vec::new();
    let mut item_errors: Vec<Value> = Vec::new();

    for item in &input.items {
        let p = PathBuf::from(item.video_path.trim());
        if !p.is_file() {
            item_errors.push(json!({
                "item_key": item.item_key,
                "video_path": item.video_path,
                "error": format!("Video file missing on disk: {}", item.video_path)
            }));
            continue;
        }
        let canon = canonical_path_string(&p);

        // 0. Pre-validate item inputs BEFORE touching `videos` table so invalid items never leave stale library rows
        if let Some(ref tp) = item
            .thumbnail_path
            .as_deref()
            .map(str::trim)
            .filter(|s| !s.is_empty())
        {
            if !Path::new(tp).is_file() {
                item_errors.push(json!({
                    "item_key": item.item_key,
                    "error": format!("Assigned thumbnail file missing: {tp}")
                }));
                continue;
            }
        }
        if item.description_source != "none"
            && item.description_source != "approved"
            && item.description.trim().is_empty()
        {
            let fname = p
                .file_name()
                .and_then(|n| n.to_str())
                .unwrap_or(&item.video_path);
            item_errors.push(json!({
                "item_key": item.item_key,
                "error": format!("Description is empty for '{}' (never silently replaced with empty text).", fname)
            }));
            continue;
        }

        // 1. Resolve existing video row (refreshing hash/metadata if overwritten on disk) or import via Rust importer
        let video_rec = if let Some(mut existing_by_path) =
            video_repo::find_by_file_path(ctx.db.pool(), &canon).await?
        {
            let disk_len = std::fs::metadata(&p).map(|m| m.len() as i64).unwrap_or(-1);
            if disk_len != existing_by_path.file_size {
                if let Ok(h) = crate::hashing::compute_sha256_async(p.clone(), false).await {
                    if h.sha256 != existing_by_path.sha256 || (h.bytes_read as i64) != existing_by_path.file_size {
                        let meta_path = p.clone();
                        let meta = tokio::task::spawn_blocking(move || {
                            crate::file_scanner::extract_video_metadata_optional(&meta_path)
                        })
                        .await
                        .unwrap_or_default();
                        let now = Utc::now().to_rfc3339();
                        video_repo::update_file_content_metadata(
                            ctx.db.pool(),
                            &existing_by_path.id,
                            h.bytes_read as i64,
                            &h.sha256,
                            meta.duration_seconds,
                            meta.width,
                            meta.height,
                            meta.format_name.as_deref(),
                            &now,
                        )
                        .await?;
                        existing_by_path.file_size = h.bytes_read as i64;
                        existing_by_path.sha256 = h.sha256;
                        existing_by_path.duration_seconds = meta.duration_seconds;
                        existing_by_path.width = meta.width;
                        existing_by_path.height = meta.height;
                        existing_by_path.format_name = meta.format_name;
                        existing_by_path.is_missing = false;
                        existing_by_path.updated_at = now;
                    }
                }
            }
            existing_by_path
        } else {
            let summary =
                video_service::import_video_files(ctx, vec![p.clone()], "Quick Upload", true, false)
                    .await?;
            if let Some(first_imp) = summary.imported.into_iter().next() {
                first_imp
            } else if let Some(first_dup) = summary
                .duplicates_skipped
                .into_iter()
                .chain(summary.duplicate_content_warnings.into_iter())
                .next()
            {
                video_repo::find_by_id(ctx.db.pool(), &first_dup.existing_video_id)
                    .await?
                    .ok_or_else(|| {
                        ServiceError::NotFound(format!(
                            "Existing duplicate video not found: {}",
                            first_dup.existing_video_id
                        ))
                    })?
            } else {
                let msg = summary
                    .failures
                    .first()
                    .map(|f| f.message.clone())
                    .unwrap_or_else(|| "Failed importing video file".to_string());
                item_errors.push(json!({
                    "item_key": item.item_key,
                    "video_path": item.video_path,
                    "error": msg
                }));
                continue;
            }
        };

        // 2. Idempotency check BEFORE mutating downstream records if task already exists for this batch
        if let Some(existing_task) = crate::upload::repo::find_task_by_quick_batch(
            ctx.db.pool(),
            input.quick_batch_id.trim(),
            &video_rec.id,
            &channel.id,
        )
        .await?
        {
            created_tasks.push(existing_task);
            continue;
        }

        // 3. Assign optional thumbnail asset cleanly via existing Phase 4 validator
        let mut thumbnail_asset_id: Option<String> = None;
        if let Some(ref tp) = item
            .thumbnail_path
            .as_deref()
            .map(str::trim)
            .filter(|s| !s.is_empty())
        {
            let tp_path = Path::new(tp);
            if !tp_path.is_file() {
                item_errors.push(json!({
                    "item_key": item.item_key,
                    "error": format!("Assigned thumbnail file missing: {tp}")
                }));
                continue;
            }
            let thumb_rec = upload_service::assign_thumbnail(
                ctx,
                AssignThumbnailInput {
                    video_id: video_rec.id.clone(),
                    file_path: canonical_path_string(tp_path),
                    mime_type: None,
                    width: None,
                    height: None,
                    is_valid: Some(true),
                    validation_message: Some("Validated via Quick Upload".to_string()),
                    is_manual: true,
                },
            )
            .await?;
            thumbnail_asset_id = Some(thumb_rec.id);
        }

        // 4. Resolve & persist per-(video, channel) approved description + preserve Description Version ID
        let mut resolved_version_id = item
            .description_version_id
            .clone()
            .filter(|s| !s.trim().is_empty());
        let mut resolved_description = item.description.clone();

        if item.description_source == "none" && resolved_description.trim().is_empty() {
            resolved_version_id = None;
            resolved_description = String::new();
        } else if item.description_source == "approved" {
            let dv = description_v2_repo::get_view_by_video_channel(
                ctx.db.pool(),
                &video_rec.id,
                &channel.id,
            )
            .await?;
            match dv {
                Some(ref view) if view.status == "approved" => {
                    if resolved_version_id.is_none() {
                        resolved_version_id = view.approved_version_id.clone();
                    }
                    if resolved_description.trim().is_empty() {
                        resolved_description = view.approved_content.clone().unwrap_or_default();
                    }
                }
                _ => {
                    item_errors.push(json!({
                        "item_key": item.item_key,
                        "error": format!("No approved Description exists for '{}' on channel '{}'", video_rec.filename, channel.name)
                    }));
                    continue;
                }
            }
        } else {
            if resolved_description.trim().is_empty() {
                item_errors.push(json!({
                    "item_key": item.item_key,
                    "error": format!("Description is empty for '{}' (never silently replaced with empty text).", video_rec.filename)
                }));
                continue;
            }
            let src_type = if item.description_source == "template" {
                "TEMPLATE_GENERATED"
            } else {
                "MANUAL_EDIT"
            };
            let (_view, ver) = description_v2_service::save_version(
                ctx,
                SaveDescriptionVersionInput {
                    video_id: video_rec.id.clone(),
                    channel_id: channel.id.clone(),
                    content: resolved_description.clone(),
                    source_type: src_type.to_string(),
                    provider_id: None,
                    provider_name: None,
                    model_name: None,
                    prompt_preset_id: None,
                    template_id: item.template_id.clone(),
                    prompt_resolved: None,
                    duration_ms: None,
                    prompt_tokens: None,
                    completion_tokens: None,
                    total_tokens: None,
                    finish_reason: None,
                    title_input: Some(item.title.clone()),
                    artist_input: None,
                    album_input: None,
                    year_input: None,
                    custom_text: None,
                    confirm_overwrite_approved: true,
                },
            )
            .await?;
            let _approved = description_v2_service::approve_description(
                ctx,
                ApproveDescriptionInput {
                    video_id: video_rec.id.clone(),
                    channel_id: channel.id.clone(),
                    version_id: Some(ver.id.clone()),
                },
            )
            .await?;
            resolved_version_id = Some(ver.id);
        }

        // 5. Persist linked Phase 3 ScheduledPublication for BOTH scheduled and direct-publish items
        //    so Publishing Calendar stays in sync for every published video.
        let now_sup = Utc::now().to_rfc3339();
        sqlx::query(
            "UPDATE scheduled_publications
             SET status = 'cancelled', updated_at = ?
             WHERE video_id = ?
               AND channel_id = ?
               AND status NOT IN ('cancelled')
               AND (
                   status IN ('execution_failed', 'requires_attention')
                   OR (
                       notes LIKE 'Quick Upload batch %'
                       AND NOT EXISTS (
                           SELECT 1 FROM upload_tasks ut
                           WHERE ut.scheduled_publication_id = scheduled_publications.id
                             AND ut.upload_stage NOT IN ('failed', 'cancelled')
                       )
                   )
               )",
        )
        .bind(&now_sup)
        .bind(&video_rec.id)
        .bind(&channel.id)
        .execute(ctx.db.pool())
        .await?;

        let scheduled_pub_id: Option<String> = if item.visibility == "scheduled" {
            match sched_service::create_publication(
                ctx,
                CreatePublicationInput {
                    video_id: video_rec.id.clone(),
                    channel_id: channel.id.clone(),
                    title: Some(item.title.clone()),
                    local_datetime: item.scheduled_local_datetime.clone(),
                    scheduled_at_utc: item.scheduled_publish_utc.clone(),
                    timezone: item.scheduled_timezone.clone(),
                    visibility: Some("public".to_string()),
                    publishing_mode: Some("scheduled".to_string()),
                    notes: format!("Quick Upload batch {}", input.quick_batch_id),
                    allow_duplicate: item.allow_reupload,
                    force_save_with_warnings: true,
                },
            )
            .await
            {
                Ok((pub_view, _outcome)) => {
                    created_schedules.push(serde_json::to_value(&pub_view).unwrap());
                    Some(pub_view.id)
                }
                Err(err) => {
                    item_errors.push(json!({
                        "item_key": item.item_key,
                        "error": format!("Failed to schedule '{}' on '{}': {}", video_rec.filename, channel.name, err)
                    }));
                    continue;
                }
            }
        } else {
            let notes_str = format!("Quick Upload batch {}", input.quick_batch_id);
            match sched_service::create_immediate_publication(
                ctx,
                &video_rec.id,
                &channel.id,
                Some(&item.title),
                &item.visibility,
                item.scheduled_timezone.as_deref(),
                &notes_str,
                item.allow_reupload,
                "execution_pending",
            )
            .await
            {
                Ok(pub_view) => {
                    created_schedules.push(serde_json::to_value(&pub_view).unwrap());
                    Some(pub_view.id)
                }
                Err(err) => {
                    item_errors.push(json!({
                        "item_key": item.item_key,
                        "error": format!("Failed to register calendar entry for '{}' on '{}': {}", video_rec.filename, channel.name, err)
                    }));
                    continue;
                }
            }
        };

        // 6. Create authoritative Phase 4 Upload Task preserving all metadata, playlist, audience, tags & SRT
        let task = upload_service::create_upload_task_v4(
            ctx,
            CreateUploadTaskV4Input {
                video_id: video_rec.id.clone(),
                channel_id: channel.id.clone(),
                scheduled_publication_id: scheduled_pub_id,
                description_version_id: resolved_version_id,
                thumbnail_asset_id,
                title: Some(item.title.clone()),
                description: Some(resolved_description),
                visibility: Some(item.visibility.clone()),
                scheduled_publish_utc: item.scheduled_publish_utc.clone(),
                scheduled_timezone: item.scheduled_timezone.clone(),
                audience_setting: item.audience_setting.clone(),
                tags: item.tags.clone(),
                playlist_name: item.playlist_name.clone(),
                playlist_names: item.playlist_names.clone(),
                confirmation_mode: Some("automated_after_explicit_opt_in".to_string()),
                subtitle_file_path: item.subtitle_path.clone(),
                subtitle_language: Some(item.subtitle_language.clone()),
                subtitle_enabled: item.subtitle_enabled,
                set_as_premiere: item.visibility == "scheduled" && item.set_as_premiere,
                altered_content: item.altered_content.clone(),
                auto_upload_enabled: input.auto_upload_enabled,
                auto_upload_at_utc: if input.auto_upload_enabled {
                    input.auto_upload_at_utc.clone()
                } else {
                    None
                },
                auto_upload_timezone: if input.auto_upload_enabled {
                    input.auto_upload_timezone.clone()
                } else {
                    None
                },
                auto_upload_cooldown_min_sec: input.cooldown_min_sec,
                auto_upload_cooldown_max_sec: input.cooldown_max_sec,
                quick_batch_id: Some(input.quick_batch_id.trim().to_string()),
                is_simulated: item.is_simulated,
                allow_reupload: item.allow_reupload,
                max_retries: 3,
            },
        )
        .await?;
        created_tasks.push(task);
    }

    if let Some(ref did) = input.draft_id.as_deref().filter(|s| !s.trim().is_empty()) {
        let now = Utc::now().to_rfc3339();
        let _ = sqlx::query(
            "UPDATE quick_upload_drafts SET status = 'submitted', updated_at = ? WHERE id = ? AND kind = 'draft'",
        )
        .bind(&now)
        .bind(did)
        .execute(ctx.db.pool())
        .await;
    }

    if !created_tasks.is_empty() {
        ctx.events.emit(
            "QUICK_UPLOAD_BATCH_SUBMITTED",
            json!({
                "quick_batch_id": input.quick_batch_id,
                "channel_id": channel.id,
                "task_count": created_tasks.len(),
                "error_count": item_errors.len()
            }),
        );
    }

    Ok(json!({
        "quick_batch_id": input.quick_batch_id,
        "channel_id": channel.id,
        "tasks": created_tasks,
        "scheduled_publications": created_schedules,
        "errors": item_errors
    }))
}
