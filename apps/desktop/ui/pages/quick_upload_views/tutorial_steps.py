"""Interactive 8-step Spotlight Tutorial script for Quick Upload."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ui.components import TutorialStep

if TYPE_CHECKING:
    from ui.pages.quick_upload import QuickUploadPage


def build_quick_upload_tutorial_steps(page: QuickUploadPage) -> list[TutorialStep]:
    """Return the concise 8-step onboarding tour for the redesigned Quick Upload workspace."""
    def _enter_auto_upload_step() -> None:
        page.set_step(1)
        scroll = getattr(page, "_schedule_left_scroll", None)
        card = getattr(page, "_auto_upload_card", None)
        if scroll is not None and card is not None:
            scroll.ensureWidgetVisible(card)

    return [
        TutorialStep(
            id="stepper",
            title="3-Step Upload Workflow",
            body="Follow Prepare → Visibility → Publish, just like YouTube Studio.",
            target_getter=lambda: getattr(page, "stepper_bar", None),
            on_enter=lambda: page.set_step(0),
            placement="bottom",
            padding=3,
        ),
        TutorialStep(
            id="source_channel",
            title="Pick Folder & Channel",
            body="Scan your video folder and confirm your connected YouTube channel.",
            target_getter=lambda: getattr(page, "_source_card", None),
            on_enter=lambda: page.set_step(0),
            placement="bottom",
        ),
        TutorialStep(
            id="media_queue",
            title="Manage Media Queue",
            body="Check videos, switch List/Grid view, reorder, or batch rename titles.",
            target_getter=lambda: getattr(page, "_media_queue_card", None),
            on_enter=lambda: page.set_step(0),
            placement="right",
        ),
        TutorialStep(
            id="batch_settings",
            title="Set Batch Defaults",
            body=(
                "Click any tile to set Description, Playlist, Tags, or Subtitles for all videos. "
                "Use Save Preset & Batch Presets in the header to reuse category templates."
            ),
            target_getter=lambda: getattr(page, "_batch_settings_card", None),
            on_enter=lambda: page.set_step(0),
            placement="top",
        ),
        TutorialStep(
            id="inspector",
            title="Preview & Edit Single Video",
            body="Click a video to preview playback or edit its title, thumbnail, and metadata.",
            target_getter=lambda: getattr(page, "_inspector_card", None),
            on_enter=lambda: page.set_step(0),
            placement="left",
        ),
        TutorialStep(
            id="schedule",
            title="Choose Visibility & Schedule",
            body="Publish now (Private/Unlisted/Public) or auto-schedule publish dates.",
            target_getter=lambda: getattr(page, "_publishing_schedule_card", None),
            on_enter=lambda: page.set_step(1),
            placement="right",
        ),
        TutorialStep(
            id="auto_upload",
            title="Schedule Auto-Upload Start Time",
            body=(
                "Set a local time for BatchPilot to start uploading silently in the background "
                "(keep PC on & app running). Also configurable in Upload Queue and Settings."
            ),
            target_getter=lambda: getattr(page, "_auto_upload_card", None),
            on_enter=_enter_auto_upload_step,
            placement="right",
        ),
        TutorialStep(
            id="replay_btn",
            title="Replay Guide Anytime",
            body="Click Tutorial in the top-right corner whenever you need this guide again.",
            target_getter=lambda: getattr(page, "tutorial_btn", None),
            on_enter=lambda: page.set_step(0),
            placement="bottom",
        ),
    ]
