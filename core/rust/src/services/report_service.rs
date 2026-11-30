use crate::models::{ReportRecord, ReportSummary};
use crate::repositories::{caption_repo, channel_repo, report_repo, task_repo, video_repo};
use crate::services::{AppContext, ServiceError};
use chrono::Utc;
use uuid::Uuid;

pub async fn get_report_summary(ctx: &AppContext) -> Result<ReportSummary, ServiceError> {
    let pool = ctx.db.pool();
    let total_videos = video_repo::count_all(pool).await?;
    let total_channels = channel_repo::count_all(pool).await?;
    let counts = task_repo::counts_by_state(pool).await?;
    let simulated_tasks = task_repo::count_simulated(pool).await?;
    let by_channel = task_repo::stats_by_channel(pool).await?;

    let mut total_tasks = 0i64;
    let mut completed_tasks = 0i64;
    let mut failed_tasks = 0i64;
    let mut pending_tasks = 0i64;
    let mut scheduled_tasks = 0i64;
    let mut cancelled_tasks = 0i64;

    for row in &counts {
        total_tasks += row.count;
        match row.state.as_str() {
            "completed" => completed_tasks += row.count,
            "failed" => failed_tasks += row.count,
            "scheduled" => scheduled_tasks += row.count,
            "cancelled" => cancelled_tasks += row.count,
            "pending" | "ready" | "imported" | "validating" | "paused" => {
                pending_tasks += row.count;
            }
            _ => {}
        }
    }

    let captions_matched = caption_repo::count_by_status(pool, "matched").await?
        + caption_repo::count_by_status(pool, "manually_assigned").await?;
    let captions_missing = caption_repo::count_by_status(pool, "missing_caption").await?;
    let captions_orphan = caption_repo::count_by_status(pool, "orphan_caption").await?;

    Ok(ReportSummary {
        generated_at: Utc::now().to_rfc3339(),
        total_videos,
        total_channels,
        total_tasks,
        simulated_tasks,
        completed_tasks,
        failed_tasks,
        pending_tasks,
        scheduled_tasks,
        cancelled_tasks,
        captions_matched,
        captions_missing,
        captions_orphan,
        by_channel,
    })
}

pub async fn record_report(
    ctx: &AppContext,
    report_type: &str,
    format: &str,
    file_path: &str,
    summary_json: &str,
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
    report_repo::insert(ctx.db.pool(), &rec).await?;
    Ok(rec)
}

pub async fn list_reports(ctx: &AppContext) -> Result<Vec<ReportRecord>, ServiceError> {
    Ok(report_repo::list_all(ctx.db.pool()).await?)
}
