use crate::models::ReportRecord;
use crate::phase5::models::{
    ChannelManagementOverviewRow, CreateReportJobInput, ReportJobRecord, UpdateReportJobInput,
};
use crate::phase5::repo as p5_repo;
use crate::repositories::channel_repo;
use crate::services::{AppContext, ServiceError};
use crate::upload::{repo as u_repo, service as u_service};
use chrono::{DateTime, Duration, Utc};
use serde_json::{json, Value};
use sqlx::Row;
use uuid::Uuid;

fn validate_report_type(rt: &str) -> Result<(), ServiceError> {
    if !matches!(
        rt,
        "daily_upload"
            | "weekly_upload"
            | "monthly_upload"
            | "channel_activity"
            | "failed_uploads"
            | "recovery"
    ) {
        return Err(ServiceError::Validation(format!(
            "Unsupported report_type: '{rt}'"
        )));
    }
    Ok(())
}

fn validate_cadence(cadence: &str) -> Result<(), ServiceError> {
    if !matches!(cadence, "manual" | "daily" | "weekly" | "monthly") {
        return Err(ServiceError::Validation(format!(
            "Unsupported schedule_cadence: '{cadence}'"
        )));
    }
    Ok(())
}

pub fn compute_next_run_utc(cadence: &str, from: DateTime<Utc>) -> Option<String> {
    match cadence {
        "daily" => Some((from + Duration::days(1)).to_rfc3339()),
        "weekly" => Some((from + Duration::days(7)).to_rfc3339()),
        "monthly" => Some((from + Duration::days(30)).to_rfc3339()),
        _ => None,
    }
}

