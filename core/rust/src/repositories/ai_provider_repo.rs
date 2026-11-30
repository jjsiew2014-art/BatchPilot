use crate::models::{AiModelRecord, AiProviderRecord, AiUsageLogRecord};
use sqlx::SqlitePool;

pub async fn list_providers(pool: &SqlitePool) -> Result<Vec<AiProviderRecord>, sqlx::Error> {
    sqlx::query_as::<_, AiProviderRecord>(
        "SELECT * FROM ai_providers ORDER BY is_default DESC, name ASC",
    )
    .fetch_all(pool)
    .await
}

pub async fn get_provider(
    pool: &SqlitePool,
    id: &str,
) -> Result<Option<AiProviderRecord>, sqlx::Error> {
    sqlx::query_as::<_, AiProviderRecord>("SELECT * FROM ai_providers WHERE id = ?")
        .bind(id)
        .fetch_optional(pool)
        .await
}

pub async fn insert_provider(
    pool: &SqlitePool,
    rec: &AiProviderRecord,
) -> Result<(), sqlx::Error> {
    let mut tx = pool.begin().await?;
    if rec.is_default {
        sqlx::query("UPDATE ai_providers SET is_default = 0")
            .execute(&mut *tx)
            .await?;
    }
    sqlx::query(
        "INSERT INTO ai_providers (
            id, name, provider_type, base_url, default_model, credential_ref,
            timeout_seconds, max_retries, default_concurrency, custom_headers_json,
            is_enabled, is_default, last_tested_at, last_test_status, last_test_message,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&rec.id)
    .bind(&rec.name)
    .bind(&rec.provider_type)
    .bind(&rec.base_url)
    .bind(&rec.default_model)
    .bind(&rec.credential_ref)
    .bind(rec.timeout_seconds)
    .bind(rec.max_retries)
    .bind(rec.default_concurrency)
    .bind(&rec.custom_headers_json)
    .bind(if rec.is_enabled { 1 } else { 0 })
    .bind(if rec.is_default { 1 } else { 0 })
    .bind(&rec.last_tested_at)
    .bind(&rec.last_test_status)
    .bind(&rec.last_test_message)
    .bind(&rec.created_at)
    .bind(&rec.updated_at)
    .execute(&mut *tx)
    .await?;
    tx.commit().await?;
    Ok(())
}

pub async fn update_provider(
    pool: &SqlitePool,
    rec: &AiProviderRecord,
) -> Result<(), sqlx::Error> {
    let mut tx = pool.begin().await?;
    if rec.is_default {
        sqlx::query("UPDATE ai_providers SET is_default = 0 WHERE id != ?")
            .bind(&rec.id)
            .execute(&mut *tx)
            .await?;
    }
    sqlx::query(
        "UPDATE ai_providers
         SET name = ?, provider_type = ?, base_url = ?, default_model = ?, credential_ref = ?,
             timeout_seconds = ?, max_retries = ?, default_concurrency = ?, custom_headers_json = ?,
             is_enabled = ?, is_default = ?, updated_at = ?
         WHERE id = ?",
    )
    .bind(&rec.name)
    .bind(&rec.provider_type)
    .bind(&rec.base_url)
    .bind(&rec.default_model)
    .bind(&rec.credential_ref)
    .bind(rec.timeout_seconds)
    .bind(rec.max_retries)
    .bind(rec.default_concurrency)
    .bind(&rec.custom_headers_json)
    .bind(if rec.is_enabled { 1 } else { 0 })
    .bind(if rec.is_default { 1 } else { 0 })
    .bind(&rec.updated_at)
    .bind(&rec.id)
    .execute(&mut *tx)
    .await?;
    tx.commit().await?;
    Ok(())
}

pub async fn update_test_status(
    pool: &SqlitePool,
    id: &str,
    status: &str,
    message: &str,
    now: &str,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "UPDATE ai_providers SET last_tested_at = ?, last_test_status = ?, last_test_message = ?, updated_at = ? WHERE id = ?",
    )
    .bind(now)
    .bind(status)
    .bind(message)
    .bind(now)
    .bind(id)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn delete_provider(pool: &SqlitePool, id: &str) -> Result<u64, sqlx::Error> {
    let res = sqlx::query("DELETE FROM ai_providers WHERE id = ?")
        .bind(id)
        .execute(pool)
        .await?;
    Ok(res.rows_affected())
}

pub async fn replace_models(
    pool: &SqlitePool,
    provider_id: &str,
    models: &[AiModelRecord],
) -> Result<(), sqlx::Error> {
    let mut tx = pool.begin().await?;
    sqlx::query("DELETE FROM ai_models WHERE provider_id = ?")
        .bind(provider_id)
        .execute(&mut *tx)
        .await?;
    for m in models {
        sqlx::query(
            "INSERT INTO ai_models (id, provider_id, model_id, display_name, context_length, metadata_json, discovered_at)
             VALUES (?, ?, ?, ?, ?, ?, ?)",
        )
        .bind(&m.id)
        .bind(&m.provider_id)
        .bind(&m.model_id)
        .bind(&m.display_name)
        .bind(m.context_length)
        .bind(&m.metadata_json)
        .bind(&m.discovered_at)
        .execute(&mut *tx)
        .await?;
    }
    tx.commit().await?;
    Ok(())
}

pub async fn list_models(
    pool: &SqlitePool,
    provider_id: Option<&str>,
) -> Result<Vec<AiModelRecord>, sqlx::Error> {
    if let Some(pid) = provider_id {
        sqlx::query_as::<_, AiModelRecord>(
            "SELECT * FROM ai_models WHERE provider_id = ? ORDER BY display_name ASC",
        )
        .bind(pid)
        .fetch_all(pool)
        .await
    } else {
        sqlx::query_as::<_, AiModelRecord>(
            "SELECT * FROM ai_models ORDER BY provider_id ASC, display_name ASC",
        )
        .fetch_all(pool)
        .await
    }
}

pub async fn insert_usage_log(
    pool: &SqlitePool,
    log: &AiUsageLogRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO ai_usage_logs (
            id, provider_id, provider_name, model_name, video_id, channel_id, job_id,
            status, duration_ms, prompt_tokens, completion_tokens, total_tokens,
            finish_reason, error_code, error_message, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&log.id)
    .bind(&log.provider_id)
    .bind(&log.provider_name)
    .bind(&log.model_name)
    .bind(&log.video_id)
    .bind(&log.channel_id)
    .bind(&log.job_id)
    .bind(&log.status)
    .bind(log.duration_ms)
    .bind(log.prompt_tokens)
    .bind(log.completion_tokens)
    .bind(log.total_tokens)
    .bind(&log.finish_reason)
    .bind(&log.error_code)
    .bind(&log.error_message)
    .bind(&log.created_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn list_usage_logs(
    pool: &SqlitePool,
    limit: i64,
) -> Result<Vec<AiUsageLogRecord>, sqlx::Error> {
    sqlx::query_as::<_, AiUsageLogRecord>(
        "SELECT * FROM ai_usage_logs ORDER BY created_at DESC LIMIT ?",
    )
    .bind(limit.clamp(1, 500))
    .fetch_all(pool)
    .await
}
