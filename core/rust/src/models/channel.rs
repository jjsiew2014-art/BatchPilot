use serde::{Deserialize, Serialize};
use sqlx::FromRow;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum BrowserProfileStatus {
    NotConfigured,
    ProfileAvailable,
    ProfileMissing,
    LoginUnknown,
    RequiresUserAttention,
}

impl BrowserProfileStatus {
    pub fn as_str(&self) -> &'static str {
        match self {
            BrowserProfileStatus::NotConfigured => "not_configured",
            BrowserProfileStatus::ProfileAvailable => "profile_available",
            BrowserProfileStatus::ProfileMissing => "profile_missing",
            BrowserProfileStatus::LoginUnknown => "login_unknown",
            BrowserProfileStatus::RequiresUserAttention => "requires_user_attention",
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct ChannelWithProfile {
    pub id: String,
    pub name: String,
    pub url: String,
    pub is_enabled: bool,
    pub notes: String,
    pub default_template_id: Option<String>,
    pub account_group: String,
    pub created_at: String,
    pub updated_at: String,
    pub profile_id: Option<String>,
    pub profile_dir: Option<String>,
    pub profile_status: Option<String>,
    pub profile_last_checked_at: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct CreateChannelInput {
    pub name: String,
    #[serde(default)]
    pub url: String,
    #[serde(default = "default_true")]
    pub is_enabled: bool,
    #[serde(default)]
    pub notes: String,
    pub profile_dir: Option<String>,
    pub default_template_id: Option<String>,
    #[serde(default)]
    pub account_group: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct UpdateChannelInput {
    pub id: String,
    pub name: Option<String>,
    pub url: Option<String>,
    pub is_enabled: Option<bool>,
    pub notes: Option<String>,
    pub profile_dir: Option<String>,
    pub default_template_id: Option<String>,
    pub account_group: Option<String>,
}

fn default_true() -> bool {
    true
}
