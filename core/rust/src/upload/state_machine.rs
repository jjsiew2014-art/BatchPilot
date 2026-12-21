use serde::{Deserialize, Serialize};
use std::fmt;
use std::str::FromStr;

/// Authoritative 15-stage Phase 4 upload execution lifecycle owned by Rust Core.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum UploadStage {
    Queued,
    Preparing,
    BrowserStarting,
    Authenticating,
    Uploading,
    Processing,
    DetailsSaving,
    ThumbnailSaving,
    VisibilityConfiguring,
    AwaitingConfirmation,
    Verifying,
    Completed,
    Failed,
    RequiresAttention,
    Cancelled,
}

impl UploadStage {
    pub fn as_str(&self) -> &'static str {
        match self {
            UploadStage::Queued => "queued",
            UploadStage::Preparing => "preparing",
            UploadStage::BrowserStarting => "browser_starting",
            UploadStage::Authenticating => "authenticating",
            UploadStage::Uploading => "uploading",
            UploadStage::Processing => "processing",
            UploadStage::DetailsSaving => "details_saving",
            UploadStage::ThumbnailSaving => "thumbnail_saving",
            UploadStage::VisibilityConfiguring => "visibility_configuring",
            UploadStage::AwaitingConfirmation => "awaiting_confirmation",
            UploadStage::Verifying => "verifying",
            UploadStage::Completed => "completed",
            UploadStage::Failed => "failed",
            UploadStage::RequiresAttention => "requires_attention",
            UploadStage::Cancelled => "cancelled",
        }
    }

    /// Maps granular Phase 4 stage to backward-compatible Phase 1 `upload_tasks.state`.
    pub fn to_coarse_task_state(&self) -> &'static str {
        match self {
            UploadStage::Queued => "pending",
            UploadStage::Preparing => "validating",
            UploadStage::BrowserStarting | UploadStage::Authenticating | UploadStage::Uploading => {
                "uploading"
            }
            UploadStage::Processing
            | UploadStage::DetailsSaving
            | UploadStage::ThumbnailSaving
            | UploadStage::VisibilityConfiguring
            | UploadStage::Verifying => "processing",
            UploadStage::AwaitingConfirmation => "paused",
            UploadStage::Completed => "completed",
            UploadStage::Failed => "failed",
            UploadStage::RequiresAttention => "requires_attention",
            UploadStage::Cancelled => "cancelled",
        }
    }

    pub fn is_active(&self) -> bool {
        matches!(
            self,
            UploadStage::Preparing
                | UploadStage::BrowserStarting
                | UploadStage::Authenticating
                | UploadStage::Uploading
                | UploadStage::Processing
                | UploadStage::DetailsSaving
                | UploadStage::ThumbnailSaving
                | UploadStage::VisibilityConfiguring
                | UploadStage::Verifying
        )
    }

    pub fn is_terminal(&self) -> bool {
        matches!(self, UploadStage::Completed | UploadStage::Cancelled)
    }

    /// Whether a failure in this stage may have already initiated a remote YouTube upload.
    pub fn may_have_remote_upload(&self) -> bool {
        matches!(
            self,
            UploadStage::Uploading
                | UploadStage::Processing
                | UploadStage::DetailsSaving
                | UploadStage::ThumbnailSaving
                | UploadStage::VisibilityConfiguring
                | UploadStage::AwaitingConfirmation
                | UploadStage::Verifying
        )
    }
}

impl fmt::Display for UploadStage {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

impl FromStr for UploadStage {
    type Err = String;

