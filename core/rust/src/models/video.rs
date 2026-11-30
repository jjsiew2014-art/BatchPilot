use serde::{Deserialize, Serialize};
use sqlx::FromRow;

#[derive(Debug, Clone, Serialize, Deserialize, FromRow)]
pub struct VideoRecord {
    pub id: String,
    pub filename: String,
    pub normalized_stem: String,
    pub file_path: String,
    pub file_size: i64,
    pub sha256: String,
    pub extension: String,
    pub duration_seconds: Option<f64>,
    pub width: Option<i64>,
    pub height: Option<i64>,
    pub format_name: Option<String>,
    pub status: String,
    pub is_missing: bool,
    pub approved_description: Option<String>,
    pub approved_title: Option<String>,
    pub imported_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct VideoView {
    #[serde(flatten)]
    pub video: VideoRecord,
    pub caption_id: Option<String>,
    pub caption_status: String,
    pub caption_filename: Option<String>,
    pub caption_preview: Option<String>,
    pub caption_full_content: Option<String>,
    pub description_status: String,
    pub duplicate_content_count: i64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DuplicateWarning {
    pub file_path: String,
    pub reason: String,
    pub existing_video_id: String,
    pub existing_file_path: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ImportFailure {
    pub file_path: String,
    pub code: String,
    pub message: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ImportSummary {
    pub batch_id: String,
    pub imported: Vec<VideoRecord>,
    pub duplicates_skipped: Vec<DuplicateWarning>,
    pub duplicate_content_warnings: Vec<DuplicateWarning>,
    pub failures: Vec<ImportFailure>,
    pub captions_matched: usize,
    pub captions_missing: usize,
    pub captions_orphan: usize,
}
