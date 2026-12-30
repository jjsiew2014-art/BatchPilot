use crate::services::{AppContext, ServiceError};
use crate::upload::models::{
    AssignThumbnailInput, BulkUpdateUploadTasksV4Input, CreateUploadTaskV4Input,
    RecordArtifactInput, RecordVerificationInput, UpdateBrowserProfileAuthInput,
    UpdateTasksAutoUploadInput, UpdateUploadStageInput, UpdateUploadTaskV4Input,
    UpsertChannelUploadSettingsInput,
};
use crate::upload::{repo, service};
use chrono::Utc;
use serde::de::DeserializeOwned;
use serde_json::{json, Value};
use std::path::PathBuf;

/// Dispatches all Phase 4 YouTube Upload Automation Engine IPC commands.
pub async fn dispatch_phase4(
    ctx: &AppContext,
    command: &str,
    payload: Value,
) -> Result<Option<Value>, ServiceError> {
    let val = match command {
        // --- Browser Profiles & Auth ---
        "GET_BROWSER_PROFILE_INFO" => {
            let cid = required_str(&payload, "channel_id")?;
            let p = service::get_browser_profile_info(ctx, &cid).await?;
            serde_json::to_value(p).unwrap()
        }
        "LIST_BROWSER_PROFILES" => {
            let list = service::list_browser_profiles_v4(ctx).await?;
            json!({ "profiles": list })
        }
        "ASSIGN_BROWSER_PROFILE" => {
            let cid = required_str(&payload, "channel_id")?;
            let dir = required_str(&payload, "profile_dir")?;
            let p = service::assign_browser_profile(ctx, &cid, &dir).await?;
            serde_json::to_value(p).unwrap()
        }
        "UPDATE_BROWSER_PROFILE_AUTH" => {
            let input: UpdateBrowserProfileAuthInput = parse_payload(payload)?;
            let p = service::update_browser_profile_auth(ctx, input).await?;
            serde_json::to_value(p).unwrap()
        }

        // --- Channel Upload Settings ---
        "GET_CHANNEL_UPLOAD_SETTINGS" => {
            let cid = required_str(&payload, "channel_id")?;
            let s = service::get_channel_upload_settings(ctx, &cid).await?;
            serde_json::to_value(s).unwrap()
        }
        "UPSERT_CHANNEL_UPLOAD_SETTINGS" => {
            let input: UpsertChannelUploadSettingsInput = parse_payload(payload)?;
            let s = service::upsert_channel_upload_settings(ctx, input).await?;
            serde_json::to_value(s).unwrap()
        }

        // --- Thumbnails ---
        "ASSIGN_THUMBNAIL" => {
            let input: AssignThumbnailInput = parse_payload(payload)?;
            let rec = service::assign_thumbnail(ctx, input).await?;
            serde_json::to_value(rec).unwrap()
        }
        "LIST_THUMBNAILS" => {
            let vid = payload.get("video_id").and_then(|v| v.as_str());
            let list = repo::list_thumbnails(ctx.db.pool(), vid).await?;
            json!({ "thumbnails": list })
        }
        "GET_VIDEO_THUMBNAIL" => {
            let vid = required_str(&payload, "video_id")?;
            let rec = repo::get_latest_thumbnail_for_video(ctx.db.pool(), &vid).await?;
            json!({ "thumbnail": rec })
        }
        "MATCH_THUMBNAILS" => {
            let dir = required_str(&payload, "directory")?;
            let matched = service::match_thumbnails_in_directory(ctx, &PathBuf::from(dir)).await?;
            json!({ "matched": matched, "matched_count": matched.len() })
        }

        // --- Upload Tasks V4 & Orchestration ---
        "CREATE_UPLOAD_TASK_V4" => {
            let input: CreateUploadTaskV4Input = parse_payload(payload)?;
            let task = service::create_upload_task_v4(ctx, input).await?;
            serde_json::to_value(task).unwrap()
        }
        "UPDATE_UPLOAD_TASK_V4" => {
            let input: UpdateUploadTaskV4Input = parse_payload(payload)?;
            let task = service::update_upload_task_v4(ctx, input).await?;
            serde_json::to_value(task).unwrap()
        }
        "BULK_UPDATE_UPLOAD_TASKS_V4" => {
            let input: BulkUpdateUploadTasksV4Input = parse_payload(payload)?;
            let tasks = service::bulk_update_upload_tasks_v4(ctx, input).await?;
            json!({ "tasks": tasks })
        }
        "GET_UPLOAD_STATUS" => {
            let id = required_str(&payload, "task_id")?;
            let task = repo::get_task_v4_view(ctx.db.pool(), &id)
                .await?
                .ok_or_else(|| ServiceError::NotFound(format!("Upload task not found: {id}")))?;
            let attempts = repo::list_attempts(ctx.db.pool(), &id).await?;
            let verifications = repo::list_verifications(ctx.db.pool(), &id).await?;
            let artifacts = repo::list_artifacts(ctx.db.pool(), &id).await?;
            let sessions = crate::repositories::task_repo::list_sessions(ctx.db.pool(), Some(&id)).await?;
            let recovery_events =
                crate::phase5::repo::list_recovery_events(ctx.db.pool(), Some(&id), 100).await?;

            let duration_seconds: Option<i64> = match (
                task.started_at.as_deref().and_then(|s| chrono::DateTime::parse_from_rfc3339(s).ok()),
                task.completed_at.as_deref().and_then(|s| chrono::DateTime::parse_from_rfc3339(s).ok()),
            ) {
                (Some(s), Some(e)) => Some((e - s).num_seconds().max(0)),
                _ => None,
            };

            let latest_ver = verifications.first();
            let stage = task.upload_stage.as_str();
            let is_verified = task.verification_status == "verified";
            let past_upload = matches!(
                stage,
                "processing" | "details_saving" | "thumbnail_saving" | "visibility_configuring" | "awaiting_confirmation" | "verifying" | "completed"
            );
            let past_processing = matches!(
                stage,
                "details_saving" | "thumbnail_saving" | "visibility_configuring" | "awaiting_confirmation" | "verifying" | "completed"
            );
            let past_metadata = matches!(
                stage,
                "thumbnail_saving" | "visibility_configuring" | "awaiting_confirmation" | "verifying" | "completed"
            );
            let past_visibility = matches!(
                stage,
                "awaiting_confirmation" | "verifying" | "completed"
            );

            let file_uploaded = latest_ver.map(|v| v.file_upload_verified).unwrap_or(false) || past_upload;
            let processing_completed = (file_uploaded && past_processing) || is_verified;
            let metadata_saved = latest_ver.map(|v| v.metadata_verified).unwrap_or(false) || past_metadata;
            let visibility_configured = latest_ver.map(|v| v.visibility_verified).unwrap_or(false) || past_visibility;
            let video_published = is_verified && stage == "completed" && task.visibility != "scheduled";
            let scheduled_confirmed = is_verified
                && stage == "completed"
                && task.visibility == "scheduled"
                && latest_ver.map(|v| v.schedule_verified).unwrap_or(false);
            let final_verification_completed = is_verified && stage == "completed";

            json!({
                "task": task,
                "attempts": attempts,
                "verifications": verifications,
                "artifacts": artifacts,
                "sessions": sessions,
                "recovery_events": recovery_events,
                "upload_duration_seconds": duration_seconds,
                "lifecycle_milestones": {
                    "file_uploaded": file_uploaded,
                    "processing_completed": processing_completed,
                    "metadata_saved": metadata_saved,
                    "visibility_configured": visibility_configured,
                    "video_published": video_published,
                    "scheduled_confirmed": scheduled_confirmed,
                    "final_verification_completed": final_verification_completed
                }
            })
        }
        "GET_UPLOAD_QUEUE" | "GET_UPLOAD_HISTORY" => {
            let ch = payload.get("channel_id").and_then(|v| v.as_str());
            let st = payload.get("stage").and_then(|v| v.as_str());
            let vis = payload.get("visibility").and_then(|v| v.as_str());
            let ver = payload.get("verification_status").and_then(|v| v.as_str());
            let sd = payload.get("start_date_utc").and_then(|v| v.as_str());
            let ed = payload.get("end_date_utc").and_then(|v| v.as_str());
            let search = payload.get("search").and_then(|v| v.as_str());
            let inc_sim = payload
                .get("include_simulated")
                .and_then(|v| v.as_bool())
                .unwrap_or(true);
            let limit = payload.get("limit").and_then(|v| v.as_i64()).unwrap_or(200);
            let offset = payload.get("offset").and_then(|v| v.as_i64()).unwrap_or(0);
            let (tasks, total) = repo::list_tasks_v4(
                ctx.db.pool(),
                ch,
                st,
                vis,
                ver,
                sd,
                ed,
                search,
                inc_sim,
                limit,
                offset,
            )
            .await?;
            json!({ "tasks": tasks, "total_count": total })
        }
        "START_UPLOAD_TASK" => {
            let task_id = required_str(&payload, "task_id")?;
            let owner = payload
                .get("worker_owner")
                .and_then(|v| v.as_str())
                .unwrap_or("playwright-worker");
            let adapter = payload
                .get("adapter_name")
                .and_then(|v| v.as_str())
                .unwrap_or("playwright_youtube_studio");
            let bver = payload
                .get("browser_version")
                .and_then(|v| v.as_str())
                .map(ToString::to_string);
            let pver = payload
                .get("playwright_version")
                .and_then(|v| v.as_str())
                .map(ToString::to_string);
            let (task, session, attempt) =
                service::start_upload_task(ctx, &task_id, owner, adapter, bver, pver).await?;
            json!({ "task": task, "session": session, "attempt": attempt })
        }
        "UPDATE_UPLOAD_STAGE" => {
            let input: UpdateUploadStageInput = parse_payload(payload)?;
            let task = service::update_upload_stage(ctx, input).await?;
            serde_json::to_value(task).unwrap()
        }
        "PAUSE_UPLOAD_TASK" => {
            let task_id = required_str(&payload, "task_id")?;
            let task = service::update_upload_stage(
                ctx,
                UpdateUploadStageInput {
                    task_id,
                    stage: "awaiting_confirmation".to_string(),
                    progress_percent: None,
                    progress_indeterminate: None,
                    session_id: None,
                    youtube_video_id: None,
                    youtube_video_url: None,
                    error_code: None,
                    error_message: None,
                    message: Some("Paused by user".to_string()),
                    event_name: None,
                },
            )
            .await?;
            serde_json::to_value(task).unwrap()
        }
        "CANCEL_UPLOAD_TASK" => {
            let task_id = required_str(&payload, "task_id")?;
            let reason = payload
                .get("reason")
                .and_then(|v| v.as_str())
                .unwrap_or("Cancelled by user");
            let task = service::update_upload_stage(
                ctx,
                UpdateUploadStageInput {
                    task_id,
                    stage: "cancelled".to_string(),
                    progress_percent: None,
                    progress_indeterminate: Some(false),
                    session_id: None,
                    youtube_video_id: None,
                    youtube_video_url: None,
                    error_code: Some("USER_CANCELLED".to_string()),
                    error_message: Some(reason.to_string()),
                    message: Some(reason.to_string()),
                    event_name: None,
                },
            )
            .await?;
            serde_json::to_value(task).unwrap()
        }
        "RELEASE_UPLOAD_LOCK" => {
            let task_id = required_str(&payload, "task_id")?;
            let owner = payload.get("worker_owner").and_then(|v| v.as_str());
            let released =
                repo::release_upload_lock(ctx.db.pool(), &task_id, owner, &Utc::now().to_rfc3339())
                    .await?;
            json!({ "released": released, "task_id": task_id })
        }
        "RECOVER_INTERRUPTED_UPLOAD" => {
            let task_id = required_str(&payload, "task_id")?;
            let assessment = service::inspect_interrupted_upload(ctx, &task_id).await?;
            serde_json::to_value(assessment).unwrap()
        }
        "RETRY_UPLOAD_TASK" | "RESUME_UPLOAD_TASK" => {
            let task_id = required_str(&payload, "task_id")?;
            let confirmed = payload
                .get("remote_check_confirmed")
                .and_then(|v| v.as_bool())
                .unwrap_or(false);
            let vid = payload
                .get("resolved_video_id")
                .and_then(|v| v.as_str())
                .map(ToString::to_string);
            let url = payload
                .get("resolved_video_url")
                .and_then(|v| v.as_str())
                .map(ToString::to_string);
            let task = service::retry_upload_task(ctx, &task_id, confirmed, vid, url).await?;
            serde_json::to_value(task).unwrap()
        }
        "RESOLVE_UPLOAD_ATTENTION_ITEM" => {
            let task_id = required_str(&payload, "task_id")?;
            let action = required_str(&payload, "action")?;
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
            let task =
                service::resolve_upload_attention_item(ctx, &task_id, &action, vid, url, note)
                    .await?;
            serde_json::to_value(task).unwrap()
        }
        "CONFIRM_UPLOAD_PUBLICATION" => {
            let task_id = required_str(&payload, "task_id")?;
            let task = service::update_upload_stage(
                ctx,
                UpdateUploadStageInput {
                    task_id,
                    stage: "verifying".to_string(),
                    progress_percent: None,
                    progress_indeterminate: None,
                    session_id: None,
                    youtube_video_id: None,
                    youtube_video_url: None,
                    error_code: None,
                    error_message: None,
                    message: Some("User confirmed final upload publication settings".to_string()),
                    event_name: Some("UPLOAD_VERIFICATION_STARTED".to_string()),
                },
            )
            .await?;
            serde_json::to_value(task).unwrap()
        }

        // --- Verification, Artifacts, Phase 3 Dispatch & Reports ---
        "RECORD_UPLOAD_VERIFICATION" => {
            let input: RecordVerificationInput = parse_payload(payload)?;
            let (task, ver) = service::record_upload_verification(ctx, input).await?;
            json!({ "task": task, "verification": ver })
        }
        "LIST_UPLOAD_VERIFICATIONS" => {
            let task_id = required_str(&payload, "task_id")?;
            let list = repo::list_verifications(ctx.db.pool(), &task_id).await?;
            json!({ "verifications": list })
        }
        "RECORD_UPLOAD_ARTIFACT" => {
            let input: RecordArtifactInput = parse_payload(payload)?;
            let rec = service::record_upload_artifact(ctx, input).await?;
            serde_json::to_value(rec).unwrap()
        }
        "LIST_UPLOAD_ARTIFACTS" => {
            let task_id = required_str(&payload, "task_id")?;
            let list = repo::list_artifacts(ctx.db.pool(), &task_id).await?;
            json!({ "artifacts": list })
        }
        "DISPATCH_DUE_SCHEDULED_PUBLICATIONS" => {
            let limit = payload.get("limit").and_then(|v| v.as_i64()).unwrap_or(20);
            service::dispatch_due_scheduled_publications(ctx, limit).await?
        }
        "UPDATE_TASKS_AUTO_UPLOAD_SCHEDULE" => {
            let input: UpdateTasksAutoUploadInput = parse_payload(payload)?;
            let tasks = service::update_tasks_auto_upload_schedule(ctx, input).await?;
            json!({ "tasks": tasks })
        }
        "CLAIM_DUE_AUTO_UPLOAD_TASKS" => {
            let grace = payload
                .get("grace_minutes")
                .and_then(|v| v.as_i64())
                .unwrap_or(30);
            service::claim_due_auto_upload_tasks(ctx, grace).await?
        }
        "GET_AUTO_UPLOAD_SUMMARY" => service::get_auto_upload_summary(ctx).await?,
        "RELEASE_CLAIMED_AUTO_UPLOAD_TASKS" => {
            let task_ids: Vec<String> = payload
                .get("task_ids")
                .and_then(|v| v.as_array())
                .map(|arr| {
                    arr.iter()
                        .filter_map(|v| v.as_str().map(ToString::to_string))
                        .collect()
                })
                .unwrap_or_default();
            let released = service::release_claimed_auto_upload_tasks(ctx, task_ids).await?;
            json!({ "released": released })
        }
        "GET_UPLOAD_REPORT_SUMMARY" => {
            let rep = service::get_upload_report_summary(ctx).await?;
            serde_json::to_value(rep).unwrap()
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