pub async fn generate_report_data(
    ctx: &AppContext,
    report_type: &str,
    channel_id: Option<&str>,
    start_date_utc: Option<&str>,
    end_date_utc: Option<&str>,
    status_filter: Option<&str>,
    include_simulated: bool,
) -> Result<Value, ServiceError> {
    validate_report_type(report_type)?;
    let pool = ctx.db.pool();
    let stage_arg = match report_type {
        "failed_uploads" => Some("failed"),
        _ => status_filter.filter(|s| !s.is_empty() && *s != "all"),
    };
    let (tasks, total) = u_repo::list_tasks_v4(
        pool,
        channel_id,
        stage_arg,
        None,
        None,
        start_date_utc,
        end_date_utc,
        None,
        include_simulated,
        1000,
        0,
    )
    .await?;

    let mut filtered_tasks = tasks;
    if report_type == "failed_uploads" && stage_arg == Some("failed") {
        // Also include requires_attention tasks alongside failed
        let (attn_tasks, _) = u_repo::list_tasks_v4(
            pool,
            channel_id,
            Some("requires_attention"),
            None,
            None,
            start_date_utc,
            end_date_utc,
            None,
            include_simulated,
            1000,
            0,
        )
        .await?;
        filtered_tasks.extend(attn_tasks);
    } else if report_type == "recovery" {
        filtered_tasks.retain(|t| {
            t.recovery_status != "none"
                || t.retry_count > 0
                || matches!(
                    t.upload_stage.as_str(),
                    "requires_attention" | "failed" | "cancelled"
                )
        });
    }

    let total_rows = filtered_tasks.len() as i64;
    let verified_completed = filtered_tasks
        .iter()
        .filter(|t| t.upload_stage == "completed" && (t.verification_status == "verified" || t.is_simulated))
        .count() as i64;
    let published_count = filtered_tasks
        .iter()
        .filter(|t| {
            t.upload_stage == "completed"
                && t.verification_status == "verified"
                && t.visibility != "scheduled"
        })
        .count() as i64;
    let scheduled_count = filtered_tasks
        .iter()
        .filter(|t| {
            t.upload_stage == "completed"
                && t.verification_status == "verified"
                && t.visibility == "scheduled"
        })
        .count() as i64;
    let failed_count = filtered_tasks
        .iter()
        .filter(|t| t.upload_stage == "failed")
        .count() as i64;
    let attention_count = filtered_tasks
        .iter()
        .filter(|t| t.upload_stage == "requires_attention")
        .count() as i64;
    let recovered_count = filtered_tasks
        .iter()
        .filter(|t| t.recovery_status == "recovered" || (t.retry_count > 0 && t.upload_stage == "completed"))
        .count() as i64;

    // Period buckets derived strictly from real DB timestamps
    let bucket_rows: Vec<(String, i64, i64, i64)> = match report_type {
        "weekly_upload" => sqlx::query(
            "SELECT strftime('%Y-W%W', created_at) AS bucket,
                    COUNT(*) AS total,
                    COALESCE(SUM(CASE WHEN upload_stage = 'completed' THEN 1 ELSE 0 END), 0) AS completed,
                    COALESCE(SUM(CASE WHEN upload_stage IN ('failed','requires_attention') THEN 1 ELSE 0 END), 0) AS issues
             FROM upload_tasks
             WHERE (?1 IS NULL OR channel_id = ?1)
               AND (?2 IS NULL OR created_at >= ?2)
               AND (?3 IS NULL OR created_at <= ?3)
             GROUP BY bucket
             ORDER BY bucket DESC
             LIMIT 104",
        )
        .bind(channel_id.filter(|s| !s.is_empty() && *s != "all"))
        .bind(start_date_utc.filter(|s| !s.is_empty()))
        .bind(end_date_utc.filter(|s| !s.is_empty()))
        .fetch_all(pool)
        .await?
        .into_iter()
        .map(|r| (r.get(0), r.get(1), r.get(2), r.get(3)))
        .collect(),
        "monthly_upload" => sqlx::query(
            "SELECT substr(created_at, 1, 7) AS bucket,
                    COUNT(*) AS total,
                    COALESCE(SUM(CASE WHEN upload_stage = 'completed' THEN 1 ELSE 0 END), 0) AS completed,
                    COALESCE(SUM(CASE WHEN upload_stage IN ('failed','requires_attention') THEN 1 ELSE 0 END), 0) AS issues
             FROM upload_tasks
             WHERE (?1 IS NULL OR channel_id = ?1)
               AND (?2 IS NULL OR created_at >= ?2)
               AND (?3 IS NULL OR created_at <= ?3)
             GROUP BY bucket
             ORDER BY bucket DESC
             LIMIT 60",
        )
        .bind(channel_id.filter(|s| !s.is_empty() && *s != "all"))
        .bind(start_date_utc.filter(|s| !s.is_empty()))
        .bind(end_date_utc.filter(|s| !s.is_empty()))
        .fetch_all(pool)
        .await?
        .into_iter()
        .map(|r| (r.get(0), r.get(1), r.get(2), r.get(3)))
        .collect(),
        _ => sqlx::query(
            "SELECT substr(created_at, 1, 10) AS bucket,
                    COUNT(*) AS total,
                    COALESCE(SUM(CASE WHEN upload_stage = 'completed' THEN 1 ELSE 0 END), 0) AS completed,
                    COALESCE(SUM(CASE WHEN upload_stage IN ('failed','requires_attention') THEN 1 ELSE 0 END), 0) AS issues
             FROM upload_tasks
             WHERE (?1 IS NULL OR channel_id = ?1)
               AND (?2 IS NULL OR created_at >= ?2)
               AND (?3 IS NULL OR created_at <= ?3)
             GROUP BY bucket
             ORDER BY bucket DESC
             LIMIT 90",
        )
        .bind(channel_id.filter(|s| !s.is_empty() && *s != "all"))
        .bind(start_date_utc.filter(|s| !s.is_empty()))
        .bind(end_date_utc.filter(|s| !s.is_empty()))
        .fetch_all(pool)
        .await?
        .into_iter()
        .map(|r| (r.get(0), r.get(1), r.get(2), r.get(3)))
        .collect(),
    };

    let recovery_events = if report_type == "recovery" {
        p5_repo::list_recovery_events(pool, None, 200).await?
    } else {
        Vec::new()
    };

    let channel_overview = get_channel_management_overview(ctx).await?;

    Ok(json!({
        "generated_at": Utc::now().to_rfc3339(),
        "report_type": report_type,
        "filters": {
            "channel_id": channel_id,
            "start_date_utc": start_date_utc,
            "end_date_utc": end_date_utc,
            "status": status_filter,
            "include_simulated": include_simulated
        },
        "data_source_notice": "Generated strictly from persisted local SQLite operational records. YouTube channel analytics (views, watch time, subscribers, engagement) are excluded unless an authorized data source provides them.",
        "summary": {
            "matching_records": total_rows,
            "total_unfiltered": total,
            "verified_completed": verified_completed,
            "published_count": published_count,
            "scheduled_count": scheduled_count,
            "failed_count": failed_count,
            "requires_attention_count": attention_count,
            "recovered_count": recovered_count
        },
        "periods": bucket_rows.into_iter().map(|(b, tot, comp, iss)| json!({
            "bucket": b, "total": tot, "completed": comp, "issues": iss
        })).collect::<Vec<_>>(),
        "channels": channel_overview,
        "records": filtered_tasks,
        "recovery_events": recovery_events
    }))
}

