use crate::models::DashboardStats;
use crate::repositories::{channel_repo, schedule_repo, task_repo, video_repo};
use crate::services::{channel_service, AppContext, ServiceError};

pub async fn get_dashboard_stats(ctx: &AppContext) -> Result<DashboardStats, ServiceError> {
    let pool = ctx.db.pool();
    let total_videos = video_repo::count_all(pool).await?;
    let total_channels = channel_repo::count_all(pool).await?;
    let task_summary = task_repo::counts_by_state(pool).await?;

    let mut pending_tasks = 0i64;
    let mut scheduled_tasks = 0i64;
    let mut completed_tasks = 0i64;
    let mut failed_tasks = 0i64;

    for row in &task_summary {
        match row.state.as_str() {
            "pending" | "ready" | "imported" | "validating" | "paused" => {
                pending_tasks += row.count;
            }
            "scheduled" => scheduled_tasks += row.count,
            "completed" => completed_tasks += row.count,
            "failed" => failed_tasks += row.count,
            _ => {}
        }
    }

    let channel_overview = channel_service::list_channels(ctx).await?;
    let recent_videos = video_repo::list_recent(pool, 8).await?;
    let upcoming_schedules = schedule_repo::list_upcoming(pool, 8).await?;
    let recent_activity = task_repo::list_logs(pool, None, 15).await?;

    Ok(DashboardStats {
        total_videos,
        total_channels,
        pending_tasks,
        scheduled_tasks,
        completed_tasks,
        failed_tasks,
        task_summary,
        channel_overview,
        recent_videos,
        upcoming_schedules,
        recent_activity,
    })
}
