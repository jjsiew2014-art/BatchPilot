use crate::upload::models::{
    BrowserProfileV4Record, ChannelUploadReportRow, ChannelUploadSettingsRecord,
    DailyUploadReportRow, ThumbnailAssetRecord, UploadArtifactRecord, UploadAttemptRecord,
    UploadTaskV4View, UploadVerificationRecord,
};
use sqlx::{Row, SqlitePool};

const TASK_V4_SELECT: &str = "
SELECT
    t.id, t.video_id, v.filename AS video_filename, v.file_path AS video_file_path,
    v.file_size AS video_file_size, v.sha256 AS video_sha256,
    t.channel_id, c.name AS channel_name,
    c.url AS channel_url, c.account_group,
    COALESCE(sap.profile_dir, bp.profile_dir) AS profile_dir, bp.auth_status AS profile_auth_status,
    t.scheduled_publication_id, t.description_version_id,
    dv.template_id AS description_template_id,
    dt.name AS description_template_name,
    t.browser_profile_id,
    t.thumbnail_asset_id, ta.file_path AS thumbnail_file_path,
    t.state, t.upload_stage, t.verification_status,
    t.recovery_status, t.next_retry_at, t.last_recovery_decision,
    t.title, t.description, t.visibility,
    t.scheduled_publish_utc, t.scheduled_timezone, t.audience_setting,
    t.tags_json, t.playlist_name, t.playlist_names_json, t.confirmation_mode,
    t.is_simulated, t.allow_reupload, t.progress_percent, t.progress_indeterminate,
    t.youtube_video_id, t.youtube_video_url,
    t.retry_count, t.max_retries, t.lock_owner, t.locked_at,
    t.scheduled_at, t.started_at, t.completed_at, t.verified_at,
    t.last_session_id, t.error_code, t.error_message,
    t.subtitle_file_path, t.subtitle_language, t.subtitle_enabled, t.subtitle_verified, t.set_as_premiere, t.altered_content,
    t.auto_upload_enabled, t.auto_upload_at_utc, t.auto_upload_timezone, t.auto_upload_triggered_at_utc, t.auto_upload_misfired_at_utc, t.auto_upload_cooldown_min_sec, t.auto_upload_cooldown_max_sec,
    t.quick_batch_id,
    t.created_at, t.updated_at
FROM upload_tasks t
INNER JOIN videos v ON v.id = t.video_id
INNER JOIN channels c ON c.id = t.channel_id
LEFT JOIN browser_profiles bp ON bp.channel_id = t.channel_id
LEFT JOIN shared_account_profiles sap ON sap.account_group = c.account_group AND c.account_group != ''
LEFT JOIN thumbnail_assets ta ON ta.id = t.thumbnail_asset_id
LEFT JOIN description_versions dv ON dv.id = t.description_version_id
LEFT JOIN description_templates dt ON dt.id = dv.template_id
";

pub async fn get_task_v4_view(
    pool: &SqlitePool,
    task_id: &str,
) -> Result<Option<UploadTaskV4View>, sqlx::Error> {
    let sql = format!("{TASK_V4_SELECT} WHERE t.id = ?");
    sqlx::query_as::<_, UploadTaskV4View>(&sql)
        .bind(task_id)
        .fetch_optional(pool)
        .await
}

pub async fn find_task_by_scheduled_publication(
    pool: &SqlitePool,
    scheduled_publication_id: &str,
) -> Result<Option<UploadTaskV4View>, sqlx::Error> {
    let sql = format!("{TASK_V4_SELECT} WHERE t.scheduled_publication_id = ? LIMIT 1");
    sqlx::query_as::<_, UploadTaskV4View>(&sql)
        .bind(scheduled_publication_id)
        .fetch_optional(pool)
        .await
}

