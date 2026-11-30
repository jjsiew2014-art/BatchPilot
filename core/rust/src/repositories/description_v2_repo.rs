use crate::models::{DescriptionVersionRecord, VideoDescriptionRecord, VideoDescriptionView};
use sqlx::SqlitePool;

pub async fn get_by_video_channel(
    pool: &SqlitePool,
    video_id: &str,
    channel_id: &str,
) -> Result<Option<VideoDescriptionRecord>, sqlx::Error> {
    sqlx::query_as::<_, VideoDescriptionRecord>(
        "SELECT * FROM video_descriptions WHERE video_id = ? AND channel_id = ?",
    )
    .bind(video_id)
    .bind(channel_id)
    .fetch_optional(pool)
    .await
}

pub async fn get_view_by_video_channel(
    pool: &SqlitePool,
    video_id: &str,
    channel_id: &str,
) -> Result<Option<VideoDescriptionView>, sqlx::Error> {
    sqlx::query_as::<_, VideoDescriptionView>(
        "SELECT
            vd.id, vd.video_id, v.filename AS video_filename,
            vd.channel_id, c.name AS channel_name,
            vd.status, vd.current_version_id, vd.approved_version_id,
            cv.version_number AS current_version_number,
            cv.content AS current_content,
            cv.source_type AS current_source_type,
            av.content AS approved_content,
            vd.title_input, vd.artist_input, vd.album_input, vd.year_input, vd.custom_text,
            vd.last_error, vd.created_at, vd.updated_at
         FROM video_descriptions vd
         INNER JOIN videos v ON v.id = vd.video_id
         INNER JOIN channels c ON c.id = vd.channel_id
         LEFT JOIN description_versions cv ON cv.id = vd.current_version_id
         LEFT JOIN description_versions av ON av.id = vd.approved_version_id
         WHERE vd.video_id = ? AND vd.channel_id = ?",
    )
    .bind(video_id)
    .bind(channel_id)
    .fetch_optional(pool)
    .await
}

pub async fn list_views(
    pool: &SqlitePool,
    channel_id: Option<&str>,
    status_filter: Option<&str>,
    search: Option<&str>,
    limit: i64,
    offset: i64,
) -> Result<Vec<VideoDescriptionView>, sqlx::Error> {
    let ch = channel_id.map(str::trim).filter(|s| !s.is_empty() && *s != "all");
    let st = status_filter.map(str::trim).filter(|s| !s.is_empty() && *s != "all");
    let pat = search
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(|s| format!("%{}%", s.to_lowercase()));

    sqlx::query_as::<_, VideoDescriptionView>(
        "SELECT
            vd.id, vd.video_id, v.filename AS video_filename,
            vd.channel_id, c.name AS channel_name,
            vd.status, vd.current_version_id, vd.approved_version_id,
            cv.version_number AS current_version_number,
            cv.content AS current_content,
            cv.source_type AS current_source_type,
            av.content AS approved_content,
            vd.title_input, vd.artist_input, vd.album_input, vd.year_input, vd.custom_text,
            vd.last_error, vd.created_at, vd.updated_at
         FROM video_descriptions vd
         INNER JOIN videos v ON v.id = vd.video_id
         INNER JOIN channels c ON c.id = vd.channel_id
         LEFT JOIN description_versions cv ON cv.id = vd.current_version_id
         LEFT JOIN description_versions av ON av.id = vd.approved_version_id
         WHERE (?1 IS NULL OR vd.channel_id = ?1)
           AND (?2 IS NULL OR vd.status = ?2)
           AND (?3 IS NULL OR LOWER(v.filename) LIKE ?3 OR LOWER(vd.title_input) LIKE ?3 OR LOWER(COALESCE(cv.content, '')) LIKE ?3)
         ORDER BY vd.updated_at DESC
         LIMIT ?4 OFFSET ?5",
    )
    .bind(ch)
    .bind(st)
    .bind(pat)
    .bind(limit.clamp(1, 1000))
    .bind(offset.max(0))
    .fetch_all(pool)
    .await
}

