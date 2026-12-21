use crate::models::{
    CreateTemplateInput, DescriptionHistoryRecord, DescriptionTemplate,
    SaveDescriptionHistoryInput, TemplateExportItem, TemplateVersionRecord, UpdateTemplateInput,
};
use crate::repositories::{description_repo, video_repo};
use crate::services::{AppContext, ServiceError};
use chrono::Utc;
use serde_json::json;
use uuid::Uuid;

pub async fn list_templates(
    ctx: &AppContext,
    category: Option<&str>,
) -> Result<Vec<DescriptionTemplate>, ServiceError> {
    Ok(description_repo::list_templates(ctx.db.pool(), category).await?)
}

pub async fn create_template(
    ctx: &AppContext,
    input: CreateTemplateInput,
) -> Result<DescriptionTemplate, ServiceError> {
    let name = input.name.trim();
    if name.is_empty() {
        return Err(ServiceError::Validation(
            "Template name cannot be empty".to_string(),
        ));
    }
    if input.content.trim().is_empty() {
        return Err(ServiceError::Validation(
            "Template content cannot be empty".to_string(),
        ));
    }
    let category = if input.category.trim().is_empty() {
        "General".to_string()
    } else {
        input.category.trim().to_string()
    };
    let now = Utc::now().to_rfc3339();
    let tpl = DescriptionTemplate {
        id: Uuid::new_v4().to_string(),
        name: name.to_string(),
        category,
        description: input.description.trim().to_string(),
        content: input.content,
        is_default: input.is_default,
        channel_id: input.channel_id,
        current_version: 1,
        created_at: now.clone(),
        updated_at: now,
    };
    description_repo::insert_template(ctx.db.pool(), &tpl)
        .await
        .map_err(|e| {
            if e.to_string().contains("UNIQUE") {
                ServiceError::Conflict(format!("Template name already exists: {name}"))
            } else {
                ServiceError::Database(e)
            }
        })?;
    ctx.events.emit(
        "TEMPLATE_UPDATED",
        json!({ "action": "created", "template_id": tpl.id, "name": tpl.name }),
    );
    Ok(tpl)
}

