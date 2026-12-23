"""Focused unit tests for the redesigned Upload History page."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from PySide6.QtWidgets import QHeaderView, QLabel

from ui.pages.history import HistoryPage


class _DummyCore:
    def __init__(self, tasks: list[dict[str, Any]]) -> None:
        self.tasks = list(tasks)
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def call_async(self, cmd: str, payload: dict[str, Any], *, on_success=None, on_error=None) -> None:
        self.calls.append((cmd, dict(payload)))
        if cmd == "LIST_CHANNELS" and on_success:
            on_success({"channels": [{"id": "ch_1", "name": "Studio Alpha"}]})
        elif cmd == "LIST_BROWSER_PROFILES" and on_success:
            on_success({"profiles": []})
        elif cmd == "GET_UPLOAD_HISTORY" and on_success:
            stage = payload.get("stage")
            ver = payload.get("verification_status")
            items = list(self.tasks)
            if stage and stage != "all":
                items = [t for t in items if t.get("upload_stage") == stage]
            if ver and ver != "all":
                items = [t for t in items if t.get("verification_status") == ver]
            on_success({"tasks": items})
        elif cmd == "LIST_TASK_LOGS" and on_success:
            on_success(
                {
                    "logs": [
                        {
                            "created_at": "2026-12-21T09:58:10Z",
                            "level": "info",
                            "from_state": "queued",
                            "to_state": "uploading",
                            "message": "Started upload session",
                        },
                        {
                            "created_at": "2026-12-21T09:59:10Z",
                            "level": "warning",
                            "from_state": "uploading",
                            "to_state": "processing",
                            "message": "Retrying chunk 7",
                        },
                        {
                            "created_at": "2026-12-21T09:59:55Z",
                            "level": "error",
                            "from_state": "verifying",
                            "to_state": "requires_attention",
                            "message": "2FA checkpoint required",
                        },
                    ]
                }
            )
        elif cmd == "GET_UPLOAD_STATUS" and on_success:
            tid = payload.get("task_id")
            t = next((x for x in self.tasks if x.get("id") == tid), self.tasks[0])
            on_success(
                {
                    "task": t,
                    "upload_duration_seconds": 95,
                    "lifecycle_milestones": {
                        "file_uploaded": True,
                        "processing_completed": True,
                        "metadata_saved": True,
                        "visibility_configured": True,
                        "video_published": t.get("upload_stage") == "completed",
                        "scheduled_confirmed": False,
                        "final_verification_completed": t.get("verification_status") == "verified",
                    },
                    "attempts": [
                        {
                            "attempt_number": 1,
                            "outcome": "success",
                            "started_stage": "queued",
                            "ended_stage": t.get("upload_stage"),
                            "youtube_video_id": t.get("youtube_video_id"),
                            "remote_checked": True,
                        }
                    ],
                    "recovery_events": [
                        {
                            "created_at": "2026-12-21T09:59:00Z",
                            "action": "verify",
                            "previous_stage": "verifying",
                            "new_stage": t.get("upload_stage"),
                            "recommendation": "none",
                            "sha256_verified": True,
                            "decision_reason": "Clean finish",
                        }
                    ],
                    "verifications": [
                        {
                            "verified_at": "2026-12-21T10:00:00Z",
                            "overall_status": t.get("verification_status"),
                            "file_upload_verified": True,
                            "video_record_verified": True,
                            "metadata_verified": True,
                            "thumbnail_verified": True,
                            "visibility_verified": True,
                            "schedule_verified": False,
                            "observed_video_id": t.get("youtube_video_id"),
                        }
                    ],
                    "artifacts": [
                        {
                            "created_at": "2026-12-21T10:00:00Z",
                            "artifact_type": "screenshot",
                            "stage": "verifying",
                            "file_path": r"C:\Diagnostics\snap.png",
                            "note": "Check",
                        }
                    ],
                }
            )


def _sample_tasks() -> list[dict[str, Any]]:
    return [
        {
            "id": "h1",
            "is_simulated": False,
            "video_filename": "Ep01.mp4",
            "title": "Epic Sunrise",
            "video_sha256": "deadbeef1234567890",
            "channel_id": "ch_1",
            "channel_name": "Studio Alpha",
            "visibility": "scheduled",
            "upload_stage": "completed",
            "verification_status": "verified",
            "youtube_video_id": "YT_HIST_001",
            "youtube_video_url": "https://youtu.be/YT_HIST_001",
            "retry_count": 0,
            "max_retries": 3,
            "started_at": "2026-12-21T09:58:00Z",
            "completed_at": "2026-12-21T09:59:35Z",
        },
        {
            "id": "h2",
            "is_simulated": False,
            "video_filename": "Ep02.mp4",
            "title": "Forest Walk",
            "channel_id": "ch_1",
            "channel_name": "Studio Alpha",
            "visibility": "private",
            "upload_stage": "requires_attention",
            "verification_status": "requires_manual_confirmation",
            "youtube_video_id": "YT_HIST_002",
            "retry_count": 1,
            "max_retries": 3,
            "error_message": "2FA required",
        },
        {
            "id": "h3",
            "is_simulated": True,
            "video_filename": "Ep03.mp4",
            "title": "Smoke Fail",
            "channel_id": "ch_1",
            "channel_name": "Studio Alpha",
            "visibility": "unlisted",
            "upload_stage": "failed",
            "verification_status": "verification_failed",
            "youtube_video_id": None,
            "retry_count": 2,
            "max_retries": 3,
            "error_message": "Timeout",
        },
    ]


def test_history_kpis_table_contracts_and_inspector(qtbot) -> None:
    core = _DummyCore(_sample_tasks())
    page = HistoryPage(core, lambda *_a: None)
    qtbot.addWidget(page)
    page.resize(1440, 860)
    page.show()
    page.refresh()
    qtbot.wait(30)

    # KPI values reflect loaded records
    assert page._kpi_total._value_lbl.text() == "3"
    assert page._kpi_completed._value_lbl.text() == "1"
    assert page._kpi_verified._value_lbl.text() == "1"
    assert page._kpi_attention._value_lbl.text() == "2"

    # Table contracts preserved
    hh = page._table.horizontalHeader()
    assert hh.sectionResizeMode(1) == QHeaderView.ResizeMode.Stretch
    assert page._table.item(0, 1) is not None
    assert page._table.cellWidget(0, 1).findChild(QLabel, "UHThumbLabel") is not None
    assert page._table.cellWidget(0, 2).findChild(QLabel, "UHChannelAvatarLabel") is not None
    assert page._table.item(0, 6).text() == "YT_HIST_001"
    assert sum(page._table.columnWidth(c) for c in range(page._table.columnCount())) >= page._table.viewport().width()
    # Low-priority technical columns hidden in Master-Detail mode
    assert page._table.isColumnHidden(7) is True
    assert page._table.isColumnHidden(10) is True
    assert page._table.isColumnHidden(11) is True

    # Details text always contains SHA-256 even when Raw Metadata is collapsed
    page._table.selectRow(0)
    qtbot.wait(20)
    assert page._details_text.isHidden() is True
    assert "SHA-256" in page._details_text.toPlainText()
    assert page._milestone_badges["final_verification_completed"].text().endswith("YES")
    assert page._ver_list.count() == 1
    assert page._art_list.count() == 1

    # Clicking Raw Metadata toggles visibility
    page._raw_toggle_btn.click()
    assert page._details_text.isHidden() is False

    # Clicking Failed / Attention KPI filters both failed + requires_attention
    page._on_kpi_clicked("attention")
    qtbot.wait(20)
    assert page._table.rowCount() == 2

    # Logs level & keyword filtering
    page._set_log_level_filter("error")
    assert page._log_list.count() == 1
    page._set_log_level_filter("all")
    page._log_search_edit.setText("chunk 7")
    assert page._log_list.count() == 1

    # Theme refresh is safe
    page.refresh_theme()


def test_history_date_presets_update_filters(qtbot) -> None:
    core = _DummyCore(_sample_tasks())
    page = HistoryPage(core, lambda *_a: None)
    qtbot.addWidget(page)
    page.show()

    today = datetime.now(timezone.utc).astimezone().date()
    page._apply_date_preset("today")
    assert page.start_date_edit.text() == today.isoformat()
    assert page.end_date_edit.text() == today.isoformat()
    assert page._custom_date_wrap.isHidden() is True

    page._apply_date_preset("7d")
    assert page.start_date_edit.text() == (today - timedelta(days=6)).isoformat()

    page._apply_date_preset("custom")
    assert page._custom_date_wrap.isHidden() is False

    page._apply_date_preset("all")
    assert page.start_date_edit.text() == ""
    assert page.end_date_edit.text() == ""
