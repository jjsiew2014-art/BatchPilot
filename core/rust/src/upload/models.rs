use serde::{Deserialize, Serialize};
use sqlx::FromRow;

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct BrowserProfileV4Record {
    pub id: String,
    pub channel_id: String,
    pub channel_name: String,
    pub account_group: String,
    pub profile_dir: String,
    pub status: String,
    pub auth_status: String,
    pub expected_youtube_channel_id: Option<String>,
    pub verified_channel_id: Option<String>,
    pub verified_channel_name: Option<String>,
    pub verified_channel_handle: Option<String>,
    pub verified_at: Option<String>,
    pub avatar_cache_path: Option<String>,
    pub subscriber_count: Option<i64>,
    pub video_count: Option<i64>,
    pub total_views: Option<i64>,
    pub channel_description: Option<String>,
    pub metadata_synced_at: Option<String>,
    pub auth_message: String,
    pub storage_bytes: i64,
    pub browser_version: Option<String>,
    pub playwright_version: Option<String>,
    pub last_checked_at: Option<String>,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct ChannelUploadSettingsRecord {
    pub id: String,
    pub channel_id: String,
    pub default_visibility: String,
    pub default_audience: String,
    pub default_tags_json: String,
    pub default_playlist: String,
    pub thumbnail_policy: String,
    pub confirmation_mode: String,
    pub unattended_opt_in_at: Option<String>,
    pub expected_youtube_channel_id: Option<String>,
    pub expected_youtube_channel_handle: Option<String>,
    pub upload_concurrency: i64,
    pub created_at: String,
    pub updated_at: String,
}

impl ChannelUploadSettingsRecord {
    pub fn default_for_channel(channel_id: &str, now: &str) -> Self {
        Self {
            id: String::new(),
            channel_id: channel_id.to_string(),
            default_visibility: "private".to_string(),
            default_audience: "not_made_for_kids".to_string(),
            default_tags_json: "[]".to_string(),
            default_playlist: String::new(),
            thumbnail_policy: "optional".to_string(),
            confirmation_mode: "manual_confirmation".to_string(),
            unattended_opt_in_at: None,
            expected_youtube_channel_id: None,
            expected_youtube_channel_handle: None,
            upload_concurrency: 1,
            created_at: now.to_string(),
            updated_at: now.to_string(),
        }
    }
}

#[derive(Debug, Clone, Deserialize)]
pub struct UpsertChannelUploadSettingsInput {
    pub channel_id: String,
    #[serde(default = "default_private")]
    pub default_visibility: String,
    #[serde(default = "default_unset")]
    pub default_audience: String,
    #[serde(default)]
    pub default_tags: Vec<String>,
    #[serde(default)]
    pub default_playlist: String,
    #[serde(default = "default_optional")]
    pub thumbnail_policy: String,
    #[serde(default = "default_manual_confirm")]
    pub confirmation_mode: String,
    #[serde(default)]
    pub confirm_unattended_opt_in: bool,
    pub expected_youtube_channel_id: Option<String>,
    pub expected_youtube_channel_handle: Option<String>,
    #[serde(default = "default_one")]
    pub upload_concurrency: i64,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct ThumbnailAssetRecord {
    pub id: String,
    pub video_id: String,
    pub file_path: String,
    pub filename: String,
    pub sha256: String,
    pub mime_type: String,
    pub width: Option<i64>,
    pub height: Option<i64>,
    pub file_size: i64,
    pub is_valid: bool,
    pub validation_message: String,
    pub is_manual: bool,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct AssignThumbnailInput {
    pub video_id: String,
    pub file_path: String,
    pub mime_type: Option<String>,
    pub width: Option<i64>,
    pub height: Option<i64>,
    pub is_valid: Option<bool>,
    pub validation_message: Option<String>,
    #[serde(default = "default_true")]
    pub is_manual: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct UploadTaskV4View {
    pub id: String,
    pub video_id: String,
    pub video_filename: String,
    pub video_file_path: String,
    pub video_file_size: i64,
    pub video_sha256: String,
    pub channel_id: String,
    pub channel_name: String,
    pub channel_url: String,
    pub account_group: String,
    pub profile_dir: Option<String>,
    pub profile_auth_status: Option<String>,
    pub scheduled_publication_id: Option<String>,
    pub description_version_id: Option<String>,
    #[serde(default)]
    pub description_template_id: Option<String>,
    #[serde(default)]
    pub description_template_name: Option<String>,
    pub browser_profile_id: Option<String>,
    pub thumbnail_asset_id: Option<String>,
    pub thumbnail_file_path: Option<String>,
    pub state: String,
    pub upload_stage: String,
    pub verification_status: String,
    pub recovery_status: String,
    pub next_retry_at: Option<String>,
    pub last_recovery_decision: Option<String>,
    pub title: String,
    pub description: String,
    pub visibility: String,
    pub scheduled_publish_utc: Option<String>,
    pub scheduled_timezone: String,
    pub audience_setting: String,
    pub tags_json: String,
    pub playlist_name: String,
    #[serde(default)]
    pub playlist_names_json: String,
    pub confirmation_mode: String,
    pub is_simulated: bool,
    pub allow_reupload: bool,
    pub progress_percent: i64,
    pub progress_indeterminate: bool,
    pub youtube_video_id: Option<String>,
    pub youtube_video_url: Option<String>,
    pub retry_count: i64,
    pub max_retries: i64,
    pub lock_owner: Option<String>,
    pub locked_at: Option<String>,
    pub scheduled_at: Option<String>,
    pub started_at: Option<String>,
    pub completed_at: Option<String>,
    pub verified_at: Option<String>,
    pub last_session_id: Option<String>,
    pub error_code: Option<String>,
    pub error_message: Option<String>,
    pub subtitle_file_path: Option<String>,
    pub subtitle_language: String,
    pub subtitle_enabled: bool,
    pub subtitle_verified: bool,
    pub set_as_premiere: bool,
    #[serde(default = "default_altered_content")]
    pub altered_content: String,
    #[serde(default)]
    pub auto_upload_enabled: bool,
    #[serde(default)]
    pub auto_upload_at_utc: Option<String>,
    #[serde(default)]
    pub auto_upload_timezone: String,
    #[serde(default)]
    pub auto_upload_triggered_at_utc: Option<String>,
    #[serde(default)]
    pub auto_upload_misfired_at_utc: Option<String>,
    #[serde(default)]
    pub auto_upload_cooldown_min_sec: Option<f64>,
    #[serde(default)]
    pub auto_upload_cooldown_max_sec: Option<f64>,
    pub quick_batch_id: Option<String>,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Deserialize, Default)]
pub struct CreateUploadTaskV4Input {
    pub video_id: String,
    pub channel_id: String,
    pub scheduled_publication_id: Option<String>,
    pub description_version_id: Option<String>,
    pub thumbnail_asset_id: Option<String>,
    pub title: Option<String>,
    pub description: Option<String>,
    pub visibility: Option<String>,
    pub scheduled_publish_utc: Option<String>,
    pub scheduled_timezone: Option<String>,
    pub audience_setting: Option<String>,
    pub tags: Option<Vec<String>>,
    pub playlist_name: Option<String>,
    #[serde(default)]
    pub playlist_names: Option<Vec<String>>,
    pub confirmation_mode: Option<String>,
    #[serde(default)]
    pub subtitle_file_path: Option<String>,
    #[serde(default)]
    pub subtitle_language: Option<String>,
    #[serde(default)]
    pub subtitle_enabled: bool,
    #[serde(default)]
    pub set_as_premiere: bool,
    #[serde(default = "default_altered_content")]
    pub altered_content: String,
    #[serde(default)]
    pub auto_upload_enabled: bool,
    #[serde(default)]
    pub auto_upload_at_utc: Option<String>,
    #[serde(default)]
    pub auto_upload_timezone: Option<String>,
    #[serde(default)]
    pub auto_upload_cooldown_min_sec: Option<f64>,
    #[serde(default)]
    pub auto_upload_cooldown_max_sec: Option<f64>,
    #[serde(default)]
    pub quick_batch_id: Option<String>,
    #[serde(default)]
    pub is_simulated: bool,
    #[serde(default)]
    pub allow_reupload: bool,
    #[serde(default = "default_three")]
    pub max_retries: i64,
}

#[derive(Debug, Clone, Deserialize)]
pub struct UpdateTasksAutoUploadInput {
    pub task_ids: Vec<String>,
    pub enabled: bool,
    #[serde(default)]
    pub auto_upload_at_utc: Option<String>,
    #[serde(default)]
    pub auto_upload_timezone: Option<String>,
    #[serde(default)]
    pub stagger_minutes: i64,
    #[serde(default)]
    pub switch_to_automatic_confirmation: bool,
    #[serde(default)]
    pub reset_failed_to_queued: bool,
}

#[derive(Debug, Clone, Deserialize, Default)]
pub struct UpdateUploadTaskV4Input {
    pub task_id: String,
    #[serde(default)]
    pub channel_id: Option<String>,
    #[serde(default)]
    pub title: Option<String>,
    #[serde(default)]
    pub description: Option<String>,
    #[serde(default)]
    pub visibility: Option<String>,
    #[serde(default)]
    pub scheduled_publish_utc: Option<String>,
    #[serde(default)]
    pub scheduled_timezone: Option<String>,
    #[serde(default)]
    pub set_as_premiere: Option<bool>,
    #[serde(default)]
    pub audience_setting: Option<String>,
    #[serde(default)]
    pub altered_content: Option<String>,
    #[serde(default)]
    pub tags: Option<Vec<String>>,
    #[serde(default)]
    pub playlist_names: Option<Vec<String>>,
    #[serde(default)]
    pub confirmation_mode: Option<String>,
    /// `None` = unchanged, `Some("")` = clear thumbnail, `Some(path)` = validate & assign thumbnail
    #[serde(default)]
    pub thumbnail_file_path: Option<String>,
    /// `None` = unchanged, `Some("")` = clear subtitle path, `Some(path)` = set subtitle path
    #[serde(default)]
    pub subtitle_file_path: Option<String>,
    #[serde(default)]
    pub subtitle_language: Option<String>,
    #[serde(default)]
    pub subtitle_enabled: Option<bool>,
    #[serde(default)]
    pub reset_to_queued: bool,
}

#[derive(Debug, Clone, Deserialize, Default)]
pub struct BulkUpdateUploadTasksV4Input {
    pub task_ids: Vec<String>,
    #[serde(default)]
    pub channel_id: Option<String>,
    #[serde(default)]
    pub visibility: Option<String>,
    #[serde(default)]
    pub scheduled_publish_utc: Option<String>,
    #[serde(default)]
    pub scheduled_timezone: Option<String>,
    #[serde(default)]
    pub set_as_premiere: Option<bool>,
    #[serde(default)]
    pub audience_setting: Option<String>,
    #[serde(default)]
    pub altered_content: Option<String>,
    #[serde(default)]
    pub tags: Option<Vec<String>>,
    #[serde(default = "default_replace")]
    pub tags_mode: String,
    #[serde(default)]
    pub playlist_names: Option<Vec<String>>,
    #[serde(default = "default_replace")]
    pub playlists_mode: String,
    #[serde(default)]
    pub description: Option<String>,
    #[serde(default)]
    pub confirmation_mode: Option<String>,
    #[serde(default)]
    pub reset_to_queued: bool,
}

#[derive(Debug, Clone, Deserialize)]
pub struct UpdateUploadStageInput {
    pub task_id: String,
    pub stage: String,
    pub progress_percent: Option<i64>,
    pub progress_indeterminate: Option<bool>,
    pub session_id: Option<String>,
    pub youtube_video_id: Option<String>,
    pub youtube_video_url: Option<String>,
    pub error_code: Option<String>,
    pub error_message: Option<String>,
    pub message: Option<String>,
    pub event_name: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct UploadAttemptRecord {
    pub id: String,
    pub task_id: String,
    pub session_id: Option<String>,
    pub attempt_number: i64,
    pub started_stage: String,
    pub ended_stage: String,
    pub outcome: String,
    pub error_code: Option<String>,
    pub error_message: Option<String>,
    pub youtube_video_id: Option<String>,
    pub remote_checked: bool,
    pub started_at: String,
    pub ended_at: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct UploadVerificationRecord {
    pub id: String,
    pub task_id: String,
    pub session_id: Option<String>,
    pub overall_status: String,
    pub file_upload_verified: bool,
    pub video_record_verified: bool,
    pub metadata_verified: bool,
    pub thumbnail_verified: bool,
    pub visibility_verified: bool,
    pub schedule_verified: bool,
    pub observed_video_id: Option<String>,
    pub observed_video_url: Option<String>,
    pub observed_title: Option<String>,
    pub observed_visibility: Option<String>,
    pub observed_schedule_text: Option<String>,
    pub limitations_json: String,
    pub details_json: String,
    pub verified_at: String,
}

#[derive(Debug, Clone, Deserialize, Default)]
pub struct RecordVerificationInput {
    pub task_id: String,
    pub session_id: Option<String>,
    pub overall_status: String,
    #[serde(default)]
    pub file_upload_verified: bool,
    #[serde(default)]
    pub video_record_verified: bool,
    #[serde(default)]
    pub metadata_verified: bool,
    #[serde(default)]
    pub thumbnail_verified: bool,
    #[serde(default)]
    pub visibility_verified: bool,
    #[serde(default)]
    pub schedule_verified: bool,
    #[serde(default)]
    pub subtitle_verified: bool,
    pub observed_video_id: Option<String>,
    pub observed_video_url: Option<String>,
    pub observed_title: Option<String>,
    pub observed_visibility: Option<String>,
    pub observed_schedule_text: Option<String>,
    #[serde(default)]
    pub limitations: Vec<String>,
    #[serde(default)]
    pub details_json: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct UploadArtifactRecord {
    pub id: String,
    pub task_id: String,
    pub session_id: Option<String>,
    pub artifact_type: String,
    pub file_path: String,
    pub stage: String,
    pub note: String,
    pub created_at: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct RecordArtifactInput {
    pub task_id: String,
    pub session_id: Option<String>,
    pub artifact_type: String,
    pub file_path: String,
    #[serde(default)]
    pub stage: String,
    #[serde(default)]
    pub note: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct UpdateBrowserProfileAuthInput {
    pub channel_id: String,
    pub auth_status: String,
    pub verified_channel_id: Option<String>,
    pub verified_channel_name: Option<String>,
    pub verified_channel_handle: Option<String>,
    #[serde(default)]
    pub auth_message: String,
    pub browser_version: Option<String>,
    pub playwright_version: Option<String>,
    #[serde(default)]
    pub avatar_cache_path: Option<String>,
    #[serde(default)]
    pub subscriber_count: Option<i64>,
    #[serde(default)]
    pub video_count: Option<i64>,
    #[serde(default)]
    pub total_views: Option<i64>,
    #[serde(default)]
    pub channel_description: Option<String>,
    #[serde(default)]
    pub metadata_synced_at: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RecoveryAssessment {
    pub task_id: String,
    pub current_stage: String,
    pub known_youtube_video_id: Option<String>,
    pub known_youtube_video_url: Option<String>,
    pub attempt_count: usize,
    pub recommendation: String, // "resume_existing_video_id" | "inspect_remote_studio_required" | "safe_fresh_retry"
    pub explanation: String,
    pub attempts: Vec<UploadAttemptRecord>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UploadReportSummary {
    pub generated_at: String,
    pub total_uploads: i64,
    pub real_uploads: i64,
    pub simulated_uploads: i64,
    pub completed_verified: i64,
    pub scheduled_verified: i64,
    pub failed_uploads: i64,
    pub requires_attention: i64,
    pub cancelled_uploads: i64,
    pub total_retries: i64,
    pub by_channel: Vec<ChannelUploadReportRow>,
    pub by_day: Vec<DailyUploadReportRow>,
    pub recent_uploads: Vec<UploadTaskV4View>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ChannelUploadReportRow {
    pub channel_id: String,
    pub channel_name: String,
    pub total: i64,
    pub completed: i64,
    pub scheduled: i64,
    pub failed: i64,
    pub attention: i64,
    pub retries: i64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DailyUploadReportRow {
    pub day: String,
    pub total: i64,
    pub completed: i64,
    pub failed: i64,
}

fn default_private() -> String {
    "private".to_string()
}
fn default_unset() -> String {
    "not_made_for_kids".to_string()
}
fn default_optional() -> String {
    "optional".to_string()
}
fn default_manual_confirm() -> String {
    "manual_confirmation".to_string()
}
fn default_true() -> bool {
    true
}
fn default_one() -> i64 {
    1
}
fn default_three() -> i64 {
    3
}
fn default_altered_content() -> String {
    "unset".to_string()
}
fn default_replace() -> String {
    "replace".to_string()
}
