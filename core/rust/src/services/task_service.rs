use crate::models::{
    CreateTaskInput, TransitionTaskInput, UploadLogRecord, UploadSessionRecord, UploadTaskRecord,
    UploadTaskView,
};
use crate::repositories::{channel_repo, task_repo, video_repo};
use crate::services::{AppContext, ServiceError};
use crate::state_machine::{validate_transition, TaskState};
use chrono::Utc;
use serde_json::json;
use std::str::FromStr;
use uuid::Uuid;

pub async fn list_tasks(
    ctx: &AppContext,
    state_filter: Option<&str>,
    channel_id_filter: Option<&str>,
) -> Result<Vec<UploadTaskView>, ServiceError> {
    Ok(task_repo::list_views(ctx.db.pool(), state_filter, channel_id_filter).await?)
}

pub async fn get_task(ctx: &AppContext, id: &str) -> Result<UploadTaskRecord, ServiceError> {
    task_repo::get_by_id(ctx.db.pool(), id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Upload task not found: {id}")))
}

/// Creates a new upload task targeting a specific channel for an existing video.
/// Prevents accidental duplicate creation for the same `(video_id, channel_id)` unless
/// `allow_reupload` is explicitly enabled by the user.
/// Phase 1 enforces `is_simulated = true` so no real YouTube upload is ever claimed.
pub async fn create_task(
    ctx: &AppContext,
    input: CreateTaskInput,
) -> Result<UploadTaskRecord, ServiceError> {
    if !input.is_simulated {
        return Err(ServiceError::Validation(
            "Phase 1 supports simulated mock tasks only (is_simulated must be true)".to_string(),
        ));
    }

    let video = video_repo::find_by_id(ctx.db.pool(), &input.video_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Video not found: {}", input.video_id)))?;
    let channel = channel_repo::get_by_id(ctx.db.pool(), &input.channel_id)
        .await?
        .ok_or_else(|| {
            ServiceError::NotFound(format!("Channel not found: {}", input.channel_id))
        })?;

    if !input.allow_reupload {
        if let Some(existing) = task_repo::find_active_duplicate(
            ctx.db.pool(),
            &input.video_id,
            &input.channel_id,
            true,
        )
        .await?
        {
            return Err(ServiceError::Conflict(format!(
                "Upload task already exists for video '{}' and channel '{}' (task {}). Enable explicit re-upload to create another task.",
                video.filename, channel.name, existing.id
            )));
        }
    }

    let now = Utc::now().to_rfc3339();
    let task_id = Uuid::new_v4().to_string();
    let initial_state = if input
        .scheduled_at
        .as_deref()
        .map(|s| !s.trim().is_empty())
        .unwrap_or(false)
    {
        TaskState::Scheduled
    } else {
        TaskState::Pending
    };

    let title = if input.title.trim().is_empty() {
        video
            .approved_title
            .clone()
            .unwrap_or_else(|| video.normalized_stem.clone())
    } else {
        input.title.trim().to_string()
    };

    let description = if input.description.trim().is_empty() {
        video.approved_description.clone().unwrap_or_default()
    } else {
        input.description
    };

    let reupload_nonce = if input.allow_reupload {
        Uuid::new_v4().to_string()
    } else {
        task_repo::release_inactive_reupload_nonces(ctx.db.pool(), &video.id, &channel.id, false)
            .await?;
        String::new()
    };

    let task = UploadTaskRecord {
        id: task_id.clone(),
        video_id: video.id,
        channel_id: channel.id,
        batch_id: input.batch_id,
        state: initial_state.as_str().to_string(),
        title,
        description,
        description_history_id: input.description_history_id,
        is_simulated: true,
        allow_reupload: input.allow_reupload,
        reupload_nonce,
        progress_percent: 0,
        scheduled_at: input.scheduled_at.clone(),
        started_at: None,
        completed_at: None,
        error_code: None,
        error_message: None,
        created_at: now.clone(),
        updated_at: now.clone(),
    };

    task_repo::insert_task(ctx.db.pool(), &task).await?;

    let log = UploadLogRecord {
        id: Uuid::new_v4().to_string(),
        task_id: task.id.clone(),
        session_id: None,
        level: "info".to_string(),
        message: format!(
            "[SIMULATED] Task created for '{}' targeting '{}'",
            video.filename, channel.name
        ),
        from_state: None,
        to_state: Some(task.state.clone()),
        created_at: now,
    };
    task_repo::insert_log(ctx.db.pool(), &log).await?;

    ctx.events.emit(
        "TASK_CREATED",
        json!({
            "task_id": task.id,
            "video_id": task.video_id,
            "channel_id": task.channel_id,
            "state": task.state,
            "is_simulated": true
        }),
    );

    if initial_state == TaskState::Scheduled {
        ctx.events.emit(
            "TASK_SCHEDULED",
            json!({
                "task_id": task.id,
                "scheduled_at": task.scheduled_at
            }),
        );
    }

    Ok(task)
}

/// Validates and persists a central Task State Machine transition and emits corresponding events.
pub async fn transition_task_state(
    ctx: &AppContext,
    input: TransitionTaskInput,
) -> Result<UploadTaskRecord, ServiceError> {
    let current = get_task(ctx, &input.task_id).await?;
    let from_state = TaskState::from_str(&current.state)?;
    let to_state = TaskState::from_str(&input.target_state)?;

    // Guard against duplicate execution if already actively uploading/processing
    if to_state == TaskState::Uploading && from_state.is_active_execution() {
        return Err(ServiceError::Conflict(format!(
            "Task {} is already actively executing (state: {})",
            current.id, from_state
        )));
    }

    validate_transition(from_state, to_state)?;

    let now = Utc::now().to_rfc3339();
    let started_at = if to_state == TaskState::Uploading {
        Some(now.as_str())
    } else {
        None
    };
    let completed_at = if matches!(to_state, TaskState::Completed | TaskState::Cancelled) {
        Some(now.as_str())
    } else {
        None
    };

    let progress = match to_state {
        TaskState::Completed => 100,
        TaskState::Pending | TaskState::Ready | TaskState::Scheduled => 0,
        _ => current.progress_percent,
    };

    task_repo::update_state(
        ctx.db.pool(),
        &current.id,
        to_state.as_str(),
        progress,
        started_at,
        completed_at,
        input.error_code.as_deref(),
        input.error_message.as_deref(),
        &now,
    )
    .await?;
    if matches!(to_state, TaskState::Failed | TaskState::Cancelled) {
        let _ = task_repo::release_task_reupload_nonce(ctx.db.pool(), &current.id).await;
    }

    let default_msg = format!(
        "[SIMULATED] State transition {} -> {}",
        from_state.as_str(),
        to_state.as_str()
    );
    let level = match to_state {
        TaskState::Failed => "error",
        TaskState::RequiresAttention | TaskState::Paused => "warn",
        _ => "info",
    };

    let log = UploadLogRecord {
        id: Uuid::new_v4().to_string(),
        task_id: current.id.clone(),
        session_id: input.session_id,
        level: level.to_string(),
        message: input.message.unwrap_or(default_msg),
        from_state: Some(from_state.as_str().to_string()),
        to_state: Some(to_state.as_str().to_string()),
        created_at: now,
    };
    task_repo::insert_log(ctx.db.pool(), &log).await?;

    let updated = get_task(ctx, &current.id).await?;
    let event_name = match to_state {
        TaskState::Scheduled => "TASK_SCHEDULED",
        TaskState::Uploading => "TASK_STARTED",
        TaskState::Completed => "TASK_COMPLETED",
        TaskState::Failed => "TASK_FAILED",
        _ => "TASK_UPDATED",
    };

    ctx.events.emit(
        event_name,
        json!({
            "task_id": updated.id,
            "from_state": from_state.as_str(),
            "to_state": to_state.as_str(),
            "is_simulated": updated.is_simulated,
            "progress_percent": updated.progress_percent
        }),
    );

    Ok(updated)
}

pub async fn update_task_progress(
    ctx: &AppContext,
    task_id: &str,
    progress_percent: i64,
    message: Option<String>,
    session_id: Option<String>,
) -> Result<UploadTaskRecord, ServiceError> {
    let existing = get_task(ctx, task_id).await?;
    let now = Utc::now().to_rfc3339();
    let clamped = progress_percent.clamp(0, 100);
    task_repo::update_progress(ctx.db.pool(), task_id, clamped, &now).await?;

    if let Some(msg) = message {
        let log = UploadLogRecord {
            id: Uuid::new_v4().to_string(),
            task_id: existing.id.clone(),
            session_id,
            level: "info".to_string(),
            message: msg,
            from_state: Some(existing.state.clone()),
            to_state: Some(existing.state.clone()),
            created_at: now,
        };
        task_repo::insert_log(ctx.db.pool(), &log).await?;
    }

    let updated = get_task(ctx, task_id).await?;
    ctx.events.emit(
        "TASK_UPDATED",
        json!({
            "task_id": updated.id,
            "state": updated.state,
            "progress_percent": updated.progress_percent,
            "is_simulated": updated.is_simulated
        }),
    );
    Ok(updated)
}

pub async fn delete_task(ctx: &AppContext, id: &str) -> Result<(bool, Option<String>), ServiceError> {
    let existing = get_task(ctx, id).await?;
    let state = TaskState::from_str(&existing.state)?;
    if state.is_active_execution() {
        return Err(ServiceError::Conflict(
            "Cannot delete an actively executing task; cancel or pause it first".to_string(),
        ));
    }
    let mut tx = ctx.db.pool().begin_with("BEGIN IMMEDIATE").await?;
    let linked: Option<(Option<String>,)> =
        sqlx::query_as("SELECT scheduled_publication_id FROM upload_tasks WHERE id = ?")
            .bind(id)
            .fetch_optional(&mut *tx)
            .await?;
    let task_res = sqlx::query("DELETE FROM upload_tasks WHERE id = ?")
        .bind(id)
        .execute(&mut *tx)
        .await?;
    let affected = task_res.rows_affected();
    let mut deleted_publication_id: Option<String> = None;
    if affected > 0 {
        if let Some((Some(spid),)) = linked {
            let clean = spid.trim().to_string();
            if !clean.is_empty() {
                let sp_res = sqlx::query("DELETE FROM scheduled_publications WHERE id = ?")
                    .bind(&clean)
                    .execute(&mut *tx)
                    .await?;
                if sp_res.rows_affected() > 0 {
                    deleted_publication_id = Some(clean);
                }
            }
        }
    }
    tx.commit().await?;
    if affected > 0 {
        ctx.events.emit(
            "TASK_DELETED",
            json!({
                "task_id": id,
                "deleted_publication_id": deleted_publication_id,
            }),
        );
        if let Some(ref spid) = deleted_publication_id {
            ctx.events.emit(
                "SCHEDULE_DELETED",
                json!({
                    "publication_id": spid,
                    "deleted_task_ids": [id],
                }),
            );
        }
    }
    Ok((affected > 0, deleted_publication_id))
}

pub async fn list_task_logs(
    ctx: &AppContext,
    task_id: Option<&str>,
    limit: i64,
) -> Result<Vec<UploadLogRecord>, ServiceError> {
    Ok(task_repo::list_logs(ctx.db.pool(), task_id, limit.clamp(1, 500)).await?)
}

pub async fn create_upload_session(
    ctx: &AppContext,
    task_id: &str,
    adapter_name: &str,
    is_simulated: bool,
) -> Result<UploadSessionRecord, ServiceError> {
    if !is_simulated {
        return Err(ServiceError::Validation(
            "Phase 1 only permits simulated upload sessions".to_string(),
        ));
    }
    let task = get_task(ctx, task_id).await?;
    let session = UploadSessionRecord {
        id: Uuid::new_v4().to_string(),
        task_id: task.id,
        channel_id: task.channel_id,
        adapter_name: adapter_name.to_string(),
        is_simulated: true,
        status: "running".to_string(),
        started_at: Utc::now().to_rfc3339(),
        ended_at: None,
        summary: "[SIMULATED] Session started".to_string(),
    };
    task_repo::insert_session(ctx.db.pool(), &session).await?;
    Ok(session)
}

pub async fn complete_upload_session(
    ctx: &AppContext,
    session_id: &str,
    status: &str,
    summary: &str,
) -> Result<bool, ServiceError> {
    let now = Utc::now().to_rfc3339();
    task_repo::complete_session(ctx.db.pool(), session_id, status, summary, &now).await?;
    Ok(true)
}

pub async fn list_upload_sessions(
    ctx: &AppContext,
    task_id: Option<&str>,
) -> Result<Vec<UploadSessionRecord>, ServiceError> {
    Ok(task_repo::list_sessions(ctx.db.pool(), task_id).await?)
}
