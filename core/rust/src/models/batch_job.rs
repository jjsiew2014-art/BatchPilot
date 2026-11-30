use serde::{Deserialize, Serialize};
use sqlx::FromRow;

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct DescriptionJobRecord {
    pub id: String,
    pub name: String,
    pub status: String,
    pub provider_id: Option<String>,
    pub model_name: String,
    pub template_id: Option<String>,
    pub prompt_preset_id: Option<String>,
    pub concurrency: i64,
    pub total_items: i64,
    pub completed_items: i64,
    pub failed_items: i64,
    pub cancelled_items: i64,
    pub overwrite_approved: bool,
    pub started_at: Option<String>,
    pub completed_at: Option<String>,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct DescriptionJobItemRecord {
    pub id: String,
    pub job_id: String,
    pub video_id: String,
    pub video_filename: Option<String>,
    pub channel_id: String,
    pub channel_name: Option<String>,
    pub status: String,
    pub attempt_count: i64,
    pub max_attempts: i64,
    pub result_version_id: Option<String>,
    pub error_code: Option<String>,
    pub error_message: Option<String>,
    pub started_at: Option<String>,
    pub completed_at: Option<String>,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DescriptionJobDetail {
    pub job: DescriptionJobRecord,
    pub items: Vec<DescriptionJobItemRecord>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct CreateDescriptionJobInput {
    pub name: String,
    pub video_ids: Vec<String>,
    pub channel_ids: Vec<String>,
    pub provider_id: Option<String>,
    #[serde(default)]
    pub model_name: String,
    pub template_id: Option<String>,
    pub prompt_preset_id: Option<String>,
    #[serde(default = "default_one")]
    pub concurrency: i64,
    #[serde(default = "default_max_attempts")]
    pub max_attempts: i64,
    #[serde(default)]
    pub overwrite_approved: bool,
}

#[derive(Debug, Clone, Deserialize)]
pub struct UpdateJobItemInput {
    pub item_id: String,
    pub status: String,
    pub result_version_id: Option<String>,
    pub error_code: Option<String>,
    pub error_message: Option<String>,
    #[serde(default)]
    pub increment_attempt: bool,
}

fn default_one() -> i64 {
    1
}
fn default_max_attempts() -> i64 {
    3
}
