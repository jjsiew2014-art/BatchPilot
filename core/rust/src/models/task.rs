use serde::{Deserialize, Serialize};
use sqlx::FromRow;

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct UploadTaskRecord {
    pub id: String,
    pub video_id: String,
    pub channel_id: String,
    pub batch_id: Option<String>,
    pub state: String,
    pub title: String,
    pub description: String,
    pub description_history_id: Option<String>,
    pub is_simulated: bool,
    pub allow_reupload: bool,
    pub reupload_nonce: String,
    pub progress_percent: i64,
    pub scheduled_at: Option<String>,
    pub started_at: Option<String>,
    pub completed_at: Option<String>,
    pub error_code: Option<String>,
    pub error_message: Option<String>,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct UploadTaskView {
    pub id: String,
    pub video_id: String,
    pub video_filename: String,
    pub video_file_path: String,
    pub channel_id: String,
    pub channel_name: String,
    pub batch_id: Option<String>,
    pub state: String,
    pub title: String,
    pub description: String,
    pub is_simulated: bool,
    pub allow_reupload: bool,
    pub progress_percent: i64,
    pub scheduled_at: Option<String>,
    pub started_at: Option<String>,
    pub completed_at: Option<String>,
    pub error_code: Option<String>,
    pub error_message: Option<String>,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct CreateTaskInput {
    pub video_id: String,
    pub channel_id: String,
    pub batch_id: Option<String>,
    #[serde(default)]
    pub title: String,
    #[serde(default)]
    pub description: String,
    pub description_history_id: Option<String>,
    #[serde(default = "default_true")]
    pub is_simulated: bool,
    #[serde(default)]
    pub allow_reupload: bool,
    pub scheduled_at: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct TransitionTaskInput {
    pub task_id: String,
    pub target_state: String,
    pub message: Option<String>,
    pub error_code: Option<String>,
    pub error_message: Option<String>,
    pub session_id: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct UploadSessionRecord {
    pub id: String,
    pub task_id: String,
    pub channel_id: String,
    pub adapter_name: String,
    pub is_simulated: bool,
    pub status: String,
    pub started_at: String,
    pub ended_at: Option<String>,
    pub summary: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct UploadLogRecord {
    pub id: String,
    pub task_id: String,
    pub session_id: Option<String>,
    pub level: String,
    pub message: String,
    pub from_state: Option<String>,
    pub to_state: Option<String>,
    pub created_at: String,
}

fn default_true() -> bool {
    true
}
