use crate::hashing::compute_sha256_async;
use crate::phase5::models::{RecoveryDiagnosticResult, RecoveryEventRecord};
use crate::phase5::repo as p5_repo;
use crate::repositories::{channel_repo, video_repo};
use crate::services::{AppContext, ServiceError};
use crate::upload::models::{RecordVerificationInput, UpdateUploadStageInput, UploadTaskV4View};
use crate::upload::state_machine::UploadStage;
use crate::upload::{repo as u_repo, service as u_service};
use chrono::{Duration, Utc};
use serde_json::{json, Value};
use std::path::Path;
use std::str::FromStr;
use uuid::Uuid;

fn is_transient_error(err_code: Option<&str>) -> bool {
    matches!(
        err_code.unwrap_or("").to_ascii_uppercase().as_str(),
        "NETWORK_ERROR"
            | "DNS_ERROR"
            | "TIMEOUT"
            | "HIGH_LATENCY"
            | "BROWSER_CRASHED"
            | "WORKER_CRASHED"
            | "APP_INTERRUPTED"
    )
}

fn compute_backoff_seconds(retry_count: i64) -> i64 {
    let shift = retry_count.clamp(0, 7) as u32;
    (30i64.saturating_mul(1i64 << shift)).min(3600)
}

pub fn categorize_recovery_task(t: &UploadTaskV4View) -> &'static str {
    let st = t.upload_stage.as_str();
    let rec_st = t.recovery_status.as_str();
    if rec_st == "recovered" || (st == "completed" && rec_st != "none") {
        return "recovered";
    }
    if rec_st == "uncertain_remote" {
        return "uncertain_remote";
    }
    if rec_st == "interrupted" {
        return "interrupted";
    }
    if st == "requires_attention"
        && t.youtube_video_id.is_none()
        && matches!(
            t.error_code.as_deref(),
            Some("APP_INTERRUPTED") | Some("BROWSER_CRASHED") | Some("WORKER_CRASHED") | Some("NETWORK_ERROR")
        )
    {
        return "uncertain_remote";
    }
    if t.error_code.as_deref() == Some("APP_INTERRUPTED") {
        return "interrupted";
    }
    if st == "failed" {
        if t.retry_count < t.max_retries && is_transient_error(t.error_code.as_deref()) {
            return "recoverable";
        }
        return "failed";
    }
    if st == "requires_attention" {
        if t.youtube_video_id.is_some() {
            return "recoverable";
        }
        return "requires_manual_attention";
    }
    if st == "cancelled" {
        return "requires_manual_attention";
    }
    "interrupted"
}

pub async fn list_recovery_tasks(
    ctx: &AppContext,
    category_filter: Option<&str>,
) -> Result<Value, ServiceError> {
    let (all_tasks, _) =
        u_repo::list_tasks_v4(ctx.db.pool(), None, None, None, None, None, None, None, true, 500, 0)
            .await?;

    let mut items = Vec::new();
    let mut c_interrupted = 0i64;
    let mut c_failed = 0i64;
    let mut c_uncertain = 0i64;
    let mut c_recoverable = 0i64;
    let mut c_manual = 0i64;
    let mut c_recovered = 0i64;

    let filter = category_filter
        .map(str::trim)
        .filter(|s| !s.is_empty() && *s != "all");

    for t in all_tasks {
        let relevant = matches!(
            t.upload_stage.as_str(),
            "requires_attention" | "failed" | "cancelled"
        ) || t.recovery_status != "none"
            || t.error_code.is_some();
        if !relevant {
            continue;
        }
        let cat = categorize_recovery_task(&t);
        match cat {
            "interrupted" => c_interrupted += 1,
            "failed" => c_failed += 1,
            "uncertain_remote" => c_uncertain += 1,
            "recoverable" => c_recoverable += 1,
            "requires_manual_attention" => c_manual += 1,
            "recovered" => c_recovered += 1,
            _ => {}
        }
        if let Some(f) = filter {
            if cat != f {
                continue;
            }
        }
        let mut val = serde_json::to_value(&t).unwrap();
        if let Some(obj) = val.as_object_mut() {
            obj.insert("recovery_category".to_string(), json!(cat));
        }
        items.push(val);
    }

    Ok(json!({
        "tasks": items,
        "counts": {
            "interrupted": c_interrupted,
            "failed": c_failed,
            "uncertain_remote": c_uncertain,
            "recoverable": c_recoverable,
            "requires_manual_attention": c_manual,
            "recovered": c_recovered
        }
    }))
}

