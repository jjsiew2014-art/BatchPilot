use crate::phase5::models::{
    ApplicationBackupRecord, NotificationHistoryRecord, NotificationPreferencesRecord,
    RecoveryEventRecord, ReportJobRecord, WatchFolderRecord, WatchedFileEventRecord,
};
use sqlx::SqlitePool;

const WATCH_FOLDER_SELECT: &str = "
SELECT
    wf.id, wf.name, wf.folder_path, wf.channel_id, c.name AS channel_name,
    wf.is_enabled, wf.is_paused, wf.recursive, wf.video_extensions_json,
    wf.thumbnail_extensions_json, wf.auto_match_txt, wf.auto_match_thumbnail,
    wf.stability_seconds, wf.automation_policy, wf.default_visibility, wf.status,
    wf.last_error, wf.last_scan_at, wf.created_at, wf.updated_at
FROM watch_folders wf
INNER JOIN channels c ON c.id = wf.channel_id
";

pub async fn list_watch_folders(pool: &SqlitePool) -> Result<Vec<WatchFolderRecord>, sqlx::Error> {
    let sql = format!("{WATCH_FOLDER_SELECT} ORDER BY wf.created_at ASC");
    sqlx::query_as::<_, WatchFolderRecord>(&sql)
        .fetch_all(pool)
        .await
}

pub async fn get_watch_folder(
    pool: &SqlitePool,
    id: &str,
) -> Result<Option<WatchFolderRecord>, sqlx::Error> {
    let sql = format!("{WATCH_FOLDER_SELECT} WHERE wf.id = ?");
    sqlx::query_as::<_, WatchFolderRecord>(&sql)
        .bind(id)
        .fetch_optional(pool)
        .await
}

pub async fn find_watch_folder_by_path(
    pool: &SqlitePool,
    folder_path: &str,
) -> Result<Option<WatchFolderRecord>, sqlx::Error> {
    let sql = format!("{WATCH_FOLDER_SELECT} WHERE wf.folder_path = ?");
    sqlx::query_as::<_, WatchFolderRecord>(&sql)
        .bind(folder_path)
        .fetch_optional(pool)
        .await
}

