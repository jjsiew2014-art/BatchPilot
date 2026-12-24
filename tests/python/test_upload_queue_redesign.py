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

    # 9-column table: Mode column removed, Video is Col 0, Visibility is Col 2, YouTube ID is Col 6
    assert page._table.columnCount() == 9
    assert page._table.columnWidth(2) >= 84

    # Col 0 keeps QTableWidgetItem alongside mounted thumbnail widget
    assert page._table.item(0, 0) is not None
    vid_widget = page._table.cellWidget(0, 0)
    assert vid_widget is not None
    assert vid_widget.findChild(QLabel, "UQThumbLabel") is not None

    # Col 1 mounts circular channel avatar label
    ch_widget = page._table.cellWidget(0, 1)
    assert ch_widget is not None
    assert ch_widget.findChild(QLabel, "UQChannelAvatarLabel") is not None

    # Col 6 keeps plain QTableWidgetItem YouTube ID
    assert page._table.item(2, 6).text() == "YT_ABC_123"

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

    # Legacy task-creation, simulated, and Dispatch Due controls removed
    assert not hasattr(page, "_add_sim_btn")
    assert not hasattr(page, "_add_real_btn")
    assert not hasattr(page, "_dispatch_btn")
    assert not hasattr(page, "_run_sim_btn")
    assert not hasattr(page, "_insp_mode_badge")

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


