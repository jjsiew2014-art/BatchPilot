use serde::{Deserialize, Serialize};
use sqlx::FromRow;

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct ScheduleRecord {
    pub id: String,
    pub name: String,
    pub channel_id: String,
    pub channel_name: Option<String>,
    pub task_id: Option<String>,
    pub scheduled_at: String,
    pub timezone: String,
    pub status: String,
    pub notes: String,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct CreateScheduleInput {
    pub name: String,
    pub channel_id: String,
    pub task_id: Option<String>,
    pub scheduled_at: String,
    #[serde(default = "default_utc")]
    pub timezone: String,
    #[serde(default = "default_active")]
    pub status: String,
    #[serde(default)]
    pub notes: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct UpdateScheduleInput {
    pub id: String,
    pub name: Option<String>,
    pub scheduled_at: Option<String>,
    pub timezone: Option<String>,
    pub status: Option<String>,
    pub notes: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct SchedulerRuleRecord {
    pub id: String,
    pub channel_id: String,
    pub rule_name: String,
    pub max_per_day: i64,
    pub min_interval_minutes: i64,
    pub window_start_utc: String,
    pub window_end_utc: String,
    pub is_enabled: bool,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Deserialize)]
pub struct CreateSchedulerRuleInput {
    pub channel_id: String,
    pub rule_name: String,
    #[serde(default = "default_max_per_day")]
    pub max_per_day: i64,
    #[serde(default = "default_min_interval")]
    pub min_interval_minutes: i64,
    #[serde(default = "default_win_start")]
    pub window_start_utc: String,
    #[serde(default = "default_win_end")]
    pub window_end_utc: String,
    #[serde(default = "default_true")]
    pub is_enabled: bool,
}

fn default_utc() -> String {
    "UTC".to_string()
}
fn default_active() -> String {
    "active".to_string()
}
fn default_max_per_day() -> i64 {
    5
}
fn default_min_interval() -> i64 {
    60
}
fn default_win_start() -> String {
    "00:00".to_string()
}
fn default_win_end() -> String {
    "23:59".to_string()
}
fn default_true() -> bool {
    true
}
