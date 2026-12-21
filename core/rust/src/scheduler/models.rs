use serde::{Deserialize, Serialize};
use sqlx::FromRow;
use std::collections::BTreeMap;

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct ChannelScheduleProfile {
    pub id: String,
    pub channel_id: String,
    pub timezone: String,
    pub allowed_days_json: String,
    pub preferred_times_json: String,
    pub max_per_day: i64,
    pub max_per_week: i64,
    pub min_interval_minutes: i64,
    pub blackout_dates_json: String,
    pub priority_dates_json: String,
    pub default_visibility: String,
    pub default_publishing_mode: String,
    pub dst_ambiguous_policy: String,
    pub dst_nonexistent_policy: String,
    pub require_approved_description: bool,
    pub missing_caption_policy: String,
    pub empty_caption_policy: String,
    pub created_at: String,
    pub updated_at: String,
}

impl ChannelScheduleProfile {
    pub fn default_for_channel(channel_id: &str, now: &str) -> Self {
        Self {
            id: String::new(),
            channel_id: channel_id.to_string(),
            timezone: "UTC".to_string(),
            allowed_days_json: "[1,2,3,4,5,6,7]".to_string(),
            preferred_times_json: r#"["12:00"]"#.to_string(),
            max_per_day: 1,
            max_per_week: 7,
            min_interval_minutes: 60,
            blackout_dates_json: "[]".to_string(),
            priority_dates_json: "[]".to_string(),
            default_visibility: "public".to_string(),
            default_publishing_mode: "scheduled".to_string(),
            dst_ambiguous_policy: "earlier".to_string(),
            dst_nonexistent_policy: "shift_forward".to_string(),
            require_approved_description: false,
            missing_caption_policy: "warning".to_string(),
            empty_caption_policy: "warning".to_string(),
            created_at: now.to_string(),
            updated_at: now.to_string(),
        }
    }

    pub fn allowed_days(&self) -> Vec<u32> {
        serde_json::from_str(&self.allowed_days_json).unwrap_or_else(|_| vec![1, 2, 3, 4, 5, 6, 7])
    }

    pub fn preferred_times(&self) -> Vec<String> {
        let mut times: Vec<String> =
            serde_json::from_str(&self.preferred_times_json).unwrap_or_else(|_| vec!["12:00".to_string()]);
        if times.is_empty() {
            times.push("12:00".to_string());
        }
        times
    }

    pub fn blackout_dates(&self) -> Vec<String> {
        serde_json::from_str(&self.blackout_dates_json).unwrap_or_default()
    }

    pub fn priority_dates(&self) -> Vec<String> {
        serde_json::from_str(&self.priority_dates_json).unwrap_or_default()
    }
}

