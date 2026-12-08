use crate::models::{VideoRecord, VideoView};
use sqlx::{Row, SqlitePool};

pub async fn insert(pool: &SqlitePool, video: &VideoRecord) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO videos (
            id, filename, normalized_stem, file_path, file_size, sha256, extension,
            duration_seconds, width, height, format_name, status, is_missing,
            approved_description, approved_title, imported_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&video.id)
    .bind(&video.filename)
    .bind(&video.normalized_stem)
    .bind(&video.file_path)
    .bind(video.file_size)
    .bind(&video.sha256)
    .bind(&video.extension)
    .bind(video.duration_seconds)
    .bind(video.width)
    .bind(video.height)
    .bind(&video.format_name)
    .bind(&video.status)
    .bind(if video.is_missing { 1 } else { 0 })
    .bind(&video.approved_description)
    .bind(&video.approved_title)
    .bind(&video.imported_at)
    .bind(&video.updated_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn find_by_file_path(
    pool: &SqlitePool,
    file_path: &str,
) -> Result<Option<VideoRecord>, sqlx::Error> {
    sqlx::query_as::<_, VideoRecord>("SELECT * FROM videos WHERE file_path = ?")
        .bind(file_path)
        .fetch_optional(pool)
        .await
}

pub async fn find_by_sha256(
    pool: &SqlitePool,
    sha256: &str,
) -> Result<Vec<VideoRecord>, sqlx::Error> {
    sqlx::query_as::<_, VideoRecord>("SELECT * FROM videos WHERE sha256 = ?")
        .bind(sha256)
        .fetch_all(pool)
        .await
}

/// Updates an existing video record when the file at the same `file_path` was replaced/re-exported on disk.
#[allow(clippy::too_many_arguments)]
pub async fn update_file_content_metadata(
    pool: &SqlitePool,
    id: &str,
    file_size: i64,
    sha256: &str,
    duration_seconds: Option<f64>,
    width: Option<i64>,
    height: Option<i64>,
    format_name: Option<&str>,
    now: &str,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "UPDATE videos
         SET file_size = ?,
             sha256 = ?,
             duration_seconds = ?,
             width = ?,
             height = ?,
             format_name = ?,
             is_missing = 0,
             updated_at = ?
         WHERE id = ?",
    )
    .bind(file_size)
    .bind(sha256)
    .bind(duration_seconds)
    .bind(width)
    .bind(height)
    .bind(format_name)
    .bind(now)
    .bind(id)
    .execute(pool)
    .await?;
    Ok(())
}

/// Per-channel real upload/schedule activity for a given video SHA-256.
#[derive(Debug, Clone, sqlx::FromRow)]
pub struct Sha256ChannelActivity {
    pub sha256: String,
    pub channel_id: String,
    pub channel_name: String,
    pub activity_kind: String, // "uploaded" | "queued" | "failed_previously"
}

/// Batch-fetches real (non-simulated) upload & schedule activity for a set of SHA-256 hashes.
/// Distinguishes actually uploaded/queued videos per channel from videos merely imported into `videos`.
pub async fn find_channel_upload_activity_by_sha256s(
    pool: &SqlitePool,
    sha256s: &[String],
) -> Result<Vec<Sha256ChannelActivity>, sqlx::Error> {
    if sha256s.is_empty() {
        return Ok(Vec::new());
    }
    let mut results = Vec::new();
    for chunk in sha256s.chunks(300) {
        let placeholders = vec!["?"; chunk.len()].join(", ");
        let sql = format!(
            "SELECT DISTINCT
                v.sha256 AS sha256,
                t.channel_id AS channel_id,
                c.name AS channel_name,
                CASE
                    WHEN t.upload_stage = 'completed' OR t.state = 'completed' OR (t.youtube_video_id IS NOT NULL AND TRIM(t.youtube_video_id) != '')
                        THEN 'uploaded'
                    WHEN t.upload_stage IN ('failed', 'cancelled') OR t.state IN ('failed', 'cancelled')
                        THEN 'failed_previously'
                    ELSE 'queued'
                END AS activity_kind
             FROM upload_tasks t
             INNER JOIN videos v ON v.id = t.video_id
             INNER JOIN channels c ON c.id = t.channel_id
             WHERE t.is_simulated = 0
               AND v.sha256 IN ({placeholders})
             UNION
             SELECT DISTINCT
                v.sha256 AS sha256,
                sp.channel_id AS channel_id,
                c.name AS channel_name,
                'queued' AS activity_kind
             FROM scheduled_publications sp
             INNER JOIN videos v ON v.id = sp.video_id
             INNER JOIN channels c ON c.id = sp.channel_id
             WHERE sp.status NOT IN ('cancelled', 'execution_failed', 'requires_attention')
               AND v.sha256 IN ({placeholders})"
        );
        let mut q = sqlx::query_as::<_, Sha256ChannelActivity>(&sql);
        for h in chunk {
            q = q.bind(h);
        }
        for h in chunk {
            q = q.bind(h);
        }
        let mut batch = q.fetch_all(pool).await?;
        results.append(&mut batch);
    }
    Ok(results)
}

