"""PySide6 UI integration tests using pytest-qt against the real Rust Core Engine."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer

from services import CoreClient, EventListener, WorkerManager
from ui.main_window import MainWindow

FIXTURE_DATASET = Path(__file__).resolve().parents[1] / "fixtures" / "caption_dataset"


def test_main_window_launches_switches_pages_and_stays_responsive_during_import(
    qtbot, tmp_path: Path
) -> None:
    data_dir = tmp_path / "ui_appdata"
    events = EventListener()
    core = CoreClient(
        data_dir=data_dir,
        on_event=events.handle_ipc_event,
        on_disconnect=events.handle_disconnect,
        on_reconnect=events.handle_reconnect,
    )
    core.start()
    try:
        reports_dir = data_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        workers = WorkerManager(core, reports_dir)

        win = MainWindow(core, events, workers)
        qtbot.addWidget(win)
        win.show()

        # Verify all active sidebar pages switch cleanly without errors
        for key in (
            "quick_upload",
            "channels",
            "video_library",
            "descriptions",
            "scheduler",
            "upload_queue",
            "history",
            "settings",
            "dashboard",
        ):
            win.switch_page(key)
            qtbot.wait(30)

        # Verify UI event loop stays responsive (heartbeat timer keeps ticking) during async folder import
        ticks = 0

        def _tick() -> None:
            nonlocal ticks
            ticks += 1

        timer = QTimer()
        timer.timeout.connect(_tick)
        timer.start(10)

        import_done = False

        def _on_done(_summary) -> None:
            nonlocal import_done
            import_done = True

        win.switch_page("video_library")
        core.call_async(
            "IMPORT_FOLDER",
            {"folder_path": str(FIXTURE_DATASET), "recursive": False, "auto_match_captions": True},
            on_success=_on_done,
        )

        qtbot.waitUntil(lambda: import_done, timeout=10000)
        timer.stop()
        assert ticks >= 1, "Qt UI event loop must continue ticking during background video import"

        # Switch to Dashboard and confirm real SQLite stats populate
        win.switch_page("dashboard")
        dash = win.pages["dashboard"]
        qtbot.waitUntil(lambda: dash._card_videos._value.text() == "5", timeout=5000)
        assert dash._card_videos._value.text() == "5"
    finally:
        core.stop()


def test_ui_worker_workflow_description_mock_upload_and_report(qtbot, tmp_path: Path) -> None:
    data_dir = tmp_path / "ui_workflow_data"
    events = EventListener()
    core = CoreClient(
        data_dir=data_dir,
        on_event=events.handle_ipc_event,
        on_disconnect=events.handle_disconnect,
        on_reconnect=events.handle_reconnect,
    )
    core.start()
    try:
        reports_dir = data_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        workers = WorkerManager(core, reports_dir)

        ch = core.call("CREATE_CHANNEL", {"name": "Studio Test Channel"})
        imp = core.call(
            "IMPORT_FOLDER",
            {"folder_path": str(FIXTURE_DATASET), "recursive": False, "auto_match_captions": True},
        )
        v0 = imp["imported"][0]

        task = core.call(
            "CREATE_TASK",
            {"video_id": v0["id"], "channel_id": ch["id"], "is_simulated": True},
        )
        task_views = core.call("LIST_TASKS", {})["tasks"]
        tv = next(t for t in task_views if t["id"] == task["id"])

        upload_result_holder: list = []
        workers.run_simulated_upload_async(
            tv,
            str(ch["profile_dir"]),
            on_success=upload_result_holder.append,
        )
        qtbot.waitUntil(lambda: len(upload_result_holder) == 1, timeout=10000)
        assert upload_result_holder[0].is_simulated is True
        assert upload_result_holder[0].status.value == "completed"

        export_holder: list = []
        workers.export_report_async("html", on_success=export_holder.append, on_error=lambda e: (_ for _ in ()).throw(e))
        qtbot.waitUntil(lambda: len(export_holder) == 1, timeout=5000)
        assert Path(export_holder[0].file_path).is_file()

        win = MainWindow(core, events, workers)
        qtbot.addWidget(win)
        win.switch_page("dashboard")
        dash = win.pages["dashboard"]
        qtbot.waitUntil(lambda: dash._card_completed._value.text() == "1", timeout=5000)
        assert dash._card_channels._value.text() == "1"
        assert dash._card_completed._value.text() == "1"
    finally:
        core.stop()
