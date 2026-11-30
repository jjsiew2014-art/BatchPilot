use crate::models::{ChannelWithProfile, ScheduleRecord, UploadLogRecord, VideoRecord};
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TaskStateCount {
    pub state: String,
    pub count: i64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DashboardStats {
    pub total_videos: i64,
    pub total_channels: i64,
    pub pending_tasks: i64,
    pub scheduled_tasks: i64,
    pub completed_tasks: i64,
    pub failed_tasks: i64,
    pub task_summary: Vec<TaskStateCount>,
    pub channel_overview: Vec<ChannelWithProfile>,
    pub recent_videos: Vec<VideoRecord>,
    pub upcoming_schedules: Vec<ScheduleRecord>,
    pub recent_activity: Vec<UploadLogRecord>,
}