pub async fn update_template(
    ctx: &AppContext,
    input: UpdateTemplateInput,
) -> Result<DescriptionTemplate, ServiceError> {
    let mut existing = description_repo::get_template(ctx.db.pool(), &input.id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Template not found: {}", input.id)))?;

    if let Some(name) = input.name {
        let clean = name.trim().to_string();
        if clean.is_empty() {
            return Err(ServiceError::Validation(
                "Template name cannot be empty".to_string(),
            ));
        }
        existing.name = clean;
    }
    if let Some(category) = input.category {
        let clean = category.trim().to_string();
        if !clean.is_empty() {
            existing.category = clean;
        }
    }
    if let Some(desc) = input.description {
        existing.description = desc.trim().to_string();
    }
    if let Some(content) = input.content {
        if content.trim().is_empty() {
            return Err(ServiceError::Validation(
                "Template content cannot be empty".to_string(),
            ));
        }
        existing.content = content;
    }
    if let Some(is_default) = input.is_default {
        existing.is_default = is_default;
    }
    if let Some(channel_id) = input.channel_id {
        existing.channel_id = channel_id;
    }
    existing.current_version += 1;
    existing.updated_at = Utc::now().to_rfc3339();

    description_repo::update_template(ctx.db.pool(), &existing)
        .await
        .map_err(|e| {
            if e.to_string().contains("UNIQUE") {
                ServiceError::Conflict(format!("Template name already exists: {}", existing.name))
            } else {
                ServiceError::Database(e)
            }
        })?;
    ctx.events.emit(
        "TEMPLATE_UPDATED",
        json!({ "action": "updated", "template_id": existing.id, "version": existing.current_version }),
    );
    Ok(existing)
}

pub async fn duplicate_template(
    ctx: &AppContext,
    id: &str,
    new_name: Option<&str>,
) -> Result<DescriptionTemplate, ServiceError> {
    let source = description_repo::get_template(ctx.db.pool(), id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Template not found: {id}")))?;

    let target_name = new_name
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(ToString::to_string)
        .unwrap_or_else(|| format!("{} (Copy {})", source.name, &Uuid::new_v4().to_string()[..4]));

    create_template(
        ctx,
        CreateTemplateInput {
            name: target_name,
            category: source.category,
            description: source.description,
            content: source.content,
            is_default: false,
            channel_id: source.channel_id,
        },
    )
    .await
}

pub async fn list_template_versions(
    ctx: &AppContext,
    template_id: &str,
) -> Result<Vec<TemplateVersionRecord>, ServiceError> {
    Ok(description_repo::list_template_versions(ctx.db.pool(), template_id).await?)
}

pub async fn export_templates(ctx: &AppContext) -> Result<Vec<TemplateExportItem>, ServiceError> {
    let list = description_repo::list_templates(ctx.db.pool(), None).await?;
    Ok(list
        .into_iter()
        .map(|t| TemplateExportItem {
            name: t.name,
            category: t.category,
            description: t.description,
            content: t.content,
            is_default: t.is_default,
        })
        .collect())
}

pub async fn import_templates(
    ctx: &AppContext,
    items: Vec<TemplateExportItem>,
) -> Result<Vec<DescriptionTemplate>, ServiceError> {
    let mut created = Vec::new();
    for item in items {
        let base_name = item.name.trim();
        if base_name.is_empty() || item.content.trim().is_empty() {
            continue;
        }
        let mut attempt_name = base_name.to_string();
        let res = create_template(
            ctx,
            CreateTemplateInput {
                name: attempt_name.clone(),
                category: item.category.clone(),
                description: item.description.clone(),
                content: item.content.clone(),
                is_default: false,
                channel_id: None,
            },
        )
        .await;
        match res {
            Ok(tpl) => created.push(tpl),
            Err(ServiceError::Conflict(_)) => {
                attempt_name = format!(
                    "{} (Imported {})",
                    base_name,
                    &Uuid::new_v4().to_string()[..4]
                );
                let tpl = create_template(
                    ctx,
                    CreateTemplateInput {
                        name: attempt_name,
                        category: item.category,
                        description: item.description,
                        content: item.content,
                        is_default: false,
                        channel_id: None,
                    },
                )
                .await?;
                created.push(tpl);
            }
            Err(e) => return Err(e),
        }
    }
    Ok(created)
}

pub async fn delete_template(ctx: &AppContext, id: &str) -> Result<bool, ServiceError> {
    let affected = description_repo::delete_template(ctx.db.pool(), id).await?;
    if affected > 0 {
        ctx.events.emit(
            "TEMPLATE_UPDATED",
            json!({ "action": "deleted", "template_id": id }),
        );
    }
    Ok(affected > 0)
}

pub async fn save_description_history(
    ctx: &AppContext,
    input: SaveDescriptionHistoryInput,
) -> Result<DescriptionHistoryRecord, ServiceError> {
    let _video = video_repo::find_by_id(ctx.db.pool(), &input.video_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Video not found: {}", input.video_id)))?;

    if !matches!(input.mode.as_str(), "template" | "ai" | "manual") {
        return Err(ServiceError::Validation(format!(
            "Unsupported description mode: {}",
            input.mode
        )));
    }

    let now = Utc::now().to_rfc3339();
    let rec = DescriptionHistoryRecord {
        id: Uuid::new_v4().to_string(),
        video_id: input.video_id.clone(),
        channel_id: input.channel_id,
        mode: input.mode.clone(),
        template_id: input.template_id,
        provider_name: input.provider_name,
        model_name: input.model_name,
        prompt_used: input.prompt_used,
        title_input: input.title_input.clone(),
        generated_text: input.generated_text,
        final_text: input.final_text.clone(),
        is_approved: input.is_approved,
        created_at: now.clone(),
    };

    description_repo::insert_history(ctx.db.pool(), &rec).await?;

    if input.is_approved {
        let title_opt = if input.title_input.trim().is_empty() {
            None
        } else {
            Some(input.title_input.trim())
        };
        video_repo::set_approved_description(
            ctx.db.pool(),
            &input.video_id,
            title_opt,
            &input.final_text,
            &now,
        )
        .await?;
    }

    ctx.events.emit(
        "DESCRIPTION_GENERATED",
        json!({
            "history_id": rec.id,
            "video_id": rec.video_id,
            "mode": rec.mode,
            "is_approved": rec.is_approved
        }),
    );

    Ok(rec)
}

pub async fn list_history(
    ctx: &AppContext,
    video_id: Option<&str>,
) -> Result<Vec<DescriptionHistoryRecord>, ServiceError> {
    Ok(description_repo::list_history(ctx.db.pool(), video_id).await?)
}