    fn from_str(s: &str) -> Result<Self, Self::Err> {
        match s.trim().to_ascii_lowercase().as_str() {
            "queued" => Ok(UploadStage::Queued),
            "preparing" => Ok(UploadStage::Preparing),
            "browser_starting" => Ok(UploadStage::BrowserStarting),
            "authenticating" => Ok(UploadStage::Authenticating),
            "uploading" => Ok(UploadStage::Uploading),
            "processing" => Ok(UploadStage::Processing),
            "details_saving" => Ok(UploadStage::DetailsSaving),
            "thumbnail_saving" => Ok(UploadStage::ThumbnailSaving),
            "visibility_configuring" => Ok(UploadStage::VisibilityConfiguring),
            "awaiting_confirmation" => Ok(UploadStage::AwaitingConfirmation),
            "verifying" => Ok(UploadStage::Verifying),
            "completed" => Ok(UploadStage::Completed),
            "failed" => Ok(UploadStage::Failed),
            "requires_attention" => Ok(UploadStage::RequiresAttention),
            "cancelled" => Ok(UploadStage::Cancelled),
            other => Err(format!("Unknown Phase 4 upload stage: '{other}'")),
        }
    }
}

/// Validates legal transitions between Phase 4 upload stages.
pub fn can_transition_stage(from: UploadStage, to: UploadStage) -> bool {
    use UploadStage::*;
    if from == to {
        return true;
    }
    match from {
        Queued => matches!(to, Preparing | RequiresAttention | Failed | Cancelled),
        Preparing => matches!(to, BrowserStarting | RequiresAttention | Failed | Cancelled),
        BrowserStarting => matches!(to, Authenticating | RequiresAttention | Failed | Cancelled),
        Authenticating => matches!(
            to,
            Uploading | DetailsSaving | VisibilityConfiguring | Verifying | RequiresAttention | Failed | Cancelled
        ),
        Uploading => matches!(
            to,
            Processing | DetailsSaving | RequiresAttention | Failed | Cancelled
        ),
        Processing => matches!(
            to,
            DetailsSaving | ThumbnailSaving | VisibilityConfiguring | Verifying | RequiresAttention | Failed | Cancelled
        ),
        DetailsSaving => matches!(
            to,
            ThumbnailSaving | VisibilityConfiguring | Verifying | RequiresAttention | Failed | Cancelled
        ),
        ThumbnailSaving => matches!(
            to,
            VisibilityConfiguring | Verifying | RequiresAttention | Failed | Cancelled
        ),
        VisibilityConfiguring => matches!(
            to,
            AwaitingConfirmation | Verifying | RequiresAttention | Failed | Cancelled
        ),
        AwaitingConfirmation => matches!(
            to,
            Verifying | VisibilityConfiguring | Completed | RequiresAttention | Failed | Cancelled
        ),
        Verifying => matches!(
            to,
            Completed | RequiresAttention | Failed | Cancelled
        ),
        RequiresAttention => matches!(
            to,
            Queued | Preparing | Authenticating | DetailsSaving | VisibilityConfiguring | Verifying | Completed | Cancelled | Failed
        ),
        Failed => matches!(to, Queued | Preparing | RequiresAttention | Cancelled),
        Cancelled => matches!(to, Queued),
        Completed => false,
    }
}

pub fn validate_stage_transition(from: UploadStage, to: UploadStage) -> Result<UploadStage, String> {
    if can_transition_stage(from, to) {
        Ok(to)
    } else {
        Err(format!(
            "Illegal upload stage transition from '{}' to '{}'",
            from.as_str(),
            to.as_str()
        ))
    }
}

/// Independent 5-state Upload Verification status (Module L).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum VerificationStatus {
    NotVerified,
    PartiallyVerified,
    Verified,
    VerificationFailed,
    RequiresManualConfirmation,
}

impl VerificationStatus {
    pub fn as_str(&self) -> &'static str {
        match self {
            VerificationStatus::NotVerified => "not_verified",
            VerificationStatus::PartiallyVerified => "partially_verified",
            VerificationStatus::Verified => "verified",
            VerificationStatus::VerificationFailed => "verification_failed",
            VerificationStatus::RequiresManualConfirmation => "requires_manual_confirmation",
        }
    }
}

impl FromStr for VerificationStatus {
    type Err = String;

    fn from_str(s: &str) -> Result<Self, Self::Err> {
        match s.trim().to_ascii_lowercase().as_str() {
            "not_verified" => Ok(VerificationStatus::NotVerified),
            "partially_verified" => Ok(VerificationStatus::PartiallyVerified),
            "verified" => Ok(VerificationStatus::Verified),
            "verification_failed" => Ok(VerificationStatus::VerificationFailed),
            "requires_manual_confirmation" => Ok(VerificationStatus::RequiresManualConfirmation),
            other => Err(format!("Unknown verification status: '{other}'")),
        }
    }
}

