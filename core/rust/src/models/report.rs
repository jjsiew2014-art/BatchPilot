use serde::{Deserialize, Serialize};
use sqlx::FromRow;

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct ReportRecord {
    pub id: String,
    pub report_type: String,
    pub format: String,
    pub file_path: String,
    pub summary_json: String,
    pub created_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ChannelTaskStats {
    pub channel_id: String,
    pub channel_name: String,
    pub total_tasks: i64,
    pub completed_tasks: i64,
    pub failed_tasks: i64,
    pub pending_tasks: i64,
    pub simulated_tasks: i64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ReportSummary {
    pub generated_at: String,
    pub total_videos: i64,
    pub total_channels: i64,
    pub total_tasks: i64,
    pub simulated_tasks: i64,
    pub completed_tasks: i64,
    pub failed_tasks: i64,
    pub pending_tasks: i64,
    pub scheduled_tasks: i64,
    pub cancelled_tasks: i64,
    pub captions_matched: i64,
    pub captions_missing: i64,
    pub captions_orphan: i64,
    pub by_channel: Vec<ChannelTaskStats>,
}
