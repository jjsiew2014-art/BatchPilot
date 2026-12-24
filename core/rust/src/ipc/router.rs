use crate::events::PROTOCOL_VERSION;
use crate::ipc::phase2_router::dispatch_phase2;
use crate::ipc::phase3_router::dispatch_phase3;
use crate::ipc::phase4_router::dispatch_phase4;
use crate::ipc::phase5_router::dispatch_phase5;
use crate::ipc::protocol::{IpcRequest, IpcResponse};
use crate::ipc::quick_upload_router::dispatch_quick_upload;
use crate::models::{
    CreateChannelInput, CreateScheduleInput, CreateSchedulerRuleInput, CreateTaskInput,
    CreateTemplateInput, SaveDescriptionHistoryInput, TransitionTaskInput, UpdateChannelInput,
    UpdateScheduleInput, UpdateTemplateInput,
};
use crate::scheduler;
use crate::services::{
    caption_service, channel_service, dashboard_service, description_service, report_service,
    settings_service, task_service, video_service, AppContext, ServiceError,
};
use chrono::Utc;
use serde::de::DeserializeOwned;
use serde_json::{json, Value};
use std::path::PathBuf;

/// Strictly typed IPC command dispatcher.
/// Never allows arbitrary command execution or dynamic code evaluation.
pub async fn handle_request(ctx: &AppContext, req: IpcRequest) -> IpcResponse {
    if req.id.trim().is_empty() {
        return IpcResponse::error(
            "missing-id",
            "INVALID_REQUEST",
            "Request 'id' must be a non-empty string",
            None,
        );
    }

    if !req.version.starts_with("1.") && req.version != PROTOCOL_VERSION {
        return IpcResponse::error(
            req.id,
            "UNSUPPORTED_PROTOCOL_VERSION",
            format!(
                "Unsupported IPC protocol version '{}'; expected '{}'",
                req.version, PROTOCOL_VERSION
            ),
            None,
        );
    }

    let id = req.id.clone();
    match dispatch(ctx, &req.command, req.payload).await {
        Ok(result) => IpcResponse::success(id, result),
        Err(err) => {
            tracing::warn!(request_id = %id, command = %req.command, code = %err.code(), error = %err, "IPC command failed");
            IpcResponse::error(id, err.code(), err.to_string(), None)
        }
    }
}