pub async fn insert_watch_folder(
    pool: &SqlitePool,
    rec: &WatchFolderRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO watch_folders (
            id, name, folder_path, channel_id, is_enabled, is_paused, recursive,
            video_extensions_json, thumbnail_extensions_json, auto_match_txt,
            auto_match_thumbnail, stability_seconds, automation_policy, default_visibility,
            status, last_error, last_scan_at, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&rec.id)
    .bind(&rec.name)
    .bind(&rec.folder_path)
    .bind(&rec.channel_id)
    .bind(if rec.is_enabled { 1 } else { 0 })
    .bind(if rec.is_paused { 1 } else { 0 })
    .bind(if rec.recursive { 1 } else { 0 })
    .bind(&rec.video_extensions_json)
    .bind(&rec.thumbnail_extensions_json)
    .bind(if rec.auto_match_txt { 1 } else { 0 })
    .bind(if rec.auto_match_thumbnail { 1 } else { 0 })
    .bind(rec.stability_seconds)
    .bind(&rec.automation_policy)
    .bind(&rec.default_visibility)
    .bind(&rec.status)
    .bind(&rec.last_error)
    .bind(&rec.last_scan_at)
    .bind(&rec.created_at)
    .bind(&rec.updated_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn update_watch_folder(
    pool: &SqlitePool,
    rec: &WatchFolderRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "UPDATE watch_folders
         SET name = ?, folder_path = ?, channel_id = ?, is_enabled = ?, is_paused = ?,
             recursive = ?, video_extensions_json = ?, thumbnail_extensions_json = ?,
             auto_match_txt = ?, auto_match_thumbnail = ?, stability_seconds = ?,
             automation_policy = ?, default_visibility = ?, status = ?, last_error = ?,
             last_scan_at = ?, updated_at = ?
         WHERE id = ?",
    )
    .bind(&rec.name)
    .bind(&rec.folder_path)
    .bind(&rec.channel_id)
    .bind(if rec.is_enabled { 1 } else { 0 })
    .bind(if rec.is_paused { 1 } else { 0 })
    .bind(if rec.recursive { 1 } else { 0 })
    .bind(&rec.video_extensions_json)
    .bind(&rec.thumbnail_extensions_json)
    .bind(if rec.auto_match_txt { 1 } else { 0 })
    .bind(if rec.auto_match_thumbnail { 1 } else { 0 })
    .bind(rec.stability_seconds)
    .bind(&rec.automation_policy)
    .bind(&rec.default_visibility)
    .bind(&rec.status)
    .bind(&rec.last_error)
    .bind(&rec.last_scan_at)
    .bind(&rec.updated_at)
    .bind(&rec.id)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn delete_watch_folder(pool: &SqlitePool, id: &str) -> Result<u64, sqlx::Error> {
    let res = sqlx::query("DELETE FROM watch_folders WHERE id = ?")
        .bind(id)
        .execute(pool)
        .await?;
    Ok(res.rows_affected())
}

pub async fn insert_watched_file_event(
    pool: &SqlitePool,
    ev: &WatchedFileEventRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO watched_file_events (
            id, watch_folder_id, channel_id, file_path, filename, file_size, sha256,
            event_type, video_id, task_id, status, message, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&ev.id)
    .bind(&ev.watch_folder_id)
    .bind(&ev.channel_id)
    .bind(&ev.file_path)
    .bind(&ev.filename)
    .bind(ev.file_size)
    .bind(&ev.sha256)
    .bind(&ev.event_type)
    .bind(&ev.video_id)
    .bind(&ev.task_id)
    .bind(&ev.status)
    .bind(&ev.message)
    .bind(&ev.created_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn list_watched_file_events(
    pool: &SqlitePool,
    watch_folder_id: Option<&str>,
    limit: i64,
) -> Result<Vec<WatchedFileEventRecord>, sqlx::Error> {
    let lim = limit.clamp(1, 500);
    if let Some(fid) = watch_folder_id.filter(|s| !s.is_empty() && *s != "all") {
        sqlx::query_as::<_, WatchedFileEventRecord>(
            "SELECT * FROM watched_file_events WHERE watch_folder_id = ? ORDER BY created_at DESC LIMIT ?",
        )
        .bind(fid)
        .bind(lim)
        .fetch_all(pool)
        .await
    } else {
        sqlx::query_as::<_, WatchedFileEventRecord>(
            "SELECT * FROM watched_file_events ORDER BY created_at DESC LIMIT ?",
        )
        .bind(lim)
        .fetch_all(pool)
        .await
    }
}

pub async fn insert_recovery_event(
    pool: &SqlitePool,
    rec: &RecoveryEventRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO recovery_events (
            id, task_id, session_id, action, previous_stage, new_stage,
            recommendation, file_exists, sha256_verified, channel_verified, profile_verified,
            remote_video_id, decision_reason, details_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&rec.id)
    .bind(&rec.task_id)
    .bind(&rec.session_id)
    .bind(&rec.action)
    .bind(&rec.previous_stage)
    .bind(&rec.new_stage)
    .bind(&rec.recommendation)
    .bind(if rec.file_exists { 1 } else { 0 })
    .bind(if rec.sha256_verified { 1 } else { 0 })
    .bind(if rec.channel_verified { 1 } else { 0 })
    .bind(if rec.profile_verified { 1 } else { 0 })
    .bind(&rec.remote_video_id)
    .bind(&rec.decision_reason)
    .bind(&rec.details_json)
    .bind(&rec.created_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn list_recovery_events(
    pool: &SqlitePool,
    task_id: Option<&str>,
    limit: i64,
) -> Result<Vec<RecoveryEventRecord>, sqlx::Error> {
    let lim = limit.clamp(1, 500);
    if let Some(tid) = task_id.filter(|s| !s.is_empty()) {
        sqlx::query_as::<_, RecoveryEventRecord>(
            "SELECT * FROM recovery_events WHERE task_id = ? ORDER BY created_at DESC LIMIT ?",
        )
        .bind(tid)
        .bind(lim)
        .fetch_all(pool)
        .await
    } else {
        sqlx::query_as::<_, RecoveryEventRecord>(
            "SELECT * FROM recovery_events ORDER BY created_at DESC LIMIT ?",
        )
        .bind(lim)
        .fetch_all(pool)
        .await
    }
}

pub async fn list_report_jobs(pool: &SqlitePool) -> Result<Vec<ReportJobRecord>, sqlx::Error> {
    sqlx::query_as::<_, ReportJobRecord>("SELECT * FROM report_jobs ORDER BY created_at DESC")
        .fetch_all(pool)
        .await
}

pub async fn get_report_job(
    pool: &SqlitePool,
    id: &str,
) -> Result<Option<ReportJobRecord>, sqlx::Error> {
    sqlx::query_as::<_, ReportJobRecord>("SELECT * FROM report_jobs WHERE id = ?")
        .bind(id)
        .fetch_optional(pool)
        .await
}

pub async fn insert_report_job(pool: &SqlitePool, rec: &ReportJobRecord) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO report_jobs (
            id, name, report_type, format, schedule_cadence, channel_id,
            output_dir, filters_json, is_enabled, last_run_at, next_run_at, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&rec.id)
    .bind(&rec.name)
    .bind(&rec.report_type)
    .bind(&rec.format)
    .bind(&rec.schedule_cadence)
    .bind(&rec.channel_id)
    .bind(&rec.output_dir)
    .bind(&rec.filters_json)
    .bind(if rec.is_enabled { 1 } else { 0 })
    .bind(&rec.last_run_at)
    .bind(&rec.next_run_at)
    .bind(&rec.created_at)
    .bind(&rec.updated_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn update_report_job(pool: &SqlitePool, rec: &ReportJobRecord) -> Result<(), sqlx::Error> {
    sqlx::query(
        "UPDATE report_jobs
         SET name = ?, report_type = ?, format = ?, schedule_cadence = ?, channel_id = ?,
             output_dir = ?, filters_json = ?, is_enabled = ?, last_run_at = ?,
             next_run_at = ?, updated_at = ?
         WHERE id = ?",
    )
    .bind(&rec.name)
    .bind(&rec.report_type)
    .bind(&rec.format)
    .bind(&rec.schedule_cadence)
    .bind(&rec.channel_id)
    .bind(&rec.output_dir)
    .bind(&rec.filters_json)
    .bind(if rec.is_enabled { 1 } else { 0 })
    .bind(&rec.last_run_at)
    .bind(&rec.next_run_at)
    .bind(&rec.updated_at)
    .bind(&rec.id)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn delete_report_job(pool: &SqlitePool, id: &str) -> Result<u64, sqlx::Error> {
    let res = sqlx::query("DELETE FROM report_jobs WHERE id = ?")
        .bind(id)
        .execute(pool)
        .await?;
    Ok(res.rows_affected())
}

pub async fn get_notification_preferences(
    pool: &SqlitePool,
) -> Result<Option<NotificationPreferencesRecord>, sqlx::Error> {
    sqlx::query_as::<_, NotificationPreferencesRecord>(
        "SELECT * FROM notification_preferences WHERE id = 'default'",
    )
    .fetch_optional(pool)
    .await
}

pub async fn upsert_notification_preferences(
    pool: &SqlitePool,
    rec: &NotificationPreferencesRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO notification_preferences (
            id, enabled, desktop_enabled, sound_enabled, new_video_imported,
            description_matched, upload_started, upload_completed, video_published,
            upload_failed, authentication_required, manual_attention_required,
            recovery_completed, report_generated, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            enabled = excluded.enabled,
            desktop_enabled = excluded.desktop_enabled,
            sound_enabled = excluded.sound_enabled,
            new_video_imported = excluded.new_video_imported,
            description_matched = excluded.description_matched,
            upload_started = excluded.upload_started,
            upload_completed = excluded.upload_completed,
            video_published = excluded.video_published,
            upload_failed = excluded.upload_failed,
            authentication_required = excluded.authentication_required,
            manual_attention_required = excluded.manual_attention_required,
            recovery_completed = excluded.recovery_completed,
            report_generated = excluded.report_generated,
            updated_at = excluded.updated_at",
    )
    .bind(&rec.id)
    .bind(if rec.enabled { 1 } else { 0 })
    .bind(if rec.desktop_enabled { 1 } else { 0 })
    .bind(if rec.sound_enabled { 1 } else { 0 })
    .bind(if rec.new_video_imported { 1 } else { 0 })
    .bind(if rec.description_matched { 1 } else { 0 })
    .bind(if rec.upload_started { 1 } else { 0 })
    .bind(if rec.upload_completed { 1 } else { 0 })
    .bind(if rec.video_published { 1 } else { 0 })
    .bind(if rec.upload_failed { 1 } else { 0 })
    .bind(if rec.authentication_required { 1 } else { 0 })
    .bind(if rec.manual_attention_required { 1 } else { 0 })
    .bind(if rec.recovery_completed { 1 } else { 0 })
    .bind(if rec.report_generated { 1 } else { 0 })
    .bind(&rec.updated_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn insert_notification_history(
    pool: &SqlitePool,
    rec: &NotificationHistoryRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO notification_history (
            id, event_type, title, message, severity, delivered, channel_id, task_id, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&rec.id)
    .bind(&rec.event_type)
    .bind(&rec.title)
    .bind(&rec.message)
    .bind(&rec.severity)
    .bind(if rec.delivered { 1 } else { 0 })
    .bind(&rec.channel_id)
    .bind(&rec.task_id)
    .bind(&rec.created_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn list_notification_history(
    pool: &SqlitePool,
    limit: i64,
) -> Result<Vec<NotificationHistoryRecord>, sqlx::Error> {
    sqlx::query_as::<_, NotificationHistoryRecord>(
        "SELECT * FROM notification_history ORDER BY created_at DESC LIMIT ?",
    )
    .bind(limit.clamp(1, 500))
    .fetch_all(pool)
    .await
}

pub async fn list_application_backups(
    pool: &SqlitePool,
    limit: i64,
) -> Result<Vec<ApplicationBackupRecord>, sqlx::Error> {
    sqlx::query_as::<_, ApplicationBackupRecord>(
        "SELECT * FROM application_backups ORDER BY created_at DESC LIMIT ?",
    )
    .bind(limit.clamp(1, 200))
    .fetch_all(pool)
    .await
}
