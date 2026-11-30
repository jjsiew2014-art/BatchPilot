use crate::models::{
    CreatePromptPresetInput, PromptPresetRecord, PromptPresetVersionRecord,
    UpdatePromptPresetInput,
};
use crate::repositories::prompt_repo;
use crate::services::{AppContext, ServiceError};
use chrono::Utc;
use serde_json::json;
use uuid::Uuid;

pub async fn list_presets(
    ctx: &AppContext,
    channel_id: Option<&str>,
) -> Result<Vec<PromptPresetRecord>, ServiceError> {
    Ok(prompt_repo::list_presets(ctx.db.pool(), channel_id).await?)
}

pub async fn get_preset(
    ctx: &AppContext,
    id: &str,
) -> Result<PromptPresetRecord, ServiceError> {
    prompt_repo::get_preset(ctx.db.pool(), id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Prompt preset not found: {id}")))
}

pub async fn create_preset(
    ctx: &AppContext,
    input: CreatePromptPresetInput,
) -> Result<PromptPresetRecord, ServiceError> {
    let name = input.name.trim();
    if name.is_empty() {
        return Err(ServiceError::Validation(
            "Prompt preset name cannot be empty".to_string(),
        ));
    }
    if input.system_prompt.trim().is_empty() || input.user_prompt.trim().is_empty() {
        return Err(ServiceError::Validation(
            "Both system_prompt and user_prompt are required".to_string(),
        ));
    }
    let now = Utc::now().to_rfc3339();
    let rec = PromptPresetRecord {
        id: Uuid::new_v4().to_string(),
        name: name.to_string(),
        category: if input.category.trim().is_empty() {
            "Music".to_string()
        } else {
            input.category.trim().to_string()
        },
        system_prompt: input.system_prompt,
        user_prompt: input.user_prompt,
        channel_id: input.channel_id,
        is_default: input.is_default,
        current_version: 1,
        created_at: now.clone(),
        updated_at: now,
    };

    prompt_repo::insert_preset(ctx.db.pool(), &rec)
        .await
        .map_err(|e| {
            if e.to_string().contains("UNIQUE") {
                ServiceError::Conflict(format!("Prompt preset name already exists: {name}"))
            } else {
                ServiceError::Database(e)
            }
        })?;

    ctx.events.emit(
        "PROMPT_PRESET_UPDATED",
        json!({ "action": "created", "preset_id": rec.id, "name": rec.name }),
    );
    Ok(rec)
}

pub async fn update_preset(
    ctx: &AppContext,
    input: UpdatePromptPresetInput,
) -> Result<PromptPresetRecord, ServiceError> {
    let mut existing = get_preset(ctx, &input.id).await?;
    if let Some(name) = input.name {
        let clean = name.trim().to_string();
        if clean.is_empty() {
            return Err(ServiceError::Validation(
                "Prompt preset name cannot be empty".to_string(),
            ));
        }
        existing.name = clean;
    }
    if let Some(cat) = input.category {
        if !cat.trim().is_empty() {
            existing.category = cat.trim().to_string();
        }
    }
    if let Some(sys) = input.system_prompt {
        if sys.trim().is_empty() {
            return Err(ServiceError::Validation(
                "system_prompt cannot be empty".to_string(),
            ));
        }
        existing.system_prompt = sys;
    }
    if let Some(usr) = input.user_prompt {
        if usr.trim().is_empty() {
            return Err(ServiceError::Validation(
                "user_prompt cannot be empty".to_string(),
            ));
        }
        existing.user_prompt = usr;
    }
    if let Some(cid) = input.channel_id {
        existing.channel_id = cid;
    }
    if let Some(is_def) = input.is_default {
        existing.is_default = is_def;
    }
    existing.current_version += 1;
    existing.updated_at = Utc::now().to_rfc3339();

    prompt_repo::update_preset(ctx.db.pool(), &existing).await?;
    ctx.events.emit(
        "PROMPT_PRESET_UPDATED",
        json!({ "action": "updated", "preset_id": existing.id, "version": existing.current_version }),
    );
    Ok(existing)
}

pub async fn duplicate_preset(
    ctx: &AppContext,
    id: &str,
    new_name: Option<&str>,
) -> Result<PromptPresetRecord, ServiceError> {
    let src = get_preset(ctx, id).await?;
    let name = new_name
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(ToString::to_string)
        .unwrap_or_else(|| format!("{} (Copy {})", src.name, &Uuid::new_v4().to_string()[..4]));
    create_preset(
        ctx,
        CreatePromptPresetInput {
            name,
            category: src.category,
            system_prompt: src.system_prompt,
            user_prompt: src.user_prompt,
            channel_id: src.channel_id,
            is_default: false,
        },
    )
    .await
}

pub async fn delete_preset(ctx: &AppContext, id: &str) -> Result<bool, ServiceError> {
    let affected = prompt_repo::delete_preset(ctx.db.pool(), id).await?;
    if affected > 0 {
        ctx.events.emit(
            "PROMPT_PRESET_UPDATED",
            json!({ "action": "deleted", "preset_id": id }),
        );
    }
    Ok(affected > 0)
}

pub async fn list_preset_versions(
    ctx: &AppContext,
    preset_id: &str,
) -> Result<Vec<PromptPresetVersionRecord>, ServiceError> {
    Ok(prompt_repo::list_preset_versions(ctx.db.pool(), preset_id).await?)
}