pub async fn create_report_job(
    ctx: &AppContext,
    input: CreateReportJobInput,
) -> Result<ReportJobRecord, ServiceError> {
    let name = input.name.trim();
    if name.is_empty() {
        return Err(ServiceError::Validation(
            "Report job name cannot be empty".to_string(),
        ));
    }
    validate_report_type(&input.report_type)?;
    if !matches!(input.format.as_str(), "csv" | "json" | "html") {
        return Err(ServiceError::Validation(format!(
            "Unsupported report format: '{}'",
            input.format
        )));
    }
    validate_cadence(&input.schedule_cadence)?;

    let now = Utc::now();
    let now_str = now.to_rfc3339();
    let next_run = if input.is_enabled {
        compute_next_run_utc(&input.schedule_cadence, now)
    } else {
        None
    };

    let rec = ReportJobRecord {
        id: Uuid::new_v4().to_string(),
        name: name.to_string(),
        report_type: input.report_type,
        format: input.format,
        schedule_cadence: input.schedule_cadence,
        channel_id: input.channel_id.filter(|s| !s.trim().is_empty() && s != "all"),
        output_dir: input.output_dir.trim().to_string(),
        filters_json: input.filters_json,
        is_enabled: input.is_enabled,
        last_run_at: None,
        next_run_at: next_run,
        created_at: now_str.clone(),
        updated_at: now_str,
    };
    p5_repo::insert_report_job(ctx.db.pool(), &rec).await?;
    Ok(rec)
}