pub async fn insert_description(
    pool: &SqlitePool,
    rec: &VideoDescriptionRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO video_descriptions (
            id, video_id, channel_id, status, current_version_id, approved_version_id,
            title_input, artist_input, album_input, year_input, custom_text, last_error,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&rec.id)
    .bind(&rec.video_id)
    .bind(&rec.channel_id)
    .bind(&rec.status)
    .bind(&rec.current_version_id)
    .bind(&rec.approved_version_id)
    .bind(&rec.title_input)
    .bind(&rec.artist_input)
    .bind(&rec.album_input)
    .bind(&rec.year_input)
    .bind(&rec.custom_text)
    .bind(&rec.last_error)
    .bind(&rec.created_at)
    .bind(&rec.updated_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn update_description(
    pool: &SqlitePool,
    rec: &VideoDescriptionRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "UPDATE video_descriptions
         SET status = ?, current_version_id = ?, approved_version_id = ?,
             title_input = ?, artist_input = ?, album_input = ?, year_input = ?, custom_text = ?,
             last_error = ?, updated_at = ?
         WHERE id = ?",
    )
    .bind(&rec.status)
    .bind(&rec.current_version_id)
    .bind(&rec.approved_version_id)
    .bind(&rec.title_input)
    .bind(&rec.artist_input)
    .bind(&rec.album_input)
    .bind(&rec.year_input)
    .bind(&rec.custom_text)
    .bind(&rec.last_error)
    .bind(&rec.updated_at)
    .bind(&rec.id)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn next_version_number(
    pool: &SqlitePool,
    description_id: &str,
) -> Result<i64, sqlx::Error> {
    let (max_v,): (Option<i64>,) = sqlx::query_as(
        "SELECT MAX(version_number) FROM description_versions WHERE description_id = ?",
    )
    .bind(description_id)
    .fetch_one(pool)
    .await?;
    Ok(max_v.unwrap_or(0) + 1)
}

pub async fn insert_version(
    pool: &SqlitePool,
    ver: &DescriptionVersionRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO description_versions (
            id, description_id, video_id, channel_id, version_number, content, source_type,
            provider_id, provider_name, model_name, prompt_preset_id, template_id,
            prompt_resolved, is_approved, duration_ms, prompt_tokens, completion_tokens,
            total_tokens, finish_reason, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&ver.id)
    .bind(&ver.description_id)
    .bind(&ver.video_id)
    .bind(&ver.channel_id)
    .bind(ver.version_number)
    .bind(&ver.content)
    .bind(&ver.source_type)
    .bind(&ver.provider_id)
    .bind(&ver.provider_name)
    .bind(&ver.model_name)
    .bind(&ver.prompt_preset_id)
    .bind(&ver.template_id)
    .bind(&ver.prompt_resolved)
    .bind(if ver.is_approved { 1 } else { 0 })
    .bind(ver.duration_ms)
    .bind(ver.prompt_tokens)
    .bind(ver.completion_tokens)
    .bind(ver.total_tokens)
    .bind(&ver.finish_reason)
    .bind(&ver.created_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn mark_version_approved(
    pool: &SqlitePool,
    version_id: &str,
) -> Result<(), sqlx::Error> {
    sqlx::query("UPDATE description_versions SET is_approved = 1 WHERE id = ?")
        .bind(version_id)
        .execute(pool)
        .await?;
    Ok(())
}

pub async fn get_version(
    pool: &SqlitePool,
    version_id: &str,
) -> Result<Option<DescriptionVersionRecord>, sqlx::Error> {
    sqlx::query_as::<_, DescriptionVersionRecord>(
        "SELECT * FROM description_versions WHERE id = ?",
    )
    .bind(version_id)
    .fetch_optional(pool)
    .await
}

pub async fn list_versions(
    pool: &SqlitePool,
    video_id: &str,
    channel_id: &str,
) -> Result<Vec<DescriptionVersionRecord>, sqlx::Error> {
    sqlx::query_as::<_, DescriptionVersionRecord>(
        "SELECT * FROM description_versions
         WHERE video_id = ? AND channel_id = ?
         ORDER BY version_number DESC",
    )
    .bind(video_id)
    .bind(channel_id)
    .fetch_all(pool)
    .await
}