/// 7-state Channel Browser Profile Authentication status (Module A).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum BrowserAuthStatus {
    NotConfigured,
    ProfileAvailable,
    LoginUnknown,
    Authenticated,
    ChannelMismatch,
    SessionExpired,
    RequiresUserAttention,
}

impl BrowserAuthStatus {
    pub fn as_str(&self) -> &'static str {
        match self {
            BrowserAuthStatus::NotConfigured => "not_configured",
            BrowserAuthStatus::ProfileAvailable => "profile_available",
            BrowserAuthStatus::LoginUnknown => "login_unknown",
            BrowserAuthStatus::Authenticated => "authenticated",
            BrowserAuthStatus::ChannelMismatch => "channel_mismatch",
            BrowserAuthStatus::SessionExpired => "session_expired",
            BrowserAuthStatus::RequiresUserAttention => "requires_user_attention",
        }
    }

    /// Maps 7-state auth status to Phase 1 5-value `browser_profiles.status` column for backward compatibility.
    pub fn to_legacy_profile_status(&self) -> &'static str {
        match self {
            BrowserAuthStatus::NotConfigured => "not_configured",
            BrowserAuthStatus::ProfileAvailable | BrowserAuthStatus::Authenticated => {
                "profile_available"
            }
            BrowserAuthStatus::LoginUnknown => "login_unknown",
            BrowserAuthStatus::ChannelMismatch
            | BrowserAuthStatus::SessionExpired
            | BrowserAuthStatus::RequiresUserAttention => "requires_user_attention",
        }
    }
}

impl FromStr for BrowserAuthStatus {
    type Err = String;

    fn from_str(s: &str) -> Result<Self, Self::Err> {
        match s.trim().to_ascii_lowercase().as_str() {
            "not_configured" => Ok(BrowserAuthStatus::NotConfigured),
            "profile_available" => Ok(BrowserAuthStatus::ProfileAvailable),
            "login_unknown" => Ok(BrowserAuthStatus::LoginUnknown),
            "authenticated" => Ok(BrowserAuthStatus::Authenticated),
            "channel_mismatch" => Ok(BrowserAuthStatus::ChannelMismatch),
            "session_expired" => Ok(BrowserAuthStatus::SessionExpired),
            "requires_user_attention" => Ok(BrowserAuthStatus::RequiresUserAttention),
            other => Err(format!("Unknown browser auth status: '{other}'")),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn validates_phase4_upload_stage_transitions_and_terminal_guard() {
        assert!(validate_stage_transition(UploadStage::Queued, UploadStage::Preparing).is_ok());
        assert!(validate_stage_transition(UploadStage::Preparing, UploadStage::BrowserStarting).is_ok());
        assert!(validate_stage_transition(UploadStage::BrowserStarting, UploadStage::Authenticating).is_ok());
        assert!(validate_stage_transition(UploadStage::Authenticating, UploadStage::Uploading).is_ok());
        assert!(validate_stage_transition(UploadStage::Uploading, UploadStage::Processing).is_ok());
        assert!(validate_stage_transition(UploadStage::Processing, UploadStage::DetailsSaving).is_ok());
        assert!(validate_stage_transition(UploadStage::DetailsSaving, UploadStage::ThumbnailSaving).is_ok());
        assert!(validate_stage_transition(UploadStage::ThumbnailSaving, UploadStage::VisibilityConfiguring).is_ok());
        assert!(validate_stage_transition(UploadStage::VisibilityConfiguring, UploadStage::AwaitingConfirmation).is_ok());
        assert!(validate_stage_transition(UploadStage::AwaitingConfirmation, UploadStage::Verifying).is_ok());
        assert!(validate_stage_transition(UploadStage::Verifying, UploadStage::Completed).is_ok());

        // Illegal shortcuts & completed immutability
        assert!(validate_stage_transition(UploadStage::Queued, UploadStage::Completed).is_err());
        assert!(validate_stage_transition(UploadStage::Uploading, UploadStage::Completed).is_err());
        assert!(validate_stage_transition(UploadStage::Completed, UploadStage::Queued).is_err());
    }
}