/// Lightweight projection for fast batch duplicate & metadata lookup during folder scans.
#[derive(Debug, Clone, sqlx::FromRow)]
pub struct VideoDuplicateCandidate {
    pub id: String,
    pub file_path: String,
    pub file_size: i64,
    pub sha256: String,
    pub duration_seconds: Option<f64>,
    pub width: Option<i64>,
    pub height: Option<i64>,
}

/// Fetch existing library videos matching any of the provided byte sizes in batched queries.
/// Allows Quick Upload scanning to skip SHA-256 hashing for videos whose size has no possible match.
pub async fn find_duplicate_candidates_by_sizes(
    pool: &SqlitePool,
    sizes: &[i64],
) -> Result<Vec<VideoDuplicateCandidate>, sqlx::Error> {
    if sizes.is_empty() {
        return Ok(Vec::new());
    }
    let mut results = Vec::new();
    // Chunk below SQLite's 999 bind parameter limit
    for chunk in sizes.chunks(500) {
        let placeholders = vec!["?"; chunk.len()].join(", ");
        let sql = format!(
            "SELECT id, file_path, file_size, sha256, duration_seconds, width, height \
             FROM videos WHERE file_size IN ({placeholders})"
        );
        let mut q = sqlx::query_as::<_, VideoDuplicateCandidate>(&sql);
        for &sz in chunk {
            q = q.bind(sz);
        }
        let mut batch = q.fetch_all(pool).await?;
        results.append(&mut batch);
    }
    Ok(results)
}

pub async fn find_by_id(
    pool: &SqlitePool,
    id: &str,
) -> Result<Option<VideoRecord>, sqlx::Error> {
    sqlx::query_as::<_, VideoRecord>("SELECT * FROM videos WHERE id = ?")
        .bind(id)
        .fetch_optional(pool)
        .await
}

pub async fn list_all_records(pool: &SqlitePool) -> Result<Vec<VideoRecord>, sqlx::Error> {
    sqlx::query_as::<_, VideoRecord>("SELECT * FROM videos ORDER BY imported_at DESC")
        .fetch_all(pool)
        .await
}

pub async fn list_recent(pool: &SqlitePool, limit: i64) -> Result<Vec<VideoRecord>, sqlx::Error> {
    sqlx::query_as::<_, VideoRecord>("SELECT * FROM videos ORDER BY imported_at DESC LIMIT ?")
        .bind(limit)
        .fetch_all(pool)
        .await
}

