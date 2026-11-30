use crate::models::{
    AiModelRecord, AiProviderRecord, AiUsageLogRecord, CreateAiProviderInput, RecordAiUsageInput,
    UpdateAiProviderInput, UpsertAiModelsInput,
};
use crate::repositories::ai_provider_repo;
use crate::services::{AppContext, ServiceError};
use chrono::Utc;
use serde_json::json;
use uuid::Uuid;

fn validate_provider_type(pt: &str) -> Result<String, ServiceError> {
    let clean = pt.trim().to_ascii_lowercase();
    if matches!(
        clean.as_str(),
        "mock" | "ollama" | "lm_studio" | "openai_compatible"
    ) {
        Ok(clean)
    } else {
        Err(ServiceError::Validation(format!(
            "Unsupported AI provider_type '{pt}'. Expected one of: mock, ollama, lm_studio, openai_compatible"
        )))
    }
}

/// Ensures `credential_ref` is only a symbolic reference (e.g. `ytbs:provider:<id>`), never a raw API key.
fn validate_credential_ref(cred_ref: &Option<String>) -> Result<Option<String>, ServiceError> {
    let Some(raw) = cred_ref.as_deref().map(str::trim).filter(|s| !s.is_empty()) else {
        return Ok(None);
    };
    let lower = raw.to_ascii_lowercase();
    if lower.starts_with("sk-") || lower.starts_with("bearer ") || raw.len() > 128 {
        return Err(ServiceError::SecurityViolation(
            "Raw API keys must NEVER be stored in SQLite. Store only a credential_ref handle (e.g. ytbs:provider:<id>)."
                .to_string(),
        ));
    }
    Ok(Some(raw.to_string()))
}

fn validate_headers_json(raw: &str) -> Result<String, ServiceError> {
    let parsed: serde_json::Value = serde_json::from_str(raw)
        .map_err(|e| ServiceError::Validation(format!("Invalid custom_headers_json: {e}")))?;
    let Some(obj) = parsed.as_object() else {
        return Err(ServiceError::Validation(
            "custom_headers_json must be a JSON object".to_string(),
        ));
    };
    for key in obj.keys() {
        let lower = key.to_ascii_lowercase();
        if lower == "authorization" || lower.contains("api-key") || lower.contains("token") {
            return Err(ServiceError::SecurityViolation(
                "Authorization or API key headers must not be persisted in SQLite custom_headers_json; use secure OS credential storage instead."
                    .to_string(),
            ));
        }
    }
    Ok(serde_json::to_string(obj).unwrap_or_else(|_| "{}".to_string()))
}

pub async fn list_providers(ctx: &AppContext) -> Result<Vec<AiProviderRecord>, ServiceError> {
    Ok(ai_provider_repo::list_providers(ctx.db.pool()).await?)
}

pub async fn get_provider(ctx: &AppContext, id: &str) -> Result<AiProviderRecord, ServiceError> {
    ai_provider_repo::get_provider(ctx.db.pool(), id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("AI provider not found: {id}")))
}

pub async fn create_provider(
    ctx: &AppContext,
    input: CreateAiProviderInput,
) -> Result<AiProviderRecord, ServiceError> {
    let name = input.name.trim();
    if name.is_empty() {
        return Err(ServiceError::Validation(
            "AI provider name cannot be empty".to_string(),
        ));
    }
    let provider_type = validate_provider_type(&input.provider_type)?;
    let credential_ref = validate_credential_ref(&input.credential_ref)?;
    let headers_json = validate_headers_json(&input.custom_headers_json)?;

    let now = Utc::now().to_rfc3339();
    let rec = AiProviderRecord {
        id: Uuid::new_v4().to_string(),
        name: name.to_string(),
        provider_type,
        base_url: input.base_url.trim().trim_end_matches('/').to_string(),
        default_model: input.default_model.trim().to_string(),
        credential_ref,
        timeout_seconds: input.timeout_seconds.clamp(1.0, 600.0),
        max_retries: input.max_retries.clamp(0, 10),
        default_concurrency: input.default_concurrency.clamp(1, 16),
        custom_headers_json: headers_json,
        is_enabled: input.is_enabled,
        is_default: input.is_default,
        last_tested_at: None,
        last_test_status: None,
        last_test_message: None,
        created_at: now.clone(),
        updated_at: now,
    };

    ai_provider_repo::insert_provider(ctx.db.pool(), &rec)
        .await
        .map_err(|e| {
            if e.to_string().contains("UNIQUE") {
                ServiceError::Conflict(format!("AI provider name already exists: {name}"))
            } else {
                ServiceError::Database(e)
            }
        })?;

    ctx.events.emit(
        "AI_PROVIDER_UPDATED",
        json!({ "action": "created", "provider_id": rec.id, "name": rec.name }),
    );
    Ok(rec)
}

