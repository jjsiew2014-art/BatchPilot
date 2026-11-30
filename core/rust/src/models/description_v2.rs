use serde::{Deserialize, Serialize};
use sqlx::FromRow;

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct VideoDescriptionRecord {
    pub id: String,
    pub video_id: String,
    pub channel_id: String,
    pub status: String,
    pub current_version_id: Option<String>,
    pub approved_version_id: Option<String>,
    pub title_input: String,
    pub artist_input: String,
    pub album_input: String,
    pub year_input: String,
    pub custom_text: String,
    pub last_error: Option<String>,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct VideoDescriptionView {
    pub id: String,
    pub video_id: String,
    pub video_filename: String,
    pub channel_id: String,
    pub channel_name: String,
    pub status: String,
    pub current_version_id: Option<String>,
    pub approved_version_id: Option<String>,
    pub current_version_number: Option<i64>,
    pub current_content: Option<String>,
    pub current_source_type: Option<String>,
    pub approved_content: Option<String>,
    pub title_input: String,
    pub artist_input: String,
    pub album_input: String,
    pub year_input: String,
    pub custom_text: String,
    pub last_error: Option<String>,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct DescriptionVersionRecord {
    pub id: String,
    pub description_id: String,
    pub video_id: String,
    pub channel_id: String,
    pub version_number: i64,
    pub content: String,
    pub source_type: String,
    pub provider_id: Option<String>,
    pub provider_name: Option<String>,
    pub model_name: Option<String>,
    pub prompt_preset_id: Option<String>,
    pub template_id: Option<String>,
    pub prompt_resolved: Option<String>,
    pub is_approved: bool,
    pub duration_ms: Option<i64>,
    pub prompt_tokens: Option<i64>,
    pub completion_tokens: Option<i64>,
    pub total_tokens: Option<i64>,
    pub finish_reason: Option<String>,
    pub created_at: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct SaveDescriptionVersionInput {
    pub video_id: String,
    pub channel_id: String,
    pub content: String,
    pub source_type: String,
    pub provider_id: Option<String>,
    pub provider_name: Option<String>,
    pub model_name: Option<String>,
    pub prompt_preset_id: Option<String>,
    pub template_id: Option<String>,
    pub prompt_resolved: Option<String>,
    pub duration_ms: Option<i64>,
    pub prompt_tokens: Option<i64>,
    pub completion_tokens: Option<i64>,
    pub total_tokens: Option<i64>,
    pub finish_reason: Option<String>,
    #[serde(default)]
    pub title_input: Option<String>,
    #[serde(default)]
    pub artist_input: Option<String>,
    #[serde(default)]
    pub album_input: Option<String>,
    #[serde(default)]
    pub year_input: Option<String>,
    #[serde(default)]
    pub custom_text: Option<String>,
    #[serde(default)]
    pub confirm_overwrite_approved: bool,
}

#[derive(Debug, Clone, Deserialize)]
pub struct SetDescriptionStatusInput {
    pub video_id: String,
    pub channel_id: String,
    pub status: String,
    pub last_error: Option<String>,
    #[serde(default)]
    pub confirm_overwrite_approved: bool,
}

#[derive(Debug, Clone, Deserialize)]
pub struct ApproveDescriptionInput {
    pub video_id: String,
    pub channel_id: String,
    pub version_id: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct BatchApproveItem {
    pub video_id: String,
    pub channel_id: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct RestoreVersionInput {
    pub video_id: String,
    pub channel_id: String,
    pub version_id: String,
}
