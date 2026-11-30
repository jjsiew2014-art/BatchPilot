pub mod conflicts;
pub mod local_service;
pub mod models;
pub mod planner;
pub mod recurrence;
pub mod repo;
pub mod service;
pub mod state_machine;
pub mod timezone;
pub mod validation;

// --- Phase 1 Legacy Scheduler Functions (Preserved 100% Backward Compatible) ---

use crate::models::{
    CreateScheduleInput, CreateSchedulerRuleInput, ScheduleRecord, SchedulerRuleRecord,
    UpdateScheduleInput,
};
use crate::repositories::{channel_repo, schedule_repo};
use crate::services::{AppContext, ServiceError};
use chrono::{DateTime, Utc};
use serde_json::json;
use uuid::Uuid;

fn validate_iso8601(ts: &str) -> Result<String, ServiceError> {
    let parsed = DateTime::parse_from_rfc3339(ts.trim()).map_err(|_| {
        ServiceError::Validation(format!(
            "Invalid ISO 8601 UTC timestamp for scheduled_at: '{ts}'"
        ))
    })?;
    Ok(parsed.with_timezone(&Utc).to_rfc3339())
}

pub async fn list_schedules(ctx: &AppContext) -> Result<Vec<ScheduleRecord>, ServiceError> {
    Ok(schedule_repo::list_schedules(ctx.db.pool()).await?)
}

pub async fn create_schedule(
    ctx: &AppContext,
    input: CreateScheduleInput,
) -> Result<ScheduleRecord, ServiceError> {
    let name = input.name.trim();
    if name.is_empty() {
        return Err(ServiceError::Validation(
            "Schedule name cannot be empty".to_string(),
        ));
    }

    let channel = channel_repo::get_by_id(ctx.db.pool(), &input.channel_id)
        .await?
        .ok_or_else(|| {
            ServiceError::NotFound(format!("Channel not found: {}", input.channel_id))
        })?;

    let normalized_ts = validate_iso8601(&input.scheduled_at)?;
    if !matches!(
        input.status.as_str(),
        "draft" | "active" | "paused" | "completed" | "cancelled"
    ) {
        return Err(ServiceError::Validation(format!(
            "Invalid schedule status: {}",
            input.status
        )));
    }

    let now = Utc::now().to_rfc3339();
    let rec = ScheduleRecord {
        id: Uuid::new_v4().to_string(),
        name: name.to_string(),
        channel_id: channel.id,
        channel_name: Some(channel.name),
        task_id: input.task_id,
        scheduled_at: normalized_ts,
        timezone: input.timezone,
        status: input.status,
        notes: input.notes,
        created_at: now.clone(),
        updated_at: now,
    };

    schedule_repo::insert_schedule(ctx.db.pool(), &rec).await?;
    ctx.events.emit(
        "SCHEDULE_CREATED",
        json!({
            "schedule_id": rec.id,
            "channel_id": rec.channel_id,
            "scheduled_at": rec.scheduled_at
        }),
    );

    Ok(rec)
}

pub async fn update_schedule(
    ctx: &AppContext,
    input: UpdateScheduleInput,
) -> Result<ScheduleRecord, ServiceError> {
    let mut existing = schedule_repo::get_schedule(ctx.db.pool(), &input.id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Schedule not found: {}", input.id)))?;

    if let Some(name) = input.name {
        let clean = name.trim().to_string();
        if clean.is_empty() {
            return Err(ServiceError::Validation(
                "Schedule name cannot be empty".to_string(),
            ));
        }
        existing.name = clean;
    }
    if let Some(ts) = input.scheduled_at {
        existing.scheduled_at = validate_iso8601(&ts)?;
    }
    if let Some(tz) = input.timezone {
        existing.timezone = tz;
    }
    if let Some(st) = input.status {
        if !matches!(
            st.as_str(),
            "draft" | "active" | "paused" | "completed" | "cancelled"
        ) {
            return Err(ServiceError::Validation(format!(
                "Invalid schedule status: {st}"
            )));
        }
        existing.status = st;
    }
    if let Some(notes) = input.notes {
        existing.notes = notes;
    }
    existing.updated_at = Utc::now().to_rfc3339();
    schedule_repo::update_schedule(ctx.db.pool(), &existing).await?;
    Ok(existing)
}

pub async fn delete_schedule(ctx: &AppContext, id: &str) -> Result<bool, ServiceError> {
    let affected = schedule_repo::delete_schedule(ctx.db.pool(), id).await?;
    Ok(affected > 0)
}

pub async fn list_rules(
    ctx: &AppContext,
    channel_id: Option<&str>,
) -> Result<Vec<SchedulerRuleRecord>, ServiceError> {
    Ok(schedule_repo::list_rules(ctx.db.pool(), channel_id).await?)
}

pub async fn create_rule(
    ctx: &AppContext,
    input: CreateSchedulerRuleInput,
) -> Result<SchedulerRuleRecord, ServiceError> {
    if input.rule_name.trim().is_empty() {
        return Err(ServiceError::Validation(
            "Scheduler rule name cannot be empty".to_string(),
        ));
    }
    if input.max_per_day <= 0 {
        return Err(ServiceError::Validation(
            "max_per_day must be greater than zero".to_string(),
        ));
    }
    let _ch = channel_repo::get_by_id(ctx.db.pool(), &input.channel_id)
        .await?
        .ok_or_else(|| {
            ServiceError::NotFound(format!("Channel not found: {}", input.channel_id))
        })?;

    let now = Utc::now().to_rfc3339();
    let rule = SchedulerRuleRecord {
        id: Uuid::new_v4().to_string(),
        channel_id: input.channel_id,
        rule_name: input.rule_name.trim().to_string(),
        max_per_day: input.max_per_day,
        min_interval_minutes: input.min_interval_minutes.max(0),
        window_start_utc: input.window_start_utc,
        window_end_utc: input.window_end_utc,
        is_enabled: input.is_enabled,
        created_at: now.clone(),
        updated_at: now,
    };
    schedule_repo::insert_rule(ctx.db.pool(), &rule).await?;
    Ok(rule)
}

pub async fn delete_rule(ctx: &AppContext, id: &str) -> Result<bool, ServiceError> {
    let affected = schedule_repo::delete_rule(ctx.db.pool(), id).await?;
    Ok(affected > 0)
}
