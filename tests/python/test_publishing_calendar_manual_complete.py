"""UI tests for manual completion of Requires Attention uploaded videos in Publishing Calendar."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QMessageBox

REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (REPO_ROOT, REPO_ROOT / "apps" / "desktop", REPO_ROOT / "workers" / "python" / "src"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from ui.pages.publishing_calendar import (
    PublishingCalendarPage,
    _can_manually_mark_completed,
    _status_display_label,
)


class _FakeCore:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.publications: list[dict[str, Any]] = [
            {
                "id": "pub_uploaded_attn",
                "video_id": "v1",
                "video_filename": "song_01.mp4",
                "video_file_path": "/tmp/song_01.mp4",
                "channel_id": "ch_1",
                "channel_name": "Alpha Channel",
                "description_status": "approved",
                "title": "Song 01 (Uploaded Attention)",
                "visibility": "public",
                "publishing_mode": "immediate_handoff",
                "scheduled_at_utc": "2026-12-15T10:00:00Z",
                "timezone": "UTC",
                "intended_local_datetime": "2026-12-15T10:00",
                "status": "requires_attention",
                "validation_status": "warning",
                "is_manually_modified": False,
                "conflict_count": 0,
                "blocked_conflict_count": 0,
                "linked_upload_task_id": "task_1",
                "linked_upload_stage": "requires_attention",
                "youtube_video_url": "https://youtu.be/TEST_01",
                "notes": "",
            },
            {
                "id": "pub_unlinked_attn",
                "video_id": "v2",
                "video_filename": "song_02.mp4",
                "video_file_path": "/tmp/song_02.mp4",
                "channel_id": "ch_1",
                "channel_name": "Alpha Channel",
                "description_status": "not_generated",
                "title": "Song 02 (Pre-upload Conflict)",
                "visibility": "public",
                "publishing_mode": "scheduled",
                "scheduled_at_utc": "2026-12-16T10:00:00Z",
                "timezone": "UTC",
                "intended_local_datetime": "2026-12-16T10:00",
                "status": "requires_attention",
                "validation_status": "blocked",
                "is_manually_modified": False,
                "conflict_count": 1,
                "blocked_conflict_count": 1,
                "linked_upload_task_id": None,
                "linked_upload_stage": None,
                "youtube_video_url": None,
                "notes": "",
            },
        ]

    def call_async(
        self,
        command: str,
        payload: dict[str, Any],
        *,
        on_success=None,
        on_error=None,
    ) -> None:
        self.calls.append((command, dict(payload)))
        if command == "LIST_CHANNELS":
            if on_success:
                on_success({"channels": [{"id": "ch_1", "name": "Alpha Channel"}]})
        elif command == "LIST_CHANNEL_SCHEDULE_PROFILES":
            if on_success:
                on_success({"profiles": []})
        elif command == "LIST_VIDEOS":
            if on_success:
                on_success({"videos": []})
        elif command == "GET_CALENDAR_EVENTS":
            if on_success:
                on_success({"publications": [dict(p) for p in self.publications]})
        elif command == "DETECT_SCHEDULE_CONFLICTS":
            if on_success:
                on_success({"conflicts": [], "validations": []})
        elif command == "MARK_PUBLICATION_COMPLETED":
            pid = payload["id"]
            for p in self.publications:
                if p["id"] == pid:
                    p["status"] = "handed_off"
                    p["validation_status"] = "pass"
                    p["linked_upload_stage"] = "completed"
                    if on_success:
                        on_success(dict(p))
                    return


def test_status_display_label_and_eligibility_helpers() -> None:
    assert _status_display_label("handed_off") == "Completed"
    assert _status_display_label("requires_attention") == "Requires Attention"

    assert _can_manually_mark_completed({"status": "requires_attention", "linked_upload_task_id": "t1"}) is True
    assert _can_manually_mark_completed({"status": "requires_attention", "linked_upload_task_id": None}) is False
    assert _can_manually_mark_completed({"status": "handed_off", "linked_upload_task_id": "t1"}) is False


def test_publishing_calendar_mark_completed_button_and_flow(
    qtbot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core = _FakeCore()
    notes: list[tuple[str, bool]] = []
    page = PublishingCalendarPage(core, lambda msg, err=False: notes.append((msg, err)))  # type: ignore[arg-type]
    qtbot.addWidget(page)
    page.refresh()

    # Completed filter option is present in status_filter
    assert page.status_filter.findData("handed_off") >= 0
    assert page.status_filter.itemText(page.status_filter.findData("handed_off")) == "Completed"

    # Unlinked requires_attention publication: Mark as Completed button MUST stay hidden
    page._select_publication(core.publications[1])
    assert page.btn_mark_completed.isHidden()

    # Uploaded requires_attention publication: Mark as Completed button MUST be visible
    page._select_publication(core.publications[0])
    assert not page.btn_mark_completed.isHidden()
    assert "https://youtu.be/TEST_01" in page.det_meta.text()

    # Confirming manual completion invokes MARK_PUBLICATION_COMPLETED and updates UI to Completed
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)
    page._mark_selected_completed()

    mark_calls = [p for cmd, p in core.calls if cmd == "MARK_PUBLICATION_COMPLETED"]
    assert len(mark_calls) == 1
    assert mark_calls[0]["id"] == "pub_uploaded_attn"
    assert page._selected_pub is not None
    assert page._selected_pub["status"] == "handed_off"
    assert page.det_status_badge.text() == "Completed"
    assert page.btn_mark_completed.isHidden()