pub async fn find_task_by_quick_batch(
    pool: &SqlitePool,
    quick_batch_id: &str,
    video_id: &str,
    channel_id: &str,
) -> Result<Option<UploadTaskV4View>, sqlx::Error> {
    let sql = format!(
        "{TASK_V4_SELECT} WHERE t.quick_batch_id = ? AND t.video_id = ? AND t.channel_id = ? LIMIT 1"
    );
    sqlx::query_as::<_, UploadTaskV4View>(&sql)
        .bind(quick_batch_id)
        .bind(video_id)
        .bind(channel_id)
        .fetch_optional(pool)
        .await
}

#[allow(clippy::too_many_arguments)]
pub async fn list_tasks_v4(
    pool: &SqlitePool,
    channel_id: Option<&str>,
    stage: Option<&str>,
    visibility: Option<&str>,
    verification_status: Option<&str>,
    start_date_utc: Option<&str>,
    end_date_utc: Option<&str>,
    search: Option<&str>,
    include_simulated: bool,
    limit: i64,
    offset: i64,
) -> Result<(Vec<UploadTaskV4View>, i64), sqlx::Error> {
    let search_pattern = search
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(|s| format!("%{}%", s.to_lowercase()));

    let mut where_clause = String::from(" WHERE 1=1");
    if !include_simulated {
        where_clause.push_str(" AND t.is_simulated = 0");
    }
    if channel_id.map(|s| !s.is_empty() && s != "all").unwrap_or(false) {
        where_clause.push_str(" AND t.channel_id = ?");
    }
    match stage.filter(|s| !s.is_empty() && *s != "all") {
        Some("pending_active") => {
            where_clause.push_str(" AND t.upload_stage NOT IN ('completed', 'cancelled')");
        }
        Some("active") => {
            where_clause.push_str(
                " AND t.upload_stage IN ('preparing','browser_starting','authenticating','uploading','processing','details_saving','thumbnail_saving','visibility_configuring','verifying')",
            );
        }
        Some("auto_upload") => {
            where_clause.push_str(
                " AND t.auto_upload_enabled = 1 AND t.upload_stage IN ('queued','failed','requires_attention')",
            );
        }
        Some(_) => {
            where_clause.push_str(" AND t.upload_stage = ?");
        }
        None => {}
    }
    if visibility.map(|s| !s.is_empty() && s != "all").unwrap_or(false) {
        where_clause.push_str(" AND t.visibility = ?");
    }
    if verification_status
        .map(|s| !s.is_empty() && s != "all")
        .unwrap_or(false)
    {
        where_clause.push_str(" AND t.verification_status = ?");
    }
    if start_date_utc.map(|s| !s.is_empty()).unwrap_or(false) {
        where_clause.push_str(" AND t.created_at >= ?");
    }
    if end_date_utc.map(|s| !s.is_empty()).unwrap_or(false) {
        where_clause.push_str(" AND t.created_at <= ?");
    }
    if search_pattern.is_some() {
        where_clause.push_str(
            " AND (LOWER(t.title) LIKE ? OR LOWER(v.filename) LIKE ? OR LOWER(COALESCE(t.youtube_video_id, '')) LIKE ?)",
        );
    }

    let count_sql = format!(
        "SELECT COUNT(*) FROM upload_tasks t INNER JOIN videos v ON v.id = t.video_id {where_clause}"
    );
    let mut cq = sqlx::query_as::<_, (i64,)>(&count_sql);
    let data_sql =
        format!("{TASK_V4_SELECT} {where_clause} ORDER BY t.created_at DESC LIMIT ? OFFSET ?");
    let mut dq = sqlx::query_as::<_, UploadTaskV4View>(&data_sql);

    if let Some(c) = channel_id.filter(|s| !s.is_empty() && *s != "all") {
        cq = cq.bind(c);
        dq = dq.bind(c);
    }
    if let Some(s) = stage.filter(|s| {
        !s.is_empty() && *s != "all" && *s != "pending_active" && *s != "active" && *s != "auto_upload"
    }) {
        cq = cq.bind(s);
        dq = dq.bind(s);
    }
    if let Some(v) = visibility.filter(|s| !s.is_empty() && *s != "all") {
        cq = cq.bind(v);
        dq = dq.bind(v);
    }
    if let Some(vs) = verification_status.filter(|s| !s.is_empty() && *s != "all") {
        cq = cq.bind(vs);
        dq = dq.bind(vs);
    }
    if let Some(sd) = start_date_utc.filter(|s| !s.is_empty()) {
        cq = cq.bind(sd);
        dq = dq.bind(sd);
    }
    if let Some(ed) = end_date_utc.filter(|s| !s.is_empty()) {
        cq = cq.bind(ed);
        dq = dq.bind(ed);
    }
    if let Some(ref pat) = search_pattern {
        cq = cq.bind(pat).bind(pat).bind(pat);
        dq = dq.bind(pat).bind(pat).bind(pat);
    }

    let total = cq.fetch_one(pool).await?.0;
    let rows = dq
        .bind(limit.clamp(1, 1000))
        .bind(offset.max(0))
        .fetch_all(pool)
        .await?;
    Ok((rows, total))
}

