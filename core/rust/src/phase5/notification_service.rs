use crate::phase5::models::{
    NotificationHistoryRecord, NotificationPreferencesRecord, UpdateNotificationPreferencesInput,
};
use crate::phase5::repo as p5_repo;
use crate::services::{AppContext, ServiceError};
use chrono::Utc;
use serde_json::json;
use uuid::Uuid;

pub async fn get_preferences(
    ctx: &AppContext,
) -> Result<NotificationPreferencesRecord, ServiceError> {
    if let Some(prefs) = p5_repo::get_notification_preferences(ctx.db.pool()).await? {
        return Ok(prefs);
    }
    let now = Utc::now().to_rfc3339();
    let def = NotificationPreferencesRecord {
        id: "default".to_string(),
        enabled: true,
        desktop_enabled: true,
        sound_enabled: true,
        new_video_imported: true,
        description_matched: true,
        upload_started: true,
        upload_completed: true,
        video_published: true,
        upload_failed: true,
        authentication_required: true,
        manual_attention_required: true,
        recovery_completed: true,
        report_generated: true,
        updated_at: now,
    };
    p5_repo::upsert_notification_preferences(ctx.db.pool(), &def).await?;
    Ok(def)
}

pub async fn update_preferences(
    ctx: &AppContext,
    input: UpdateNotificationPreferencesInput,
) -> Result<NotificationPreferencesRecord, ServiceError> {
    let mut prefs = get_preferences(ctx).await?;
    if let Some(v) = input.enabled {
        prefs.enabled = v;
    }
    if let Some(v) = input.desktop_enabled {
        prefs.desktop_enabled = v;
    }
    if let Some(v) = input.sound_enabled {
        prefs.sound_enabled = v;
    }
    if let Some(v) = input.new_video_imported {
        prefs.new_video_imported = v;
    }
    if let Some(v) = input.description_matched {
        prefs.description_matched = v;
    }
    if let Some(v) = input.upload_started {
        prefs.upload_started = v;
    }
    if let Some(v) = input.upload_completed {
        prefs.upload_completed = v;
    }
    if let Some(v) = input.video_published {
        prefs.video_published = v;
    }
    if let Some(v) = input.upload_failed {
        prefs.upload_failed = v;
    }
    if let Some(v) = input.authentication_required {
        prefs.authentication_required = v;
    }
    if let Some(v) = input.manual_attention_required {
        prefs.manual_attention_required = v;
    }
    if let Some(v) = input.recovery_completed {
        prefs.recovery_completed = v;
    }
    if let Some(v) = input.report_generated {
        prefs.report_generated = v;
    }
    prefs.updated_at = Utc::now().to_rfc3339();
    p5_repo::upsert_notification_preferences(ctx.db.pool(), &prefs).await?;
    Ok(prefs)
}

pub async fn record_notification(
    ctx: &AppContext,
    event_type: &str,
    title: &str,
    message: &str,
    severity: &str,
    delivered: bool,
    channel_id: Option<String>,
    task_id: Option<String>,
) -> Result<NotificationHistoryRecord, ServiceError> {
    let sev = if matches!(severity, "info" | "success" | "warning" | "error") {
        severity
    } else {
        "info"
    };
    let rec = NotificationHistoryRecord {
        id: Uuid::new_v4().to_string(),
        event_type: event_type.to_string(),
        title: title.to_string(),
        message: message.to_string(),
        severity: sev.to_string(),
        delivered,
        channel_id,
        task_id,
        created_at: Utc::now().to_rfc3339(),
    };
    p5_repo::insert_notification_history(ctx.db.pool(), &rec).await?;
    ctx.events.emit(
        "NOTIFICATION_RECORDED",
        json!({
            "id": rec.id,
            "event_type": rec.event_type,
            "title": rec.title,
            "delivered": rec.delivered
        }),
    );
    Ok(rec)
}
