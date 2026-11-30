pub mod description_state;
pub use description_state::{validate_description_transition, DescriptionStatus};

use serde::{Deserialize, Serialize};
use std::fmt;
use std::str::FromStr;
use thiserror::Error;

/// Central task lifecycle states enforced by the Rust Core Engine.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TaskState {
    Imported,
    Validating,
    Ready,
    Scheduled,
    Pending,
    Uploading,
    Paused,
    Processing,
    Completed,
    Failed,
    Cancelled,
    RequiresAttention,
}

impl TaskState {
    pub fn as_str(&self) -> &'static str {
        match self {
            TaskState::Imported => "imported",
            TaskState::Validating => "validating",
            TaskState::Ready => "ready",
            TaskState::Scheduled => "scheduled",
            TaskState::Pending => "pending",
            TaskState::Uploading => "uploading",
            TaskState::Paused => "paused",
            TaskState::Processing => "processing",
            TaskState::Completed => "completed",
            TaskState::Failed => "failed",
            TaskState::Cancelled => "cancelled",
            TaskState::RequiresAttention => "requires_attention",
        }
    }

    pub fn is_terminal(&self) -> bool {
        matches!(self, TaskState::Completed | TaskState::Cancelled)
    }

    pub fn is_active_execution(&self) -> bool {
        matches!(self, TaskState::Uploading | TaskState::Processing)
    }
}

impl fmt::Display for TaskState {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

#[derive(Debug, Error)]
pub enum StateMachineError {
    #[error("unknown task state: '{0}'")]
    UnknownState(String),
    #[error("illegal task state transition from '{from}' to '{to}'")]
    IllegalTransition { from: TaskState, to: TaskState },
}

impl FromStr for TaskState {
    type Err = StateMachineError;

    fn from_str(s: &str) -> Result<Self, Self::Err> {
        match s.trim().to_lowercase().as_str() {
            "imported" => Ok(TaskState::Imported),
            "validating" => Ok(TaskState::Validating),
            "ready" => Ok(TaskState::Ready),
            "scheduled" => Ok(TaskState::Scheduled),
            "pending" => Ok(TaskState::Pending),
            "uploading" => Ok(TaskState::Uploading),
            "paused" => Ok(TaskState::Paused),
            "processing" => Ok(TaskState::Processing),
            "completed" => Ok(TaskState::Completed),
            "failed" => Ok(TaskState::Failed),
            "cancelled" => Ok(TaskState::Cancelled),
            "requires_attention" => Ok(TaskState::RequiresAttention),
            other => Err(StateMachineError::UnknownState(other.to_string())),
        }
    }
}

/// Validates whether transitioning from `from` to `to` is permitted.
pub fn can_transition(from: TaskState, to: TaskState) -> bool {
    use TaskState::*;
    if from == to {
        return false;
    }
    match from {
        Imported => matches!(to, Validating | Ready | Pending | Cancelled | Failed),
        Validating => matches!(to, Ready | Failed | RequiresAttention | Cancelled),
        Ready => matches!(to, Scheduled | Pending | Uploading | Cancelled | RequiresAttention),
        Scheduled => matches!(to, Pending | Ready | Paused | Cancelled | RequiresAttention),
        Pending => matches!(to, Uploading | Scheduled | Paused | Cancelled | Failed | RequiresAttention),
        Uploading => matches!(to, Processing | Completed | Paused | Failed | Cancelled | RequiresAttention),
        Paused => matches!(to, Pending | Scheduled | Ready | Uploading | Cancelled),
        Processing => matches!(to, Completed | Failed | RequiresAttention | Cancelled),
        Failed => matches!(to, Pending | Ready | Scheduled | Cancelled),
        RequiresAttention => matches!(to, Ready | Pending | Scheduled | Cancelled | Failed),
        Completed => false,
        Cancelled => matches!(to, Pending | Ready),
    }
}

/// Validate a transition and return the target state or a structured `IllegalTransition` error.
pub fn validate_transition(from: TaskState, to: TaskState) -> Result<TaskState, StateMachineError> {
    if can_transition(from, to) {
        Ok(to)
    } else {
        Err(StateMachineError::IllegalTransition { from, to })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn legal_happy_path_transitions() {
        assert!(validate_transition(TaskState::Imported, TaskState::Validating).is_ok());
        assert!(validate_transition(TaskState::Validating, TaskState::Ready).is_ok());
        assert!(validate_transition(TaskState::Ready, TaskState::Scheduled).is_ok());
        assert!(validate_transition(TaskState::Scheduled, TaskState::Pending).is_ok());
        assert!(validate_transition(TaskState::Pending, TaskState::Uploading).is_ok());
        assert!(validate_transition(TaskState::Uploading, TaskState::Processing).is_ok());
        assert!(validate_transition(TaskState::Processing, TaskState::Completed).is_ok());
    }

    #[test]
    fn illegal_transitions_rejected() {
        assert!(validate_transition(TaskState::Completed, TaskState::Uploading).is_err());
        assert!(validate_transition(TaskState::Completed, TaskState::Pending).is_err());
        assert!(validate_transition(TaskState::Imported, TaskState::Completed).is_err());
        assert!(validate_transition(TaskState::Pending, TaskState::Pending).is_err());
    }
}
