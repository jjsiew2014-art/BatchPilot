use serde::{Deserialize, Serialize};
use sqlx::FromRow;

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct AiProviderRecord {
    pub id: String,
    pub name: String,
    pub provider_type: String,
    pub base_url: String,
    pub default_model: String,
    pub credential_ref: Option<String>,
    pub timeout_seconds: f64,
    pub max_retries: i64,
    pub default_concurrency: i64,
    pub custom_headers_json: String,
    pub is_enabled: bool,
    pub is_default: bool,
    pub last_tested_at: Option<String>,
    pub last_test_status: Option<String>,
    pub last_test_message: Option<String>,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct CreateAiProviderInput {
    pub name: String,
    pub provider_type: String,
    #[serde(default)]
    pub base_url: String,
    #[serde(default)]
    pub default_model: String,
    pub credential_ref: Option<String>,
    #[serde(default = "default_timeout")]
    pub timeout_seconds: f64,
    #[serde(default = "default_retries")]
    pub max_retries: i64,
    #[serde(default = "default_concurrency")]
    pub default_concurrency: i64,
    #[serde(default = "default_headers")]
    pub custom_headers_json: String,
    #[serde(default = "default_true")]
    pub is_enabled: bool,
    #[serde(default)]
    pub is_default: bool,
}

#[derive(Debug, Clone, Deserialize)]
pub struct UpdateAiProviderInput {
    pub id: String,
    pub name: Option<String>,
    pub provider_type: Option<String>,
    pub base_url: Option<String>,
    pub default_model: Option<String>,
    pub credential_ref: Option<Option<String>>,
    pub timeout_seconds: Option<f64>,
    pub max_retries: Option<i64>,
    pub default_concurrency: Option<i64>,
    pub custom_headers_json: Option<String>,
    pub is_enabled: Option<bool>,
    pub is_default: Option<bool>,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct AiModelRecord {
    pub id: String,
    pub provider_id: String,
    pub model_id: String,
    pub display_name: String,
    pub context_length: Option<i64>,
    pub metadata_json: String,
    pub discovered_at: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct DiscoveredModelInput {
    pub model_id: String,
    #[serde(default)]
    pub display_name: String,
    pub context_length: Option<i64>,
    #[serde(default = "default_headers")]
    pub metadata_json: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct UpsertAiModelsInput {
    pub provider_id: String,
    pub models: Vec<DiscoveredModelInput>,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct AiUsageLogRecord {
    pub id: String,
    pub provider_id: Option<String>,
    pub provider_name: String,
    pub model_name: String,
    pub video_id: Option<String>,
    pub channel_id: Option<String>,
    pub job_id: Option<String>,
    pub status: String,
    pub duration_ms: Option<i64>,
    pub prompt_tokens: Option<i64>,
    pub completion_tokens: Option<i64>,
    pub total_tokens: Option<i64>,
    pub finish_reason: Option<String>,
    pub error_code: Option<String>,
    pub error_message: Option<String>,
    pub created_at: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct RecordAiUsageInput {
    pub provider_id: Option<String>,
    pub provider_name: String,
    #[serde(default)]
    pub model_name: String,
    pub video_id: Option<String>,
    pub channel_id: Option<String>,
    pub job_id: Option<String>,
    pub status: String,
    pub duration_ms: Option<i64>,
    pub prompt_tokens: Option<i64>,
    pub completion_tokens: Option<i64>,
    pub total_tokens: Option<i64>,
    pub finish_reason: Option<String>,
    pub error_code: Option<String>,
    pub error_message: Option<String>,
}

fn default_timeout() -> f64 {
    60.0
}
fn default_retries() -> i64 {
    2
}
fn default_concurrency() -> i64 {
    1
}
fn default_headers() -> String {
    "{}".to_string()
}
fn default_true() -> bool {
    true
}