def test_upload_queue_progress_view_flows_and_ops(qtbot) -> None:
    """Verify segmented switcher, Upload Selected / Start Playwright Upload auto-switch, inline confirm, retry failed, inspect, and pause/resume/stop."""
    from ui.styles.theme_manager import apply_theme

    class _SpyWorkers:
        def __init__(self) -> None:
            self.batch_calls: list[list[str]] = []
            self.batch_cbs: dict[str, Any] = {}
            self.paused_ids: list[str] = []
            self.resumed_ids: list[str] = []
            self.cancelled_ids: list[str] = []
            self.confirmed_ids: list[str] = []

        def get_browser_resource_snapshot(self) -> dict[str, int]:
            return {"active_uploads": 1, "max_concurrent_uploads": 1, "max_active_browsers": 2}

        def run_quick_upload_batch_async(self, task_ids, **kw) -> str:
            self.batch_calls.append(list(task_ids))
            self.batch_cbs = dict(kw)
            return "run-spy-1"

        def pause_quick_batch(self, rid: str) -> bool:
            self.paused_ids.append(rid)
            return True

        def resume_quick_batch(self, rid: str) -> bool:
            self.resumed_ids.append(rid)
            return True

        def cancel_quick_batch(self, rid: str) -> bool:
            self.cancelled_ids.append(rid)
            return True

        def cancel_playwright_upload(self, _tid: str) -> bool:
            return False

        def confirm_playwright_upload(self, tid: str) -> bool:
            self.confirmed_ids.append(tid)
            return True

    tasks = [
        {
            "id": "r1",
            "is_simulated": False,
            "video_filename": "Ep01.mp4",
            "title": "Episode 01 Launch",
            "channel_id": "ch_1",
            "channel_name": "Studio Alpha",
            "visibility": "scheduled",
            "scheduled_publish_utc": "2026-12-25T10:00:00Z",
            "scheduled_timezone": "UTC",
            "upload_stage": "queued",
            "progress_percent": 0,
            "verification_status": "not_verified",
            "retry_count": 0,
            "max_retries": 3,
        },
        {
            "id": "r2",
            "is_simulated": False,
            "video_filename": "Ep02.mp4",
            "title": "Episode 02 Deep Dive",
            "channel_id": "ch_1",
            "channel_name": "Studio Alpha",
            "visibility": "public",
            "upload_stage": "queued",
            "progress_percent": 0,
            "verification_status": "not_verified",
            "retry_count": 0,
            "max_retries": 3,
        },
    ]

    core = _DummyCore(tasks)
    workers = _SpyWorkers()
    page = UploadQueuePage(core, workers, lambda *_a: None)  # type: ignore[arg-type]
    history_signals: list[str] = []
    page.open_page_requested.connect(history_signals.append)
    qtbot.addWidget(page)
    page.resize(1440, 860)
    page.show()
    page.refresh()
    qtbot.wait(30)

    # Default section is Queue Tasks
    assert page._section == "queue"
    assert page._view_stack.currentIndex() == 0

    # Select r1 + r2 and click Upload Selected -> auto-switches to Upload Progress
    page._table.selectRow(0)
    from PySide6.QtCore import QItemSelectionModel

    sel_model = page._table.selectionModel()
    idx2 = page._table.model().index(1, 0)
    sel_model.select(idx2, QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
    page._hdr_upload_selected_btn.click()

    assert page._section == "progress"
    assert page._view_stack.currentIndex() == 1
    assert workers.batch_calls == [["r1", "r2"]]
    pv = page._progress_view
    assert pv.is_running() is True
    assert pv._kpi_total_lbl.text() == "2"
    assert not hasattr(pv, "_run_mode_badge")
    assert not hasattr(pv, "_cur_mode_badge")
    assert "0/2" in page._seg_btns["progress"].text()

    # Pause / Resume / Stop buttons wire to WorkerManager
    pv.pause_btn.click()
    assert workers.paused_ids == ["run-spy-1"]
    assert pv.resume_btn.isEnabled() is True
    pv.resume_btn.click()
    assert workers.resumed_ids == ["run-spy-1"]
    pv.stop_btn.click()
    assert workers.cancelled_ids == ["run-spy-1"]

    # Live progress: uploading -> awaiting_confirmation -> inline Confirm Publish
    workers.batch_cbs["on_task_progress"](
        {"task_id": "r1", "stage": "uploading", "progress_percent": 55, "message": "Uploading 55%"}
    )
    assert pv._kpi_active_lbl.text() == "1"
    assert pv._cur_upload_pct_lbl.text() == "55%"

    workers.batch_cbs["on_task_progress"](
        {
            "task_id": "r1",
            "stage": "awaiting_confirmation",
            "progress_percent": 95,
            "message": "Paused for manual confirmation",
        }
    )
    assert pv._cur_confirm_row.isHidden() is False
    pv._inline_confirm_btn.click()
    assert workers.confirmed_ids == ["r1"]

    # Complete r1 with URL, fail r2 -> Retry Failed button appears for only r2
    workers.batch_cbs["on_task_progress"](
        {
            "task_id": "r1",
            "stage": "completed",
            "progress_percent": 100,
            "youtube_video_id": "VID_R1",
            "youtube_video_url": "https://youtu.be/VID_R1",
            "message": "Published",
        }
    )
    workers.batch_cbs["on_task_progress"](
        {"task_id": "r2", "stage": "failed", "progress_percent": 30, "message": "Network timeout"}
    )
    workers.batch_cbs["on_success"]({"completed": 1, "cancelled": False})

    assert pv.is_running() is False
    assert pv._kpi_done_lbl.text() == "1"
    assert pv._kpi_failed_lbl.text() == "1"
    assert pv.retry_failed_btn.isHidden() is False
    assert "(1)" in pv.retry_failed_btn.text()
    assert pv.view_history_btn.isHidden() is False
    pv.view_history_btn.click()
    assert history_signals == ["history"]

    # Click Retry Failed -> relaunches only r2
    pv.retry_failed_btn.click()
    assert workers.batch_calls[-1] == ["r2"]

    # Inspect in Queue switches back and selects r2
    page._inspect_task_in_queue("r2")
    assert page._section == "queue"
    assert page._raw_selected_task() is not None
    assert page._raw_selected_task()["id"] == "r2"

    # Start Playwright Upload (inspector button) also switches to Upload Progress
    page._table.selectRow(0)
    page._start_btn.click()
    assert page._section == "progress"
    assert workers.batch_calls[-1] == ["r1"]

    # Theme refresh in both dark & light modes runs cleanly
    apply_theme("light")
    page.refresh_theme()
    apply_theme("dark")
    page.refresh_theme()
