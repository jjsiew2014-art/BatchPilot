use serde::{Deserialize, Serialize};
use sqlx::FromRow;

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct WatchFolderRecord {
    pub id: String,
    pub name: String,
    pub folder_path: String,
    pub channel_id: String,
    pub channel_name: String,
    pub is_enabled: bool,
    pub is_paused: bool,
    pub recursive: bool,
    pub video_extensions_json: String,
    pub thumbnail_extensions_json: String,
    pub auto_match_txt: bool,
    pub auto_match_thumbnail: bool,
    pub stability_seconds: f64,
    pub automation_policy: String,
    pub default_visibility: String,
    pub status: String,
    pub last_error: Option<String>,
    pub last_scan_at: Option<String>,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct CreateWatchFolderInput {
    pub name: String,
    pub folder_path: String,
    pub channel_id: String,
    #[serde(default = "default_true")]
    pub is_enabled: bool,
    #[serde(default)]
    pub is_paused: bool,
    #[serde(default)]
    pub recursive: bool,
    #[serde(default = "default_video_exts")]
    pub video_extensions: Vec<String>,
    #[serde(default = "default_thumb_exts")]
    pub thumbnail_extensions: Vec<String>,
    #[serde(default = "default_true")]
    pub auto_match_txt: bool,
    #[serde(default = "default_true")]
    pub auto_match_thumbnail: bool,
    #[serde(default = "default_stability")]
    pub stability_seconds: f64,
    #[serde(default = "default_policy")]
    pub automation_policy: String,
    #[serde(default = "default_private")]
    pub default_visibility: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct UpdateWatchFolderInput {
    pub id: String,
    pub name: Option<String>,
    pub folder_path: Option<String>,
    pub channel_id: Option<String>,
    pub is_enabled: Option<bool>,
    pub is_paused: Option<bool>,
    pub recursive: Option<bool>,
    pub video_extensions: Option<Vec<String>>,
    pub thumbnail_extensions: Option<Vec<String>>,
    pub auto_match_txt: Option<bool>,
    pub auto_match_thumbnail: Option<bool>,
    pub stability_seconds: Option<f64>,
    pub automation_policy: Option<String>,
    pub default_visibility: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct WatchedFileEventRecord {
    pub id: String,
    pub watch_folder_id: String,
    pub channel_id: String,
    pub file_path: String,
    pub filename: String,
    pub file_size: i64,
    pub sha256: Option<String>,
    pub event_type: String,
    pub video_id: Option<String>,
    pub task_id: Option<String>,
    pub status: String,
    pub message: String,
    pub created_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct RecoveryEventRecord {
    pub id: String,
    pub task_id: String,
    pub session_id: Option<String>,
    pub action: String,
    pub previous_stage: String,
    pub new_stage: String,
    pub recommendation: String,
    pub file_exists: bool,
    pub sha256_verified: bool,
    pub channel_verified: bool,
    pub profile_verified: bool,
    pub remote_video_id: Option<String>,
    pub decision_reason: String,
    pub details_json: String,
    pub created_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RecoveryDiagnosticResult {
    pub task_id: String,
    pub current_stage: String,
    pub recovery_status: String,
    pub category: String,
    pub local_file_exists: bool,
    pub sha256_verified: bool,
    pub expected_sha256: String,
    pub actual_sha256: Option<String>,
    pub channel_enabled: bool,
    pub profile_exists: bool,
    pub profile_isolated: bool,
    pub may_have_remote_upload: bool,
    pub known_youtube_video_id: Option<String>,
    pub known_youtube_video_url: Option<String>,
    pub safe_to_resume: bool,
    pub safe_to_fresh_retry: bool,
    pub requires_manual_attention: bool,
    pub transient_backoff_seconds: Option<i64>,
    pub next_retry_at: Option<String>,
    pub recommendation: String,
    pub explanation: String,
    pub recovery_event: RecoveryEventRecord,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct ReportJobRecord {
    pub id: String,
    pub name: String,
    pub report_type: String,
    pub format: String,
    pub schedule_cadence: String,
    pub channel_id: Option<String>,
    pub output_dir: String,
    pub filters_json: String,
    pub is_enabled: bool,
    pub last_run_at: Option<String>,
    pub next_run_at: Option<String>,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct CreateReportJobInput {
    pub name: String,
    pub report_type: String,
    pub format: String,
    #[serde(default = "default_cadence")]
    pub schedule_cadence: String,
    pub channel_id: Option<String>,
    #[serde(default)]
    pub output_dir: String,
    #[serde(default = "default_empty_obj")]
    pub filters_json: String,
    #[serde(default = "default_true")]
    pub is_enabled: bool,
}

#[derive(Debug, Clone, Deserialize)]
pub struct UpdateReportJobInput {
    pub id: String,
    pub name: Option<String>,
    pub report_type: Option<String>,
    pub format: Option<String>,
    pub schedule_cadence: Option<String>,
    pub channel_id: Option<String>,
    pub output_dir: Option<String>,
    pub filters_json: Option<String>,
    pub is_enabled: Option<bool>,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct NotificationPreferencesRecord {
    pub id: String,
    pub enabled: bool,
    pub desktop_enabled: bool,
    pub sound_enabled: bool,
    pub new_video_imported: bool,
    pub description_matched: bool,
    pub upload_started: bool,
    pub upload_completed: bool,
    pub video_published: bool,
    pub upload_failed: bool,
    pub authentication_required: bool,
    pub manual_attention_required: bool,
    pub recovery_completed: bool,
    pub report_generated: bool,
    pub updated_at: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct UpdateNotificationPreferencesInput {
    pub enabled: Option<bool>,
    pub desktop_enabled: Option<bool>,
    pub sound_enabled: Option<bool>,
    pub new_video_imported: Option<bool>,
    pub description_matched: Option<bool>,
    pub upload_started: Option<bool>,
    pub upload_completed: Option<bool>,
    pub video_published: Option<bool>,
    pub upload_failed: Option<bool>,
    pub authentication_required: Option<bool>,
    pub manual_attention_required: Option<bool>,
    pub recovery_completed: Option<bool>,
    pub report_generated: Option<bool>,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct NotificationHistoryRecord {
    pub id: String,
    pub event_type: String,
    pub title: String,
    pub message: String,
    pub severity: String,
    pub delivered: bool,
    pub channel_id: Option<String>,
    pub task_id: Option<String>,
    pub created_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct ApplicationBackupRecord {
    pub id: String,
    pub label: String,
    pub file_path: String,
    pub file_size: i64,
    pub sha256: String,
    pub schema_version: i64,
    pub integrity_ok: bool,
    pub created_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ChannelManagementOverviewRow {
    pub channel_id: String,
    pub channel_name: String,
    pub url: String,
    pub is_enabled: bool,
    pub default_template_id: Option<String>,
    pub default_template_name: Option<String>,
    pub profile_dir: Option<String>,
    pub profile_status: String,
    pub auth_status: String,
    pub verified_channel_id: Option<String>,
    pub verified_channel_handle: Option<String>,
    pub avatar_cache_path: Option<String>,
    pub subscriber_count: Option<i64>,
    pub video_count: Option<i64>,
    pub total_views: Option<i64>,
    pub channel_description: Option<String>,
    pub metadata_synced_at: Option<String>,
    pub scheduled_tasks: i64,
    pub pending_uploads: i64,
    pub completed_uploads: i64,
    pub failed_uploads: i64,
    pub requires_attention: i64,
    pub last_successful_upload_at: Option<String>,
    pub default_visibility: String,
    pub default_playlist: String,
    pub default_audience: String,
    pub thumbnail_policy: String,
    pub upload_concurrency: i64,
    pub confirmation_mode: String,
    pub watch_folder_count: i64,
    pub watch_folder_paths: Vec<String>,
}

fn default_true() -> bool {
    true
}
fn default_video_exts() -> Vec<String> {
    vec![
        "mp4".to_string(),
        "mov".to_string(),
        "mkv".to_string(),
        "avi".to_string(),
        "webm".to_string(),
    ]
}
fn default_thumb_exts() -> Vec<String> {
    vec![
        "jpg".to_string(),
        "jpeg".to_string(),
        "png".to_string(),
        "webp".to_string(),
    ]
}
fn default_stability() -> f64 {
    2.0
}
fn default_policy() -> String {
    "watch_import_review".to_string()
}
fn default_private() -> String {
    "private".to_string()
}
fn default_cadence() -> String {
    "manual".to_string()
}
fn default_empty_obj() -> String {
    "{}".to_string()
}