#[derive(Debug, Clone, Deserialize)]
pub struct UpsertChannelScheduleProfileInput {
    pub channel_id: String,
    #[serde(default = "default_utc")]
    pub timezone: String,
    #[serde(default = "default_allowed_days")]
    pub allowed_days: Vec<u32>,
    #[serde(default = "default_times")]
    pub preferred_times: Vec<String>,
    #[serde(default = "default_one")]
    pub max_per_day: i64,
    #[serde(default = "default_seven")]
    pub max_per_week: i64,
    #[serde(default = "default_day_mins")]
    pub min_interval_minutes: i64,
    #[serde(default)]
    pub blackout_dates: Vec<String>,
    #[serde(default)]
    pub priority_dates: Vec<String>,
    #[serde(default = "default_public")]
    pub default_visibility: String,
    #[serde(default = "default_scheduled_mode")]
    pub default_publishing_mode: String,
    #[serde(default = "default_earlier")]
    pub dst_ambiguous_policy: String,
    #[serde(default = "default_shift_forward")]
    pub dst_nonexistent_policy: String,
    #[serde(default = "default_true")]
    pub require_approved_description: bool,
    #[serde(default = "default_warning")]
    pub missing_caption_policy: String,
    #[serde(default = "default_warning")]
    pub empty_caption_policy: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct ScheduledPublicationRecord {
    pub id: String,
    pub video_id: String,
    pub channel_id: String,
    pub plan_id: Option<String>,
    pub rule_id: Option<String>,
    pub description_id: Option<String>,
    pub description_version_id: Option<String>,
    pub title: String,
    pub visibility: String,
    pub publishing_mode: String,
    pub scheduled_at_utc: String,
    pub timezone: String,
    pub intended_local_datetime: String,
    pub dst_resolution_note: Option<String>,
    pub status: String,
    pub validation_status: String,
    pub is_manually_modified: bool,
    pub allow_duplicate_nonce: String,
    pub lock_owner: Option<String>,
    pub locked_at: Option<String>,
    pub last_validated_at: Option<String>,
    pub due_detected_at: Option<String>,
    pub notes: String,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct ScheduledPublicationView {
    pub id: String,
    pub video_id: String,
    pub video_filename: String,
    pub video_file_path: String,
    pub channel_id: String,
    pub channel_name: String,
    pub plan_id: Option<String>,
    pub rule_id: Option<String>,
    pub description_id: Option<String>,
    pub description_version_id: Option<String>,
    pub description_status: String,
    pub title: String,
    pub visibility: String,
    pub publishing_mode: String,
    pub scheduled_at_utc: String,
    pub timezone: String,
    pub intended_local_datetime: String,
    pub dst_resolution_note: Option<String>,
    pub status: String,
    pub validation_status: String,
    pub is_manually_modified: bool,
    pub conflict_count: i64,
    pub blocked_conflict_count: i64,
    #[serde(default)]
    pub linked_upload_task_id: Option<String>,
    #[serde(default)]
    pub linked_upload_stage: Option<String>,
    #[serde(default)]
    pub youtube_video_url: Option<String>,
    pub notes: String,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct ScheduleConflictRecord {
    pub id: String,
    pub publication_id: String,
    pub conflict_code: String,
    pub severity: String,
    pub message: String,
    pub suggested_resolution: Option<String>,
    pub is_resolved: bool,
    pub resolved_at: Option<String>,
    pub created_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct ScheduleValidationRecord {
    pub id: String,
    pub publication_id: String,
    pub check_group: String,
    pub validation_code: String,
    pub severity: String,
    pub message: String,
    pub video_id: String,
    pub channel_id: String,
    pub suggested_resolution: Option<String>,
    pub checked_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ValidationOutcome {
    pub overall_status: String, // "pass" | "warning" | "blocked"
    pub checks: Vec<ScheduleValidationRecord>,
    pub conflicts: Vec<ScheduleConflictRecord>,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct PublishingPlanRecord {
    pub id: String,
    pub name: String,
    pub strategy: String,
    pub start_date: String,
    pub end_date: String,
    pub timezone: String,
    pub total_items: i64,
    pub created_items: i64,
    pub rejected_items: i64,
    pub status: String,
    pub notes: String,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct RecurringRuleRecord {
    pub id: String,
    pub name: String,
    pub channel_id: String,
    pub channel_name: Option<String>,
    pub pattern_type: String,
    pub weekdays_json: String,
    pub times_json: String,
    pub day_time_map_json: String,
    pub start_date: String,
    pub end_date: Option<String>,
    pub timezone: String,
    pub max_per_day: i64,
    pub max_per_week: i64,
    pub min_interval_minutes: i64,
    pub planning_horizon_days: i64,
    pub blackout_dates_json: String,
    pub is_enabled: bool,
    pub last_generated_at: Option<String>,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct ScheduleTemplateRecord {
    pub id: String,
    pub name: String,
    pub description: String,
    pub config_json: String,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct ScheduleExecutionLogRecord {
    pub id: String,
    pub publication_id: String,
    pub event_type: String,
    pub from_status: Option<String>,
    pub to_status: Option<String>,
    pub message: String,
    pub details_json: String,
    pub created_at: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct CreatePublicationInput {
    pub video_id: String,
    pub channel_id: String,
    pub title: Option<String>,
    pub local_datetime: Option<String>, // YYYY-MM-DDTHH:MM or YYYY-MM-DDTHH:MM:SS
    pub scheduled_at_utc: Option<String>,
    pub timezone: Option<String>,
    pub visibility: Option<String>,
    pub publishing_mode: Option<String>,
    #[serde(default)]
    pub notes: String,
    #[serde(default)]
    pub allow_duplicate: bool,
    #[serde(default)]
    pub force_save_with_warnings: bool,
}

#[derive(Debug, Clone, Deserialize)]
pub struct UpdatePublicationInput {
    pub id: String,
    pub channel_id: Option<String>,
    pub title: Option<String>,
    pub local_datetime: Option<String>,
    pub scheduled_at_utc: Option<String>,
    pub timezone: Option<String>,
    pub visibility: Option<String>,
    pub publishing_mode: Option<String>,
    pub notes: Option<String>,
    #[serde(default)]
    pub allow_blocked_override: bool,
}

#[derive(Debug, Clone, Deserialize)]
pub struct CustomChannelRuleOverride {
    pub channel_id: String,
    pub timezone: Option<String>,
    pub allowed_days: Option<Vec<u32>>,
    pub preferred_times: Option<Vec<String>>,
    pub max_per_day: Option<i64>,
    pub max_per_week: Option<i64>,
    pub min_interval_minutes: Option<i64>,
    pub blackout_dates: Option<Vec<String>>,
    pub priority_dates: Option<Vec<String>>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct BulkScheduleRequest {
    #[serde(default = "default_plan_name")]
    pub plan_name: String,
    pub video_ids: Vec<String>,
    pub channel_ids: Vec<String>,
    pub start_date: String,
    pub end_date: String,
    #[serde(default = "default_start_time")]
    pub start_time: String,
    #[serde(default = "default_utc")]
    pub timezone: String,
    #[serde(default = "default_strategy")]
    pub strategy: String, // "sequential" | "round_robin" | "custom_rules"
    pub allowed_days: Option<Vec<u32>>,
    pub preferred_times: Option<Vec<String>>,
    pub max_per_day: Option<i64>,
    pub max_per_week: Option<i64>,
    pub min_interval_minutes: Option<i64>,
    #[serde(default)]
    pub blackout_dates: Vec<String>,
    #[serde(default)]
    pub priority_dates: Vec<String>,
    #[serde(default)]
    pub channel_overrides: Vec<CustomChannelRuleOverride>,
    #[serde(default)]
    pub allow_duplicate: bool,
    #[serde(default)]
    pub allow_partial: bool,
    #[serde(default)]
    pub notes: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BulkPreviewItem {
    pub index: usize,
    pub video_id: String,
    pub video_filename: String,
    pub channel_id: String,
    pub channel_name: String,
    pub scheduled_date: String,
    pub scheduled_time: String,
    pub scheduled_at_utc: String,
    pub intended_local_datetime: String,
    pub timezone: String,
    pub dst_resolution_note: Option<String>,
    pub description_status: String,
    pub validation_status: String,
    pub conflict_status: String,
    pub conflicts: Vec<ScheduleConflictRecord>,
    pub validation_checks: Vec<ScheduleValidationRecord>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BulkSchedulePreview {
    pub plan_name: String,
    pub strategy: String,
    pub start_date: String,
    pub end_date: String,
    pub timezone: String,
    pub total_videos: usize,
    pub total_tasks: usize,
    pub channel_count: usize,
    pub first_scheduled_utc: Option<String>,
    pub last_scheduled_utc: Option<String>,
    pub total_days_required: i64,
    pub conflict_count: usize,
    pub warning_count: usize,
    pub blocked_count: usize,
    pub items: Vec<BulkPreviewItem>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BulkConfirmResult {
    pub plan: PublishingPlanRecord,
    pub created: Vec<ScheduledPublicationView>,
    pub rejected: Vec<BulkPreviewItem>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct CreateRecurringRuleInput {
    pub name: String,
    pub channel_id: String,
    pub pattern_type: String,
    #[serde(default = "default_mwf")]
    pub weekdays: Vec<u32>,
    #[serde(default = "default_times")]
    pub times: Vec<String>,
    #[serde(default)]
    pub day_time_map: BTreeMap<String, Vec<String>>,
    pub start_date: String,
    pub end_date: Option<String>,
    #[serde(default = "default_utc")]
    pub timezone: String,
    #[serde(default = "default_one")]
    pub max_per_day: i64,
    #[serde(default = "default_seven")]
    pub max_per_week: i64,
    #[serde(default = "default_hour")]
    pub min_interval_minutes: i64,
    #[serde(default = "default_horizon")]
    pub planning_horizon_days: i64,
    #[serde(default)]
    pub blackout_dates: Vec<String>,
    #[serde(default)]
    pub exception_dates: Vec<String>,
    #[serde(default = "default_true")]
    pub is_enabled: bool,
}

#[derive(Debug, Clone, Deserialize)]
pub struct UpdateRecurringRuleInput {
    pub id: String,
    pub name: Option<String>,
    pub pattern_type: Option<String>,
    pub weekdays: Option<Vec<u32>>,
    pub times: Option<Vec<String>>,
    pub day_time_map: Option<BTreeMap<String, Vec<String>>>,
    pub start_date: Option<String>,
    pub end_date: Option<Option<String>>,
    pub timezone: Option<String>,
    pub max_per_day: Option<i64>,
    pub max_per_week: Option<i64>,
    pub min_interval_minutes: Option<i64>,
    pub planning_horizon_days: Option<i64>,
    pub blackout_dates: Option<Vec<String>>,
    pub is_enabled: Option<bool>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ScheduleReportSummary {
    pub generated_at: String,
    pub total_publications: i64,
    pub upcoming_count: i64,
    pub ready_count: i64,
    pub execution_pending_count: i64,
    pub requires_attention_count: i64,
    pub paused_count: i64,
    pub cancelled_count: i64,
    pub unresolved_conflicts: i64,
    pub failed_validations: i64,
    pub by_day: Vec<BucketCount>,
    pub by_week: Vec<BucketCount>,
    pub by_month: Vec<BucketCount>,
    pub by_channel: Vec<ChannelScheduleSummary>,
    pub upcoming: Vec<ScheduledPublicationView>,
    pub conflicts: Vec<ScheduleConflictRecord>,
    pub failed_items: Vec<ScheduledPublicationView>,
    pub cancelled_items: Vec<ScheduledPublicationView>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BucketCount {
    pub bucket: String,
    pub count: i64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ChannelScheduleSummary {
    pub channel_id: String,
    pub channel_name: String,
    pub total: i64,
    pub scheduled: i64,
    pub ready: i64,
    pub attention: i64,
    pub cancelled: i64,
}

fn default_utc() -> String {
    "UTC".to_string()
}
fn default_allowed_days() -> Vec<u32> {
    vec![1, 2, 3, 4, 5, 6, 7]
}
fn default_mwf() -> Vec<u32> {
    vec![1, 3, 5]
}
fn default_times() -> Vec<String> {
    vec!["12:00".to_string()]
}
fn default_one() -> i64 {
    1
}
fn default_seven() -> i64 {
    7
}
fn default_day_mins() -> i64 {
    1440
}
fn default_hour() -> i64 {
    60
}
fn default_horizon() -> i64 {
    30
}
fn default_public() -> String {
    "public".to_string()
}
fn default_scheduled_mode() -> String {
    "scheduled".to_string()
}
fn default_earlier() -> String {
    "earlier".to_string()
}
fn default_shift_forward() -> String {
    "shift_forward".to_string()
}
fn default_warning() -> String {
    "warning".to_string()
}
fn default_true() -> bool {
    true
}
fn default_plan_name() -> String {
    "Bulk Publishing Plan".to_string()
}
fn default_start_time() -> String {
    "12:00".to_string()
}
fn default_strategy() -> String {
    "sequential".to_string()
}
