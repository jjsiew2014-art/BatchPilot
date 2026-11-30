use crate::models::{DescriptionHistoryRecord, DescriptionTemplate, TemplateVersionRecord};
use sqlx::SqlitePool;
use uuid::Uuid;

pub async fn list_templates(
    pool: &SqlitePool,
    category: Option<&str>,
) -> Result<Vec<DescriptionTemplate>, sqlx::Error> {
    if let Some(cat) = category {
        if !cat.trim().is_empty() && cat != "All" {
            return sqlx::query_as::<_, DescriptionTemplate>(
                "SELECT * FROM description_templates WHERE category = ? ORDER BY is_default DESC, name ASC",
            )
            .bind(cat)
            .fetch_all(pool)
            .await;
        }
    }
    sqlx::query_as::<_, DescriptionTemplate>(
        "SELECT * FROM description_templates ORDER BY is_default DESC, category ASC, name ASC",
    )
    .fetch_all(pool)
    .await
}

pub async fn get_template(
    pool: &SqlitePool,
    id: &str,
) -> Result<Option<DescriptionTemplate>, sqlx::Error> {
    sqlx::query_as::<_, DescriptionTemplate>("SELECT * FROM description_templates WHERE id = ?")
        .bind(id)
        .fetch_optional(pool)
        .await
}

pub async fn insert_template(
    pool: &SqlitePool,
    tpl: &DescriptionTemplate,
) -> Result<(), sqlx::Error> {
    let mut tx = pool.begin().await?;
    if tpl.is_default {
        if let Some(cid) = &tpl.channel_id {
            sqlx::query("UPDATE description_templates SET is_default = 0 WHERE channel_id = ?")
                .bind(cid)
                .execute(&mut *tx)
                .await?;
        } else {
            sqlx::query("UPDATE description_templates SET is_default = 0 WHERE channel_id IS NULL")
                .execute(&mut *tx)
                .await?;
        }
    }
    sqlx::query(
        "INSERT INTO description_templates (
            id, name, category, description, content, is_default, channel_id, current_version, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&tpl.id)
    .bind(&tpl.name)
    .bind(&tpl.category)
    .bind(&tpl.description)
    .bind(&tpl.content)
    .bind(if tpl.is_default { 1 } else { 0 })
    .bind(&tpl.channel_id)
    .bind(tpl.current_version)
    .bind(&tpl.created_at)
    .bind(&tpl.updated_at)
    .execute(&mut *tx)
    .await?;

    sqlx::query(
        "INSERT INTO description_template_versions (id, template_id, version_number, name, category, content, created_at)
         VALUES (?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(Uuid::new_v4().to_string())
    .bind(&tpl.id)
    .bind(tpl.current_version)
    .bind(&tpl.name)
    .bind(&tpl.category)
    .bind(&tpl.content)
    .bind(&tpl.created_at)
    .execute(&mut *tx)
    .await?;

    tx.commit().await?;
    Ok(())
}

pub async fn update_template(
    pool: &SqlitePool,
    tpl: &DescriptionTemplate,
) -> Result<(), sqlx::Error> {
    let mut tx = pool.begin().await?;
    if tpl.is_default {
        if let Some(cid) = &tpl.channel_id {
            sqlx::query(
                "UPDATE description_templates SET is_default = 0 WHERE channel_id = ? AND id != ?",
            )
            .bind(cid)
            .bind(&tpl.id)
            .execute(&mut *tx)
            .await?;
        } else {
            sqlx::query(
                "UPDATE description_templates SET is_default = 0 WHERE channel_id IS NULL AND id != ?",
            )
            .bind(&tpl.id)
            .execute(&mut *tx)
            .await?;
        }
    }
    sqlx::query(
        "UPDATE description_templates
         SET name = ?, category = ?, description = ?, content = ?, is_default = ?, channel_id = ?, current_version = ?, updated_at = ?
         WHERE id = ?",
    )
    .bind(&tpl.name)
    .bind(&tpl.category)
    .bind(&tpl.description)
    .bind(&tpl.content)
    .bind(if tpl.is_default { 1 } else { 0 })
    .bind(&tpl.channel_id)
    .bind(tpl.current_version)
    .bind(&tpl.updated_at)
    .bind(&tpl.id)
    .execute(&mut *tx)
    .await?;

    sqlx::query(
        "INSERT INTO description_template_versions (id, template_id, version_number, name, category, content, created_at)
         VALUES (?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(Uuid::new_v4().to_string())
    .bind(&tpl.id)
    .bind(tpl.current_version)
    .bind(&tpl.name)
    .bind(&tpl.category)
    .bind(&tpl.content)
    .bind(&tpl.updated_at)
    .execute(&mut *tx)
    .await?;

    tx.commit().await?;
    Ok(())
}

pub async fn list_template_versions(
    pool: &SqlitePool,
    template_id: &str,
) -> Result<Vec<TemplateVersionRecord>, sqlx::Error> {
    sqlx::query_as::<_, TemplateVersionRecord>(
        "SELECT * FROM description_template_versions WHERE template_id = ? ORDER BY version_number DESC",
    )
    .bind(template_id)
    .fetch_all(pool)
    .await
}

pub async fn delete_template(pool: &SqlitePool, id: &str) -> Result<u64, sqlx::Error> {
    let res = sqlx::query("DELETE FROM description_templates WHERE id = ?")
        .bind(id)
        .execute(pool)
        .await?;
    Ok(res.rows_affected())
}

pub async fn insert_history(
    pool: &SqlitePool,
    rec: &DescriptionHistoryRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO description_history (
            id, video_id, channel_id, mode, template_id, provider_name, model_name,
            prompt_used, title_input, generated_text, final_text, is_approved, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&rec.id)
    .bind(&rec.video_id)
    .bind(&rec.channel_id)
    .bind(&rec.mode)
    .bind(&rec.template_id)
    .bind(&rec.provider_name)
    .bind(&rec.model_name)
    .bind(&rec.prompt_used)
    .bind(&rec.title_input)
    .bind(&rec.generated_text)
    .bind(&rec.final_text)
    .bind(if rec.is_approved { 1 } else { 0 })
    .bind(&rec.created_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn list_history(
    pool: &SqlitePool,
    video_id: Option<&str>,
) -> Result<Vec<DescriptionHistoryRecord>, sqlx::Error> {
    if let Some(vid) = video_id {
        sqlx::query_as::<_, DescriptionHistoryRecord>(
            "SELECT * FROM description_history WHERE video_id = ? ORDER BY created_at DESC",
        )
        .bind(vid)
        .fetch_all(pool)
        .await
    } else {
        sqlx::query_as::<_, DescriptionHistoryRecord>(
            "SELECT * FROM description_history ORDER BY created_at DESC LIMIT 100",
        )
        .fetch_all(pool)
        .await
    }
}
