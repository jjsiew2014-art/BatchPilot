use serde::{Deserialize, Serialize};
use sqlx::FromRow;

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct TagTemplateRecord {
    pub id: String,
    pub name: String,
    pub channel_id: Option<String>,
    pub tags_json: String,
    pub notes: String,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct CreateTagTemplateInput {
    pub name: String,
    pub channel_id: Option<String>,
    pub tags: Vec<String>,
    #[serde(default)]
    pub notes: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct UpdateTagTemplateInput {
    pub id: String,
    pub name: Option<String>,
    pub channel_id: Option<String>,
    pub tags: Option<Vec<String>>,
    pub notes: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct ChannelPlaylistRecord {
    pub id: String,
    pub channel_id: String,
    pub youtube_playlist_id: Option<String>,
    pub title: String,
    pub visibility: String,
    pub source: String,
    #[serde(default)]
    pub sort_order: i64,
    pub last_synced_at: String,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct UpsertPlaylistEntry {
    pub youtube_playlist_id: Option<String>,
    pub title: String,
    #[serde(default = "default_public")]
    pub visibility: String,
    #[serde(default = "default_studio_synced")]
    pub source: String,
    #[serde(default)]
    pub sort_order: Option<i64>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct UpsertChannelPlaylistsInput {
    pub channel_id: String,
    pub playlists: Vec<UpsertPlaylistEntry>,
    #[serde(default)]
    pub replace_synced: bool,
    #[serde(default)]
    pub prepend: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct QuickUploadDraftRecord {
    pub id: String,
    pub name: String,
    pub folder_path: String,
    pub channel_id: Option<String>,
    pub config_json: String,
    pub items_json: String,
    pub status: String,
    #[serde(default = "default_draft_kind")]
    pub kind: String,
    #[serde(default)]
    pub category: String,
    #[serde(default)]
    pub notes: String,
    #[serde(default)]
    pub is_pinned: bool,
    #[serde(default)]
    pub use_count: i64,
    #[serde(default)]
    pub last_used_at: Option<String>,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct SaveQuickUploadDraftInput {
    pub id: Option<String>,
    pub name: String,
    #[serde(default)]
    pub folder_path: String,
    pub channel_id: Option<String>,
    pub config_json: serde_json::Value,
    pub items_json: serde_json::Value,
    #[serde(default = "default_draft_status")]
    pub status: String,
    #[serde(default = "default_draft_kind")]
    pub kind: String,
    #[serde(default)]
    pub category: String,
    #[serde(default)]
    pub notes: String,
    #[serde(default)]
    pub is_pinned: Option<bool>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct ToggleDraftPinInput {
    pub id: String,
    pub is_pinned: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct QuickScanVideoItem {
    pub item_key: String,
    pub video_path: String,
    pub filename: String,
    pub normalized_stem: String,
    pub extension: String,
    pub file_size: i64,
    pub sha256: String,
    #[serde(default)]
    pub duration_seconds: Option<f64>,
    #[serde(default)]
    pub width: Option<i64>,
    #[serde(default)]
    pub height: Option<i64>,
    #[serde(default)]
    pub is_short: bool,
    pub is_stable: bool,
    pub stability_note: String,
    pub duplicate_in_library: bool,
    pub existing_video_id: Option<String>,
    pub duplicate_in_folder: bool,
    #[serde(default)]
    pub uploaded_on_channel: bool,
    #[serde(default)]
    pub queued_on_channel: bool,
    #[serde(default = "default_none_status")]
    pub channel_upload_status: String, // none | uploaded | queued | failed_previously
    #[serde(default)]
    pub uploaded_channel_names: Vec<String>,
    pub status: String, // READY | WARNING | INVALID | DUPLICATE
    pub warnings: Vec<String>,
    pub errors: Vec<String>,
    pub matched_thumbnail: Option<String>,
    pub thumbnail_candidates: Vec<String>,
    pub thumbnail_ambiguous: bool,
    pub matched_txt: Option<String>,
    pub txt_candidates: Vec<String>,
    pub txt_ambiguous: bool,
    pub txt_content_preview: String,
    pub txt_full_content: String,
    pub txt_char_count: usize,
    pub matched_srt: Option<String>,
    pub srt_candidates: Vec<String>,
    pub srt_ambiguous: bool,
    pub srt_valid: bool,
    pub srt_cue_count: usize,
    pub srt_preview: String,
    pub srt_language_hint: Option<String>,
    pub srt_error: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct QuickScanSummary {
    pub folder_path: String,
    pub total_files_enumerated: usize,
    pub videos_found: usize,
    pub thumbnails_matched: usize,
    pub txt_matched: usize,
    pub srt_matched: usize,
    pub duplicates_count: usize,
    pub ambiguous_count: usize,
    pub warnings_count: usize,
    pub invalid_count: usize,
    pub unsupported_files: Vec<String>,
    pub ignored_temp_files: Vec<String>,
    pub items: Vec<QuickScanVideoItem>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct QuickScheduleItemInput {
    pub item_key: String,
    pub title: String,
    pub video_id: Option<String>,
    pub manual_date: Option<String>,
    pub manual_time: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct PreviewQuickBatchScheduleInput {
    pub channel_id: String,
    pub timezone: Option<String>,
    pub items: Vec<QuickScheduleItemInput>,
    #[serde(default)]
    pub publishing_dates: Vec<String>,
    pub start_date: Option<String>,
    pub end_date: Option<String>,
    #[serde(default = "default_first_time")]
    pub first_time: String,
    #[serde(default = "default_interval_min")]
    pub interval_minutes: i64,
    #[serde(default = "default_max_per_day")]
    pub max_per_day: i64,
    #[serde(default = "default_window_start")]
    pub window_start: String,
    #[serde(default = "default_window_end")]
    pub window_end: String,
    #[serde(default)]
    pub allow_past: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct QuickSchedulePreviewRow {
    pub item_key: String,
    pub title: String,
    pub channel_id: String,
    pub channel_name: String,
    pub publication_date: String,
    pub publication_time: String,
    pub local_datetime: String,
    pub utc_rfc3339: String,
    pub timezone: String,
    pub visibility: String,
    pub schedule_status: String, // READY | WARNING | CONFLICT | PAST_TIME | UNSCHEDULED
    pub is_manual_override: bool,
    pub dst_note: Option<String>,
    pub warnings: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct QuickSchedulePreviewResult {
    pub valid_count: usize,
    pub conflict_count: usize,
    pub unscheduled_count: usize,
    pub days_used: usize,
    pub timezone: String,
    pub rows: Vec<QuickSchedulePreviewRow>,
    pub unscheduled_items: Vec<String>,
    pub errors: Vec<String>,
    pub warnings: Vec<String>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct QuickSubmitItemInput {
    pub item_key: String,
    pub video_path: String,
    pub title: String,
    #[serde(default)]
    pub description: String,
    #[serde(default = "default_desc_src")]
    pub description_source: String, // txt | template | approved | custom
    pub template_id: Option<String>,
    pub description_version_id: Option<String>,
    pub thumbnail_path: Option<String>,
    pub audience_setting: Option<String>,
    pub tags: Option<Vec<String>>,
    pub playlist_name: Option<String>,
    #[serde(default)]
    pub playlist_names: Option<Vec<String>>,
    #[serde(default)]
    pub subtitle_enabled: bool,
    pub subtitle_path: Option<String>,
    #[serde(default)]
    pub subtitle_language: String,
    #[serde(default = "default_private")]
    pub visibility: String,
    pub scheduled_publish_utc: Option<String>,
    pub scheduled_timezone: Option<String>,
    pub scheduled_local_datetime: Option<String>,
    #[serde(default)]
    pub set_as_premiere: bool,
    #[serde(default = "default_altered_content")]
    pub altered_content: String,
    #[serde(default)]
    pub is_simulated: bool,
    #[serde(default)]
    pub allow_reupload: bool,
}

#[derive(Debug, Clone, Deserialize)]
pub struct SubmitQuickBatchInput {
    pub quick_batch_id: String,
    pub channel_id: String,
    pub draft_id: Option<String>,
    #[serde(default)]
    pub auto_upload_enabled: bool,
    #[serde(default)]
    pub auto_upload_at_utc: Option<String>,
    #[serde(default)]
    pub auto_upload_timezone: Option<String>,
    #[serde(default)]
    pub cooldown_min_sec: Option<f64>,
    #[serde(default)]
    pub cooldown_max_sec: Option<f64>,
    pub items: Vec<QuickSubmitItemInput>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct CheckChannelDuplicateItemInput {
    pub item_key: String,
    pub video_path: String,
    pub file_size: i64,
    #[serde(default)]
    pub sha256: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct CheckChannelDuplicatesInput {
    pub channel_id: Option<String>,
    pub items: Vec<CheckChannelDuplicateItemInput>,
}

#[derive(Debug, Clone, Serialize)]
pub struct CheckChannelDuplicateItemResult {
    pub item_key: String,
    pub sha256: String,
    pub duplicate_in_library: bool,
    pub existing_video_id: Option<String>,
    pub uploaded_on_channel: bool,
    pub queued_on_channel: bool,
    pub channel_upload_status: String,
    pub uploaded_channel_names: Vec<String>,
    pub warning_message: Option<String>,
}

fn default_none_status() -> String {
    "none".to_string()
}

fn default_public() -> String {
    "public".to_string()
}
fn default_studio_synced() -> String {
    "studio_synced".to_string()
}
fn default_draft_status() -> String {
    "draft".to_string()
}
fn default_draft_kind() -> String {
    "draft".to_string()
}
fn default_first_time() -> String {
    "10:00".to_string()
}
fn default_interval_min() -> i64 {
    120
}
fn default_max_per_day() -> i64 {
    4
}
fn default_window_start() -> String {
    "00:00".to_string()
}
fn default_window_end() -> String {
    "23:59".to_string()
}
fn default_desc_src() -> String {
    "txt".to_string()
}
fn default_private() -> String {
    "private".to_string()
}
fn default_altered_content() -> String {
    "unset".to_string()
}
