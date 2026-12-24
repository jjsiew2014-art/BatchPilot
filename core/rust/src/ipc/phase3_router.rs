use crate::scheduler::models::{
    BulkScheduleRequest, CreatePublicationInput, CreateRecurringRuleInput,
    UpdatePublicationInput, UpdateRecurringRuleInput, UpsertChannelScheduleProfileInput,
};
use crate::scheduler::{conflicts, local_service, planner, recurrence, repo, service};
use crate::services::{AppContext, ServiceError};
use chrono::{DateTime, Utc};
use serde::de::DeserializeOwned;
use serde_json::{json, Value};

/// Dispatches all Phase 3 Scheduling & Publishing Planner IPC commands.
pub async fn dispatch_phase3(
    ctx: &AppContext,
    command: &str,
    payload: Value,
) -> Result<Option<Value>, ServiceError> {
    let val = match command {
        // --- Channel Scheduling Profiles ---
        "GET_CHANNEL_SCHEDULE_PROFILE" => {
            let cid = required_str(&payload, "channel_id")?;
            let p = service::get_channel_schedule_profile(ctx, &cid).await?;
            serde_json::to_value(p).unwrap()
        }
        "LIST_CHANNEL_SCHEDULE_PROFILES" => {
            let list = service::list_channel_schedule_profiles(ctx).await?;
            json!({ "profiles": list })
        }
        "UPSERT_CHANNEL_SCHEDULE_PROFILE" => {
            let input: UpsertChannelScheduleProfileInput = parse_payload(payload)?;
            let p = service::upsert_channel_schedule_profile(ctx, input).await?;
            serde_json::to_value(p).unwrap()
        }

        // --- Calendar Events & Scheduled Publications ---
        "GET_CALENDAR_EVENTS" | "GET_PUBLISHING_QUEUE" => {
            let ch = payload.get("channel_id").and_then(|v| v.as_str());
            let st = payload.get("status").and_then(|v| v.as_str());
            let dst = payload.get("description_status").and_then(|v| v.as_str());
            let search = payload.get("search").and_then(|v| v.as_str());
            let start_utc = payload.get("start_utc").and_then(|v| v.as_str());
            let end_utc = payload.get("end_utc").and_then(|v| v.as_str());
            let limit = payload.get("limit").and_then(|v| v.as_i64()).unwrap_or(500);
            let offset = payload.get("offset").and_then(|v| v.as_i64()).unwrap_or(0);
            let (events, total) = service::get_calendar_events(
                ctx, ch, st, dst, search, start_utc, end_utc, limit, offset,
            )
            .await?;
            json!({ "publications": events, "total_count": total })
        }
        "CREATE_SCHEDULED_PUBLICATION" => {
            let input: CreatePublicationInput = parse_payload(payload)?;
            let (view, outcome) = service::create_publication(ctx, input).await?;
            json!({ "publication": view, "validation": outcome })
        }
        "UPDATE_SCHEDULED_PUBLICATION" | "MOVE_SCHEDULED_PUBLICATION" => {
            let input: UpdatePublicationInput = parse_payload(payload)?;
            let (view, outcome) = service::update_or_move_publication(ctx, input).await?;
            json!({ "publication": view, "validation": outcome })
        }
        "DELETE_SCHEDULED_PUBLICATION" => {
            let id = required_str(&payload, "id")?;
            let (deleted, deleted_task_ids) = service::delete_publication(ctx, &id).await?;
            json!({
                "deleted": deleted,
                "id": id,
                "deleted_task_ids": deleted_task_ids,
            })
        }
        "DUPLICATE_SCHEDULED_PUBLICATION" => {
            let id = required_str(&payload, "id")?;
            let new_local = payload
                .get("local_datetime")
                .and_then(|v| v.as_str())
                .map(ToString::to_string);
            let new_ch = payload
                .get("channel_id")
                .and_then(|v| v.as_str())
                .map(ToString::to_string);
            let (view, outcome) =
                service::duplicate_publication(ctx, &id, new_local, new_ch).await?;
            json!({ "publication": view, "validation": outcome })
        }
        "PAUSE_SCHEDULED_PUBLICATION" => {
            let id = required_str(&payload, "id")?;
            let view = service::transition_publication_status(ctx, &id, "paused", None).await?;
            serde_json::to_value(view).unwrap()
        }
        "RESUME_SCHEDULED_PUBLICATION" => {
            let id = required_str(&payload, "id")?;
            let view = service::transition_publication_status(ctx, &id, "scheduled", None).await?;
            let (validated, _) = service::validate_publication(ctx, &view.id).await?;
            serde_json::to_value(validated).unwrap()
        }
        "CANCEL_SCHEDULED_PUBLICATION" => {
            let id = required_str(&payload, "id")?;
            let view = service::transition_publication_status(ctx, &id, "cancelled", None).await?;
            serde_json::to_value(view).unwrap()
        }
        "MARK_PUBLICATION_COMPLETED" => {
            let id = required_str(&payload, "id")?;
            let note = payload
                .get("note")
                .and_then(|v| v.as_str())
                .map(ToString::to_string);
            let view = service::mark_publication_completed(ctx, &id, note).await?;
            serde_json::to_value(view).unwrap()
        }
        "BULK_RESCHEDULE_PUBLICATIONS" => {
            let ids: Vec<String> = parse_payload(payload.get("publication_ids").cloned().unwrap_or(json!([])))?;
            let shift_minutes = payload
                .get("shift_minutes")
                .and_then(|v| v.as_i64())
                .ok_or_else(|| ServiceError::Validation("'shift_minutes' integer is required".to_string()))?;
            let updated = service::bulk_reschedule_publications(ctx, &ids, shift_minutes).await?;
            json!({ "updated": updated })
        }

        // --- Bulk Scheduling Engine ---
        "PREVIEW_BULK_SCHEDULE" => {
            let req: BulkScheduleRequest = parse_payload(payload)?;
            let preview = planner::preview_bulk_schedule(ctx, &req).await?;
            serde_json::to_value(preview).unwrap()
        }
        "CONFIRM_BULK_SCHEDULE" => {
            let req: BulkScheduleRequest = parse_payload(payload)?;
            let res = planner::confirm_bulk_schedule(ctx, &req).await?;
            serde_json::to_value(res).unwrap()
        }
        "LIST_PUBLISHING_PLANS" => {
            let plans = repo::list_plans(ctx.db.pool()).await?;
            json!({ "plans": plans })
        }

        // --- Validation & Conflict Detection / Auto-Resolve ---
        "VALIDATE_SCHEDULED_PUBLICATION" => {
            let id = required_str(&payload, "id")?;
            let (view, outcome) = service::validate_publication(ctx, &id).await?;
            json!({ "publication": view, "validation": outcome })
        }
        "DETECT_SCHEDULE_CONFLICTS" => {
            let pub_id = payload.get("publication_id").and_then(|v| v.as_str());
            let list = repo::list_conflicts(ctx.db.pool(), pub_id).await?;
            let validations = if let Some(pid) = pub_id {
                repo::list_validation_results(ctx.db.pool(), pid).await?
            } else {
                vec![]
            };
            json!({ "conflicts": list, "validations": validations })
        }
        "RESOLVE_SCHEDULE_CONFLICTS" => {
            let ids: Vec<String> = parse_payload(payload.get("publication_ids").cloned().unwrap_or(json!([])))?;
            let start_date = required_str(&payload, "start_date")?;
            let end_date = required_str(&payload, "end_date")?;
            let apply = payload.get("apply").and_then(|v| v.as_bool()).unwrap_or(false);
            let proposals =
                conflicts::resolve_conflicts(ctx, &ids, &start_date, &end_date, apply).await?;
            json!({ "proposals": proposals, "applied": apply })
        }

        // --- Recurring Rules ---
        "LIST_RECURRING_RULES" => {
            let ch = payload.get("channel_id").and_then(|v| v.as_str());
            let rules = recurrence::list_recurring_rules(ctx, ch).await?;
            json!({ "rules": rules })
        }
        "CREATE_RECURRING_RULE" => {
            let input: CreateRecurringRuleInput = parse_payload(payload)?;
            let rule = recurrence::create_recurring_rule(ctx, input).await?;
            serde_json::to_value(rule).unwrap()
        }
        "UPDATE_RECURRING_RULE" => {
            let input: UpdateRecurringRuleInput = parse_payload(payload)?;
            let rule = recurrence::update_recurring_rule(ctx, input).await?;
            serde_json::to_value(rule).unwrap()
        }
        "DELETE_RECURRING_RULE" => {
            let id = required_str(&payload, "id")?;
            let delete_future = payload
                .get("delete_future_generated_tasks")
                .and_then(|v| v.as_bool())
                .unwrap_or(false);
            let deleted = recurrence::delete_recurring_rule(ctx, &id, delete_future).await?;
            json!({ "deleted": deleted, "id": id })
        }
        "GENERATE_FUTURE_RULE_TASKS" => {
            let id = required_str(&payload, "rule_id")?;
            let video_ids: Vec<String> =
                parse_payload(payload.get("video_ids").cloned().unwrap_or(json!([])))?;
            let created = recurrence::generate_future_tasks_for_rule(ctx, &id, &video_ids).await?;
            json!({ "created": created })
        }

        // --- Schedule Templates ---
        "LIST_SCHEDULE_TEMPLATES" => {
            let list = service::list_schedule_templates(ctx).await?;
            json!({ "templates": list })
        }
        "CREATE_SCHEDULE_TEMPLATE" => {
            let name = required_str(&payload, "name")?;
            let desc = payload.get("description").and_then(|v| v.as_str()).unwrap_or("");
            let cfg = required_str(&payload, "config_json")?;
            let tpl = service::create_schedule_template(ctx, &name, desc, &cfg).await?;
            serde_json::to_value(tpl).unwrap()
        }
        "UPDATE_SCHEDULE_TEMPLATE" => {
            let id = required_str(&payload, "id")?;
            let name = payload.get("name").and_then(|v| v.as_str());
            let desc = payload.get("description").and_then(|v| v.as_str());
            let cfg = payload.get("config_json").and_then(|v| v.as_str());
            let tpl = service::update_schedule_template(ctx, &id, name, desc, cfg).await?;
            serde_json::to_value(tpl).unwrap()
        }
        "DUPLICATE_SCHEDULE_TEMPLATE" => {
            let id = required_str(&payload, "id")?;
            let tpl = service::duplicate_schedule_template(ctx, &id).await?;
            serde_json::to_value(tpl).unwrap()
        }
        "DELETE_SCHEDULE_TEMPLATE" => {
            let id = required_str(&payload, "id")?;
            let deleted = service::delete_schedule_template(ctx, &id).await?;
            json!({ "deleted": deleted, "id": id })
        }

        // --- Local Scheduler & Reporting ---
        "RUN_LOCAL_SCHEDULER_TICK" => {
            let now_override = payload
                .get("now_utc")
                .and_then(|v| v.as_str())
                .and_then(|s| DateTime::parse_from_rfc3339(s).ok())
                .map(|d| d.with_timezone(&Utc));
            let rep = local_service::run_due_tick(ctx, now_override).await?;
            serde_json::to_value(rep).unwrap()
        }
        "GET_LOCAL_SCHEDULER_STATUS" => local_service::get_local_scheduler_status(ctx).await?,
        "GET_SCHEDULE_REPORT_SUMMARY" => {
            let rep = service::get_schedule_report_summary(ctx).await?;
            serde_json::to_value(rep).unwrap()
        }
        "LIST_SCHEDULE_EXECUTION_LOGS" => {
            let pub_id = payload.get("publication_id").and_then(|v| v.as_str());
            let limit = payload.get("limit").and_then(|v| v.as_i64()).unwrap_or(100);
            let logs = repo::list_execution_logs(ctx.db.pool(), pub_id, limit).await?;
            json!({ "logs": logs })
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
