"""Independent per-channel local browser profile manager for Playwright contexts (Phase 1 + Phase 4)."""

from __future__ import annotations

import logging
import os
import re
import shutil
from enum import Enum
from pathlib import Path

from pydantic import BaseModel

logger = logging.getLogger(__name__)

_SENSITIVE_PATTERN = re.compile(
    r"(cookie|password|passwd|secret|token|authorization|api_key|apikey|sid|hsid|ssid|apisid|sapisid)\s*[:=]\s*(?:Bearer\s+)?[^\s,;]+",
    re.IGNORECASE,
)
_RAW_SECRET_PATTERN = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{8,}|Bearer\s+[A-Za-z0-9._-]{8,})\b")

PROFILE_SECURITY_WARNING = (
    "Browser profile directories contain sensitive local YouTube/Google session state. "
    "Keep them private on this machine, never share profiles across channels, and use "
    "'Clear Profile Data' to revoke local sessions."
)


def redact_sensitive_text(text: str) -> str:
    """Redact potential cookie, password, or token values before writing any log message."""
    cleaned = _SENSITIVE_PATTERN.sub(r"\1=[REDACTED]", text)
    return _RAW_SECRET_PATTERN.sub("[REDACTED]", cleaned)


class ProfileStatus(str, Enum):
    NOT_CONFIGURED = "not_configured"
    PROFILE_AVAILABLE = "profile_available"
    PROFILE_MISSING = "profile_missing"
    LOGIN_UNKNOWN = "login_unknown"
    REQUIRES_USER_ATTENTION = "requires_user_attention"


class BrowserAuthStatus(str, Enum):
    """7-state Phase 4 authentication status distinguishing filesystem readiness from verified channel identity."""

    NOT_CONFIGURED = "not_configured"
    PROFILE_AVAILABLE = "profile_available"
    LOGIN_UNKNOWN = "login_unknown"
    AUTHENTICATED = "authenticated"
    CHANNEL_MISMATCH = "channel_mismatch"
    SESSION_EXPIRED = "session_expired"
    REQUIRES_USER_ATTENTION = "requires_user_attention"


class ProfileIsolationError(Exception):
    """Raised when two channels attempt to share or overlap browser profile directories."""


class ProfileInfo(BaseModel):
    channel_id: str
    profile_dir: str
    status: ProfileStatus
    auth_status: BrowserAuthStatus = BrowserAuthStatus.NOT_CONFIGURED
    exists: bool
    has_profile_data: bool
    storage_bytes: int = 0
    file_count: int = 0
    security_warning: str = PROFILE_SECURITY_WARNING


def _harden_directory_permissions(path: Path) -> None:
    """Apply owner-only 0o700 permissions on POSIX/macOS; Windows relies on %LOCALAPPDATA% user ACLs."""
    if os.name == "posix":
        try:
            os.chmod(path, 0o700)
        except OSError:
            pass


def compute_profile_storage(path: Path) -> tuple[int, int]:
    """Return (total_bytes, file_count) inside a profile directory without reading file contents."""
    if not path.exists() or not path.is_dir():
        return (0, 0)
    total = 0
    count = 0
    for root, _dirs, files in os.walk(path):
        for fname in files:
            fp = Path(root) / fname
            try:
                total += fp.stat().st_size
                count += 1
            except OSError:
                continue
    return (total, count)


