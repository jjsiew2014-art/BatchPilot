use serde::{Deserialize, Serialize};
use sqlx::FromRow;

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct PromptPresetRecord {
    pub id: String,
    pub name: String,
    pub category: String,
    pub system_prompt: String,
    pub user_prompt: String,
    pub channel_id: Option<String>,
    pub is_default: bool,
    pub current_version: i64,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct PromptPresetVersionRecord {
    pub id: String,
    pub preset_id: String,
    pub version_number: i64,
    pub system_prompt: String,
    pub user_prompt: String,
    pub created_at: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct CreatePromptPresetInput {
    pub name: String,
    #[serde(default = "default_prompt_category")]
    pub category: String,
    pub system_prompt: String,
    pub user_prompt: String,
    pub channel_id: Option<String>,
    #[serde(default)]
    pub is_default: bool,
}

#[derive(Debug, Clone, Deserialize)]
pub struct UpdatePromptPresetInput {
    pub id: String,
    pub name: Option<String>,
    pub category: Option<String>,
    pub system_prompt: Option<String>,
    pub user_prompt: Option<String>,
    pub channel_id: Option<Option<String>>,
    pub is_default: Option<bool>,
}

fn default_prompt_category() -> String {
    "Music".to_string()
}
