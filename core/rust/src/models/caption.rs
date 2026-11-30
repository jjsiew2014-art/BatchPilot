use serde::{Deserialize, Serialize};
use sqlx::FromRow;

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct CaptionRecord {
    pub id: String,
    pub video_id: Option<String>,
    pub filename: String,
    pub normalized_stem: String,
    pub file_path: Option<String>,
    pub encoding: String,
    pub line_ending: String,
    pub content_preview: String,
    pub full_content: String,
    pub status: String,
    pub is_manual: bool,
    pub error_message: Option<String>,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CaptionMatchReport {
    pub matched: usize,
    pub missing_caption: usize,
    pub empty_caption: usize,
    pub invalid_caption: usize,
    pub orphan_caption: usize,
    pub manually_assigned: usize,
    pub captions: Vec<CaptionRecord>,
}
