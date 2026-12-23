"""Focused unit tests for the redesigned Upload Queue page."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QLabel

from ui.components.channel_widgets import DangerConfirmDialog
from ui.pages.upload_queue import UploadQueuePage


class _DummyWorkers:
    def get_browser_resource_snapshot(self) -> dict[str, int]:
        return {"active_uploads": 1, "max_concurrent_uploads": 1, "max_active_browsers": 2}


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
        elif cmd == "GET_UPLOAD_QUEUE" and on_success:
            on_success({"tasks": list(self.tasks)})
        elif cmd == "DELETE_TASK" and on_success:
            tid = payload.get("id")
            self.tasks = [t for t in self.tasks if t.get("id") != tid]
            on_success({"deleted": True})


def _sample_tasks() -> list[dict[str, Any]]:
    return [
        {
            "id": "t1",
            "is_simulated": False,
            "video_filename": "Ep01_Mountain.mp4",
            "title": "Epic Mountain Sunrise 4K",
            "channel_id": "ch_1",
            "channel_name": "Studio Alpha",
            "visibility": "scheduled",
            "upload_stage": "uploading",
            "progress_percent": 60,
            "verification_status": "not_verified",
            "youtube_video_id": None,
            "retry_count": 0,
            "max_retries": 3,
        },
        {
            "id": "t2",
            "is_simulated": False,
            "video_filename": "Ep02_Rain.mp4",
            "title": "Rain Study Music",
            "channel_id": "ch_1",
            "channel_name": "Studio Alpha",
            "visibility": "public",
            "upload_stage": "queued",
            "progress_percent": 0,
            "verification_status": "not_verified",
            "youtube_video_id": None,
            "retry_count": 0,
            "max_retries": 3,
        },
        {
            "id": "t3",
            "is_simulated": True,
            "video_filename": "Ep03_Fail.mp4",
            "title": "Attention Test",
            "channel_id": "ch_1",
            "channel_name": "Studio Alpha",
            "visibility": "private",
            "upload_stage": "requires_attention",
            "progress_percent": 25,
            "verification_status": "partially_verified",
            "youtube_video_id": "YT_ABC_123",
            "retry_count": 1,
            "max_retries": 3,
            "error_message": "2FA required",
        },
    ]


def test_upload_queue_kpis_cells_and_contracts(qtbot) -> None:
    core = _DummyCore(_sample_tasks())
    page = UploadQueuePage(core, _DummyWorkers(), lambda *_a: None)  # type: ignore[arg-type]
    qtbot.addWidget(page)
    page.resize(1440, 860)
    page.show()
    page.refresh()
    qtbot.wait(30)

    # KPI card counts reflect real tasks
    assert page._kpi_total._value_lbl.text() == "3"
    assert page._kpi_queued._value_lbl.text() == "1"
    assert page._kpi_active._value_lbl.text() == "1"
    assert page._kpi_attention._value_lbl.text() == "1"

    # Column widths prevent REAL / Scheduled clipping
    assert page._table.columnWidth(0) >= 66
    assert page._table.columnWidth(3) >= 84

    # Col 1 keeps QTableWidgetItem alongside mounted thumbnail widget
    assert page._table.item(0, 1) is not None
    vid_widget = page._table.cellWidget(0, 1)
    assert vid_widget is not None
    assert vid_widget.findChild(QLabel, "UQThumbLabel") is not None

    # Col 2 mounts circular channel avatar label
    ch_widget = page._table.cellWidget(0, 2)
    assert ch_widget is not None
    assert ch_widget.findChild(QLabel, "UQChannelAvatarLabel") is not None

    # Col 7 keeps plain QTableWidgetItem YouTube ID contract
    assert page._table.item(2, 7).text() == "YT_ABC_123"

    # Recovery & Diagnostics defaults collapsed, toggles cleanly, auto-expands on diagnostic
    assert page._recovery_body.isHidden() is True
    page._recovery_toggle_btn.click()
    assert page._recovery_body.isHidden() is False
    page._recovery_toggle_btn.click()
    assert page._recovery_body.isHidden() is True

    page._on_diagnostic(
        {
            "recommendation": "open_studio_confirm",
            "recovery_status": "needs_review",
            "local_file_exists": True,
            "sha256_verified": True,
            "profile_isolated": True,
            "may_have_remote_upload": True,
            "known_youtube_video_id": "YT_ABC_123",
            "explanation": "2FA checkpoint detected",
        }
    )
    assert page._recovery_body.isHidden() is False
    assert page._diag_banner.isHidden() is False

    # Legacy task-creation header buttons removed
    assert not hasattr(page, "_add_sim_btn")
    assert not hasattr(page, "_add_real_btn")

    # Run Simulated is hidden when no task selected or real task selected, visible on simulated task
    assert page._run_sim_btn.isHidden() is True
    page._table.selectRow(0)  # real task
    assert page._run_sim_btn.isHidden() is True
    page._table.selectRow(2)  # is_simulated=True
    assert page._run_sim_btn.isHidden() is False
    page._table.setCurrentCell(-1, -1)
    page._table.clearSelection()
    page._update_inspector()
    assert page._run_sim_btn.isHidden() is True

    # refresh_theme works cleanly in both modes
    page.refresh_theme()


def test_upload_queue_remove_uses_danger_confirm_dialog(qtbot, monkeypatch) -> None:
    core = _DummyCore(_sample_tasks())
    page = UploadQueuePage(core, _DummyWorkers(), lambda *_a: None)  # type: ignore[arg-type]
    qtbot.addWidget(page)
    page.refresh()
    qtbot.wait(20)

    page._table.selectRow(0)

    # Cancel -> no DELETE_TASK sent
    monkeypatch.setattr(DangerConfirmDialog, "exec", lambda _self: DangerConfirmDialog.DialogCode.Rejected)
    page._remove_selected()
    assert not any(cmd == "DELETE_TASK" for cmd, _ in core.calls)
    assert len(core.tasks) == 3

    # Accept -> DELETE_TASK sent and row removed
    monkeypatch.setattr(DangerConfirmDialog, "exec", lambda _self: DangerConfirmDialog.DialogCode.Accepted)
    page._remove_selected()
    assert any(cmd == "DELETE_TASK" and payload.get("id") == "t1" for cmd, payload in core.calls)
    assert len(core.tasks) == 2