async fn dispatch(ctx: &AppContext, command: &str, payload: Value) -> Result<Value, ServiceError> {
    match command {
        "PING" => Ok(json!({
            "pong": true,
            "protocol_version": PROTOCOL_VERSION,
            "timestamp": Utc::now().to_rfc3339()
        })),

        "GET_SYSTEM_INFO" => {
            let migrations = ctx
                .db
                .applied_migrations()
                .await
                .map_err(|e| ServiceError::Validation(e.to_string()))?;
            let db_migration_version = migrations.iter().map(|(v, _, _)| *v).max().unwrap_or(0);
            Ok(json!({
                "app": "YT Batch Studio Core",
                "app_version": env!("CARGO_PKG_VERSION"),
                "core_version": env!("CARGO_PKG_VERSION"),
                "build_number": 111,
                "release_channel": "release-candidate",
                "db_migration_version": db_migration_version,
                "protocol_version": PROTOCOL_VERSION,
                "os": std::env::consts::OS,
                "arch": std::env::consts::ARCH,
                "paths": ctx.paths,
                "migrations": migrations.into_iter().map(|(v, n, ts)| json!({
                    "version": v, "name": n, "applied_at": ts
                })).collect::<Vec<_>>()
            }))
        }

        "GET_DASHBOARD_STATS" => {
            let stats = dashboard_service::get_dashboard_stats(ctx).await?;
            Ok(serde_json::to_value(stats).unwrap())
        }

        // --- Channels ---
        "LIST_CHANNELS" => {
            let list = channel_service::list_channels(ctx).await?;
            Ok(json!({ "channels": list }))
        }
        "GET_CHANNEL" => {
            let id = required_str(&payload, "id")?;
            let ch = channel_service::get_channel(ctx, &id).await?;
            Ok(serde_json::to_value(ch).unwrap())
        }
        "CREATE_CHANNEL" => {
            let input: CreateChannelInput = parse_payload(payload)?;
            let ch = channel_service::create_channel(ctx, input).await?;
            Ok(serde_json::to_value(ch).unwrap())
        }
        "UPDATE_CHANNEL" => {
            let input: UpdateChannelInput = parse_payload(payload)?;
            let ch = channel_service::update_channel(ctx, input).await?;
            Ok(serde_json::to_value(ch).unwrap())
        }
        "DELETE_CHANNEL" => {
            let id = required_str(&payload, "id")?;
            let deleted = channel_service::delete_channel(ctx, &id).await?;
            Ok(json!({ "deleted": deleted, "id": id }))
        }
        "REFRESH_CHANNEL_PROFILE_STATUS" => {
            let id = required_str(&payload, "id")?;
            let ch = channel_service::refresh_profile_status(ctx, &id).await?;
            Ok(serde_json::to_value(ch).unwrap())
        }
        "CLEAR_CHANNEL_PROFILE" => {
            let id = required_str(&payload, "id")?;
            let confirmed = payload
                .get("confirmed")
                .and_then(|v| v.as_bool())
                .unwrap_or(false);
            let ch = channel_service::clear_channel_profile(ctx, &id, confirmed).await?;
            Ok(serde_json::to_value(ch).unwrap())
        }

        // --- Videos ---
        "LIST_VIDEOS" => {
            let search = payload.get("search").and_then(|v| v.as_str());
            let caption_status = payload.get("caption_status").and_then(|v| v.as_str());
            let channel_id = payload.get("channel_id").and_then(|v| v.as_str());
            let limit = payload.get("limit").and_then(|v| v.as_i64());
            let offset = payload.get("offset").and_then(|v| v.as_i64());
            let (list, total_count) = video_service::list_videos_paginated(
                ctx,
                search,
                caption_status,
                channel_id,
                limit,
                offset,
            )
            .await?;
            Ok(json!({ "videos": list, "total_count": total_count }))
        }
        "GET_VIDEO" => {
            let id = required_str(&payload, "id")?;
            let v = video_service::get_video(ctx, &id).await?;
            Ok(serde_json::to_value(v).unwrap())
        }
        "IMPORT_VIDEOS" => {
            let paths: Vec<PathBuf> = payload
                .get("file_paths")
                .and_then(|v| v.as_array())
                .ok_or_else(|| {
                    ServiceError::Validation("'file_paths' array is required".to_string())
                })?
                .iter()
                .filter_map(|v| v.as_str().map(PathBuf::from))
                .collect();
            let auto_match = payload
                .get("auto_match_captions")
                .and_then(|v| v.as_bool())
                .unwrap_or(true);
            let check_stability = payload
                .get("check_stability")
                .and_then(|v| v.as_bool())
                .unwrap_or(false);
            let source_label = payload
                .get("source_label")
                .and_then(|v| v.as_str())
                .unwrap_or("Manual File Import");
            let summary = video_service::import_video_files(
                ctx,
                paths,
                source_label,
                auto_match,
                check_stability,
            )
            .await?;
            Ok(serde_json::to_value(summary).unwrap())
        }
        "IMPORT_FOLDER" => {
            let folder = required_str(&payload, "folder_path")?;
            let recursive = payload
                .get("recursive")
                .and_then(|v| v.as_bool())
                .unwrap_or(false);
            let auto_match = payload
                .get("auto_match_captions")
                .and_then(|v| v.as_bool())
                .unwrap_or(true);
            let summary =
                video_service::import_folder(ctx, &PathBuf::from(folder), recursive, auto_match)
                    .await?;
            Ok(serde_json::to_value(summary).unwrap())
        }
        "DELETE_VIDEO" => {
            let id = required_str(&payload, "id")?;
            let deleted = video_service::delete_video(ctx, &id).await?;
            Ok(json!({ "deleted": deleted, "id": id }))
        }
        "VERIFY_VIDEO_FILES" => {
            let missing = video_service::verify_video_files(ctx).await?;
            Ok(json!({ "missing_count": missing }))
        }

        // --- Captions ---
        "LIST_CAPTIONS" => {
            let status = payload.get("status").and_then(|v| v.as_str());
            let list = caption_service::list_captions(ctx, status).await?;
            Ok(json!({ "captions": list }))
        }
        "MATCH_CAPTIONS" => {
            let dir = payload
                .get("directory")
                .and_then(|v| v.as_str())
                .filter(|s| !s.trim().is_empty())
                .map(PathBuf::from);
            let recursive = payload
                .get("recursive")
                .and_then(|v| v.as_bool())
                .unwrap_or(false);
            let report =
                caption_service::match_captions_in_directory(ctx, dir.as_deref(), recursive)
                    .await?;
            Ok(serde_json::to_value(report).unwrap())
        }
        "ASSIGN_CAPTION" => {
            let video_id = required_str(&payload, "video_id")?;
            let file_path = required_str(&payload, "file_path")?;
            let rec = caption_service::assign_caption_manually(
                ctx,
                &video_id,
                &PathBuf::from(file_path),
            )
            .await?;
            Ok(serde_json::to_value(rec).unwrap())
        }

        // --- Descriptions ---
        "LIST_DESCRIPTION_TEMPLATES" => {
            let category = payload.get("category").and_then(|v| v.as_str());
            let list = description_service::list_templates(ctx, category).await?;
            Ok(json!({ "templates": list }))
        }
        "CREATE_DESCRIPTION_TEMPLATE" => {
            let input: CreateTemplateInput = parse_payload(payload)?;
            let tpl = description_service::create_template(ctx, input).await?;
            Ok(serde_json::to_value(tpl).unwrap())
        }
        "UPDATE_DESCRIPTION_TEMPLATE" => {
            let input: UpdateTemplateInput = parse_payload(payload)?;
            let tpl = description_service::update_template(ctx, input).await?;
            Ok(serde_json::to_value(tpl).unwrap())
        }
        "DELETE_DESCRIPTION_TEMPLATE" => {
            let id = required_str(&payload, "id")?;
            let deleted = description_service::delete_template(ctx, &id).await?;
            Ok(json!({ "deleted": deleted, "id": id }))
        }
        "SAVE_DESCRIPTION_HISTORY" => {
            let input: SaveDescriptionHistoryInput = parse_payload(payload)?;
            let rec = description_service::save_description_history(ctx, input).await?;
            Ok(serde_json::to_value(rec).unwrap())
        }
        "LIST_DESCRIPTION_HISTORY" => {
            let video_id = payload.get("video_id").and_then(|v| v.as_str());
            let list = description_service::list_history(ctx, video_id).await?;
            Ok(json!({ "history": list }))
        }

        // --- Tasks & Sessions ---
        "LIST_TASKS" => {
            let state = payload.get("state").and_then(|v| v.as_str());
            let channel_id = payload.get("channel_id").and_then(|v| v.as_str());
            let list = task_service::list_tasks(ctx, state, channel_id).await?;
            Ok(json!({ "tasks": list }))
        }
        "GET_TASK" => {
            let id = required_str(&payload, "id")?;
            let task = task_service::get_task(ctx, &id).await?;
            Ok(serde_json::to_value(task).unwrap())
        }
        "CREATE_TASK" => {
            let input: CreateTaskInput = parse_payload(payload)?;
            let task = task_service::create_task(ctx, input).await?;
            Ok(serde_json::to_value(task).unwrap())
        }
        "TRANSITION_TASK_STATE" => {
            let input: TransitionTaskInput = parse_payload(payload)?;
            let task = task_service::transition_task_state(ctx, input).await?;
            Ok(serde_json::to_value(task).unwrap())
        }
        "UPDATE_TASK_PROGRESS" => {
            let task_id = required_str(&payload, "task_id")?;
            let progress = payload
                .get("progress_percent")
                .and_then(|v| v.as_i64())
                .ok_or_else(|| {
                    ServiceError::Validation("'progress_percent' integer is required".to_string())
                })?;
            let message = payload
                .get("message")
                .and_then(|v| v.as_str())
                .map(ToString::to_string);
            let session_id = payload
                .get("session_id")
                .and_then(|v| v.as_str())
                .map(ToString::to_string);
            let task =
                task_service::update_task_progress(ctx, &task_id, progress, message, session_id)
                    .await?;
            Ok(serde_json::to_value(task).unwrap())
        }
        "DELETE_TASK" => {
            let id = required_str(&payload, "id")?;
            let (deleted, deleted_publication_id) = task_service::delete_task(ctx, &id).await?;
            Ok(json!({
                "deleted": deleted,
                "id": id,
                "deleted_publication_id": deleted_publication_id,
            }))
        }
        "LIST_TASK_LOGS" => {
            let task_id = payload.get("task_id").and_then(|v| v.as_str());
            let limit = payload.get("limit").and_then(|v| v.as_i64()).unwrap_or(100);
            let logs = task_service::list_task_logs(ctx, task_id, limit).await?;
            Ok(json!({ "logs": logs }))
        }
        "CREATE_UPLOAD_SESSION" => {
            let task_id = required_str(&payload, "task_id")?;
            let adapter_name = payload
                .get("adapter_name")
                .and_then(|v| v.as_str())
                .unwrap_or("mock_upload_adapter");
            let is_simulated = payload
                .get("is_simulated")
                .and_then(|v| v.as_bool())
                .unwrap_or(true);
            let session =
                task_service::create_upload_session(ctx, &task_id, adapter_name, is_simulated)
                    .await?;
            Ok(serde_json::to_value(session).unwrap())
        }
        "COMPLETE_UPLOAD_SESSION" => {
            let session_id = required_str(&payload, "session_id")?;
            let status = required_str(&payload, "status")?;
            let summary = payload
                .get("summary")
                .and_then(|v| v.as_str())
                .unwrap_or("");
            let ok = task_service::complete_upload_session(ctx, &session_id, &status, summary)
                .await?;
            Ok(json!({ "updated": ok }))
        }
        "LIST_UPLOAD_SESSIONS" => {
            let task_id = payload.get("task_id").and_then(|v| v.as_str());
            let sessions = task_service::list_upload_sessions(ctx, task_id).await?;
            Ok(json!({ "sessions": sessions }))
        }

        // --- Scheduler ---
        "LIST_SCHEDULES" => {
            let schedules = scheduler::list_schedules(ctx).await?;
            Ok(json!({ "schedules": schedules }))
        }
        "CREATE_SCHEDULE" => {
            let input: CreateScheduleInput = parse_payload(payload)?;
            let rec = scheduler::create_schedule(ctx, input).await?;
            Ok(serde_json::to_value(rec).unwrap())
        }
        "UPDATE_SCHEDULE" => {
            let input: UpdateScheduleInput = parse_payload(payload)?;
            let rec = scheduler::update_schedule(ctx, input).await?;
            Ok(serde_json::to_value(rec).unwrap())
        }
        "DELETE_SCHEDULE" => {
            let id = required_str(&payload, "id")?;
            let deleted = scheduler::delete_schedule(ctx, &id).await?;
            Ok(json!({ "deleted": deleted, "id": id }))
        }
        "LIST_SCHEDULER_RULES" => {
            let channel_id = payload.get("channel_id").and_then(|v| v.as_str());
            let rules = scheduler::list_rules(ctx, channel_id).await?;
            Ok(json!({ "rules": rules }))
        }
        "CREATE_SCHEDULER_RULE" => {
            let input: CreateSchedulerRuleInput = parse_payload(payload)?;
            let rule = scheduler::create_rule(ctx, input).await?;
            Ok(serde_json::to_value(rule).unwrap())
        }
        "DELETE_SCHEDULER_RULE" => {
            let id = required_str(&payload, "id")?;
            let deleted = scheduler::delete_rule(ctx, &id).await?;
            Ok(json!({ "deleted": deleted, "id": id }))
        }

        // --- Reports & Settings ---
        "GET_REPORT_SUMMARY" => {
            let summary = report_service::get_report_summary(ctx).await?;
            Ok(serde_json::to_value(summary).unwrap())
        }
        "RECORD_REPORT" => {
            let report_type = required_str(&payload, "report_type")?;
            let format = required_str(&payload, "format")?;
            let file_path = required_str(&payload, "file_path")?;
            let summary_json = required_str(&payload, "summary_json")?;
            let channel_id = payload.get("channel_id").and_then(|v| v.as_str());
            let filters_json = payload.get("filters_json").and_then(|v| v.as_str());
            let job_id = payload.get("job_id").and_then(|v| v.as_str());
            let row_count = payload.get("row_count").and_then(|v| v.as_i64()).unwrap_or(0);
            let rec = crate::phase5::reporting_service::record_report_extended(
                ctx,
                &report_type,
                &format,
                &file_path,
                &summary_json,
                channel_id,
                filters_json,
                job_id,
                row_count,
            )
            .await?;
            Ok(serde_json::to_value(rec).unwrap())
        }
        "LIST_REPORTS" => {
            let reports = report_service::list_reports(ctx).await?;
            Ok(json!({ "reports": reports }))
        }
        "GET_SETTINGS" => {
            let settings = settings_service::get_settings(ctx).await?;
            Ok(json!({ "settings": settings }))
        }
        "SET_SETTING" => {
            let key = required_str(&payload, "key")?;
            let value = payload.get("value").cloned().unwrap_or(Value::Null);
            let settings = settings_service::set_setting(ctx, &key, value).await?;
            Ok(json!({ "settings": settings }))
        }
        "BACKUP_DATABASE" => {
            let label = payload.get("label").and_then(|v| v.as_str());
            settings_service::backup_database(ctx, label).await
        }

        other => {
            if let Some(val) = dispatch_phase2(ctx, other, payload.clone()).await? {
                Ok(val)
            } else if let Some(val) = dispatch_phase3(ctx, other, payload.clone()).await? {
                Ok(val)
            } else if let Some(val) = dispatch_phase4(ctx, other, payload.clone()).await? {
                Ok(val)
            } else if let Some(val) = dispatch_phase5(ctx, other, payload.clone()).await? {
                Ok(val)
            } else if let Some(val) = dispatch_quick_upload(ctx, other, payload).await? {
                Ok(val)
            } else {
                Err(ServiceError::Validation(format!(
                    "Unknown IPC command: '{other}'"
                )))
            }
        }
    }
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