pub async fn count_active_channel_uploads(
    pool: &SqlitePool,
    channel_id: &str,
) -> Result<i64, sqlx::Error> {
    let (cnt,): (i64,) = sqlx::query_as(
        "SELECT COUNT(*) FROM upload_tasks
         WHERE channel_id = ?
           AND (lock_owner IS NOT NULL OR upload_stage IN (
               'preparing','browser_starting','authenticating','uploading',
               'processing','details_saving','thumbnail_saving','visibility_configuring','verifying'
           ))",
    )
    .bind(channel_id)
    .fetch_one(pool)
    .await?;
    Ok(cnt)
}

pub async fn try_acquire_upload_lock(
    pool: &SqlitePool,
    task_id: &str,
    owner: &str,
    now: &str,
) -> Result<bool, sqlx::Error> {
    let res = sqlx::query(
        "UPDATE upload_tasks
         SET lock_owner = ?, locked_at = ?, updated_at = ?
         WHERE id = ? AND (lock_owner IS NULL OR lock_owner = ?)",
    )
    .bind(owner)
    .bind(now)
    .bind(now)
    .bind(task_id)
    .bind(owner)
    .execute(pool)
    .await?;
    Ok(res.rows_affected() > 0)
}

pub async fn release_upload_lock(
    pool: &SqlitePool,
    task_id: &str,
    owner: Option<&str>,
    now: &str,
) -> Result<bool, sqlx::Error> {
    let res = if let Some(o) = owner {
        sqlx::query(
            "UPDATE upload_tasks SET lock_owner = NULL, locked_at = NULL, updated_at = ?
             WHERE id = ? AND lock_owner = ?",
        )
        .bind(now)
        .bind(task_id)
        .bind(o)
        .execute(pool)
        .await?
    } else {
        sqlx::query(
            "UPDATE upload_tasks SET lock_owner = NULL, locked_at = NULL, updated_at = ?
             WHERE id = ?",
        )
        .bind(now)
        .bind(task_id)
        .execute(pool)
        .await?
    };
    Ok(res.rows_affected() > 0)
}

pub async fn get_browser_profile_v4(
    pool: &SqlitePool,
    channel_id: &str,
) -> Result<Option<BrowserProfileV4Record>, sqlx::Error> {
    sqlx::query_as::<_, BrowserProfileV4Record>(
        "SELECT
            bp.id, bp.channel_id, c.name AS channel_name, c.account_group,
            COALESCE(sap.profile_dir, bp.profile_dir) AS profile_dir,
            bp.status, bp.auth_status, bp.expected_youtube_channel_id,
            bp.verified_channel_id, bp.verified_channel_name, bp.verified_channel_handle,
            bp.verified_at,
            bp.avatar_cache_path, bp.subscriber_count, bp.video_count,
            bp.total_views, bp.channel_description, bp.metadata_synced_at,
            bp.auth_message, bp.storage_bytes,
            bp.browser_version, bp.playwright_version,
            bp.last_checked_at, bp.created_at, bp.updated_at
         FROM browser_profiles bp
         INNER JOIN channels c ON c.id = bp.channel_id
         LEFT JOIN shared_account_profiles sap ON sap.account_group = c.account_group AND c.account_group != ''
         WHERE bp.channel_id = ?",
    )
    .bind(channel_id)
    .fetch_optional(pool)
    .await
}

