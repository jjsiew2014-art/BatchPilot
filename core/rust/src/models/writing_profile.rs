use serde::{Deserialize, Serialize};
use sqlx::FromRow;

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct ChannelWritingProfile {
    pub id: String,
    pub channel_id: String,
    pub default_template_id: Option<String>,
    pub default_provider_id: Option<String>,
    pub default_model: String,
    pub default_prompt_preset_id: Option<String>,
    pub writing_style: String,
    pub language_preference: String,
    pub hashtag_rules: String,
    pub fixed_intro: String,
    pub copyright_notice: String,
    pub custom_instructions: String,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct UpsertWritingProfileInput {
    pub channel_id: String,
    pub default_template_id: Option<String>,
    pub default_provider_id: Option<String>,
    #[serde(default)]
    pub default_model: String,
    pub default_prompt_preset_id: Option<String>,
    #[serde(default = "default_style")]
    pub writing_style: String,
    #[serde(default = "default_lang")]
    pub language_preference: String,
    #[serde(default = "default_hashtags")]
    pub hashtag_rules: String,
    #[serde(default)]
    pub fixed_intro: String,
    #[serde(default)]
    pub copyright_notice: String,
    #[serde(default)]
    pub custom_instructions: String,
}

fn default_style() -> String {
    "Professional".to_string()
}
fn default_lang() -> String {
    "Auto".to_string()
}
fn default_hashtags() -> String {
    "Include 2-5 relevant music hashtags only when appropriate.".to_string()
}