pub async fn update_provider(
    ctx: &AppContext,
    input: UpdateAiProviderInput,
) -> Result<AiProviderRecord, ServiceError> {
    let mut existing = get_provider(ctx, &input.id).await?;

    if let Some(name) = input.name {
        let clean = name.trim().to_string();
        if clean.is_empty() {
            return Err(ServiceError::Validation(
                "AI provider name cannot be empty".to_string(),
            ));
        }
        existing.name = clean;
    }
    if let Some(pt) = input.provider_type {
        existing.provider_type = validate_provider_type(&pt)?;
    }
    if let Some(url) = input.base_url {
        existing.base_url = url.trim().trim_end_matches('/').to_string();
    }
    if let Some(model) = input.default_model {
        existing.default_model = model.trim().to_string();
    }
    if let Some(cred) = input.credential_ref {
        existing.credential_ref = validate_credential_ref(&cred)?;
    }
    if let Some(timeout) = input.timeout_seconds {
        existing.timeout_seconds = timeout.clamp(1.0, 600.0);
    }
    if let Some(retries) = input.max_retries {
        existing.max_retries = retries.clamp(0, 10);
    }
    if let Some(conc) = input.default_concurrency {
        existing.default_concurrency = conc.clamp(1, 16);
    }
    if let Some(hdrs) = input.custom_headers_json {
        existing.custom_headers_json = validate_headers_json(&hdrs)?;
    }
    if let Some(enabled) = input.is_enabled {
        existing.is_enabled = enabled;
    }
    if let Some(is_default) = input.is_default {
        existing.is_default = is_default;
    }
    existing.updated_at = Utc::now().to_rfc3339();

    ai_provider_repo::update_provider(ctx.db.pool(), &existing).await?;
    ctx.events.emit(
        "AI_PROVIDER_UPDATED",
        json!({ "action": "updated", "provider_id": existing.id, "name": existing.name }),
    );
    Ok(existing)
}

pub async fn update_test_status(
    ctx: &AppContext,
    id: &str,
    status: &str,
    message: &str,
) -> Result<AiProviderRecord, ServiceError> {
    let _existing = get_provider(ctx, id).await?;
    let now = Utc::now().to_rfc3339();
    ai_provider_repo::update_test_status(ctx.db.pool(), id, status, message, &now).await?;
    let updated = get_provider(ctx, id).await?;
    ctx.events.emit(
        "AI_PROVIDER_UPDATED",
        json!({ "action": "tested", "provider_id": updated.id, "status": status }),
    );
    Ok(updated)
}

pub async fn delete_provider(ctx: &AppContext, id: &str) -> Result<bool, ServiceError> {
    let affected = ai_provider_repo::delete_provider(ctx.db.pool(), id).await?;
    if affected > 0 {
        ctx.events.emit(
            "AI_PROVIDER_UPDATED",
            json!({ "action": "deleted", "provider_id": id }),
        );
    }
    Ok(affected > 0)
}

pub async fn upsert_models(
    ctx: &AppContext,
    input: UpsertAiModelsInput,
) -> Result<Vec<AiModelRecord>, ServiceError> {
    let _prov = get_provider(ctx, &input.provider_id).await?;
    let now = Utc::now().to_rfc3339();
    let records: Vec<AiModelRecord> = input
        .models
        .into_iter()
        .filter(|m| !m.model_id.trim().is_empty())
        .map(|m| {
            let mid = m.model_id.trim().to_string();
            let display = if m.display_name.trim().is_empty() {
                mid.clone()
            } else {
                m.display_name.trim().to_string()
            };
            AiModelRecord {
                id: Uuid::new_v4().to_string(),
                provider_id: input.provider_id.clone(),
                model_id: mid,
                display_name: display,
                context_length: m.context_length,
                metadata_json: m.metadata_json,
                discovered_at: now.clone(),
            }
        })
        .collect();

    ai_provider_repo::replace_models(ctx.db.pool(), &input.provider_id, &records).await?;
    ctx.events.emit(
        "AI_PROVIDER_UPDATED",
        json!({ "action": "models_discovered", "provider_id": input.provider_id, "count": records.len() }),
    );
    Ok(records)
}

pub async fn list_models(
    ctx: &AppContext,
    provider_id: Option<&str>,
) -> Result<Vec<AiModelRecord>, ServiceError> {
    Ok(ai_provider_repo::list_models(ctx.db.pool(), provider_id).await?)
}

pub async fn record_usage(
    ctx: &AppContext,
    input: RecordAiUsageInput,
) -> Result<AiUsageLogRecord, ServiceError> {
    let rec = AiUsageLogRecord {
        id: Uuid::new_v4().to_string(),
        provider_id: input.provider_id,
        provider_name: input.provider_name,
        model_name: input.model_name,
        video_id: input.video_id,
        channel_id: input.channel_id,
        job_id: input.job_id,
        status: input.status,
        duration_ms: input.duration_ms,
        prompt_tokens: input.prompt_tokens,
        completion_tokens: input.completion_tokens,
        total_tokens: input.total_tokens,
        finish_reason: input.finish_reason,
        error_code: input.error_code,
        error_message: input.error_message,
        created_at: Utc::now().to_rfc3339(),
    };
    ai_provider_repo::insert_usage_log(ctx.db.pool(), &rec).await?;
    Ok(rec)
}

pub async fn list_usage_logs(
    ctx: &AppContext,
    limit: i64,
) -> Result<Vec<AiUsageLogRecord>, ServiceError> {
    Ok(ai_provider_repo::list_usage_logs(ctx.db.pool(), limit).await?)
}
