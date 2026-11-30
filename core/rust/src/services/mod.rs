pub mod ai_provider_service;
pub mod batch_job_service;
pub mod caption_service;
pub mod channel_service;
pub mod dashboard_service;
pub mod description_service;
pub mod description_v2_service;
pub mod prompt_service;
pub mod report_service;
pub mod settings_service;
pub mod task_service;
pub mod video_service;
pub mod writing_profile_service;

use crate::config::AppPaths;
use crate::database::Database;
use crate::events::EventBus;
use crate::state_machine::StateMachineError;
use thiserror::Error;

#[derive(Clone)]
pub struct AppContext {
    pub db: Database,
    pub paths: AppPaths,
    pub events: EventBus,
}

impl AppContext {
    pub fn new(db: Database, paths: AppPaths, events: EventBus) -> Self {
        Self { db, paths, events }
    }
}

#[derive(Debug, Error)]
pub enum ServiceError {
    #[error("{0}")]
    Validation(String),
    #[error("{0}")]
    NotFound(String),
    #[error("{0}")]
    Conflict(String),
    #[error("{0}")]
    SecurityViolation(String),
    #[error("{0}")]
    StateMachine(#[from] StateMachineError),
    #[error("Database error: {0}")]
    Database(#[from] sqlx::Error),
    #[error("I/O error: {0}")]
    Io(#[from] std::io::Error),
}

impl ServiceError {
    pub fn code(&self) -> &'static str {
        match self {
            ServiceError::Validation(_) => "VALIDATION_ERROR",
            ServiceError::NotFound(_) => "NOT_FOUND",
            ServiceError::Conflict(_) => "CONFLICT",
            ServiceError::SecurityViolation(_) => "SECURITY_VIOLATION",
            ServiceError::StateMachine(_) => "ILLEGAL_STATE_TRANSITION",
            ServiceError::Database(_) => "DATABASE_ERROR",
            ServiceError::Io(_) => "IO_ERROR",
        }
    }
}
