use serde::{Deserialize, Serialize};
use sqlx::FromRow;

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct DescriptionTemplate {
    pub id: String,
    pub name: String,
    pub category: String,
    pub description: String,
    pub content: String,
    pub is_default: bool,
    pub channel_id: Option<String>,
    pub current_version: i64,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct TemplateVersionRecord {
    pub id: String,
    pub template_id: String,
    pub version_number: i64,
    pub name: String,
    pub category: String,
    pub content: String,
    pub created_at: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct CreateTemplateInput {
    pub name: String,
    #[serde(default = "default_category")]
    pub category: String,
    #[serde(default)]
    pub description: String,
    pub content: String,
    #[serde(default)]
    pub is_default: bool,
    pub channel_id: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct UpdateTemplateInput {
    pub id: String,
    pub name: Option<String>,
    pub category: Option<String>,
    pub description: Option<String>,
    pub content: Option<String>,
    pub is_default: Option<bool>,
    pub channel_id: Option<Option<String>>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TemplateExportItem {
    pub name: String,
    #[serde(default = "default_category")]
    pub category: String,
    #[serde(default)]
    pub description: String,
    pub content: String,
    #[serde(default)]
    pub is_default: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct DescriptionHistoryRecord {
    pub id: String,
    pub video_id: String,
    pub channel_id: Option<String>,
    pub mode: String,
    pub template_id: Option<String>,
    pub provider_name: Option<String>,
    pub model_name: Option<String>,
    pub prompt_used: Option<String>,
    pub title_input: String,
    pub generated_text: String,
    pub final_text: String,
    pub is_approved: bool,
    pub created_at: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct SaveDescriptionHistoryInput {
    pub video_id: String,
    pub channel_id: Option<String>,
    pub mode: String,
    pub template_id: Option<String>,
    pub provider_name: Option<String>,
    pub model_name: Option<String>,
    pub prompt_used: Option<String>,
    #[serde(default)]
    pub title_input: String,
    pub generated_text: String,
    pub final_text: String,
    #[serde(default)]
    pub is_approved: bool,
}

fn default_category() -> String {
    "General".to_string()
}
