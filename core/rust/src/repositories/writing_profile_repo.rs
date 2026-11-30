use crate::models::ChannelWritingProfile;
use sqlx::SqlitePool;

pub async fn get_by_channel(
    pool: &SqlitePool,
    channel_id: &str,
) -> Result<Option<ChannelWritingProfile>, sqlx::Error> {
    sqlx::query_as::<_, ChannelWritingProfile>(
        "SELECT * FROM channel_writing_profiles WHERE channel_id = ?",
    )
    .bind(channel_id)
    .fetch_optional(pool)
    .await
}

pub async fn list_all(pool: &SqlitePool) -> Result<Vec<ChannelWritingProfile>, sqlx::Error> {
    sqlx::query_as::<_, ChannelWritingProfile>(
        "SELECT * FROM channel_writing_profiles ORDER BY updated_at DESC",
    )
    .fetch_all(pool)
    .await
}

pub async fn upsert(
    pool: &SqlitePool,
    profile: &ChannelWritingProfile,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO channel_writing_profiles (
            id, channel_id, default_template_id, default_provider_id, default_model,
            default_prompt_preset_id, writing_style, language_preference, hashtag_rules,
            fixed_intro, copyright_notice, custom_instructions, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(channel_id) DO UPDATE SET
            default_template_id = excluded.default_template_id,
            default_provider_id = excluded.default_provider_id,
            default_model = excluded.default_model,
            default_prompt_preset_id = excluded.default_prompt_preset_id,
            writing_style = excluded.writing_style,
            language_preference = excluded.language_preference,
            hashtag_rules = excluded.hashtag_rules,
            fixed_intro = excluded.fixed_intro,
            copyright_notice = excluded.copyright_notice,
            custom_instructions = excluded.custom_instructions,
            updated_at = excluded.updated_at",
    )
    .bind(&profile.id)
    .bind(&profile.channel_id)
    .bind(&profile.default_template_id)
    .bind(&profile.default_provider_id)
    .bind(&profile.default_model)
    .bind(&profile.default_prompt_preset_id)
    .bind(&profile.writing_style)
    .bind(&profile.language_preference)
    .bind(&profile.hashtag_rules)
    .bind(&profile.fixed_intro)
    .bind(&profile.copyright_notice)
    .bind(&profile.custom_instructions)
    .bind(&profile.created_at)
    .bind(&profile.updated_at)
    .execute(pool)
    .await?;
    Ok(())
}