pub async fn list_browser_profiles_v4(
    pool: &SqlitePool,
) -> Result<Vec<BrowserProfileV4Record>, sqlx::Error> {
    sqlx::query_as::<_, BrowserProfileV4Record>(
        "SELECT
            bp.id, bp.channel_id, c.name AS channel_name, c.account_group,
            COALESCE(sap.profile_dir, bp.profile_dir) AS profile_dir,
            bp.status, bp.auth_status, bp.expected_youtube_channel_id,
            bp.verified_channel_id, bp.verified_channel_name, bp.verified_channel_handle,
            bp.verified_at,
            bp.avatar_cache_path, bp.subscriber_count, bp.video_count,
            bp.total_views, bp.channel_description, bp.metadata_synced_at,
            bp.auth_message, bp.storage_bytes,
            bp.browser_version, bp.playwright_version,
            bp.last_checked_at, bp.created_at, bp.updated_at
         FROM browser_profiles bp
         INNER JOIN channels c ON c.id = bp.channel_id
         LEFT JOIN shared_account_profiles sap ON sap.account_group = c.account_group AND c.account_group != ''
         ORDER BY c.name ASC",
    )
    .fetch_all(pool)
    .await
}

pub async fn get_channel_upload_settings(
    pool: &SqlitePool,
    channel_id: &str,
) -> Result<Option<ChannelUploadSettingsRecord>, sqlx::Error> {
    sqlx::query_as::<_, ChannelUploadSettingsRecord>(
        "SELECT * FROM channel_upload_settings WHERE channel_id = ?",
    )
    .bind(channel_id)
    .fetch_optional(pool)
    .await
}

