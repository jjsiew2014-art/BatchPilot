"""Semantic status pill badges for tasks, captions, profiles, descriptions, versions, and batch jobs."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel

from ui.i18n import tr
from ui.styles.theme_manager import is_light_theme


def badge_colors_for_status(status: str) -> tuple[str, str, str]:
    """Return (bg, border, text) hex colors for a given status key."""
    key = status.strip().lower()
    light = is_light_theme()
    if key in (
        "none",
        "no_caption",
        "matched_srt_found",
        "cyan",
    ):
        return ("#ECFEFF", "#67E8F9", "#0E7490") if light else ("#112A32", "#1F6275", "#22D3EE")
    if key in (
        "matched",
        "manually_assigned",
        "completed",
        "approved",
        "profile_available",
        "active",
        "connected",
        "ok",
        "pass",
        "handed_off",
        "authenticated",
        "verified",
        "real",
        "recovered",
        "watching",
        "queued",
        "imported",
        "ready",
        "success",
    ):
        return ("#ECFDF5", "#6EE7B7", "#047857") if light else ("#132E26", "#246B54", "#38C998")
    if key in (
        "uploading",
        "processing",
        "scheduled",
        "validating",
        "generating",
        "running",
        "ai_generated",
        "template_generated",
        "execution_pending",
        "executing",
        "preparing",
        "browser_starting",
        "authenticating",
        "details_saving",
        "thumbnail_saving",
        "visibility_configuring",
        "verifying",
        "requeued",
        "renamed",
        "custom",
    ):
        return ("#EEF2FF", "#A5B4FC", "#4338CA") if light else ("#1D2140", "#4950A8", "#A5AAFF")
    if key in (
        "pending",
        "paused",
        "login_unknown",
        "simulated",
        "empty_caption",
        "orphan_caption",
        "edited",
        "manual_edit",
        "restored_version",
        "interrupted",
        "warning",
        "awaiting_confirmation",
        "partially_verified",
        "requires_manual_confirmation",
        "not_verified",
        "review_required",
        "duplicate",
        "duplicate_skipped",
        "uncertain_remote",
        "stopped",
    ):
        return ("#FFFBEB", "#FCD34D", "#B45309") if light else ("#2E2414", "#7A5622", "#F0AD55")
    if key in (
        "failed",
        "error",
        "invalid",
        "missing_caption",
        "invalid_caption",
        "profile_missing",
        "requires_attention",
        "requires_user_attention",
        "disconnected",
        "permission_error",
        "deleted",
        "blocked",
        "execution_failed",
        "channel_mismatch",
        "session_expired",
        "verification_failed",
    ):
        return ("#FEF2F2", "#FCA5A5", "#B91C1C") if light else ("#311A20", "#7D2F3A", "#F16D75")
    if key in (
        "idle",
        "draft",
        "incomplete",
        "inherited",
        "disabled",
        "unavailable",
        "excluded",
        "cancelled",
    ):
        return ("#F1F5F9", "#CBD5E1", "#64748B") if light else ("#222A34", "#343E4D", "#8B95A5")
    return ("#F1F5F9", "#CBD5E1", "#475569") if light else ("#222A34", "#343E4D", "#A3B0C2")


class StatusBadge(QLabel):
    def __init__(self, text: str, status_key: str | None = None, parent=None) -> None:
        super().__init__(text, parent)
        self._raw_text = text
        self._status_key = status_key or text
        self._last_style_sig: tuple[str, str, str] | None = None
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.set_status(text, self._status_key)

    def set_status(self, text: str, status_key: str | None = None) -> None:
        self._raw_text = text
        self._status_key = status_key or text
        new_txt = tr(text)
        if new_txt != self.text():
            self.setText(new_txt)
        colors = badge_colors_for_status(self._status_key)
        if colors != self._last_style_sig:
            bg, border, fg = colors
            self._last_style_sig = colors
            self.setStyleSheet(
                f"background-color: {bg}; border: 1px solid {border}; color: {fg}; "
                f"border-radius: 10px; padding: 2px 9px; font-size: 11px; font-weight: 600;"
            )

    def refresh_language(self) -> None:
        new_txt = tr(self._raw_text)
        if new_txt != self.text():
            self.setText(new_txt)

    def refresh_theme(self) -> None:
        colors = badge_colors_for_status(self._status_key)
        if colors != self._last_style_sig:
            bg, border, fg = colors
            self._last_style_sig = colors
            self.setStyleSheet(
                f"background-color: {bg}; border: 1px solid {border}; color: {fg}; "
                f"border-radius: 10px; padding: 2px 9px; font-size: 11px; font-weight: 600;"
            )