class BrowserProfileManager:
    """Manages isolated local browser profile directories under the app data `profiles/` root.

    - Enforces strict 1:1 channel-to-profile isolation (no shared or nested profile paths).
    - Never copies cookies between profiles, never extracts passwords/tokens, never logs secrets.
    - Never claims a YouTube account is authenticated without real observable Studio verification.
    """

    def __init__(self, profiles_root: Path | str) -> None:
        self._profiles_root = Path(profiles_root)
        self._profiles_root.mkdir(parents=True, exist_ok=True)
        _harden_directory_permissions(self._profiles_root)
        self._assigned: dict[str, tuple[Path, str]] = {}

    @property
    def profiles_root(self) -> Path:
        return self._profiles_root

    def allocate_profile_dir(self, channel_slug: str) -> Path:
        clean = re.sub(r"[^a-zA-Z0-9_-]", "_", channel_slug).strip("_") or "channel"
        target = (self._profiles_root / clean).resolve()
        target.mkdir(parents=True, exist_ok=True)
        _harden_directory_permissions(target)
        return target

    def register_channel_profile(
        self,
        channel_id: str,
        profile_dir: Path | str,
        *,
        account_group: str = "",
    ) -> Path:
        """Register and validate that `profile_dir` is isolated unless sharing an explicit Google account group."""
        resolved = Path(profile_dir).resolve()
        grp = (account_group or "").strip()
        for other_id, (other_path, other_grp) in self._assigned.items():
            if other_id == channel_id:
                continue
            if resolved == other_path and grp and other_grp == grp:
                continue
            if resolved == other_path or resolved in other_path.parents or other_path in resolved.parents:
                raise ProfileIsolationError(
                    f"Channel '{channel_id}' cannot share or nest browser profile directory "
                    f"with channel '{other_id}'"
                )
        self._assigned[channel_id] = (resolved, grp)
        return resolved

    def inspect_profile(
        self,
        channel_id: str,
        profile_dir: Path | str | None,
        *,
        persisted_auth_status: str | None = None,
    ) -> ProfileInfo:
        if profile_dir is None or not str(profile_dir).strip():
            return ProfileInfo(
                channel_id=channel_id,
                profile_dir="",
                status=ProfileStatus.NOT_CONFIGURED,
                auth_status=BrowserAuthStatus.NOT_CONFIGURED,
                exists=False,
                has_profile_data=False,
            )

        path = Path(profile_dir)
        if not path.exists():
            return ProfileInfo(
                channel_id=channel_id,
                profile_dir=str(path),
                status=ProfileStatus.PROFILE_MISSING,
                auth_status=BrowserAuthStatus.REQUIRES_USER_ATTENTION,
                exists=False,
                has_profile_data=False,
            )
        if not path.is_dir():
            return ProfileInfo(
                channel_id=channel_id,
                profile_dir=str(path),
                status=ProfileStatus.REQUIRES_USER_ATTENTION,
                auth_status=BrowserAuthStatus.REQUIRES_USER_ATTENTION,
                exists=True,
                has_profile_data=False,
            )

        storage_bytes, file_count = compute_profile_storage(path)
        has_data = file_count > 0 or any(path.iterdir())
        status = ProfileStatus.LOGIN_UNKNOWN if has_data else ProfileStatus.PROFILE_AVAILABLE

        auth = BrowserAuthStatus.LOGIN_UNKNOWN if has_data else BrowserAuthStatus.PROFILE_AVAILABLE
        if persisted_auth_status:
            try:
                parsed = BrowserAuthStatus(persisted_auth_status)
                if has_data or parsed in (
                    BrowserAuthStatus.CHANNEL_MISMATCH,
                    BrowserAuthStatus.SESSION_EXPIRED,
                    BrowserAuthStatus.REQUIRES_USER_ATTENTION,
                ):
                    auth = parsed
            except ValueError:
                pass

        return ProfileInfo(
            channel_id=channel_id,
            profile_dir=str(path),
            status=status,
            auth_status=auth,
            exists=True,
            has_profile_data=has_data,
            storage_bytes=storage_bytes,
            file_count=file_count,
        )

    def clear_profile(self, channel_id: str, profile_dir: Path | str, *, confirmed: bool) -> ProfileInfo:
        """Clear local browser profile files after explicit user confirmation."""
        if not confirmed:
            raise ValueError("Clearing a browser profile requires confirmed=True")
        path = Path(profile_dir)
        if path.exists() and path.is_dir():
            for child in path.iterdir():
                if child.is_dir():
                    shutil.rmtree(child)
                else:
                    child.unlink()
        else:
            path.mkdir(parents=True, exist_ok=True)
        _harden_directory_permissions(path)
        logger.info("Cleared local browser profile directory for channel %s", channel_id)
        return self.inspect_profile(channel_id, path)
