use crate::models::CaptionRecord;
use sqlx::SqlitePool;

pub async fn upsert_by_file_path(pool: &SqlitePool, cap: &CaptionRecord) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO captions (
            id, video_id, filename, normalized_stem, file_path, encoding, line_ending,
            content_preview, full_content, status, is_manual, error_message, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(file_path) DO UPDATE SET
            video_id = excluded.video_id,
            filename = excluded.filename,
            normalized_stem = excluded.normalized_stem,
            encoding = excluded.encoding,
            line_ending = excluded.line_ending,
            content_preview = excluded.content_preview,
            full_content = excluded.full_content,
            status = excluded.status,
            is_manual = excluded.is_manual,
            error_message = excluded.error_message,
            updated_at = excluded.updated_at",
    )
    .bind(&cap.id)
    .bind(&cap.video_id)
    .bind(&cap.filename)
    .bind(&cap.normalized_stem)
    .bind(&cap.file_path)
    .bind(&cap.encoding)
    .bind(&cap.line_ending)
    .bind(&cap.content_preview)
    .bind(&cap.full_content)
    .bind(&cap.status)
    .bind(if cap.is_manual { 1 } else { 0 })
    .bind(&cap.error_message)
    .bind(&cap.created_at)
    .bind(&cap.updated_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn upsert_missing_for_video(
    pool: &SqlitePool,
    cap: &CaptionRecord,
) -> Result<(), sqlx::Error> {
    // Only insert missing marker if no caption currently exists for this video
    let existing: Option<(String,)> =
        sqlx::query_as("SELECT id FROM captions WHERE video_id = ? LIMIT 1")
            .bind(&cap.video_id)
            .fetch_optional(pool)
            .await?;

    if existing.is_none() {
        sqlx::query(
            "INSERT INTO captions (
                id, video_id, filename, normalized_stem, file_path, encoding, line_ending,
                content_preview, full_content, status, is_manual, error_message, created_at, updated_at
            ) VALUES (?, ?, ?, ?, NULL, ?, ?, '', '', 'missing_caption', 0, NULL, ?, ?)",
        )
        .bind(&cap.id)
        .bind(&cap.video_id)
        .bind(&cap.filename)
        .bind(&cap.normalized_stem)
        .bind(&cap.encoding)
        .bind(&cap.line_ending)
        .bind(&cap.created_at)
        .bind(&cap.updated_at)
        .execute(pool)
        .await?;
    }
    Ok(())
}

pub async fn clear_missing_markers_for_video(
    pool: &SqlitePool,
    video_id: &str,
) -> Result<(), sqlx::Error> {
    sqlx::query("DELETE FROM captions WHERE video_id = ? AND status = 'missing_caption'")
        .bind(video_id)
        .execute(pool)
        .await?;
    Ok(())
}

pub async fn detach_video_captions(
    pool: &SqlitePool,
    video_id: &str,
) -> Result<(), sqlx::Error> {
    sqlx::query("DELETE FROM captions WHERE video_id = ? AND file_path IS NULL")
        .bind(video_id)
        .execute(pool)
        .await?;
    sqlx::query("UPDATE captions SET video_id = NULL, is_manual = 0, status = 'orphan_caption' WHERE video_id = ?")
        .bind(video_id)
        .execute(pool)
        .await?;
    Ok(())
}

pub async fn list_all(
    pool: &SqlitePool,
    status_filter: Option<&str>,
) -> Result<Vec<CaptionRecord>, sqlx::Error> {
    if let Some(status) = status_filter {
        if !status.is_empty() && status != "all" {
            return sqlx::query_as::<_, CaptionRecord>(
                "SELECT * FROM captions WHERE status = ? ORDER BY filename ASC",
            )
            .bind(status)
            .fetch_all(pool)
            .await;
        }
    }
    sqlx::query_as::<_, CaptionRecord>("SELECT * FROM captions ORDER BY filename ASC")
        .fetch_all(pool)
        .await
}

pub async fn get_by_video_id(
    pool: &SqlitePool,
    video_id: &str,
) -> Result<Option<CaptionRecord>, sqlx::Error> {
    sqlx::query_as::<_, CaptionRecord>(
        "SELECT * FROM captions WHERE video_id = ? ORDER BY is_manual DESC, updated_at DESC LIMIT 1",
    )
    .bind(video_id)
    .fetch_optional(pool)
    .await
}

pub async fn count_by_status(pool: &SqlitePool, status: &str) -> Result<i64, sqlx::Error> {
    let (count,): (i64,) = sqlx::query_as("SELECT COUNT(*) FROM captions WHERE status = ?")
        .bind(status)
        .fetch_one(pool)
        .await?;
    Ok(count)
}