pub async fn update_report_job(
    ctx: &AppContext,
    input: UpdateReportJobInput,
) -> Result<ReportJobRecord, ServiceError> {
    let mut rec = p5_repo::get_report_job(ctx.db.pool(), &input.id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Report job not found: {}", input.id)))?;
    if let Some(n) = input.name {
        let t = n.trim();
        if t.is_empty() {
            return Err(ServiceError::Validation("Name cannot be empty".to_string()));
        }
        rec.name = t.to_string();
    }
    if let Some(rt) = input.report_type {
        validate_report_type(&rt)?;
        rec.report_type = rt;
    }
    if let Some(fmt) = input.format {
        if !matches!(fmt.as_str(), "csv" | "json" | "html") {
            return Err(ServiceError::Validation(format!("Unsupported format: {fmt}")));
        }
        rec.format = fmt;
    }
    if let Some(cad) = input.schedule_cadence {
        validate_cadence(&cad)?;
        rec.schedule_cadence = cad;
    }
    if input.channel_id.is_some() {
        rec.channel_id = input.channel_id.filter(|s| !s.trim().is_empty() && s != "all");
    }
    if let Some(out) = input.output_dir {
        rec.output_dir = out.trim().to_string();
    }
    if let Some(fj) = input.filters_json {
        rec.filters_json = fj;
    }
    if let Some(en) = input.is_enabled {
        rec.is_enabled = en;
    }
    let now = Utc::now();
    rec.next_run_at = if rec.is_enabled {
        compute_next_run_utc(&rec.schedule_cadence, now)
    } else {
        None
    };
    rec.updated_at = now.to_rfc3339();
    p5_repo::update_report_job(ctx.db.pool(), &rec).await?;
    Ok(rec)
}

pub async fn list_due_report_jobs(
    ctx: &AppContext,
    now_override: Option<DateTime<Utc>>,
) -> Result<Vec<ReportJobRecord>, ServiceError> {
    let now = now_override.unwrap_or_else(Utc::now).to_rfc3339();
    let jobs = p5_repo::list_report_jobs(ctx.db.pool()).await?;
    Ok(jobs
        .into_iter()
        .filter(|j| {
            j.is_enabled
                && j.schedule_cadence != "manual"
                && j.next_run_at.as_deref().map(|nr| nr <= now.as_str()).unwrap_or(true)
        })
        .collect())
}

pub async fn mark_report_job_executed(
    ctx: &AppContext,
    job_id: &str,
) -> Result<ReportJobRecord, ServiceError> {
    let mut rec = p5_repo::get_report_job(ctx.db.pool(), job_id)
        .await?
        .ok_or_else(|| ServiceError::NotFound(format!("Report job not found: {job_id}")))?;
    let now = Utc::now();
    rec.last_run_at = Some(now.to_rfc3339());
    rec.next_run_at = if rec.is_enabled {
        compute_next_run_utc(&rec.schedule_cadence, now)
    } else {
        None
    };
    rec.updated_at = now.to_rfc3339();
    p5_repo::update_report_job(ctx.db.pool(), &rec).await?;
    Ok(rec)
}

pub async fn record_report_extended(
    ctx: &AppContext,
    report_type: &str,
    format: &str,
    file_path: &str,
    summary_json: &str,
    channel_id: Option<&str>,
    filters_json: Option<&str>,
    job_id: Option<&str>,
    row_count: i64,
) -> Result<ReportRecord, ServiceError> {
    if !matches!(format, "csv" | "json" | "html" | "pdf") {
        return Err(ServiceError::Validation(format!(
            "Unsupported report format: {format}"
        )));
    }
    let rec = ReportRecord {
        id: Uuid::new_v4().to_string(),
        report_type: report_type.to_string(),
        format: format.to_string(),
        file_path: file_path.to_string(),
        summary_json: summary_json.to_string(),
        created_at: Utc::now().to_rfc3339(),
    };
    sqlx::query(
        "INSERT INTO reports (id, report_type, format, file_path, summary_json, channel_id, filters_json, job_id, row_count, created_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
    )
    .bind(&rec.id)
    .bind(&rec.report_type)
    .bind(&rec.format)
    .bind(&rec.file_path)
    .bind(&rec.summary_json)
    .bind(channel_id)
    .bind(filters_json.unwrap_or("{}"))
    .bind(job_id)
    .bind(row_count)
    .bind(&rec.created_at)
    .execute(ctx.db.pool())
    .await?;

    ctx.events.emit(
        "REPORT_GENERATED",
        json!({
            "report_id": rec.id,
            "report_type": rec.report_type,
            "format": rec.format,
            "file_path": rec.file_path,
            "channel_id": channel_id,
            "row_count": row_count
        }),
    );

    Ok(rec)
}

/// Returns comprehensive per-channel status & settings across unlimited channels.
pub async fn get_channel_management_overview(
    ctx: &AppContext,
) -> Result<Vec<ChannelManagementOverviewRow>, ServiceError> {
    let pool = ctx.db.pool();
    let channels = channel_repo::list_all(pool).await?;
    let profiles = u_repo::list_browser_profiles_v4(pool).await?;
    let watch_folders = p5_repo::list_watch_folders(pool).await?;

    let mut out = Vec::with_capacity(channels.len());
    for ch in channels {
        let pv4 = profiles.iter().find(|p| p.channel_id == ch.id);
        let settings = u_service::get_channel_upload_settings(ctx, &ch.id).await?;

        let sched_count: (i64,) = sqlx::query_as(
            "SELECT COUNT(*) FROM scheduled_publications WHERE channel_id = ? AND status IN ('draft','scheduled','ready','execution_pending')",
        )
        .bind(&ch.id)
        .fetch_one(pool)
        .await?;

        let task_counts = sqlx::query(
            "SELECT
                COALESCE(SUM(CASE WHEN upload_stage IN ('queued','preparing','browser_starting','authenticating','uploading','processing','details_saving','thumbnail_saving','visibility_configuring','awaiting_confirmation','verifying') THEN 1 ELSE 0 END), 0) AS pending_cnt,
                COALESCE(SUM(CASE WHEN upload_stage = 'completed' THEN 1 ELSE 0 END), 0) AS completed_cnt,
                COALESCE(SUM(CASE WHEN upload_stage = 'failed' THEN 1 ELSE 0 END), 0) AS failed_cnt,
                COALESCE(SUM(CASE WHEN upload_stage = 'requires_attention' THEN 1 ELSE 0 END), 0) AS attn_cnt,
                MAX(CASE WHEN upload_stage = 'completed' THEN completed_at ELSE NULL END) AS last_ok
             FROM upload_tasks
             WHERE channel_id = ?",
        )
        .bind(&ch.id)
        .fetch_one(pool)
        .await?;

        let tpl_name: Option<(String,)> = if let Some(ref tid) = ch.default_template_id {
            sqlx::query_as("SELECT name FROM description_templates WHERE id = ?")
                .bind(tid)
                .fetch_optional(pool)
                .await?
        } else {
            None
        };

        let ch_watches: Vec<String> = watch_folders
            .iter()
            .filter(|w| w.channel_id == ch.id)
            .map(|w| w.folder_path.clone())
            .collect();

        out.push(ChannelManagementOverviewRow {
            channel_id: ch.id.clone(),
            channel_name: ch.name.clone(),
            url: ch.url.clone(),
            is_enabled: ch.is_enabled,
            default_template_id: ch.default_template_id.clone(),
            default_template_name: tpl_name.map(|t| t.0),
            profile_dir: ch.profile_dir.clone(),
            profile_status: ch
                .profile_status
                .unwrap_or_else(|| "not_configured".to_string()),
            auth_status: pv4
                .map(|p| p.auth_status.clone())
                .unwrap_or_else(|| "not_configured".to_string()),
            verified_channel_id: pv4.and_then(|p| p.verified_channel_id.clone()),
            verified_channel_handle: pv4.and_then(|p| p.verified_channel_handle.clone()),
            avatar_cache_path: pv4.and_then(|p| p.avatar_cache_path.clone()),
            subscriber_count: pv4.and_then(|p| p.subscriber_count),
            video_count: pv4.and_then(|p| p.video_count),
            total_views: pv4.and_then(|p| p.total_views),
            channel_description: pv4.and_then(|p| p.channel_description.clone()),
            metadata_synced_at: pv4.and_then(|p| p.metadata_synced_at.clone()),
            scheduled_tasks: sched_count.0,
            pending_uploads: task_counts.get(0),
            completed_uploads: task_counts.get(1),
            failed_uploads: task_counts.get(2),
            requires_attention: task_counts.get(3),
            last_successful_upload_at: task_counts.get(4),
            default_visibility: settings.default_visibility,
            default_playlist: settings.default_playlist,
            default_audience: settings.default_audience,
            thumbnail_policy: settings.thumbnail_policy,
            upload_concurrency: settings.upload_concurrency,
            confirmation_mode: settings.confirmation_mode,
            watch_folder_count: ch_watches.len() as i64,
            watch_folder_paths: ch_watches,
        });
    }
    Ok(out)
}
