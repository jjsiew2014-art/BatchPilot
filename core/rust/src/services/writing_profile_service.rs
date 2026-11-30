use crate::models::{ChannelWritingProfile, UpsertWritingProfileInput};
use crate::repositories::{channel_repo, writing_profile_repo};
use crate::services::{AppContext, ServiceError};
use chrono::Utc;
use serde_json::json;
use uuid::Uuid;

pub async fn get_profile(
    ctx: &AppContext,
    channel_id: &str,
) -> Result<ChannelWritingProfile, ServiceError> {
    let _ch = channel_repo::get_by_id(ctx.db.pool(), channel_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Channel not found: {channel_id}")))?;

    if let Some(existing) = writing_profile_repo::get_by_channel(ctx.db.pool(), channel_id).await? {
        return Ok(existing);
    }

    let now = Utc::now().to_rfc3339();
    Ok(ChannelWritingProfile {
        id: String::new(),
        channel_id: channel_id.to_string(),
        default_template_id: None,
        default_provider_id: None,
        default_model: String::new(),
        default_prompt_preset_id: None,
        writing_style: "Professional".to_string(),
        language_preference: "Auto".to_string(),
        hashtag_rules: "Include 2-5 relevant music hashtags only when appropriate.".to_string(),
        fixed_intro: String::new(),
        copyright_notice: String::new(),
        custom_instructions: String::new(),
        created_at: now.clone(),
        updated_at: now,
    })
}

pub async fn list_profiles(ctx: &AppContext) -> Result<Vec<ChannelWritingProfile>, ServiceError> {
    Ok(writing_profile_repo::list_all(ctx.db.pool()).await?)
}

pub async fn upsert_profile(
    ctx: &AppContext,
    input: UpsertWritingProfileInput,
) -> Result<ChannelWritingProfile, ServiceError> {
    let _ch = channel_repo::get_by_id(ctx.db.pool(), &input.channel_id)
        .await?
        .ok_or_else(|| {
            ServiceError::NotFound(format!("Channel not found: {}", input.channel_id))
        })?;

    let now = Utc::now().to_rfc3339();
    let existing = writing_profile_repo::get_by_channel(ctx.db.pool(), &input.channel_id).await?;
    let id = existing
        .as_ref()
        .map(|p| p.id.clone())
        .unwrap_or_else(|| Uuid::new_v4().to_string());
    let created_at = existing
        .as_ref()
        .map(|p| p.created_at.clone())
        .unwrap_or_else(|| now.clone());

    let profile = ChannelWritingProfile {
        id,
        channel_id: input.channel_id.clone(),
        default_template_id: input.default_template_id,
        default_provider_id: input.default_provider_id,
        default_model: input.default_model.trim().to_string(),
        default_prompt_preset_id: input.default_prompt_preset_id,
        writing_style: input.writing_style.trim().to_string(),
        language_preference: input.language_preference.trim().to_string(),
        hashtag_rules: input.hashtag_rules.trim().to_string(),
        fixed_intro: input.fixed_intro,
        copyright_notice: input.copyright_notice,
        custom_instructions: input.custom_instructions,
        created_at,
        updated_at: now,
    };

    writing_profile_repo::upsert(ctx.db.pool(), &profile).await?;
    ctx.events.emit(
        "CHANNEL_UPDATED",
        json!({ "channel_id": profile.channel_id, "writing_profile_updated": true }),
    );
    Ok(profile)
}
