use crate::models::{PromptPresetRecord, PromptPresetVersionRecord};
use sqlx::SqlitePool;
use uuid::Uuid;

pub async fn list_presets(
    pool: &SqlitePool,
    channel_id: Option<&str>,
) -> Result<Vec<PromptPresetRecord>, sqlx::Error> {
    if let Some(cid) = channel_id {
        sqlx::query_as::<_, PromptPresetRecord>(
            "SELECT * FROM ai_prompt_presets WHERE channel_id = ? OR channel_id IS NULL ORDER BY is_default DESC, name ASC",
        )
        .bind(cid)
        .fetch_all(pool)
        .await
    } else {
        sqlx::query_as::<_, PromptPresetRecord>(
            "SELECT * FROM ai_prompt_presets ORDER BY is_default DESC, name ASC",
        )
        .fetch_all(pool)
        .await
    }
}

pub async fn get_preset(
    pool: &SqlitePool,
    id: &str,
) -> Result<Option<PromptPresetRecord>, sqlx::Error> {
    sqlx::query_as::<_, PromptPresetRecord>("SELECT * FROM ai_prompt_presets WHERE id = ?")
        .bind(id)
        .fetch_optional(pool)
        .await
}

pub async fn insert_preset(
    pool: &SqlitePool,
    rec: &PromptPresetRecord,
) -> Result<(), sqlx::Error> {
    let mut tx = pool.begin().await?;
    if rec.is_default {
        if let Some(cid) = &rec.channel_id {
            sqlx::query("UPDATE ai_prompt_presets SET is_default = 0 WHERE channel_id = ?")
                .bind(cid)
                .execute(&mut *tx)
                .await?;
        } else {
            sqlx::query("UPDATE ai_prompt_presets SET is_default = 0 WHERE channel_id IS NULL")
                .execute(&mut *tx)
                .await?;
        }
    }

    sqlx::query(
        "INSERT INTO ai_prompt_presets (
            id, name, category, system_prompt, user_prompt, channel_id, is_default,
            current_version, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&rec.id)
    .bind(&rec.name)
    .bind(&rec.category)
    .bind(&rec.system_prompt)
    .bind(&rec.user_prompt)
    .bind(&rec.channel_id)
    .bind(if rec.is_default { 1 } else { 0 })
    .bind(rec.current_version)
    .bind(&rec.created_at)
    .bind(&rec.updated_at)
    .execute(&mut *tx)
    .await?;

    sqlx::query(
        "INSERT INTO ai_prompt_preset_versions (id, preset_id, version_number, system_prompt, user_prompt, created_at)
         VALUES (?, ?, ?, ?, ?, ?)",
    )
    .bind(Uuid::new_v4().to_string())
    .bind(&rec.id)
    .bind(rec.current_version)
    .bind(&rec.system_prompt)
    .bind(&rec.user_prompt)
    .bind(&rec.created_at)
    .execute(&mut *tx)
    .await?;

    tx.commit().await?;
    Ok(())
}

pub async fn update_preset(
    pool: &SqlitePool,
    rec: &PromptPresetRecord,
) -> Result<(), sqlx::Error> {
    let mut tx = pool.begin().await?;
    if rec.is_default {
        if let Some(cid) = &rec.channel_id {
            sqlx::query(
                "UPDATE ai_prompt_presets SET is_default = 0 WHERE channel_id = ? AND id != ?",
            )
            .bind(cid)
            .bind(&rec.id)
            .execute(&mut *tx)
            .await?;
        } else {
            sqlx::query(
                "UPDATE ai_prompt_presets SET is_default = 0 WHERE channel_id IS NULL AND id != ?",
            )
            .bind(&rec.id)
            .execute(&mut *tx)
            .await?;
        }
    }

    sqlx::query(
        "UPDATE ai_prompt_presets
         SET name = ?, category = ?, system_prompt = ?, user_prompt = ?, channel_id = ?,
             is_default = ?, current_version = ?, updated_at = ?
         WHERE id = ?",
    )
    .bind(&rec.name)
    .bind(&rec.category)
    .bind(&rec.system_prompt)
    .bind(&rec.user_prompt)
    .bind(&rec.channel_id)
    .bind(if rec.is_default { 1 } else { 0 })
    .bind(rec.current_version)
    .bind(&rec.updated_at)
    .bind(&rec.id)
    .execute(&mut *tx)
    .await?;

    sqlx::query(
        "INSERT INTO ai_prompt_preset_versions (id, preset_id, version_number, system_prompt, user_prompt, created_at)
         VALUES (?, ?, ?, ?, ?, ?)",
    )
    .bind(Uuid::new_v4().to_string())
    .bind(&rec.id)
    .bind(rec.current_version)
    .bind(&rec.system_prompt)
    .bind(&rec.user_prompt)
    .bind(&rec.updated_at)
    .execute(&mut *tx)
    .await?;

    tx.commit().await?;
    Ok(())
}

pub async fn list_preset_versions(
    pool: &SqlitePool,
    preset_id: &str,
) -> Result<Vec<PromptPresetVersionRecord>, sqlx::Error> {
    sqlx::query_as::<_, PromptPresetVersionRecord>(
        "SELECT * FROM ai_prompt_preset_versions WHERE preset_id = ? ORDER BY version_number DESC",
    )
    .bind(preset_id)
    .fetch_all(pool)
    .await
}

pub async fn delete_preset(pool: &SqlitePool, id: &str) -> Result<u64, sqlx::Error> {
    let res = sqlx::query("DELETE FROM ai_prompt_presets WHERE id = ?")
        .bind(id)
        .execute(pool)
        .await?;
    Ok(res.rows_affected())
}