pub async fn upsert_channel_upload_settings(
    pool: &SqlitePool,
    rec: &ChannelUploadSettingsRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO channel_upload_settings (
            id, channel_id, default_visibility, default_audience, default_tags_json,
            default_playlist, thumbnail_policy, confirmation_mode, unattended_opt_in_at,
            expected_youtube_channel_id, expected_youtube_channel_handle, upload_concurrency,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(channel_id) DO UPDATE SET
            default_visibility = excluded.default_visibility,
            default_audience = excluded.default_audience,
            default_tags_json = excluded.default_tags_json,
            default_playlist = excluded.default_playlist,
            thumbnail_policy = excluded.thumbnail_policy,
            confirmation_mode = excluded.confirmation_mode,
            unattended_opt_in_at = excluded.unattended_opt_in_at,
            expected_youtube_channel_id = excluded.expected_youtube_channel_id,
            expected_youtube_channel_handle = excluded.expected_youtube_channel_handle,
            upload_concurrency = excluded.upload_concurrency,
            updated_at = excluded.updated_at",
    )
    .bind(&rec.id)
    .bind(&rec.channel_id)
    .bind(&rec.default_visibility)
    .bind(&rec.default_audience)
    .bind(&rec.default_tags_json)
    .bind(&rec.default_playlist)
    .bind(&rec.thumbnail_policy)
    .bind(&rec.confirmation_mode)
    .bind(&rec.unattended_opt_in_at)
    .bind(&rec.expected_youtube_channel_id)
    .bind(&rec.expected_youtube_channel_handle)
    .bind(rec.upload_concurrency)
    .bind(&rec.created_at)
    .bind(&rec.updated_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn insert_thumbnail(
    pool: &SqlitePool,
    rec: &ThumbnailAssetRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO thumbnail_assets (
            id, video_id, file_path, filename, sha256, mime_type, width, height,
            file_size, is_valid, validation_message, is_manual, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&rec.id)
    .bind(&rec.video_id)
    .bind(&rec.file_path)
    .bind(&rec.filename)
    .bind(&rec.sha256)
    .bind(&rec.mime_type)
    .bind(rec.width)
    .bind(rec.height)
    .bind(rec.file_size)
    .bind(if rec.is_valid { 1 } else { 0 })
    .bind(&rec.validation_message)
    .bind(if rec.is_manual { 1 } else { 0 })
    .bind(&rec.created_at)
    .bind(&rec.updated_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn get_latest_thumbnail_for_video(
    pool: &SqlitePool,
    video_id: &str,
) -> Result<Option<ThumbnailAssetRecord>, sqlx::Error> {
    sqlx::query_as::<_, ThumbnailAssetRecord>(
        "SELECT * FROM thumbnail_assets WHERE video_id = ? ORDER BY is_manual DESC, updated_at DESC LIMIT 1",
    )
    .bind(video_id)
    .fetch_optional(pool)
    .await
}

pub async fn list_thumbnails(
    pool: &SqlitePool,
    video_id: Option<&str>,
) -> Result<Vec<ThumbnailAssetRecord>, sqlx::Error> {
    if let Some(vid) = video_id.filter(|s| !s.is_empty()) {
        sqlx::query_as::<_, ThumbnailAssetRecord>(
            "SELECT * FROM thumbnail_assets WHERE video_id = ? ORDER BY updated_at DESC",
        )
        .bind(vid)
        .fetch_all(pool)
        .await
    } else {
        sqlx::query_as::<_, ThumbnailAssetRecord>(
            "SELECT * FROM thumbnail_assets ORDER BY updated_at DESC LIMIT 500",
        )
        .fetch_all(pool)
        .await
    }
}

pub async fn insert_attempt(
    pool: &SqlitePool,
    rec: &UploadAttemptRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO upload_attempts (
            id, task_id, session_id, attempt_number, started_stage, ended_stage,
            outcome, error_code, error_message, youtube_video_id, remote_checked,
            started_at, ended_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&rec.id)
    .bind(&rec.task_id)
    .bind(&rec.session_id)
    .bind(rec.attempt_number)
    .bind(&rec.started_stage)
    .bind(&rec.ended_stage)
    .bind(&rec.outcome)
    .bind(&rec.error_code)
    .bind(&rec.error_message)
    .bind(&rec.youtube_video_id)
    .bind(if rec.remote_checked { 1 } else { 0 })
    .bind(&rec.started_at)
    .bind(&rec.ended_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn list_attempts(
    pool: &SqlitePool,
    task_id: &str,
) -> Result<Vec<UploadAttemptRecord>, sqlx::Error> {
    sqlx::query_as::<_, UploadAttemptRecord>(
        "SELECT * FROM upload_attempts WHERE task_id = ? ORDER BY attempt_number DESC",
    )
    .bind(task_id)
    .fetch_all(pool)
    .await
}

pub async fn insert_verification(
    pool: &SqlitePool,
    rec: &UploadVerificationRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO upload_verifications (
            id, task_id, session_id, overall_status,
            file_upload_verified, video_record_verified, metadata_verified,
            thumbnail_verified, visibility_verified, schedule_verified,
            observed_video_id, observed_video_url, observed_title,
            observed_visibility, observed_schedule_text,
            limitations_json, details_json, verified_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&rec.id)
    .bind(&rec.task_id)
    .bind(&rec.session_id)
    .bind(&rec.overall_status)
    .bind(if rec.file_upload_verified { 1 } else { 0 })
    .bind(if rec.video_record_verified { 1 } else { 0 })
    .bind(if rec.metadata_verified { 1 } else { 0 })
    .bind(if rec.thumbnail_verified { 1 } else { 0 })
    .bind(if rec.visibility_verified { 1 } else { 0 })
    .bind(if rec.schedule_verified { 1 } else { 0 })
    .bind(&rec.observed_video_id)
    .bind(&rec.observed_video_url)
    .bind(&rec.observed_title)
    .bind(&rec.observed_visibility)
    .bind(&rec.observed_schedule_text)
    .bind(&rec.limitations_json)
    .bind(&rec.details_json)
    .bind(&rec.verified_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn list_verifications(
    pool: &SqlitePool,
    task_id: &str,
) -> Result<Vec<UploadVerificationRecord>, sqlx::Error> {
    sqlx::query_as::<_, UploadVerificationRecord>(
        "SELECT * FROM upload_verifications WHERE task_id = ? ORDER BY verified_at DESC",
    )
    .bind(task_id)
    .fetch_all(pool)
    .await
}

pub async fn insert_artifact(
    pool: &SqlitePool,
    rec: &UploadArtifactRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO upload_artifacts (id, task_id, session_id, artifact_type, file_path, stage, note, created_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&rec.id)
    .bind(&rec.task_id)
    .bind(&rec.session_id)
    .bind(&rec.artifact_type)
    .bind(&rec.file_path)
    .bind(&rec.stage)
    .bind(&rec.note)
    .bind(&rec.created_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn list_artifacts(
    pool: &SqlitePool,
    task_id: &str,
) -> Result<Vec<UploadArtifactRecord>, sqlx::Error> {
    sqlx::query_as::<_, UploadArtifactRecord>(
        "SELECT * FROM upload_artifacts WHERE task_id = ? ORDER BY created_at DESC",
    )
    .bind(task_id)
    .fetch_all(pool)
    .await
}

pub async fn channel_upload_report_rows(
    pool: &SqlitePool,
) -> Result<Vec<ChannelUploadReportRow>, sqlx::Error> {
    let rows = sqlx::query(
        "SELECT
            c.id,
            c.name,
            COUNT(t.id) AS total,
            COALESCE(SUM(CASE WHEN t.upload_stage = 'completed' THEN 1 ELSE 0 END), 0) AS completed,
            COALESCE(SUM(CASE WHEN t.upload_stage = 'completed' AND t.visibility = 'scheduled' THEN 1 ELSE 0 END), 0) AS scheduled,
            COALESCE(SUM(CASE WHEN t.upload_stage = 'failed' THEN 1 ELSE 0 END), 0) AS failed,
            COALESCE(SUM(CASE WHEN t.upload_stage = 'requires_attention' THEN 1 ELSE 0 END), 0) AS attention,
            COALESCE(SUM(t.retry_count), 0) AS retries
         FROM channels c
         LEFT JOIN upload_tasks t ON t.channel_id = c.id
         GROUP BY c.id, c.name
         ORDER BY c.name ASC",
    )
    .fetch_all(pool)
    .await?;

    Ok(rows
        .into_iter()
        .map(|r| ChannelUploadReportRow {
            channel_id: r.get(0),
            channel_name: r.get(1),
            total: r.get(2),
            completed: r.get(3),
            scheduled: r.get(4),
            failed: r.get(5),
            attention: r.get(6),
            retries: r.get(7),
        })
        .collect())
}

pub async fn daily_upload_report_rows(
    pool: &SqlitePool,
) -> Result<Vec<DailyUploadReportRow>, sqlx::Error> {
    let rows = sqlx::query(
        "SELECT
            substr(created_at, 1, 10) AS day,
            COUNT(*) AS total,
            COALESCE(SUM(CASE WHEN upload_stage = 'completed' THEN 1 ELSE 0 END), 0) AS completed,
            COALESCE(SUM(CASE WHEN upload_stage = 'failed' THEN 1 ELSE 0 END), 0) AS failed
         FROM upload_tasks
         GROUP BY substr(created_at, 1, 10)
         ORDER BY day DESC
         LIMIT 60",
    )
    .fetch_all(pool)
    .await?;

    Ok(rows
        .into_iter()
        .map(|r| DailyUploadReportRow {
            day: r.get(0),
            total: r.get(1),
            completed: r.get(2),
            failed: r.get(3),
        })
        .collect())
}
