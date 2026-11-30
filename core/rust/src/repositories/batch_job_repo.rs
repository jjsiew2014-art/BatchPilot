use crate::models::{DescriptionJobItemRecord, DescriptionJobRecord};
use sqlx::SqlitePool;

pub async fn insert_job_with_items(
    pool: &SqlitePool,
    job: &DescriptionJobRecord,
    items: &[DescriptionJobItemRecord],
) -> Result<(), sqlx::Error> {
    let mut tx = pool.begin().await?;
    sqlx::query(
        "INSERT INTO description_jobs (
            id, name, status, provider_id, model_name, template_id, prompt_preset_id,
            concurrency, total_items, completed_items, failed_items, cancelled_items,
            overwrite_approved, started_at, completed_at, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&job.id)
    .bind(&job.name)
    .bind(&job.status)
    .bind(&job.provider_id)
    .bind(&job.model_name)
    .bind(&job.template_id)
    .bind(&job.prompt_preset_id)
    .bind(job.concurrency)
    .bind(job.total_items)
    .bind(job.completed_items)
    .bind(job.failed_items)
    .bind(job.cancelled_items)
    .bind(if job.overwrite_approved { 1 } else { 0 })
    .bind(&job.started_at)
    .bind(&job.completed_at)
    .bind(&job.created_at)
    .bind(&job.updated_at)
    .execute(&mut *tx)
    .await?;

    for item in items {
        sqlx::query(
            "INSERT INTO description_job_items (
                id, job_id, video_id, channel_id, status, attempt_count, max_attempts,
                result_version_id, error_code, error_message, started_at, completed_at,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        )
        .bind(&item.id)
        .bind(&item.job_id)
        .bind(&item.video_id)
        .bind(&item.channel_id)
        .bind(&item.status)
        .bind(item.attempt_count)
        .bind(item.max_attempts)
        .bind(&item.result_version_id)
        .bind(&item.error_code)
        .bind(&item.error_message)
        .bind(&item.started_at)
        .bind(&item.completed_at)
        .bind(&item.created_at)
        .bind(&item.updated_at)
        .execute(&mut *tx)
        .await?;
    }

    tx.commit().await?;
    Ok(())
}

pub async fn has_active_item_for_pair(
    pool: &SqlitePool,
    video_id: &str,
    channel_id: &str,
) -> Result<bool, sqlx::Error> {
    let (cnt,): (i64,) = sqlx::query_as(
        "SELECT COUNT(*)
         FROM description_job_items i
         INNER JOIN description_jobs j ON j.id = i.job_id
         WHERE i.video_id = ? AND i.channel_id = ?
           AND j.status IN ('pending', 'running')
           AND i.status IN ('pending', 'running')",
    )
    .bind(video_id)
    .bind(channel_id)
    .fetch_one(pool)
    .await?;
    Ok(cnt > 0)
}

pub async fn list_jobs(pool: &SqlitePool) -> Result<Vec<DescriptionJobRecord>, sqlx::Error> {
    sqlx::query_as::<_, DescriptionJobRecord>(
        "SELECT * FROM description_jobs ORDER BY created_at DESC LIMIT 100",
    )
    .fetch_all(pool)
    .await
}

pub async fn get_job(
    pool: &SqlitePool,
    id: &str,
) -> Result<Option<DescriptionJobRecord>, sqlx::Error> {
    sqlx::query_as::<_, DescriptionJobRecord>("SELECT * FROM description_jobs WHERE id = ?")
        .bind(id)
        .fetch_optional(pool)
        .await
}

pub async fn list_job_items(
    pool: &SqlitePool,
    job_id: &str,
) -> Result<Vec<DescriptionJobItemRecord>, sqlx::Error> {
    sqlx::query_as::<_, DescriptionJobItemRecord>(
        "SELECT
            i.id, i.job_id, i.video_id, v.filename AS video_filename,
            i.channel_id, c.name AS channel_name, i.status, i.attempt_count, i.max_attempts,
            i.result_version_id, i.error_code, i.error_message,
            i.started_at, i.completed_at, i.created_at, i.updated_at
         FROM description_job_items i
         LEFT JOIN videos v ON v.id = i.video_id
         LEFT JOIN channels c ON c.id = i.channel_id
         WHERE i.job_id = ?
         ORDER BY i.created_at ASC, i.id ASC",
    )
    .bind(job_id)
    .fetch_all(pool)
    .await
}

