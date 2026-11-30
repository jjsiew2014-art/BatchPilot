use crate::scheduler::models::{ScheduleExecutionLogRecord, ScheduledPublicationView};
use crate::scheduler::repo;
use crate::scheduler::state_machine::{validate_schedule_transition, ScheduleStatus};
use crate::scheduler::validation::{evaluate_candidate, CandidateScheduleCheck};
use crate::services::{AppContext, ServiceError};
use chrono::{DateTime, Utc};
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::str::FromStr;
use std::time::Duration;
use uuid::Uuid;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct LocalSchedulerTickReport {
    pub checked_at_utc: String,
    pub due_found: usize,
    pub moved_to_execution_pending: Vec<String>,
    pub moved_to_requires_attention: Vec<String>,
    pub phase3_notice: String,
}

/// Runs one authoritative Local Scheduler evaluation pass:
/// 1. Loads due `scheduled` / `ready` publications (`scheduled_at_utc <= now_utc` & unlocked)
/// 2. Acquires an atomic DB task lock (`lock_owner`) to prevent duplicate execution
/// 3. Re-runs full Pre-Publishing Validation (video file, channel enabled, description approval, etc.)
/// 4. Transitions valid due tasks to `execution_pending` (Phase 4 upload handoff queue — NEVER `completed`!)
///    or invalid due tasks to `requires_attention`
/// 5. Releases the lock, persists execution audit logs, and emits structured IPC events.
pub async fn run_due_tick(
    ctx: &AppContext,
    now_override: Option<DateTime<Utc>>,
) -> Result<LocalSchedulerTickReport, ServiceError> {
    let now = now_override.unwrap_or_else(Utc::now);
    let now_str = now.to_rfc3339();
    let owner = format!("local-scheduler-{}", &Uuid::new_v4().to_string()[..8]);

    let candidates = repo::list_due_candidates(ctx.db.pool(), &now_str, 50).await?;
    let mut moved_pending = Vec::new();
    let mut moved_attention = Vec::new();

    for cand in &candidates {
        let locked = repo::try_acquire_lock(ctx.db.pool(), &cand.id, &owner, &now_str).await?;
        if !locked {
            continue;
        }

        let res = process_locked_due_task(ctx, cand, &now_str).await;
        // Always release the transient tick lock cleanly
        let _ = repo::release_lock(ctx.db.pool(), &cand.id, &owner, &Utc::now().to_rfc3339()).await;

        match res {
            Ok(ScheduleStatus::ExecutionPending) => moved_pending.push(cand.id.clone()),
            Ok(ScheduleStatus::RequiresAttention) => moved_attention.push(cand.id.clone()),
            Ok(_) => {}
            Err(err) => {
                tracing::error!(publication_id = %cand.id, error = %err, "Error processing due scheduled publication");
            }
        }
    }

    Ok(LocalSchedulerTickReport {
        checked_at_utc: now_str,
        due_found: candidates.len(),
        moved_to_execution_pending: moved_pending,
        moved_to_requires_attention: moved_attention,
        phase3_notice: "Phase 3 Local Scheduler prepares due tasks as EXECUTION_PENDING for Phase 4 upload automation; no YouTube uploads are performed in Phase 3.".to_string(),
    })
}

