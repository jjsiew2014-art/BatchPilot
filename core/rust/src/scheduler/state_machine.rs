use serde::{Deserialize, Serialize};
use std::fmt;
use std::str::FromStr;

/// Authoritative 11-state lifecycle for Phase 3 scheduled publications.
/// NOTE: None of these states means YouTube has uploaded/published the video.
/// Real YouTube uploading belongs to Phase 4.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ScheduleStatus {
    Draft,
    Validating,
    Ready,
    Scheduled,
    Paused,
    RequiresAttention,
    Cancelled,
    ExecutionPending,
    Executing,
    ExecutionFailed,
    HandedOff,
}

impl ScheduleStatus {
    pub fn as_str(&self) -> &'static str {
        match self {
            ScheduleStatus::Draft => "draft",
            ScheduleStatus::Validating => "validating",
            ScheduleStatus::Ready => "ready",
            ScheduleStatus::Scheduled => "scheduled",
            ScheduleStatus::Paused => "paused",
            ScheduleStatus::RequiresAttention => "requires_attention",
            ScheduleStatus::Cancelled => "cancelled",
            ScheduleStatus::ExecutionPending => "execution_pending",
            ScheduleStatus::Executing => "executing",
            ScheduleStatus::ExecutionFailed => "execution_failed",
            ScheduleStatus::HandedOff => "handed_off",
        }
    }

    pub fn is_active(&self) -> bool {
        !matches!(self, ScheduleStatus::Cancelled | ScheduleStatus::HandedOff)
    }
}

impl fmt::Display for ScheduleStatus {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

impl FromStr for ScheduleStatus {
    type Err = String;

    fn from_str(s: &str) -> Result<Self, Self::Err> {
        match s.trim().to_ascii_lowercase().as_str() {
            "draft" => Ok(ScheduleStatus::Draft),
            "validating" => Ok(ScheduleStatus::Validating),
            "ready" => Ok(ScheduleStatus::Ready),
            "scheduled" => Ok(ScheduleStatus::Scheduled),
            "paused" => Ok(ScheduleStatus::Paused),
            "requires_attention" => Ok(ScheduleStatus::RequiresAttention),
            "cancelled" => Ok(ScheduleStatus::Cancelled),
            "execution_pending" => Ok(ScheduleStatus::ExecutionPending),
            "executing" => Ok(ScheduleStatus::Executing),
            "execution_failed" => Ok(ScheduleStatus::ExecutionFailed),
            "handed_off" => Ok(ScheduleStatus::HandedOff),
            other => Err(format!("Unknown schedule status: '{other}'")),
        }
    }
}

/// Validates legal Phase 3 schedule state transitions.
pub fn can_transition_schedule(from: ScheduleStatus, to: ScheduleStatus) -> bool {
    use ScheduleStatus::*;
    if from == to {
        return true;
    }
    match from {
        Draft => matches!(to, Validating | Scheduled | Ready | RequiresAttention | Cancelled),
        Validating => matches!(to, Ready | Scheduled | RequiresAttention | Cancelled | Draft),
        Ready => matches!(
            to,
            Validating | Scheduled | Paused | RequiresAttention | ExecutionPending | Cancelled
        ),
        Scheduled => matches!(
            to,
            Validating | Ready | Paused | RequiresAttention | ExecutionPending | Cancelled
        ),
        Paused => matches!(to, Scheduled | Validating | Ready | RequiresAttention | Cancelled),
        RequiresAttention => matches!(to, Validating | Scheduled | Ready | Paused | Cancelled | HandedOff),
        ExecutionPending => matches!(
            to,
            Executing | HandedOff | RequiresAttention | ExecutionFailed | Paused | Cancelled | Scheduled
        ),
        Executing => matches!(to, HandedOff | ExecutionFailed | RequiresAttention),
        ExecutionFailed => matches!(
            to,
            Validating | Scheduled | Ready | ExecutionPending | RequiresAttention | Cancelled
        ),
        HandedOff => false,
        Cancelled => matches!(to, Draft | Scheduled | Validating),
    }
}

pub fn validate_schedule_transition(
    from: ScheduleStatus,
    to: ScheduleStatus,
) -> Result<ScheduleStatus, String> {
    if can_transition_schedule(from, to) {
        Ok(to)
    } else {
        Err(format!(
            "Illegal schedule state transition from '{}' to '{}'",
            from.as_str(),
            to.as_str()
        ))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn validates_legal_and_illegal_schedule_transitions() {
        assert!(validate_schedule_transition(ScheduleStatus::Draft, ScheduleStatus::Validating).is_ok());
        assert!(validate_schedule_transition(ScheduleStatus::Scheduled, ScheduleStatus::ExecutionPending).is_ok());
        assert!(validate_schedule_transition(ScheduleStatus::ExecutionPending, ScheduleStatus::HandedOff).is_ok());
        assert!(validate_schedule_transition(ScheduleStatus::HandedOff, ScheduleStatus::Scheduled).is_err());
        assert!(validate_schedule_transition(ScheduleStatus::Draft, ScheduleStatus::HandedOff).is_err());
    }
}
