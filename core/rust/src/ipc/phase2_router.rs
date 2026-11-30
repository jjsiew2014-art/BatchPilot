use crate::models::{
    ApproveDescriptionInput, BatchApproveItem, CreateAiProviderInput, CreateDescriptionJobInput,
    CreatePromptPresetInput, RecordAiUsageInput, RestoreVersionInput, SaveDescriptionVersionInput,
    SetDescriptionStatusInput, TemplateExportItem, UpdateAiProviderInput, UpdateJobItemInput,
    UpdatePromptPresetInput, UpsertAiModelsInput, UpsertWritingProfileInput,
};
use crate::services::{
    ai_provider_service, batch_job_service, description_service, description_v2_service,
    prompt_service, writing_profile_service, AppContext, ServiceError,
};
use serde::de::DeserializeOwned;
use serde_json::{json, Value};

/// Dispatches all Phase 2 IPC commands (Templates v2, AI Providers & Models, Prompt Presets,
/// Channel Writing Profiles, Per-Channel Descriptions & Versions, and Batch Generation Jobs).
/// Returns `Ok(Some(value))` if handled, `Ok(None)` if command is not a Phase 2 command.
pub async fn dispatch_phase2(
    ctx: &AppContext,
    command: &str,
    payload: Value,
) -> Result<Option<Value>, ServiceError> {
    let val = match command {
        // --- Templates v2 ---
        "DUPLICATE_DESCRIPTION_TEMPLATE" => {
            let id = required_str(&payload, "id")?;
            let new_name = payload.get("new_name").and_then(|v| v.as_str());
            let tpl = description_service::duplicate_template(ctx, &id, new_name).await?;
            serde_json::to_value(tpl).unwrap()
        }
        "LIST_TEMPLATE_VERSIONS" => {
            let template_id = required_str(&payload, "template_id")?;
            let versions = description_service::list_template_versions(ctx, &template_id).await?;
            json!({ "versions": versions })
        }
        "EXPORT_DESCRIPTION_TEMPLATES" => {
            let items = description_service::export_templates(ctx).await?;
            json!({ "templates": items })
        }
        "IMPORT_DESCRIPTION_TEMPLATES" => {
            let raw = payload.get("templates").cloned().unwrap_or(json!([]));
            let items: Vec<TemplateExportItem> = parse_payload(raw)?;
            let created = description_service::import_templates(ctx, items).await?;
            json!({ "imported": created })
        }

        // --- AI Providers & Models ---
        "LIST_AI_PROVIDERS" => {
            let list = ai_provider_service::list_providers(ctx).await?;
            json!({ "providers": list })
        }
        "GET_AI_PROVIDER" => {
            let id = required_str(&payload, "id")?;
            let p = ai_provider_service::get_provider(ctx, &id).await?;
            serde_json::to_value(p).unwrap()
        }
        "CREATE_AI_PROVIDER" => {
            let input: CreateAiProviderInput = parse_payload(payload)?;
            let p = ai_provider_service::create_provider(ctx, input).await?;
            serde_json::to_value(p).unwrap()
        }
        "UPDATE_AI_PROVIDER" => {
            let input: UpdateAiProviderInput = parse_payload(payload)?;
            let p = ai_provider_service::update_provider(ctx, input).await?;
            serde_json::to_value(p).unwrap()
        }
        "DELETE_AI_PROVIDER" => {
            let id = required_str(&payload, "id")?;
            let deleted = ai_provider_service::delete_provider(ctx, &id).await?;
            json!({ "deleted": deleted, "id": id })
        }
        "UPDATE_AI_PROVIDER_TEST_STATUS" => {
            let id = required_str(&payload, "id")?;
            let status = required_str(&payload, "status")?;
            let message = payload.get("message").and_then(|v| v.as_str()).unwrap_or("");
            let p = ai_provider_service::update_test_status(ctx, &id, &status, message).await?;
            serde_json::to_value(p).unwrap()
        }
        "UPSERT_AI_MODELS" => {
            let input: UpsertAiModelsInput = parse_payload(payload)?;
            let models = ai_provider_service::upsert_models(ctx, input).await?;
            json!({ "models": models })
        }
        "LIST_AI_MODELS" => {
            let provider_id = payload.get("provider_id").and_then(|v| v.as_str());
            let models = ai_provider_service::list_models(ctx, provider_id).await?;
            json!({ "models": models })
        }
        "RECORD_AI_USAGE" => {
            let input: RecordAiUsageInput = parse_payload(payload)?;
            let log = ai_provider_service::record_usage(ctx, input).await?;
            serde_json::to_value(log).unwrap()
        }
        "LIST_AI_USAGE_LOGS" => {
            let limit = payload.get("limit").and_then(|v| v.as_i64()).unwrap_or(100);
            let logs = ai_provider_service::list_usage_logs(ctx, limit).await?;
            json!({ "logs": logs })
        }

        // --- Prompt Presets ---
        "LIST_PROMPT_PRESETS" => {
            let channel_id = payload.get("channel_id").and_then(|v| v.as_str());
            let presets = prompt_service::list_presets(ctx, channel_id).await?;
            json!({ "presets": presets })
        }
        "GET_PROMPT_PRESET" => {
            let id = required_str(&payload, "id")?;
            let p = prompt_service::get_preset(ctx, &id).await?;
            serde_json::to_value(p).unwrap()
        }
        "CREATE_PROMPT_PRESET" => {
            let input: CreatePromptPresetInput = parse_payload(payload)?;
            let p = prompt_service::create_preset(ctx, input).await?;
            serde_json::to_value(p).unwrap()
        }
        "UPDATE_PROMPT_PRESET" => {
            let input: UpdatePromptPresetInput = parse_payload(payload)?;
            let p = prompt_service::update_preset(ctx, input).await?;
            serde_json::to_value(p).unwrap()
        }
        "DUPLICATE_PROMPT_PRESET" => {
            let id = required_str(&payload, "id")?;
            let new_name = payload.get("new_name").and_then(|v| v.as_str());
            let p = prompt_service::duplicate_preset(ctx, &id, new_name).await?;
            serde_json::to_value(p).unwrap()
        }
        "DELETE_PROMPT_PRESET" => {
            let id = required_str(&payload, "id")?;
            let deleted = prompt_service::delete_preset(ctx, &id).await?;
            json!({ "deleted": deleted, "id": id })
        }
        "LIST_PROMPT_PRESET_VERSIONS" => {
            let preset_id = required_str(&payload, "preset_id")?;
            let versions = prompt_service::list_preset_versions(ctx, &preset_id).await?;
            json!({ "versions": versions })
        }

        // --- Channel Writing Profiles ---
        "GET_CHANNEL_WRITING_PROFILE" => {
            let channel_id = required_str(&payload, "channel_id")?;
            let profile = writing_profile_service::get_profile(ctx, &channel_id).await?;
            serde_json::to_value(profile).unwrap()
        }
        "LIST_CHANNEL_WRITING_PROFILES" => {
            let profiles = writing_profile_service::list_profiles(ctx).await?;
            json!({ "profiles": profiles })
        }
        "UPSERT_CHANNEL_WRITING_PROFILE" => {
            let input: UpsertWritingProfileInput = parse_payload(payload)?;
            let profile = writing_profile_service::upsert_profile(ctx, input).await?;
            serde_json::to_value(profile).unwrap()
        }

        // --- Per-Channel Descriptions, Approval & Version History ---
        "LIST_VIDEO_DESCRIPTIONS" => {
            let channel_id = payload.get("channel_id").and_then(|v| v.as_str());
            let status = payload.get("status").and_then(|v| v.as_str());
            let search = payload.get("search").and_then(|v| v.as_str());
            let limit = payload.get("limit").and_then(|v| v.as_i64()).unwrap_or(200);
            let offset = payload.get("offset").and_then(|v| v.as_i64()).unwrap_or(0);
            let list = description_v2_service::list_video_descriptions(
                ctx, channel_id, status, search, limit, offset,
            )
            .await?;
            json!({ "descriptions": list })
        }
        "GET_VIDEO_DESCRIPTION" => {
            let video_id = required_str(&payload, "video_id")?;
            let channel_id = required_str(&payload, "channel_id")?;
            let view =
                description_v2_service::get_video_description(ctx, &video_id, &channel_id).await?;
            json!({ "description": view })
        }
        "SET_DESCRIPTION_STATUS" => {
            let input: SetDescriptionStatusInput = parse_payload(payload)?;
            let view = description_v2_service::set_status(ctx, input).await?;
            serde_json::to_value(view).unwrap()
        }
        "SAVE_DESCRIPTION_VERSION" => {
            let input: SaveDescriptionVersionInput = parse_payload(payload)?;
            let (view, version) = description_v2_service::save_version(ctx, input).await?;
            json!({ "description": view, "version": version })
        }
        "APPROVE_DESCRIPTION" => {
            let input: ApproveDescriptionInput = parse_payload(payload)?;
            let view = description_v2_service::approve_description(ctx, input).await?;
            serde_json::to_value(view).unwrap()
        }
        "BATCH_APPROVE_DESCRIPTIONS" => {
            let confirmed = payload
                .get("confirmed")
                .and_then(|v| v.as_bool())
                .unwrap_or(false);
            let raw_items = payload.get("items").cloned().unwrap_or(json!([]));
            let items: Vec<BatchApproveItem> = parse_payload(raw_items)?;
            let approved = description_v2_service::batch_approve(ctx, items, confirmed).await?;
            json!({ "approved": approved })
        }
        "REJECT_DESCRIPTION_DRAFT" => {
            let video_id = required_str(&payload, "video_id")?;
            let channel_id = required_str(&payload, "channel_id")?;
            let reason = payload
                .get("reason")
                .and_then(|v| v.as_str())
                .map(ToString::to_string);
            let view =
                description_v2_service::reject_draft(ctx, &video_id, &channel_id, reason).await?;
            serde_json::to_value(view).unwrap()
        }
        "LIST_DESCRIPTION_VERSIONS" => {
            let video_id = required_str(&payload, "video_id")?;
            let channel_id = required_str(&payload, "channel_id")?;
            let versions =
                description_v2_service::list_versions(ctx, &video_id, &channel_id).await?;
            json!({ "versions": versions })
        }
        "RESTORE_DESCRIPTION_VERSION" => {
            let input: RestoreVersionInput = parse_payload(payload)?;
            let (view, version) = description_v2_service::restore_version(ctx, input).await?;
            json!({ "description": view, "version": version })
        }

        // --- Batch Generation Jobs ---
        "CREATE_DESCRIPTION_JOB" => {
            let input: CreateDescriptionJobInput = parse_payload(payload)?;
            let detail = batch_job_service::create_job(ctx, input).await?;
            serde_json::to_value(detail).unwrap()
        }
        "LIST_DESCRIPTION_JOBS" => {
            let jobs = batch_job_service::list_jobs(ctx).await?;
            json!({ "jobs": jobs })
        }
        "GET_DESCRIPTION_JOB" => {
            let id = required_str(&payload, "id")?;
            let detail = batch_job_service::get_job_detail(ctx, &id).await?;
            serde_json::to_value(detail).unwrap()
        }
        "UPDATE_DESCRIPTION_JOB_STATUS" => {
            let id = required_str(&payload, "id")?;
            let status = required_str(&payload, "status")?;
            let job = batch_job_service::update_job_status(ctx, &id, &status).await?;
            serde_json::to_value(job).unwrap()
        }
        "UPDATE_DESCRIPTION_JOB_ITEM" => {
            let input: UpdateJobItemInput = parse_payload(payload)?;
            let (job, item) = batch_job_service::update_job_item(ctx, input).await?;
            json!({ "job": job, "item": item })
        }
        "RETRY_FAILED_JOB_ITEMS" => {
            let id = required_str(&payload, "id")?;
            let include_interrupted = payload
                .get("include_interrupted")
                .and_then(|v| v.as_bool())
                .unwrap_or(true);
            let detail =
                batch_job_service::retry_failed_items(ctx, &id, include_interrupted).await?;
            serde_json::to_value(detail).unwrap()
        }
        "RECOVER_INTERRUPTED_JOBS" => {
            let recovered = batch_job_service::recover_interrupted_jobs(ctx).await?;
            json!({ "recovered_jobs": recovered })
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
