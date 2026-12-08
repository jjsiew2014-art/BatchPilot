use crate::models::{
    ChannelTaskStats, TaskStateCount, UploadLogRecord, UploadSessionRecord, UploadTaskRecord,
    UploadTaskView,
};
use sqlx::{Row, SqlitePool};

pub async fn insert_task(pool: &SqlitePool, task: &UploadTaskRecord) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO upload_tasks (
            id, video_id, channel_id, batch_id, state, title, description, description_history_id,
            is_simulated, allow_reupload, reupload_nonce, progress_percent,
            scheduled_at, started_at, completed_at, error_code, error_message, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&task.id)
    .bind(&task.video_id)
    .bind(&task.channel_id)
    .bind(&task.batch_id)
    .bind(&task.state)
    .bind(&task.title)
    .bind(&task.description)
    .bind(&task.description_history_id)
    .bind(if task.is_simulated { 1 } else { 0 })
    .bind(if task.allow_reupload { 1 } else { 0 })
    .bind(&task.reupload_nonce)
    .bind(task.progress_percent)
    .bind(&task.scheduled_at)
    .bind(&task.started_at)
    .bind(&task.completed_at)
    .bind(&task.error_code)
    .bind(&task.error_message)
    .bind(&task.created_at)
    .bind(&task.updated_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn find_standard_duplicate(
    pool: &SqlitePool,
    video_id: &str,
    channel_id: &str,
) -> Result<Option<UploadTaskRecord>, sqlx::Error> {
    find_active_duplicate(pool, video_id, channel_id, false).await
}

/// Checks whether an active or completed upload task already exists on `channel_id`
/// for either the exact `video_id` OR any library video sharing the exact same `sha256`.
/// Always ignores `failed` and `cancelled` tasks; when `is_simulated == false`, also ignores simulated tasks.
pub async fn find_active_duplicate(
    pool: &SqlitePool,
    video_id: &str,
    channel_id: &str,
    is_simulated: bool,
) -> Result<Option<UploadTaskRecord>, sqlx::Error> {
    if is_simulated {
        sqlx::query_as::<_, UploadTaskRecord>(
            "SELECT t.*
             FROM upload_tasks t
             INNER JOIN videos v ON v.id = t.video_id
             WHERE t.channel_id = ?
               AND t.reupload_nonce = ''
               AND t.state NOT IN ('failed', 'cancelled')
               AND t.upload_stage NOT IN ('failed', 'cancelled')
               AND (
                   t.video_id = ?
                   OR (v.sha256 != '' AND v.sha256 = (SELECT sha256 FROM videos WHERE id = ?))
               )
             LIMIT 1",
        )
        .bind(channel_id)
        .bind(video_id)
        .bind(video_id)
        .fetch_optional(pool)
        .await
    } else {
        sqlx::query_as::<_, UploadTaskRecord>(
            "SELECT t.*
             FROM upload_tasks t
             INNER JOIN videos v ON v.id = t.video_id
             WHERE t.channel_id = ?
               AND t.is_simulated = 0
               AND t.state NOT IN ('failed', 'cancelled')
               AND t.upload_stage NOT IN ('failed', 'cancelled')
               AND (
                   t.video_id = ?
                   OR (v.sha256 != '' AND v.sha256 = (SELECT sha256 FROM videos WHERE id = ?))
               )
             LIMIT 1",
        )
        .bind(channel_id)
        .bind(video_id)
        .bind(video_id)
        .fetch_optional(pool)
        .await
    }
}

/// Releases `reupload_nonce` on terminal failed/cancelled (and, for real uploads, simulated) tasks
/// so a fresh standard task for `(video_id, channel_id)` never hits SQLite's UNIQUE constraint.
pub async fn release_inactive_reupload_nonces(
    pool: &SqlitePool,
    video_id: &str,
    channel_id: &str,
    release_simulated: bool,
) -> Result<(), sqlx::Error> {
    if release_simulated {
        sqlx::query(
            "UPDATE upload_tasks
             SET reupload_nonce = 'released:' || id
             WHERE video_id = ?
               AND channel_id = ?
               AND reupload_nonce = ''
               AND (
                   is_simulated = 1
                   OR upload_stage IN ('failed', 'cancelled')
                   OR state IN ('failed', 'cancelled')
               )",
        )
        .bind(video_id)
        .bind(channel_id)
        .execute(pool)
        .await?;
    } else {
        sqlx::query(
            "UPDATE upload_tasks
             SET reupload_nonce = 'released:' || id
             WHERE video_id = ?
               AND channel_id = ?
               AND reupload_nonce = ''
               AND (
                   upload_stage IN ('failed', 'cancelled')
                   OR state IN ('failed', 'cancelled')
               )",
        )
        .bind(video_id)
        .bind(channel_id)
        .execute(pool)
        .await?;
    }
    Ok(())
}

/// Releases `reupload_nonce` on a single task when it transitions to `failed` or `cancelled`.
pub async fn release_task_reupload_nonce(
    pool: &SqlitePool,
    task_id: &str,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "UPDATE upload_tasks
         SET reupload_nonce = 'released:' || id
         WHERE id = ? AND reupload_nonce = ''",
    )
    .bind(task_id)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn get_by_id(
    pool: &SqlitePool,
    id: &str,
) -> Result<Option<UploadTaskRecord>, sqlx::Error> {
    sqlx::query_as::<_, UploadTaskRecord>("SELECT * FROM upload_tasks WHERE id = ?")
        .bind(id)
        .fetch_optional(pool)
        .await
}

pub async fn list_views(
    pool: &SqlitePool,
    state_filter: Option<&str>,
    channel_id_filter: Option<&str>,
) -> Result<Vec<UploadTaskView>, sqlx::Error> {
    let mut sql = String::from(
        "SELECT
            t.id, t.video_id, v.filename AS video_filename, v.file_path AS video_file_path,
            t.channel_id, c.name AS channel_name, t.batch_id, t.state, t.title, t.description,
            t.is_simulated, t.allow_reupload, t.progress_percent, t.scheduled_at, t.started_at,
            t.completed_at, t.error_code, t.error_message, t.created_at, t.updated_at
         FROM upload_tasks t
         INNER JOIN videos v ON v.id = t.video_id
         INNER JOIN channels c ON c.id = t.channel_id
         WHERE 1=1",
    );

    if let Some(st) = state_filter {
        if !st.is_empty() && st != "all" {
            sql.push_str(" AND t.state = ?");
        }
    }
    if let Some(cid) = channel_id_filter {
        if !cid.is_empty() && cid != "all" {
            sql.push_str(" AND t.channel_id = ?");
        }
    }
    sql.push_str(" ORDER BY t.created_at DESC");

    let mut q = sqlx::query_as::<_, UploadTaskView>(&sql);
    if let Some(st) = state_filter {
        if !st.is_empty() && st != "all" {
            q = q.bind(st);
        }
    }
    if let Some(cid) = channel_id_filter {
        if !cid.is_empty() && cid != "all" {
            q = q.bind(cid);
        }
    }
    q.fetch_all(pool).await
}

#[allow(clippy::too_many_arguments)]
pub async fn update_state(
    pool: &SqlitePool,
    task_id: &str,
    new_state: &str,
    progress_percent: i64,
    started_at: Option<&str>,
    completed_at: Option<&str>,
    error_code: Option<&str>,
    error_message: Option<&str>,
    now: &str,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "UPDATE upload_tasks
         SET state = ?,
             progress_percent = ?,
             started_at = COALESCE(?, started_at),
             completed_at = COALESCE(?, completed_at),
             error_code = ?,
             error_message = ?,
             updated_at = ?
         WHERE id = ?",
    )
    .bind(new_state)
    .bind(progress_percent)
    .bind(started_at)
    .bind(completed_at)
    .bind(error_code)
    .bind(error_message)
    .bind(now)
    .bind(task_id)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn update_progress(
    pool: &SqlitePool,
    task_id: &str,
    progress_percent: i64,
    now: &str,
) -> Result<(), sqlx::Error> {
    sqlx::query("UPDATE upload_tasks SET progress_percent = ?, updated_at = ? WHERE id = ?")
        .bind(progress_percent.clamp(0, 100))
        .bind(now)
        .bind(task_id)
        .execute(pool)
        .await?;
    Ok(())
}

pub async fn delete_by_id(pool: &SqlitePool, id: &str) -> Result<u64, sqlx::Error> {
    let res = sqlx::query("DELETE FROM upload_tasks WHERE id = ?")
        .bind(id)
        .execute(pool)
        .await?;
    Ok(res.rows_affected())
}

pub async fn insert_log(pool: &SqlitePool, log: &UploadLogRecord) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO upload_logs (id, task_id, session_id, level, message, from_state, to_state, created_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&log.id)
    .bind(&log.task_id)
    .bind(&log.session_id)
    .bind(&log.level)
    .bind(&log.message)
    .bind(&log.from_state)
    .bind(&log.to_state)
    .bind(&log.created_at)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn list_logs(
    pool: &SqlitePool,
    task_id: Option<&str>,
    limit: i64,
) -> Result<Vec<UploadLogRecord>, sqlx::Error> {
    if let Some(tid) = task_id {
        sqlx::query_as::<_, UploadLogRecord>(
            "SELECT * FROM upload_logs WHERE task_id = ? ORDER BY created_at DESC LIMIT ?",
        )
        .bind(tid)
        .bind(limit)
        .fetch_all(pool)
        .await
    } else {
        sqlx::query_as::<_, UploadLogRecord>(
            "SELECT * FROM upload_logs ORDER BY created_at DESC LIMIT ?",
        )
        .bind(limit)
        .fetch_all(pool)
        .await
    }
}

pub async fn insert_session(
    pool: &SqlitePool,
    session: &UploadSessionRecord,
) -> Result<(), sqlx::Error> {
    sqlx::query(
        "INSERT INTO upload_sessions (id, task_id, channel_id, adapter_name, is_simulated, status, started_at, ended_at, summary)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&session.id)
    .bind(&session.task_id)
    .bind(&session.channel_id)
    .bind(&session.adapter_name)
    .bind(if session.is_simulated { 1 } else { 0 })
    .bind(&session.status)
    .bind(&session.started_at)
    .bind(&session.ended_at)
    .bind(&session.summary)
    .execute(pool)
    .await?;
    Ok(())
}

pub async fn complete_session(
    pool: &SqlitePool,
    session_id: &str,
    status: &str,
    summary: &str,
    ended_at: &str,
) -> Result<(), sqlx::Error> {
    sqlx::query("UPDATE upload_sessions SET status = ?, summary = ?, ended_at = ? WHERE id = ?")
        .bind(status)
        .bind(summary)
        .bind(ended_at)
        .bind(session_id)
        .execute(pool)
        .await?;
    Ok(())
}

pub async fn list_sessions(
    pool: &SqlitePool,
    task_id: Option<&str>,
) -> Result<Vec<UploadSessionRecord>, sqlx::Error> {
    if let Some(tid) = task_id {
        sqlx::query_as::<_, UploadSessionRecord>(
            "SELECT * FROM upload_sessions WHERE task_id = ? ORDER BY started_at DESC",
        )
        .bind(tid)
        .fetch_all(pool)
        .await
    } else {
        sqlx::query_as::<_, UploadSessionRecord>(
            "SELECT * FROM upload_sessions ORDER BY started_at DESC LIMIT 100",
        )
        .fetch_all(pool)
        .await
    }
}

pub async fn counts_by_state(pool: &SqlitePool) -> Result<Vec<TaskStateCount>, sqlx::Error> {
    let rows = sqlx::query("SELECT state, COUNT(*) AS cnt FROM upload_tasks GROUP BY state")
        .fetch_all(pool)
        .await?;
    Ok(rows
        .into_iter()
        .map(|r| TaskStateCount {
            state: r.get(0),
            count: r.get(1),
        })
        .collect())
}

pub async fn stats_by_channel(pool: &SqlitePool) -> Result<Vec<ChannelTaskStats>, sqlx::Error> {
    let rows = sqlx::query(
        "SELECT
            c.id,
            c.name,
            COUNT(t.id) AS total_tasks,
            COALESCE(SUM(CASE WHEN t.state = 'completed' THEN 1 ELSE 0 END), 0) AS completed_tasks,
            COALESCE(SUM(CASE WHEN t.state = 'failed' THEN 1 ELSE 0 END), 0) AS failed_tasks,
            COALESCE(SUM(CASE WHEN t.state IN ('pending', 'ready', 'imported', 'validating') THEN 1 ELSE 0 END), 0) AS pending_tasks,
            COALESCE(SUM(CASE WHEN t.is_simulated = 1 THEN 1 ELSE 0 END), 0) AS simulated_tasks
         FROM channels c
         LEFT JOIN upload_tasks t ON t.channel_id = c.id
         GROUP BY c.id, c.name
         ORDER BY c.name ASC",
    )
    .fetch_all(pool)
    .await?;

    Ok(rows
        .into_iter()
        .map(|r| ChannelTaskStats {
            channel_id: r.get(0),
            channel_name: r.get(1),
            total_tasks: r.get(2),
            completed_tasks: r.get(3),
            failed_tasks: r.get(4),
            pending_tasks: r.get(5),
            simulated_tasks: r.get(6),
        })
        .collect())
}

pub async fn count_simulated(pool: &SqlitePool) -> Result<i64, sqlx::Error> {
    let (count,): (i64,) =
        sqlx::query_as("SELECT COUNT(*) FROM upload_tasks WHERE is_simulated = 1")
            .fetch_one(pool)
            .await?;
    Ok(count)
}