pub async fn get_job_item(
    pool: &SqlitePool,
    item_id: &str,
) -> Result<Option<DescriptionJobItemRecord>, sqlx::Error> {
    sqlx::query_as::<_, DescriptionJobItemRecord>(
        "SELECT
            i.id, i.job_id, i.video_id, v.filename AS video_filename,
            i.channel_id, c.name AS channel_name, i.status, i.attempt_count, i.max_attempts,
            i.result_version_id, i.error_code, i.error_message,
            i.started_at, i.completed_at, i.created_at, i.updated_at
         FROM description_job_items i
         LEFT JOIN videos v ON v.id = i.video_id
         LEFT JOIN channels c ON c.id = i.channel_id
         WHERE i.id = ?",
    )
    .bind(item_id)
    .fetch_optional(pool)
    .await
}

pub async fn update_job_status(
    pool: &SqlitePool,
    job_id: &str,
    status: &str,
    started_at: Option<&str>,
    completed_at: Option<&str>,
    now: &str,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "UPDATE description_jobs
         SET status = ?,
             started_at = COALESCE(?, started_at),
             completed_at = COALESCE(?, completed_at),
             updated_at = ?
         WHERE id = ?",
    )
    .bind(status)
    .bind(started_at)
    .bind(completed_at)
    .bind(now)
    .bind(job_id)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn cancel_pending_items(
    pool: &SqlitePool,
    job_id: &str,
    now: &str,
) -> Result<u64, sqlx::Error> {
    let res = sqlx::query(
        "UPDATE description_job_items
         SET status = 'cancelled', completed_at = ?, updated_at = ?
         WHERE job_id = ? AND status IN ('pending', 'interrupted')",
    )
    .bind(now)
    .bind(now)
    .bind(job_id)
    .execute(pool)
    .await?;
    Ok(res.rows_affected())
}

pub async fn reset_items_for_retry(
    pool: &SqlitePool,
    job_id: &str,
    include_interrupted: bool,
    now: &str,
) -> Result<u64, sqlx::Error> {
    let sql = if include_interrupted {
        "UPDATE description_job_items
         SET status = 'pending', error_code = NULL, error_message = NULL, completed_at = NULL, updated_at = ?
         WHERE job_id = ? AND status IN ('failed', 'interrupted', 'cancelled')"
    } else {
        "UPDATE description_job_items
         SET status = 'pending', error_code = NULL, error_message = NULL, completed_at = NULL, updated_at = ?
         WHERE job_id = ? AND status = 'failed'"
    };
    let res = sqlx::query(sql)
        .bind(now)
        .bind(job_id)
        .execute(pool)
        .await?;
    Ok(res.rows_affected())
}

#[allow(clippy::too_many_arguments)]
pub async fn update_job_item(
    pool: &SqlitePool,
    item_id: &str,
    status: &str,
    increment_attempt: bool,
    result_version_id: Option<&str>,
    error_code: Option<&str>,
    error_message: Option<&str>,
    started_at: Option<&str>,
    completed_at: Option<&str>,
    now: &str,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "UPDATE description_job_items
         SET status = ?,
             attempt_count = attempt_count + ?,
             result_version_id = COALESCE(?, result_version_id),
             error_code = ?,
             error_message = ?,
             started_at = COALESCE(?, started_at),
             completed_at = ?,
             updated_at = ?
         WHERE id = ?",
    )
    .bind(status)
    .bind(if increment_attempt { 1 } else { 0 })
    .bind(result_version_id)
    .bind(error_code)
    .bind(error_message)
    .bind(started_at)
    .bind(completed_at)
    .bind(now)
    .bind(item_id)
    .execute(pool)
    .await?;
    Ok(())
}

/// Recomputes authoritative completed/failed/cancelled counters from `description_job_items`.
pub async fn refresh_job_counters(
    pool: &SqlitePool,
    job_id: &str,
    now: &str,
) -> Result<DescriptionJobRecord, sqlx::Error> {
    let (total, completed, failed, cancelled): (i64, i64, i64, i64) = sqlx::query_as(
        "SELECT
            COUNT(*),
            COALESCE(SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END), 0),
            COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0),
            COALESCE(SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END), 0)
         FROM description_job_items
         WHERE job_id = ?",
    )
    .bind(job_id)
    .fetch_one(pool)
    .await?;

    sqlx::query(
        "UPDATE description_jobs
         SET total_items = ?, completed_items = ?, failed_items = ?, cancelled_items = ?, updated_at = ?
         WHERE id = ?",
    )
    .bind(total)
    .bind(completed)
    .bind(failed)
    .bind(cancelled)
    .bind(now)
    .bind(job_id)
    .execute(pool)
    .await?;

    get_job(pool, job_id)
        .await?
        .ok_or(sqlx::Error::RowNotFound)
}
