use crate::state_machine::StateMachineError;
use serde::{Deserialize, Serialize};
use std::fmt;
use std::str::FromStr;

/// Authoritative per-(video, channel) Description lifecycle statuses.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DescriptionStatus {
    NotGenerated,
    Generating,
    Draft,
    Approved,
    Edited,
    Failed,
}

impl DescriptionStatus {
    pub fn as_str(&self) -> &'static str {
        match self {
            DescriptionStatus::NotGenerated => "not_generated",
            DescriptionStatus::Generating => "generating",
            DescriptionStatus::Draft => "draft",
            DescriptionStatus::Approved => "approved",
            DescriptionStatus::Edited => "edited",
            DescriptionStatus::Failed => "failed",
        }
    }
}

impl fmt::Display for DescriptionStatus {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

impl FromStr for DescriptionStatus {
    type Err = StateMachineError;

    fn from_str(s: &str) -> Result<Self, Self::Err> {
        match s.trim().to_lowercase().as_str() {
            "not_generated" => Ok(DescriptionStatus::NotGenerated),
            "generating" => Ok(DescriptionStatus::Generating),
            "draft" => Ok(DescriptionStatus::Draft),
            "approved" => Ok(DescriptionStatus::Approved),
            "edited" => Ok(DescriptionStatus::Edited),
            "failed" => Ok(DescriptionStatus::Failed),
            other => Err(StateMachineError::UnknownState(other.to_string())),
        }
    }
}

/// Validates legal Description Status transitions.
/// Overwriting an `Approved` description via regeneration (`Generating` or `Draft`)
/// is forbidden unless `confirm_overwrite_approved` is explicitly `true`.
pub fn validate_description_transition(
    from: DescriptionStatus,
    to: DescriptionStatus,
    confirm_overwrite_approved: bool,
) -> Result<DescriptionStatus, String> {
    use DescriptionStatus::*;

    if from == Approved && matches!(to, Generating | Draft) && !confirm_overwrite_approved {
        return Err(
            "Cannot overwrite an approved description without explicit confirmation (confirm_overwrite_approved=true)"
                .to_string(),
        );
    }

    let allowed = match from {
        NotGenerated => matches!(to, Generating | Draft | Edited | Failed),
        Generating => matches!(to, Draft | Failed | NotGenerated | Approved | Edited),
        Draft => matches!(to, Generating | Draft | Edited | Approved | Failed | NotGenerated),
        Edited => matches!(to, Generating | Draft | Edited | Approved | Failed),
        Approved => matches!(to, Generating | Draft | Edited | Approved),
        Failed => matches!(to, Generating | Draft | Edited | NotGenerated),
    };

    if allowed {
        Ok(to)
    } else {
        Err(format!(
            "Illegal description status transition from '{}' to '{}'",
            from.as_str(),
            to.as_str()
        ))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn approved_overwrite_requires_explicit_confirmation() {
        assert!(validate_description_transition(
            DescriptionStatus::Approved,
            DescriptionStatus::Generating,
            false
        )
        .is_err());
        assert!(validate_description_transition(
            DescriptionStatus::Approved,
            DescriptionStatus::Generating,
            true
        )
        .is_ok());
    }

    #[test]
    fn cannot_jump_directly_from_not_generated_to_approved() {
        assert!(validate_description_transition(
            DescriptionStatus::NotGenerated,
            DescriptionStatus::Approved,
            false
        )
        .is_err());
    }
}