pub async fn run_recovery_diagnostic(
    ctx: &AppContext,
    task_id: &str,
    remote_check: Option<Value>,
) -> Result<RecoveryDiagnosticResult, ServiceError> {
    let task = u_repo::get_task_v4_view(ctx.db.pool(), task_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Upload task not found: {task_id}")))?;
    let video = video_repo::find_by_id(ctx.db.pool(), &task.video_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Video not found: {}", task.video_id)))?;
    let channel = channel_repo::get_by_id(ctx.db.pool(), &task.channel_id)
        .await?
        .ok_or_else(|| {
            ServiceError::NotFound(format!("Channel not found: {}", task.channel_id))
        })?;
    let attempts = u_repo::list_attempts(ctx.db.pool(), task_id).await?;

    // Step 3 & 4: Verify local file exists and SHA-256 matches
    let local_path = Path::new(&task.video_file_path);
    let local_file_exists = local_path.is_file();
    let mut sha256_verified = false;
    let mut actual_sha256: Option<String> = None;
    if local_file_exists {
        if let Ok(hash) = compute_sha256_async(local_path.to_path_buf(), false).await {
            sha256_verified = hash.sha256 == video.sha256;
            actual_sha256 = Some(hash.sha256);
        }
    }

    // Step 5 & 6: Verify target channel enabled and assigned isolated browser profile
    let channel_enabled = channel.is_enabled;
    let profile_exists = task
        .profile_dir
        .as_deref()
        .map(|d| Path::new(d).is_dir())
        .unwrap_or(false);
    let profile_isolated = match task.profile_dir.as_deref() {
        Some(dir) if !dir.trim().is_empty() => !channel_repo::profile_dir_in_use(
            ctx.db.pool(),
            dir,
            Some(&task.channel_id),
        )
        .await
        .unwrap_or(true),
        _ => false,
    };

    // Step 7-10: Inspect previous stage & remote Studio evidence (both attempt ended_stage and stage logs)
    let log_states: Vec<(Option<String>, Option<String>)> = sqlx::query_as(
        "SELECT from_state, to_state FROM upload_logs WHERE task_id = ?",
    )
    .bind(task_id)
    .fetch_all(ctx.db.pool())
    .await?;

    let may_have_remote = attempts.iter().any(|a| {
        UploadStage::from_str(&a.ended_stage)
            .map(|s| s.may_have_remote_upload())
            .unwrap_or(false)
    }) || log_states.iter().any(|(fs, ts)| {
        [fs.as_deref(), ts.as_deref()]
            .into_iter()
            .flatten()
            .any(|st| {
                UploadStage::from_str(st)
                    .map(|s| s.may_have_remote_upload())
                    .unwrap_or(false)
            })
    });

    let mut known_vid = task.youtube_video_id.clone().or_else(|| {
        attempts.iter().find_map(|a| a.youtube_video_id.clone())
    });
    let mut known_url = task.youtube_video_url.clone();

    let mut remote_reliable_match = false;
    let mut remote_uncertain = false;
    let mut remote_confirmed_absent = false;

    if let Some(rc) = remote_check.as_ref() {
        let found = rc
            .get("found_existing_video")
            .and_then(|v| v.as_bool())
            .unwrap_or(false);
        let reliable = rc
            .get("reliable_match")
            .and_then(|v| v.as_bool())
            .unwrap_or(false);
        let uncertain = rc
            .get("uncertain_remote_match")
            .and_then(|v| v.as_bool())
            .unwrap_or(false);
        let safe_fresh = rc
            .get("safe_to_fresh_upload")
            .and_then(|v| v.as_bool())
            .unwrap_or(false);
        if found {
            if let Some(mvid) = rc
                .get("matched_video_id")
                .and_then(|v| v.as_str())
                .map(str::trim)
                .filter(|s| !s.is_empty())
            {
                known_vid = Some(mvid.to_string());
            }
            if let Some(murl) = rc
                .get("matched_video_url")
                .and_then(|v| v.as_str())
                .map(str::trim)
                .filter(|s| !s.is_empty())
            {
                known_url = Some(murl.to_string());
            }
            if reliable {
                remote_reliable_match = true;
            } else if uncertain {
                remote_uncertain = true;
            }
        } else if safe_fresh {
            remote_confirmed_absent = true;
        }
    }

    let now = Utc::now();
    let now_str = now.to_rfc3339();
    let retries_remaining = task.retry_count < task.max_retries;
    let transient = is_transient_error(task.error_code.as_deref());

    let (
        recommendation,
        recovery_status,
        safe_to_resume,
        safe_to_fresh_retry,
        requires_manual_attention,
        backoff_secs,
        next_retry_at,
        explanation,
    ) = if !local_file_exists {
        (
            "requires_manual_attention",
            "requires_attention",
            false,
            false,
            true,
            None,
            None,
            format!(
                "Local video file missing at '{}'. Restore file or cancel task.",
                task.video_file_path
            ),
        )
    } else if !sha256_verified {
        (
            "requires_manual_attention",
            "requires_attention",
            false,
            false,
            true,
            None,
            None,
            format!(
                "SHA-256 verification failed for '{}'. Local file changed after import; manual review required.",
                task.video_filename
            ),
        )
    } else if !channel_enabled || !profile_exists || !profile_isolated {
        (
            "requires_manual_attention",
            "requires_attention",
            false,
            false,
            true,
            None,
            None,
            "Channel is disabled or assigned Browser Profile is missing/unisolated; resolve in Channel Manager before resuming.".to_string(),
        )
    } else if known_vid.is_some() && !remote_uncertain {
        (
            "resume_existing_video_id",
            "recoverable",
            true,
            false,
            false,
            if transient && retries_remaining {
                Some(compute_backoff_seconds(task.retry_count))
            } else {
                None
            },
            if transient && retries_remaining {
                Some((now + Duration::seconds(compute_backoff_seconds(task.retry_count))).to_rfc3339())
            } else {
                None
            },
            format!(
                "Verified local file SHA-256, channel, and profile. Existing YouTube Video ID '{}' confirmed{}; safe to resume metadata/visibility/verification without re-uploading.",
                known_vid.as_deref().unwrap_or(""),
                if remote_reliable_match { " in remote Studio" } else { "" }
            ),
        )
    } else if remote_uncertain || (may_have_remote && !remote_confirmed_absent) {
        (
            "inspect_remote_studio_required",
            "uncertain_remote",
            false,
            false,
            true,
            None,
            None,
            "Upload stopped after file selection without a verified YouTube Video ID (or remote Studio showed an uncertain non-ID match). Inspect YouTube Studio Content manually before deciding to prevent duplicates.".to_string(),
        )
    } else if !retries_remaining {
        (
            "requires_manual_attention",
            "requires_attention",
            false,
            false,
            true,
            None,
            None,
            format!(
                "Bounded retry policy exhausted ({}/{} retries used). Manual intervention required.",
                task.retry_count, task.max_retries
            ),
        )
    } else {
        let backoff = if transient {
            Some(compute_backoff_seconds(task.retry_count))
        } else {
            None
        };
        let next_at = backoff.map(|b| (now + Duration::seconds(b)).to_rfc3339());
        (
            "safe_fresh_retry",
            "recoverable",
            false,
            true,
            false,
            backoff,
            next_at,
            "Local file SHA-256, channel, and profile verified; no remote upload detected. Safe for bounded retry.".to_string(),
        )
    };

    sqlx::query(
        "UPDATE upload_tasks
         SET recovery_status = ?,
             next_retry_at = ?,
             last_recovery_decision = ?,
             youtube_video_id = COALESCE(?, youtube_video_id),
             youtube_video_url = COALESCE(?, youtube_video_url),
             updated_at = ?
         WHERE id = ?",
    )
    .bind(recovery_status)
    .bind(&next_retry_at)
    .bind(&explanation)
    .bind(&known_vid)
    .bind(&known_url)
    .bind(&now_str)
    .bind(task_id)
    .execute(ctx.db.pool())
    .await?;

    let ev = RecoveryEventRecord {
        id: Uuid::new_v4().to_string(),
        task_id: task.id.clone(),
        session_id: task.last_session_id.clone(),
        action: "diagnose".to_string(),
        previous_stage: task.upload_stage.clone(),
        new_stage: task.upload_stage.clone(),
        recommendation: recommendation.to_string(),
        file_exists: local_file_exists,
        sha256_verified,
        channel_verified: channel_enabled,
        profile_verified: profile_exists && profile_isolated,
        remote_video_id: known_vid.clone(),
        decision_reason: explanation.clone(),
        details_json: json!({
            "expected_sha256": video.sha256,
            "actual_sha256": actual_sha256,
            "may_have_remote_upload": may_have_remote,
            "backoff_seconds": backoff_secs,
            "remote_check_supplied": remote_check.is_some()
        })
        .to_string(),
        created_at: now_str,
    };
    p5_repo::insert_recovery_event(ctx.db.pool(), &ev).await?;

    ctx.events.emit(
        "UPLOAD_RECOVERY_STARTED",
        json!({
            "task_id": task_id,
            "recommendation": recommendation,
            "recovery_status": recovery_status
        }),
    );
    if requires_manual_attention {
        ctx.events.emit(
            "UPLOAD_REQUIRES_ATTENTION",
            json!({
                "task_id": task_id,
                "channel_id": task.channel_id,
                "recommendation": recommendation,
                "message": explanation,
            }),
        );
    }

    let updated_view = u_repo::get_task_v4_view(ctx.db.pool(), task_id)
        .await?
        .unwrap_or(task);
    let category = categorize_recovery_task(&updated_view).to_string();

    Ok(RecoveryDiagnosticResult {
        task_id: updated_view.id,
        current_stage: updated_view.upload_stage,
        recovery_status: recovery_status.to_string(),
        category,
        local_file_exists,
        sha256_verified,
        expected_sha256: video.sha256,
        actual_sha256,
        channel_enabled,
        profile_exists,
        profile_isolated,
        may_have_remote_upload: may_have_remote,
        known_youtube_video_id: known_vid,
        known_youtube_video_url: known_url,
        safe_to_resume,
        safe_to_fresh_retry,
        requires_manual_attention,
        transient_backoff_seconds: backoff_secs,
        next_retry_at,
        recommendation: recommendation.to_string(),
        explanation,
        recovery_event: ev,
    })
}

#[allow(clippy::too_many_arguments)]
pub async fn execute_recovery_action(
    ctx: &AppContext,
    task_id: &str,
    action: &str,
    remote_check_confirmed: bool,
    youtube_video_id: Option<String>,
    youtube_video_url: Option<String>,
    note: Option<String>,
    force_manual_override: bool,
) -> Result<Value, ServiceError> {
    let diag = run_recovery_diagnostic(ctx, task_id, None).await?;
    let task = u_repo::get_task_v4_view(ctx.db.pool(), task_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Upload task not found: {task_id}")))?;
    let prev_stage = task.upload_stage.clone();
    let now = Utc::now().to_rfc3339();
    let norm_vid = youtube_video_id
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .or_else(|| diag.known_youtube_video_id.clone());
    let norm_url = youtube_video_url
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .or_else(|| norm_vid.as_ref().map(|v| format!("https://youtu.be/{v}")))
        .or_else(|| diag.known_youtube_video_url.clone());

    let (new_stage, new_rec_status, reason) = match action {
        "retry" => {
            if !diag.local_file_exists || !diag.sha256_verified {
                return Err(ServiceError::Validation(
                    "Cannot retry upload: local video file is missing or SHA-256 verification failed."
                        .to_string(),
                ));
            }
            if !diag.channel_enabled || !diag.profile_exists || !diag.profile_isolated {
                return Err(ServiceError::Validation(
                    "Cannot retry upload: target channel disabled or Browser Profile invalid."
                        .to_string(),
                ));
            }
            if task.retry_count >= task.max_retries && !force_manual_override {
                return Err(ServiceError::Conflict(format!(
                    "Retry limit ({}/{}) reached; resolve manually if you still want to re-queue.",
                    task.retry_count, task.max_retries
                )));
            }
            if diag.may_have_remote_upload && norm_vid.is_none() && !remote_check_confirmed {
                return Err(ServiceError::Conflict(
                    "Duplicate-upload protection: cannot retry an uncertain upload without confirmed remote Studio inspection or Video ID.".to_string(),
                ));
            }
            let r = note.clone().unwrap_or_else(|| {
                "Safe retry authorized after local SHA-256 & remote duplicate inspection."
                    .to_string()
            });
            sqlx::query(
                "UPDATE upload_tasks
                 SET state = 'pending',
                     upload_stage = 'queued',
                     retry_count = retry_count + 1,
                     recovery_status = 'requeued',
                     last_recovery_decision = ?,
                     next_retry_at = NULL,
                     youtube_video_id = COALESCE(?, youtube_video_id),
                     youtube_video_url = COALESCE(?, youtube_video_url),
                     lock_owner = NULL,
                     locked_at = NULL,
                     error_code = NULL,
                     error_message = NULL,
                     updated_at = ?
                 WHERE id = ?",
            )
            .bind(&r)
            .bind(&norm_vid)
            .bind(&norm_url)
            .bind(&now)
            .bind(task_id)
            .execute(ctx.db.pool())
            .await?;
            ("queued".to_string(), "requeued".to_string(), r)
        }
        "resume" => {
            if !diag.local_file_exists || !diag.sha256_verified {
                return Err(ServiceError::Validation(
                    "Cannot resume upload: local file missing or SHA-256 mismatch.".to_string(),
                ));
            }
            if norm_vid.is_none() && !remote_check_confirmed {
                return Err(ServiceError::Conflict(
                    "Cannot safely resume without a confirmed YouTube Video ID or explicit remote inspection.".to_string(),
                ));
            }
            let r = note.clone().unwrap_or_else(|| {
                format!(
                    "Resuming existing Studio draft ({}) without re-uploading file.",
                    norm_vid.as_deref().unwrap_or("remote-verified")
                )
            });
            sqlx::query(
                "UPDATE upload_tasks
                 SET state = 'pending',
                     upload_stage = 'queued',
                     recovery_status = 'requeued',
                     last_recovery_decision = ?,
                     next_retry_at = NULL,
                     youtube_video_id = COALESCE(?, youtube_video_id),
                     youtube_video_url = COALESCE(?, youtube_video_url),
                     lock_owner = NULL,
                     locked_at = NULL,
                     error_code = NULL,
                     error_message = NULL,
                     updated_at = ?
                 WHERE id = ?",
            )
            .bind(&r)
            .bind(&norm_vid)
            .bind(&norm_url)
            .bind(&now)
            .bind(task_id)
            .execute(ctx.db.pool())
            .await?;
            ("queued".to_string(), "requeued".to_string(), r)
        }
        "verify_again" => {
            if norm_vid.is_none() && !remote_check_confirmed {
                return Err(ServiceError::Validation(
                    "Cannot run Verify Again without a known YouTube Video ID or manual confirmation."
                        .to_string(),
                ));
            }
            let current = UploadStage::from_str(&task.upload_stage).unwrap_or(UploadStage::RequiresAttention);
            if current != UploadStage::Verifying {
                let _ = u_service::update_upload_stage(
                    ctx,
                    UpdateUploadStageInput {
                        task_id: task_id.to_string(),
                        stage: "verifying".to_string(),
                        progress_percent: None,
                        progress_indeterminate: Some(true),
                        session_id: task.last_session_id.clone(),
                        youtube_video_id: norm_vid.clone(),
                        youtube_video_url: norm_url.clone(),
                        error_code: None,
                        error_message: None,
                        message: Some("Queued for re-verification from Recovery Center".to_string()),
                        event_name: Some("UPLOAD_VERIFICATION_STARTED".to_string()),
                    },
                )
                .await?;
            }
            let r = note.clone().unwrap_or_else(|| {
                "Moved to verifying stage for remote Studio re-verification.".to_string()
            });
            sqlx::query(
                "UPDATE upload_tasks SET recovery_status = 'requeued', last_recovery_decision = ?, updated_at = ? WHERE id = ?",
            )
            .bind(&r)
            .bind(&now)
            .bind(task_id)
            .execute(ctx.db.pool())
            .await?;
            ("verifying".to_string(), "requeued".to_string(), r)
        }
        "resolve_manual" => {
            if norm_vid.is_some() {
                let r = note.clone().unwrap_or_else(|| {
                    "Manually resolved and verified by operator with YouTube Video ID.".to_string()
                });
                let _ = u_service::record_upload_verification(
                    ctx,
                    RecordVerificationInput {
                        task_id: task_id.to_string(),
                        session_id: task.last_session_id.clone(),
                        overall_status: "verified".to_string(),
                        file_upload_verified: true,
                        video_record_verified: true,
                        metadata_verified: true,
                        thumbnail_verified: true,
                        visibility_verified: true,
                        schedule_verified: true,
                        observed_video_id: norm_vid.clone(),
                        observed_video_url: norm_url.clone(),
                        observed_title: Some(task.title.clone()),
                        observed_visibility: Some(task.visibility.clone()),
                        observed_schedule_text: task.scheduled_publish_utc.clone(),
                        limitations: vec!["Manually resolved in Recovery Center".to_string()],
                        details_json: json!({ "manual_note": r }).to_string(),
                        ..Default::default()
                    },
                )
                .await?;
                sqlx::query(
                    "UPDATE upload_tasks SET recovery_status = 'recovered', last_recovery_decision = ?, updated_at = ? WHERE id = ?",
                )
                .bind(&r)
                .bind(&now)
                .bind(task_id)
                .execute(ctx.db.pool())
                .await?;
                ("completed".to_string(), "recovered".to_string(), r)
            } else {
                if !remote_check_confirmed {
                    return Err(ServiceError::Validation(
                        "Provide a YouTube Video ID or confirm remote check before resolving manually."
                            .to_string(),
                    ));
                }
                let r = note.clone().unwrap_or_else(|| {
                    "Operator confirmed remote Studio clean; re-queued safely.".to_string()
                });
                sqlx::query(
                    "UPDATE upload_tasks
                     SET state = 'pending', upload_stage = 'queued', recovery_status = 'requeued',
                         last_recovery_decision = ?, next_retry_at = NULL,
                         lock_owner = NULL, locked_at = NULL, error_code = NULL, error_message = NULL,
                         updated_at = ?
                     WHERE id = ?",
                )
                .bind(&r)
                .bind(&now)
                .bind(task_id)
                .execute(ctx.db.pool())
                .await?;
                ("queued".to_string(), "requeued".to_string(), r)
            }
        }
        "cancel_recovery" => {
            let r = note
                .clone()
                .unwrap_or_else(|| "Recovery cancelled by user in Recovery Center.".to_string());
            let _ = u_service::update_upload_stage(
                ctx,
                UpdateUploadStageInput {
                    task_id: task_id.to_string(),
                    stage: "cancelled".to_string(),
                    progress_percent: None,
                    progress_indeterminate: Some(false),
                    session_id: task.last_session_id.clone(),
                    youtube_video_id: norm_vid.clone(),
                    youtube_video_url: norm_url.clone(),
                    error_code: Some("RECOVERY_CANCELLED".to_string()),
                    error_message: Some(r.clone()),
                    message: Some(r.clone()),
                    event_name: None,
                },
            )
            .await?;
            sqlx::query(
                "UPDATE upload_tasks SET recovery_status = 'cancelled', last_recovery_decision = ?, updated_at = ? WHERE id = ?",
            )
            .bind(&r)
            .bind(&now)
            .bind(task_id)
            .execute(ctx.db.pool())
            .await?;
            ("cancelled".to_string(), "cancelled".to_string(), r)
        }
        other => {
            return Err(ServiceError::Validation(format!(
                "Unsupported recovery action: '{other}'"
            )))
        }
    };

    let ev = RecoveryEventRecord {
        id: Uuid::new_v4().to_string(),
        task_id: task_id.to_string(),
        session_id: task.last_session_id.clone(),
        action: action.to_string(),
        previous_stage: prev_stage,
        new_stage: new_stage.clone(),
        recommendation: diag.recommendation,
        file_exists: diag.local_file_exists,
        sha256_verified: diag.sha256_verified,
        channel_verified: diag.channel_enabled,
        profile_verified: diag.profile_exists && diag.profile_isolated,
        remote_video_id: norm_vid.clone(),
        decision_reason: reason.clone(),
        details_json: json!({
            "remote_check_confirmed": remote_check_confirmed,
            "recovery_status": new_rec_status
        })
        .to_string(),
        created_at: now,
    };
    p5_repo::insert_recovery_event(ctx.db.pool(), &ev).await?;

    ctx.events.emit(
        "UPLOAD_RECOVERY_COMPLETED",
        json!({
            "task_id": task_id,
            "action": action,
            "new_stage": new_stage,
            "recovery_status": new_rec_status,
            "youtube_video_id": norm_vid
        }),
    );

    let updated = u_repo::get_task_v4_view(ctx.db.pool(), task_id).await?;
    Ok(json!({
        "task": updated,
        "recovery_event": ev
    }))
}
