use crate::quick_upload::models::{
    CheckChannelDuplicatesInput, CreateTagTemplateInput, PreviewQuickBatchScheduleInput,
    SaveQuickUploadDraftInput, SubmitQuickBatchInput, ToggleDraftPinInput, UpdateTagTemplateInput,
    UpsertChannelPlaylistsInput,
};
use crate::quick_upload::{repo, scanner, scheduler_bridge, service};
use crate::services::{AppContext, ServiceError};
use serde::de::DeserializeOwned;
use serde_json::{json, Value};

pub async fn dispatch_quick_upload(
    ctx: &AppContext,
    command: &str,
    payload: Value,
) -> Result<Option<Value>, ServiceError> {
    let val = match command {
        "SCAN_QUICK_UPLOAD_FOLDER" => {
            let folder_path = required_str(&payload, "folder_path")?;
            let recursive = payload
                .get("recursive")
                .and_then(|v| v.as_bool())
                .unwrap_or(true);
            let stability_ms = payload
                .get("stability_ms")
                .and_then(|v| v.as_u64())
                .unwrap_or(300);
            let channel_id = payload
                .get("channel_id")
                .and_then(|v| v.as_str())
                .map(str::trim)
                .filter(|s| !s.is_empty());
            let summary = scanner::scan_quick_upload_folder_for_channel(
                ctx,
                &folder_path,
                recursive,
                stability_ms,
                channel_id,
            )
            .await?;
            serde_json::to_value(summary).unwrap()
        }
        "CHECK_QUICK_UPLOAD_CHANNEL_DUPLICATES" => {
            let input: CheckChannelDuplicatesInput = parse_payload(payload)?;
            let items = scanner::check_quick_upload_channel_duplicates(ctx, input).await?;
            json!({ "items": items })
        }
        "GET_CHANNEL_QUICK_CONTEXT" => {
            let channel_id = required_str(&payload, "channel_id")?;
            service::get_channel_quick_context(ctx, &channel_id).await?
        }

        // Tag Templates
        "LIST_TAG_TEMPLATES" => {
            let ch = payload.get("channel_id").and_then(|v| v.as_str());
            let list = repo::list_tag_templates(ctx.db.pool(), ch).await?;
            json!({ "tag_templates": list })
        }
        "CREATE_TAG_TEMPLATE" => {
            let input: CreateTagTemplateInput = parse_payload(payload)?;
            let rec = service::create_tag_template(ctx, input).await?;
            serde_json::to_value(rec).unwrap()
        }
        "UPDATE_TAG_TEMPLATE" => {
            let input: UpdateTagTemplateInput = parse_payload(payload)?;
            let rec = service::update_tag_template(ctx, input).await?;
            serde_json::to_value(rec).unwrap()
        }
        "DELETE_TAG_TEMPLATE" => {
            let id = required_str(&payload, "id")?;
            let deleted = repo::delete_tag_template(ctx.db.pool(), &id).await? > 0;
            json!({ "deleted": deleted, "id": id })
        }

        // Channel Playlists
        "LIST_CHANNEL_PLAYLISTS" => {
            let cid = required_str(&payload, "channel_id")?;
            let list = repo::list_channel_playlists(ctx.db.pool(), &cid).await?;
            json!({ "playlists": list })
        }
        "UPSERT_CHANNEL_PLAYLISTS" => {
            let input: UpsertChannelPlaylistsInput = parse_payload(payload)?;
            let list = service::upsert_channel_playlists(ctx, input).await?;
            json!({ "playlists": list })
        }

        // Quick Upload Drafts
        "LIST_QUICK_UPLOAD_DRAFTS" => {
            let list = repo::list_drafts(ctx.db.pool()).await?;
            json!({ "drafts": list })
        }
        "GET_QUICK_UPLOAD_DRAFT" => {
            let id = required_str(&payload, "id")?;
            let rec = repo::get_draft(ctx.db.pool(), &id)
                .await?
                .ok_or_else(|| ServiceError::NotFound(format!("Draft not found: {id}")))?;
            serde_json::to_value(rec).unwrap()
        }
        "SAVE_QUICK_UPLOAD_DRAFT" => {
            let input: SaveQuickUploadDraftInput = parse_payload(payload)?;
            let rec = service::save_draft(ctx, input).await?;
            serde_json::to_value(rec).unwrap()
        }
        "DELETE_QUICK_UPLOAD_DRAFT" => {
            let id = required_str(&payload, "id")?;
            let deleted = repo::delete_draft(ctx.db.pool(), &id).await? > 0;
            json!({ "deleted": deleted, "id": id })
        }
        "MARK_QUICK_UPLOAD_DRAFT_USED" => {
            let id = required_str(&payload, "id")?;
            let now = chrono::Utc::now().to_rfc3339();
            let rec = repo::mark_draft_used(ctx.db.pool(), &id, &now)
                .await?
                .ok_or_else(|| ServiceError::NotFound(format!("Draft/Preset not found: {id}")))?;
            serde_json::to_value(rec).unwrap()
        }
        "TOGGLE_QUICK_UPLOAD_DRAFT_PIN" => {
            let input: ToggleDraftPinInput = parse_payload(payload)?;
            let now = chrono::Utc::now().to_rfc3339();
            let rec = repo::set_draft_pinned(ctx.db.pool(), &input.id, input.is_pinned, &now)
                .await?
                .ok_or_else(|| {
                    ServiceError::NotFound(format!("Draft/Preset not found: {}", input.id))
                })?;
            serde_json::to_value(rec).unwrap()
        }

        // Schedule Preview & Idempotent Batch Submission
        "PREVIEW_QUICK_BATCH_SCHEDULE" => {
            let input: PreviewQuickBatchScheduleInput = parse_payload(payload)?;
            let preview = scheduler_bridge::preview_quick_batch_schedule(ctx, input).await?;
            serde_json::to_value(preview).unwrap()
        }
        "SUBMIT_QUICK_UPLOAD_BATCH" => {
            let input: SubmitQuickBatchInput = parse_payload(payload)?;
            service::submit_quick_upload_batch(ctx, input).await?
        }

        _ => return Ok(None),
    };

    Ok(Some(val))
}

fn parse_payload<T: DeserializeOwned>(payload: Value) -> Result<T, ServiceError> {
    serde_json::from_value(payload)
        .map_err(|e| ServiceError::Validation(format!("Invalid request payload: {e}")))
}

fn required_str(payload: &Value, field: &str) -> Result<String, ServiceError> {
    payload
        .get(field)
        .and_then(|v| v.as_str())
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(ToString::to_string)
        .ok_or_else(|| ServiceError::Validation(format!("Missing required string field '{field}'")))
}