/// Optimized paginated video listing using SQL subqueries (eliminates N+1 queries)
/// and supports optional search, caption status filter, channel-specific description status,
/// and SQL LIMIT/OFFSET pagination for large video libraries.
pub async fn list_views_paginated(
    pool: &SqlitePool,
    search: Option<&str>,
    caption_status_filter: Option<&str>,
    channel_id: Option<&str>,
    limit: Option<i64>,
    offset: Option<i64>,
) -> Result<(Vec<VideoView>, i64), sqlx::Error> {
    let search_pattern = search
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(|s| format!("%{}%", s.to_lowercase()));

    let cap_filter = caption_status_filter
        .map(str::trim)
        .filter(|s| !s.is_empty() && *s != "all");

    let ch_id = channel_id.map(str::trim).filter(|s| !s.is_empty());

    let effective_limit = limit.unwrap_or(500).clamp(1, 2000);
    let effective_offset = offset.unwrap_or(0).max(0);

    let sql = "
        WITH ranked_captions AS (
            SELECT
                id, video_id, status, filename, content_preview, full_content,
                ROW_NUMBER() OVER (PARTITION BY video_id ORDER BY is_manual DESC, updated_at DESC) AS rn
            FROM captions
            WHERE video_id IS NOT NULL
        ),
        dup_counts AS (
            SELECT sha256, COUNT(*) AS cnt FROM videos GROUP BY sha256
        ),
        base AS (
            SELECT
                v.id, v.filename, v.normalized_stem, v.file_path, v.file_size, v.sha256, v.extension,
                v.duration_seconds, v.width, v.height, v.format_name, v.status, v.is_missing,
                v.approved_description, v.approved_title, v.imported_at, v.updated_at,
                rc.id AS caption_id,
                COALESCE(rc.status, 'missing_caption') AS caption_status,
                rc.filename AS caption_filename,
                rc.content_preview AS caption_preview,
                rc.full_content AS caption_full_content,
                COALESCE(dc.cnt, 1) AS duplicate_content_count,
                CASE
                    WHEN ?3 IS NOT NULL THEN COALESCE(
                        (SELECT vd.status FROM video_descriptions vd WHERE vd.video_id = v.id AND vd.channel_id = ?3 LIMIT 1),
                        'not_generated'
                    )
                    WHEN EXISTS (SELECT 1 FROM video_descriptions vd WHERE vd.video_id = v.id AND vd.status = 'approved')
                         OR (v.approved_description IS NOT NULL AND TRIM(v.approved_description) != '')
                        THEN 'approved'
                    WHEN EXISTS (SELECT 1 FROM video_descriptions vd WHERE vd.video_id = v.id AND vd.status = 'generating')
                        THEN 'generating'
                    WHEN EXISTS (SELECT 1 FROM video_descriptions vd WHERE vd.video_id = v.id AND vd.status = 'edited')
                        THEN 'edited'
                    WHEN EXISTS (SELECT 1 FROM video_descriptions vd WHERE vd.video_id = v.id AND vd.status = 'draft')
                         OR EXISTS (SELECT 1 FROM description_history dh WHERE dh.video_id = v.id)
                        THEN 'draft'
                    WHEN EXISTS (SELECT 1 FROM video_descriptions vd WHERE vd.video_id = v.id AND vd.status = 'failed')
                        THEN 'failed'
                    ELSE 'not_generated'
                END AS description_status
            FROM videos v
            LEFT JOIN ranked_captions rc ON rc.video_id = v.id AND rc.rn = 1
            LEFT JOIN dup_counts dc ON dc.sha256 = v.sha256
            WHERE (?1 IS NULL OR LOWER(v.filename) LIKE ?1 OR LOWER(v.file_path) LIKE ?1 OR LOWER(v.sha256) LIKE ?1)
              AND (?2 IS NULL OR COALESCE(rc.status, 'missing_caption') = ?2)
        )
        SELECT *, COUNT(*) OVER() AS total_rows
        FROM base
        ORDER BY imported_at DESC
        LIMIT ?4 OFFSET ?5
    ";

    let rows = sqlx::query(sql)
        .bind(&search_pattern)
        .bind(cap_filter)
        .bind(ch_id)
        .bind(effective_limit)
        .bind(effective_offset)
        .fetch_all(pool)
        .await?;

    let total_count: i64 = rows
        .first()
        .map(|r| r.get::<i64, _>("total_rows"))
        .unwrap_or(0);

    let mut views = Vec::with_capacity(rows.len());
    for r in rows {
        let rec = VideoRecord {
            id: r.get("id"),
            filename: r.get("filename"),
            normalized_stem: r.get("normalized_stem"),
            file_path: r.get("file_path"),
            file_size: r.get("file_size"),
            sha256: r.get("sha256"),
            extension: r.get("extension"),
            duration_seconds: r.get("duration_seconds"),
            width: r.get("width"),
            height: r.get("height"),
            format_name: r.get("format_name"),
            status: r.get("status"),
            is_missing: r.get::<i64, _>("is_missing") != 0,
            approved_description: r.get("approved_description"),
            approved_title: r.get("approved_title"),
            imported_at: r.get("imported_at"),
            updated_at: r.get("updated_at"),
        };
        views.push(VideoView {
            video: rec,
            caption_id: r.get("caption_id"),
            caption_status: r.get("caption_status"),
            caption_filename: r.get("caption_filename"),
            caption_preview: r.get("caption_preview"),
            caption_full_content: r.get("caption_full_content"),
            description_status: r.get("description_status"),
            duplicate_content_count: r.get("duplicate_content_count"),
        });
    }

    Ok((views, total_count))
}

/// Backward-compatible wrapper used by existing callers/tests.
pub async fn list_views(
    pool: &SqlitePool,
    search: Option<&str>,
    caption_status_filter: Option<&str>,
) -> Result<Vec<VideoView>, sqlx::Error> {
    let (views, _) = list_views_paginated(pool, search, caption_status_filter, None, None, None).await?;
    Ok(views)
}

pub async fn set_missing_flag(
    pool: &SqlitePool,
    id: &str,
    is_missing: bool,
    now: &str,
) -> Result<(), sqlx::Error> {
    sqlx::query("UPDATE videos SET is_missing = ?, updated_at = ? WHERE id = ?")
        .bind(if is_missing { 1 } else { 0 })
        .bind(now)
        .bind(id)
        .execute(pool)
        .await?;
    Ok(())
}

pub async fn set_approved_description(
    pool: &SqlitePool,
    video_id: &str,
    title: Option<&str>,
    description: &str,
    now: &str,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "UPDATE videos SET approved_title = COALESCE(?, approved_title), approved_description = ?, updated_at = ? WHERE id = ?",
    )
    .bind(title)
    .bind(description)
    .bind(now)
    .bind(video_id)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn delete_by_id(pool: &SqlitePool, id: &str) -> Result<u64, sqlx::Error> {
    let res = sqlx::query("DELETE FROM videos WHERE id = ?")
        .bind(id)
        .execute(pool)
        .await?;
    Ok(res.rows_affected())
}

pub async fn count_all(pool: &SqlitePool) -> Result<i64, sqlx::Error> {
    let (count,): (i64,) = sqlx::query_as("SELECT COUNT(*) FROM videos")
        .fetch_one(pool)
        .await?;
    Ok(count)
}

pub async fn insert_batch(
    pool: &SqlitePool,
    id: &str,
    name: &str,
    source_path: &str,
    total_items: i64,
    created_at: &str,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO batches (id, name, source_path, total_items, created_at) VALUES (?, ?, ?, ?, ?)",
    )
    .bind(id)
    .bind(name)
    .bind(source_path)
    .bind(total_items)
    .bind(created_at)
    .execute(pool)
    .await?;
    Ok(())
}