async fn process_locked_due_task(
    ctx: &AppContext,
    rec: &crate::scheduler::models::ScheduledPublicationRecord,
    now_str: &str,
) -> Result<ScheduleStatus, ServiceError> {
    let sched_utc = DateTime::parse_from_rfc3339(&rec.scheduled_at_utc)
        .map(|d| d.with_timezone(&Utc))
        .unwrap_or_else(|_| Utc::now());

    // Re-validate video, channel, description approval, and schedule rules (skipping past-time check since task IS due!)
    let outcome = evaluate_candidate(
        ctx,
        &CandidateScheduleCheck {
            publication_id: &rec.id,
            video_id: &rec.video_id,
            channel_id: &rec.channel_id,
            scheduled_at_utc: sched_utc,
            timezone: &rec.timezone,
            dst_resolution_note: rec.dst_resolution_note.as_deref(),
            exclude_publication_id: Some(&rec.id),
            allow_duplicate: !rec.allow_duplicate_nonce.is_empty(),
            extra_channel_times_utc: &[],
            skip_past_check: true,
        },
    )
    .await?;

    let from = ScheduleStatus::from_str(&rec.status).unwrap_or(ScheduleStatus::Scheduled);
    let target = if outcome.overall_status == "blocked" {
        ScheduleStatus::RequiresAttention
    } else {
        ScheduleStatus::ExecutionPending
    };
    validate_schedule_transition(from, target).map_err(ServiceError::Conflict)?;

    let mut updated = rec.clone();
    updated.status = target.as_str().to_string();
    updated.validation_status = outcome.overall_status.clone();
    updated.last_validated_at = Some(now_str.to_string());
    updated.due_detected_at = Some(now_str.to_string());
    updated.updated_at = now_str.to_string();

    let message = match target {
        ScheduleStatus::ExecutionPending => {
            "Task is due and passed pre-publishing validation. Marked EXECUTION_PENDING for YouTube upload dispatch."
        }
        _ => "Task became due but failed pre-publishing validation. Marked REQUIRES_ATTENTION.",
    };

    let mut tx = ctx.db.pool().begin().await?;
    repo::update_publication_tx(&mut tx, &updated).await?;
    repo::replace_validations_tx(&mut tx, &updated.id, &outcome.checks).await?;
    repo::replace_conflicts_tx(&mut tx, &updated.id, &outcome.conflicts).await?;
    repo::insert_log_tx(
        &mut tx,
        &ScheduleExecutionLogRecord {
            id: Uuid::new_v4().to_string(),
            publication_id: updated.id.clone(),
            event_type: if target == ScheduleStatus::ExecutionPending {
                "DUE_EXECUTION_PENDING".to_string()
            } else {
                "DUE_REQUIRES_ATTENTION".to_string()
            },
            from_status: Some(from.as_str().to_string()),
            to_status: Some(target.as_str().to_string()),
            message: message.to_string(),
            details_json: json!({
                "validation_status": outcome.overall_status,
                "conflict_count": outcome.conflicts.len()
            })
            .to_string(),
            created_at: now_str.to_string(),
        },
    )
    .await?;
    tx.commit().await?;

    if target == ScheduleStatus::ExecutionPending {
        ctx.events.emit(
            "SCHEDULE_TASK_DUE",
            json!({
                "publication_id": updated.id,
                "video_id": updated.video_id,
                "channel_id": updated.channel_id,
                "status": "execution_pending",
                "message": message
            }),
        );
    } else {
        ctx.events.emit(
            "SCHEDULE_REQUIRES_ATTENTION",
            json!({
                "publication_id": updated.id,
                "video_id": updated.video_id,
                "channel_id": updated.channel_id,
                "status": "requires_attention",
                "message": message
            }),
        );
    }

    Ok(target)
}

/// Spawns the lightweight background Local Scheduler ticker in Rust Core.
/// Note: Local execution operates only while YT Batch Studio is running and the computer is awake.
pub fn spawn_background_scheduler(ctx: AppContext, poll_interval_secs: u64) {
    tokio::spawn(async move {
        // Notify UI that startup recovery completed cleanly
        ctx.events.emit(
            "SCHEDULER_RECOVERY_COMPLETED",
            json!({
                "checked_at_utc": Utc::now().to_rfc3339(),
                "poll_interval_secs": poll_interval_secs
            }),
        );

        let mut interval = tokio::time::interval(Duration::from_secs(poll_interval_secs.max(5)));
        loop {
            interval.tick().await;
            if let Err(err) = run_due_tick(&ctx, None).await {
                tracing::warn!(error = %err, "Background local scheduler tick failed");
            }
        }
    });
}

pub async fn get_local_scheduler_status(ctx: &AppContext) -> Result<serde_json::Value, ServiceError> {
    let (due_pending, _) = repo::list_publication_views(
        ctx.db.pool(),
        None,
        Some("execution_pending"),
        None,
        None,
        None,
        None,
        50,
        0,
    )
    .await?;
    let (attention, _) = repo::list_publication_views(
        ctx.db.pool(),
        None,
        Some("requires_attention"),
        None,
        None,
        None,
        None,
        50,
        0,
    )
    .await?;
    let due_views: Vec<ScheduledPublicationView> = due_pending;
    Ok(json!({
        "running": true,
        "phase": 6,
        "real_youtube_uploads_enabled": true,
        "execution_pending_count": due_views.len(),
        "requires_attention_count": attention.len(),
        "local_limitations": [
            "Local scheduling, folder monitoring, and background uploads run only while YT Batch Studio is running and the computer is powered on and awake.",
            "The local SQLite database must be accessible.",
            "Closed applications do not monitor folders or run background uploads unless an explicit OS background service is configured."
        ]
    }))
}
