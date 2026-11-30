use crate::phase5::models::{
    CreateReportJobInput, CreateWatchFolderInput, UpdateNotificationPreferencesInput,
    UpdateReportJobInput, UpdateWatchFolderInput,
};
use crate::phase5::{
    backup_service, notification_service, recovery_service, repo, reporting_service, watch_service,
};
use crate::services::{AppContext, ServiceError};
use chrono::{DateTime, Utc};
use serde::de::DeserializeOwned;
use serde_json::{json, Value};

/// Dispatches all Phase 5 & Phase 6 IPC commands (Recovery Center, Automated Reporting,
/// Multi-Channel Overview, Folder Monitoring, Notifications, and Database Recovery/Integrity).
pub async fn dispatch_phase5(
    ctx: &AppContext,
    command: &str,
    payload: Value,
) -> Result<Option<Value>, ServiceError> {
    let val = match command {
        // --- Recovery Center ---
        "LIST_RECOVERY_TASKS" => {
            let cat = payload.get("category").and_then(|v| v.as_str());
            recovery_service::list_recovery_tasks(ctx, cat).await?
        }
        "RUN_RECOVERY_DIAGNOSTIC" => {
            let task_id = required_str(&payload, "task_id")?;
            let remote_check = payload.get("remote_check").cloned();
            let res = recovery_service::run_recovery_diagnostic(ctx, &task_id, remote_check).await?;
            serde_json::to_value(res).unwrap()
        }
        "EXECUTE_RECOVERY_ACTION" => {
            let task_id = required_str(&payload, "task_id")?;
            let action = required_str(&payload, "action")?;
            let remote_confirmed = payload
                .get("remote_check_confirmed")
                .and_then(|v| v.as_bool())
                .unwrap_or(false);
            let vid = payload
                .get("youtube_video_id")
                .and_then(|v| v.as_str())
                .map(ToString::to_string);
            let url = payload
                .get("youtube_video_url")
                .and_then(|v| v.as_str())
                .map(ToString::to_string);
            let note = payload
                .get("note")
                .and_then(|v| v.as_str())
                .map(ToString::to_string);
            let force = payload
                .get("force_manual_override")
                .and_then(|v| v.as_bool())
                .unwrap_or(false);
            recovery_service::execute_recovery_action(
                ctx,
                &task_id,
                &action,
                remote_confirmed,
                vid,
                url,
                note,
                force,
            )
            .await?
        }
        "LIST_RECOVERY_EVENTS" => {
            let task_id = payload.get("task_id").and_then(|v| v.as_str());
            let limit = payload.get("limit").and_then(|v| v.as_i64()).unwrap_or(100);
            let events = repo::list_recovery_events(ctx.db.pool(), task_id, limit).await?;
            json!({ "events": events })
        }

        // --- Automated Reporting & Report Jobs ---
        "GENERATE_REPORT_DATA" => {
            let report_type = required_str(&payload, "report_type")?;
            let ch = payload.get("channel_id").and_then(|v| v.as_str());
            let sd = payload.get("start_date_utc").and_then(|v| v.as_str());
            let ed = payload.get("end_date_utc").and_then(|v| v.as_str());
            let status = payload.get("status").and_then(|v| v.as_str());
            let inc_sim = payload
                .get("include_simulated")
                .and_then(|v| v.as_bool())
                .unwrap_or(true);
            reporting_service::generate_report_data(ctx, &report_type, ch, sd, ed, status, inc_sim)
                .await?
        }
        "LIST_REPORT_JOBS" => {
            let jobs = repo::list_report_jobs(ctx.db.pool()).await?;
            json!({ "jobs": jobs })
        }
        "CREATE_REPORT_JOB" => {
            let input: CreateReportJobInput = parse_payload(payload)?;
            let job = reporting_service::create_report_job(ctx, input).await?;
            serde_json::to_value(job).unwrap()
        }
        "UPDATE_REPORT_JOB" => {
            let input: UpdateReportJobInput = parse_payload(payload)?;
            let job = reporting_service::update_report_job(ctx, input).await?;
            serde_json::to_value(job).unwrap()
        }
        "DELETE_REPORT_JOB" => {
            let id = required_str(&payload, "id")?;
            let deleted = repo::delete_report_job(ctx.db.pool(), &id).await? > 0;
            json!({ "deleted": deleted, "id": id })
        }
        "LIST_DUE_REPORT_JOBS" => {
            let now_override = payload
                .get("now_utc")
                .and_then(|v| v.as_str())
                .and_then(|s| DateTime::parse_from_rfc3339(s).ok())
                .map(|d| d.with_timezone(&Utc));
            let jobs = reporting_service::list_due_report_jobs(ctx, now_override).await?;
            json!({ "due_jobs": jobs })
        }
        "MARK_REPORT_JOB_EXECUTED" => {
            let id = required_str(&payload, "id")?;
            let job = reporting_service::mark_report_job_executed(ctx, &id).await?;
            serde_json::to_value(job).unwrap()
        }

        // --- Multi-Channel Management Overview ---
        "GET_CHANNEL_MANAGEMENT_OVERVIEW" => {
            let rows = reporting_service::get_channel_management_overview(ctx).await?;
            json!({ "channels": rows })
        }

        // --- Automatic Folder Monitoring ---
        "LIST_WATCH_FOLDERS" => {
            let folders = repo::list_watch_folders(ctx.db.pool()).await?;
            json!({ "watch_folders": folders })
        }
        "CREATE_WATCH_FOLDER" => {
            let input: CreateWatchFolderInput = parse_payload(payload)?;
            let rec = watch_service::create_watch_folder(ctx, input).await?;
            serde_json::to_value(rec).unwrap()
        }
        "UPDATE_WATCH_FOLDER" => {
            let input: UpdateWatchFolderInput = parse_payload(payload)?;
            let rec = watch_service::update_watch_folder(ctx, input).await?;
            serde_json::to_value(rec).unwrap()
        }
        "DELETE_WATCH_FOLDER" => {
            let id = required_str(&payload, "id")?;
            let deleted = repo::delete_watch_folder(ctx.db.pool(), &id).await? > 0;
            ctx.events.emit("WATCH_FOLDER_UPDATED", json!({ "watch_folder_id": id, "deleted": deleted }));
            json!({ "deleted": deleted, "id": id })
        }
        "PAUSE_WATCH_FOLDER" => {
            let id = required_str(&payload, "id")?;
            let rec = watch_service::set_watch_folder_paused(ctx, &id, true).await?;
            serde_json::to_value(rec).unwrap()
        }
        "RESUME_WATCH_FOLDER" => {
            let id = required_str(&payload, "id")?;
            let rec = watch_service::set_watch_folder_paused(ctx, &id, false).await?;
            serde_json::to_value(rec).unwrap()
        }
        "PAUSE_ALL_WATCHERS" => {
            let folders = watch_service::set_all_watchers_paused(ctx, true).await?;
            json!({ "watch_folders": folders })
        }
        "RESUME_ALL_WATCHERS" => {
            let folders = watch_service::set_all_watchers_paused(ctx, false).await?;
            json!({ "watch_folders": folders })
        }
        "UPDATE_WATCH_FOLDER_STATUS" => {
            let id = required_str(&payload, "id")?;
            let status = required_str(&payload, "status")?;
            let err = payload
                .get("last_error")
                .and_then(|v| v.as_str())
                .map(ToString::to_string);
            let rec = watch_service::update_watch_folder_status(ctx, &id, &status, err).await?;
            serde_json::to_value(rec).unwrap()
        }
        "LIST_WATCH_EVENTS" => {
            let fid = payload.get("watch_folder_id").and_then(|v| v.as_str());
            let limit = payload.get("limit").and_then(|v| v.as_i64()).unwrap_or(100);
            let events = repo::list_watched_file_events(ctx.db.pool(), fid, limit).await?;
            json!({ "events": events })
        }
        "RECORD_WATCH_EVENT" => {
            let fid = required_str(&payload, "watch_folder_id")?;
            let fp = required_str(&payload, "file_path")?;
            let ev_type = required_str(&payload, "event_type")?;
            let status = payload.get("status").and_then(|v| v.as_str()).unwrap_or("ok");
            let msg = payload.get("message").and_then(|v| v.as_str()).unwrap_or("");
            let vid = payload.get("video_id").and_then(|v| v.as_str()).map(ToString::to_string);
            let tid = payload.get("task_id").and_then(|v| v.as_str()).map(ToString::to_string);
            let sha = payload.get("sha256").and_then(|v| v.as_str()).map(ToString::to_string);
            let sz = payload.get("file_size").and_then(|v| v.as_i64()).unwrap_or(0);
            let ev = watch_service::record_watch_event(
                ctx, &fid, &fp, &ev_type, status, msg, vid, tid, sha, sz,
            )
            .await?;
            serde_json::to_value(ev).unwrap()
        }
        "INGEST_WATCHED_FILE" => {
            let fid = required_str(&payload, "watch_folder_id")?;
            let fp = required_str(&payload, "file_path")?;
            watch_service::ingest_watched_file(ctx, &fid, &fp).await?
        }

        // --- System Notifications ---
        "GET_NOTIFICATION_PREFERENCES" => {
            let prefs = notification_service::get_preferences(ctx).await?;
            serde_json::to_value(prefs).unwrap()
        }
        "UPDATE_NOTIFICATION_PREFERENCES" => {
            let input: UpdateNotificationPreferencesInput = parse_payload(payload)?;
            let prefs = notification_service::update_preferences(ctx, input).await?;
            serde_json::to_value(prefs).unwrap()
        }
        "RECORD_NOTIFICATION_EVENT" => {
            let ev_type = required_str(&payload, "event_type")?;
            let title = required_str(&payload, "title")?;
            let msg = payload.get("message").and_then(|v| v.as_str()).unwrap_or("");
            let sev = payload.get("severity").and_then(|v| v.as_str()).unwrap_or("info");
            let deliv = payload.get("delivered").and_then(|v| v.as_bool()).unwrap_or(true);
            let cid = payload.get("channel_id").and_then(|v| v.as_str()).map(ToString::to_string);
            let tid = payload.get("task_id").and_then(|v| v.as_str()).map(ToString::to_string);
            let rec = notification_service::record_notification(
                ctx, &ev_type, &title, msg, sev, deliv, cid, tid,
            )
            .await?;
            serde_json::to_value(rec).unwrap()
        }
        "LIST_NOTIFICATION_HISTORY" => {
            let limit = payload.get("limit").and_then(|v| v.as_i64()).unwrap_or(100);
            let list = repo::list_notification_history(ctx.db.pool(), limit).await?;
            json!({ "notifications": list })
        }

        // --- Database Integrity & Backup Restoration ---
        "CHECK_DATABASE_INTEGRITY" => backup_service::check_database_integrity(ctx).await?,
        "LIST_BACKUPS" => {
            let limit = payload.get("limit").and_then(|v| v.as_i64()).unwrap_or(50);
            let list = backup_service::list_backups(ctx, limit).await?;
            json!({ "backups": list })
        }
        "RESTORE_BACKUP_TO_TEMP" => {
            let bp = required_str(&payload, "backup_path")?;
            let tp = required_str(&payload, "target_path")?;
            backup_service::verify_and_restore_backup_to_temp(ctx, &bp, &tp).await?
        }

        _ => return Ok(None),
    };

    Ok(Some(val))
}

fn parse_payload<T: DeserializeOwned>(payload: Value) -> Result<T, ServiceError> {
    serde_json::from_value(payload)
        .map_err(|e| ServiceError::Validation(format!("Invalid request payload: {e}")))
}

fn required_str(payload: &Value, field: &str) -> Result<String, ServiceError> {
    payload
        .get(field)
        .and_then(|v| v.as_str())
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(ToString::to_string)
        .ok_or_else(|| ServiceError::Validation(format!("Missing required string field '{field}'")))
}
