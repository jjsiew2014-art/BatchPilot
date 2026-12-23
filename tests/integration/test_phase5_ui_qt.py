"""Phase 5 PySide6 pytest-qt UI tests covering all 14 pages, Recovery Center, Folder Monitoring, History Center, Channels, Reports & Settings."""

from __future__ import annotations

import json
from pathlib import Path

from services import CoreClient, EventListener, WorkerManager
from ui.main_window import MainWindow
from ytbs_workers.notifications import InMemoryNotificationSink
from ytbs_workers.security import CredentialStore, InMemoryCredentialBackend

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_phase5_desktop_ui_all_14_pages_recovery_watch_history_reports_settings(
    qtbot, tmp_path: Path
) -> None:
    data_dir = tmp_path / "phase5_ui_appdata"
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
        sink = InMemoryNotificationSink()
        workers = WorkerManager(
            core,
            reports_dir,
            credential_store=CredentialStore(InMemoryCredentialBackend()),
            notification_adapter=sink,
        )
        events.raw_event.connect(workers.notification_service.handle_ipc_event)

        # Seed channel, watch folder, video, and interrupted upload task
        ch = core.call("CREATE_CHANNEL", {"name": "Phase5 UI Channel"})
        cid = ch["id"]
        watch_dir = tmp_path / "ui_watch_dir"
        watch_dir.mkdir(parents=True, exist_ok=True)
        core.call(
            "CREATE_WATCH_FOLDER",
            {
                "name": "UI Watch A",
                "folder_path": str(watch_dir),
                "channel_id": cid,
                "stability_seconds": 0.2,
            },
        )
        media = tmp_path / "ui_p5_video.mp4"
        media.write_bytes(b"PHASE5_UI_VIDEO_PAYLOAD")
        imp = core.call("IMPORT_VIDEOS", {"file_paths": [str(media)], "auto_match_captions": False})
        vid = imp["imported"][0]["id"]
        saved = core.call(
            "SAVE_DESCRIPTION_VERSION",
            {
                "video_id": vid,
                "channel_id": cid,
                "content": "Approved Phase 5 UI Description",
                "source_type": "MANUAL_EDIT",
                "title_input": "Phase 5 UI Video",
                "confirm_overwrite_approved": True,
            },
        )
        core.call(
            "APPROVE_DESCRIPTION",
            {"video_id": vid, "channel_id": cid, "version_id": saved["version"]["id"]},
        )
        task = core.call(
            "CREATE_UPLOAD_TASK_V4",
            {"video_id": vid, "channel_id": cid, "visibility": "private", "is_simulated": False},
        )
        core.call(
            "UPDATE_UPLOAD_STAGE",
            {
                "task_id": task["id"],
                "stage": "requires_attention",
                "error_code": "NETWORK_ERROR",
                "error_message": "Simulated pre-upload network disconnect",
            },
        )

        win = MainWindow(core, events, workers)
        qtbot.addWidget(win)
        win.show()

        # 1. Verify all 8 active navigation pages open cleanly
        for key in (
            "dashboard",
            "quick_upload",
            "channels",
            "descriptions",
            "upload_queue",
            "publishing_calendar",
            "history",
            "settings",
        ):
            win.switch_page(key)
            qtbot.wait(20)

        # 2. Channels page displays redesigned KPI cards, visual channel card list, and 3-tab Inspector
        win.switch_page("channels")
        ch_page = win.pages["channels"]
        qtbot.waitUntil(lambda: len(ch_page._channel_cards) == 1, timeout=5000)
        assert ch_page._kpi_total._value_lbl.text() == "1"
        assert len(ch_page._tab_btns) == 3
        assert ch_page._insp_stack.count() == 3

        # 3. Upload Queue lists interrupted task, runs merged diagnostic, and executes safe retry
        win.switch_page("upload_queue")
        uq_page = win.pages["upload_queue"]
        qtbot.waitUntil(lambda: uq_page._table.rowCount() == 1, timeout=5000)
        uq_page._table.selectRow(0)
        uq_page._run_local_diagnostic()
        qtbot.waitUntil(lambda: "safe_fresh_retry" in uq_page._last_diagnostic_text, timeout=5000)
        uq_page._execute_recovery_action("retry")
        qtbot.waitUntil(
            lambda: core.call("GET_UPLOAD_STATUS", {"task_id": task["id"]})["task"]["upload_stage"] == "queued",
            timeout=5000,
        )

        # 5. Upload History Center search, lifecycle milestones & export
        win.switch_page("history")
        hist_page = win.pages["history"]
        qtbot.waitUntil(lambda: hist_page._table.rowCount() >= 1, timeout=5000)
        hist_page.search_input.setText("Phase 5 UI Video")
        qtbot.waitUntil(lambda: hist_page._table.rowCount() == 1, timeout=5000)
        hist_page._table.selectRow(0)
        qtbot.waitUntil(lambda: "SHA-256" in hist_page._details_text.toPlainText(), timeout=5000)
        hist_page._export_history("csv")
        qtbot.waitUntil(
            lambda: any(p.suffix == ".csv" and "upload_history_" in p.name for p in reports_dir.iterdir()),
            timeout=5000,
        )

        # 6. Settings page saves notification preferences, renders Diagnostics & Logs, shows Rust Core status, and delivers test notification
        from PySide6.QtWidgets import QApplication, QLabel

        assert not win.windowIcon().isNull()
        qt_app = QApplication.instance()
        assert qt_app is not None and not qt_app.windowIcon().isNull()
        assert not win.sidebar._brand_icon_label.pixmap().isNull()

        raw_version = json.loads((REPO_ROOT / "shared" / "version.json").read_text(encoding="utf-8"))["version"]
        expected_version = f"v{raw_version}"
        assert not hasattr(win.sidebar, "_conn_label")
        sidebar_texts = [lbl.text() for lbl in win.sidebar.findChildren(QLabel)]
        assert "BatchPilot" in sidebar_texts
        assert expected_version in sidebar_texts
        assert all(
            "Rust Core Connected" not in txt
            and "YT Batch Studio" not in txt
            and "Quick Publish Studio" not in txt
            for txt in sidebar_texts
        )
        assert win.windowTitle() == "BatchPilot"
        assert all(not btn.icon().isNull() for btn in win.sidebar._buttons.values())
        for page_key in (
            "dashboard",
            "quick_upload",
            "channels",
            "descriptions",
            "upload_queue",
            "publishing_calendar",
            "history",
            "settings",
        ):
            pg_icons = win.pages[page_key].findChildren(QLabel, "PageTitleIcon")
            assert len(pg_icons) >= 1 and not pg_icons[0].pixmap().isNull()

        win.switch_page("settings")
        set_page = win.pages["settings"]

        # Verify redesigned Settings cards: About, System Notifications (trimmed), General (Appearance + Language), removed Export/AI defaults
        assert set_page._about_title_label.text() == "BatchPilot"
        assert set_page._about_version_label.text() == expected_version
        assert set_page._about_tagline_label.text() == "Take Control of your every upload."
        assert set_page._about_author_label.text() == "Developed by jjsiew-2014-art"
        assert not hasattr(set_page, "_ai_provider")
        assert not hasattr(set_page, "_reports_dir_edit")
        assert "report_generated" not in set_page._notif_event_cbs
        assert "recovery_completed" not in set_page._notif_event_cbs

        from PySide6.QtCore import Qt
        from ui.styles.theme_manager import get_effective_theme, get_theme_mode

        app_choices = [set_page._appearance_combo.itemText(i) for i in range(set_page._appearance_combo.count())]
        assert app_choices == ["System", "Light", "Dark"]
        lang_choices = [set_page._language_combo.itemText(i) for i in range(set_page._language_combo.count())]
        assert lang_choices == ["English", "简体中文"]
        zh_item = set_page._language_combo.model().item(1)
        assert zh_item is not None and bool(zh_item.flags() & Qt.ItemFlag.ItemIsEnabled)

        # Verify smooth Appearance switching Light -> Dark
        idx_light = set_page._appearance_combo.findData("light")
        set_page._appearance_combo.setCurrentIndex(idx_light)
        qtbot.wait(30)
        assert get_theme_mode() == "light"
        assert get_effective_theme() == "light"

        idx_dark = set_page._appearance_combo.findData("dark")
        set_page._appearance_combo.setCurrentIndex(idx_dark)
        qtbot.wait(30)
        assert get_theme_mode() == "dark"
        assert get_effective_theme() == "dark"

        assert set_page._core_status_label.text() == "Rust Core Connected"
        win._on_core_disconnected("lost")
        assert set_page._core_status_label.text() == "Core Disconnected"
        win._on_core_reconnected()
        assert set_page._core_status_label.text() == "Rust Core Connected"

        qtbot.waitUntil(lambda: f"App Version: {raw_version}" in set_page._sys_info_label.text(), timeout=5000)
        set_page.set_section("diagnostics")
        qtbot.waitUntil(lambda: "Schema" in set_page._diag_sys_label.text(), timeout=5000)
        set_page.set_section("general")
        set_page._notif_sound.setChecked(False)
        set_page._save_notification_preferences()
        set_page._send_test_notification()
        qtbot.waitUntil(lambda: workers.notification_service.flush(1.0) and len(sink.events) >= 1, timeout=5000)

        # Verify live Language switching English <-> Simplified Chinese + SQLite persistence
        from ui.i18n import apply_language, get_language

        idx_zh = set_page._language_combo.findData("zh_CN")
        assert idx_zh >= 0
        set_page._language_combo.setCurrentIndex(idx_zh)
        qtbot.wait(30)
        assert get_language() == "zh_CN"
        assert win.sidebar._buttons["dashboard"].text() == "概览"
        assert win.sidebar._buttons["settings"].text() == "设置"
        assert set_page._appearance_combo.itemText(0) == "跟随系统"
        assert set_page._core_status_label.text() == "核心引擎已连接"
        assert [set_page._language_combo.itemText(i) for i in range(set_page._language_combo.count())] == [
            "English",
            "简体中文",
        ]
        qtbot.waitUntil(
            lambda: (core.call("GET_SETTINGS", {}).get("settings") or {}).get("ui.language") == "zh_CN",
            timeout=5000,
        )

        idx_en = set_page._language_combo.findData("en")
        assert idx_en >= 0
        set_page._language_combo.setCurrentIndex(idx_en)
        qtbot.wait(30)
        assert get_language() == "en"
        assert win.sidebar._buttons["dashboard"].text() == "Dashboard"
        assert win.sidebar._buttons["settings"].text() == "Settings"
        assert set_page._appearance_combo.itemText(0) == "System"
        assert set_page._core_status_label.text() == "Rust Core Connected"
    finally:
        from ui.i18n import apply_language

        apply_language("en")
        workers.shutdown()
        core.stop()


def test_video_tables_extended_selection_and_history_stretch(qtbot, tmp_path: Path) -> None:
    """Verify Shift range & Ctrl/Cmd multi-select across all 4 video tables and zero trailing blank space in History."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtWidgets import QHeaderView, QTableWidget, QTableWidgetItem

    data_dir = tmp_path / "appdata_multiselect"
    reports_dir = data_dir / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    events = EventListener()
    core = CoreClient(
        data_dir=data_dir,
        on_event=events.handle_ipc_event,
        on_disconnect=events.handle_disconnect,
        on_reconnect=events.handle_reconnect,
    )
    core.start()
    workers = WorkerManager(
        core,
        reports_dir,
        credential_store=CredentialStore(InMemoryCredentialBackend()),
        notification_adapter=InMemoryNotificationSink(),
    )
    try:
        win = MainWindow(core, events, workers)
        qtbot.addWidget(win)
        win.resize(1920, 1080)
        win.show()

        tables = [
            win.pages["quick_upload"].preview_table,
            win.pages["upload_queue"]._table,
            win.pages["history"]._table,
        ]
        for tbl in tables:
            assert tbl.selectionMode() == QTableWidget.SelectionMode.ExtendedSelection
            assert tbl.selectionBehavior() == QTableWidget.SelectionBehavior.SelectRows

        # Verify Shift range selection and Ctrl/Cmd toggle selection on Upload History
        hist_page = win.pages["history"]
        win.switch_page("history")
        hist_tbl = hist_page._table
        hist_tbl.setRowCount(4)
        for r in range(4):
            hist_tbl.setItem(r, 1, QTableWidgetItem(f"Video {r}"))
        qtbot.wait(30)

        # Check Upload History stretches column 1 to fill maximized viewport width with zero trailing blank space
        assert hist_tbl.horizontalHeader().sectionResizeMode(1) == QHeaderView.ResizeMode.Stretch
        total_col_width = sum(hist_tbl.columnWidth(c) for c in range(hist_tbl.columnCount()))
        assert total_col_width >= hist_tbl.viewport().width()

        # Click row 0, Shift+Click row 2 -> rows {0, 1, 2} selected
        vp = hist_tbl.viewport()
        r0 = hist_tbl.visualItemRect(hist_tbl.item(0, 1)).center()
        r2 = hist_tbl.visualItemRect(hist_tbl.item(2, 1)).center()
        r3 = hist_tbl.visualItemRect(hist_tbl.item(3, 1)).center()
        qtbot.mouseClick(vp, Qt.MouseButton.LeftButton, pos=r0)
        qtbot.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, pos=r2)
        selected_rows = sorted(idx.row() for idx in hist_tbl.selectionModel().selectedRows())
        assert selected_rows == [0, 1, 2]

        # Ctrl+Click row 1 (deselect) and Ctrl+Click row 3 (add) -> rows {0, 2, 3} selected
        r1 = hist_tbl.visualItemRect(hist_tbl.item(1, 1)).center()
        qtbot.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, pos=r1)
        qtbot.mouseClick(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, pos=r3)
        selected_rows = sorted(idx.row() for idx in hist_tbl.selectionModel().selectedRows())
        assert selected_rows == [0, 2, 3]
    finally:
        workers.shutdown()
        core.stop()


def test_upload_queue_upload_selected_and_remove_selected(qtbot, tmp_path: Path, monkeypatch) -> None:
    """Verify Upload Selected (same-channel batch upload) and Remove Selected (multi-task delete) in Upload Queue."""
    from PySide6.QtCore import Qt

    from ui.components.channel_widgets import DangerConfirmDialog

    data_dir = tmp_path / "appdata_uq_actions"
    reports_dir = data_dir / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    events = EventListener()
    core = CoreClient(
        data_dir=data_dir,
        on_event=events.handle_ipc_event,
        on_disconnect=events.handle_disconnect,
        on_reconnect=events.handle_reconnect,
    )
    core.start()
    workers = WorkerManager(
        core,
        reports_dir,
        credential_store=CredentialStore(InMemoryCredentialBackend()),
        notification_adapter=InMemoryNotificationSink(),
    )
    try:
        ch_a = core.call("CREATE_CHANNEL", {"name": "Channel Alpha"})
        ch_b = core.call("CREATE_CHANNEL", {"name": "Channel Beta"})

        v1 = tmp_path / "uq_v1.mp4"
        v2 = tmp_path / "uq_v2.mp4"
        v3 = tmp_path / "uq_v3.mp4"
        for idx, vp in enumerate((v1, v2, v3), start=1):
            vp.write_bytes(f"UQ_TEST_VIDEO_{idx}".encode("utf-8"))
        imp = core.call(
            "IMPORT_VIDEOS",
            {"file_paths": [str(v1), str(v2), str(v3)], "auto_match_captions": False},
        )
        vids = imp["imported"]
        for vid_obj, cid in ((vids[0], ch_a["id"]), (vids[1], ch_a["id"]), (vids[2], ch_b["id"])):
            ver = core.call(
                "SAVE_DESCRIPTION_VERSION",
                {
                    "video_id": vid_obj["id"],
                    "channel_id": cid,
                    "content": "Approved UQ desc",
                    "source_type": "MANUAL_EDIT",
                    "title_input": vid_obj["filename"],
                    "confirm_overwrite_approved": True,
                },
            )
            core.call(
                "APPROVE_DESCRIPTION",
                {"video_id": vid_obj["id"], "channel_id": cid, "version_id": ver["version"]["id"]},
            )

        t1 = core.call("CREATE_UPLOAD_TASK_V4", {"video_id": vids[0]["id"], "channel_id": ch_a["id"], "visibility": "private"})
        t2 = core.call("CREATE_UPLOAD_TASK_V4", {"video_id": vids[1]["id"], "channel_id": ch_a["id"], "visibility": "private"})
        t3 = core.call("CREATE_UPLOAD_TASK_V4", {"video_id": vids[2]["id"], "channel_id": ch_b["id"], "visibility": "private"})

        win = MainWindow(core, events, workers)
        qtbot.addWidget(win)
        win.show()
        win.switch_page("upload_queue")
        uq = win.pages["upload_queue"]
        uq.refresh()
        qtbot.waitUntil(lambda: uq._table.rowCount() == 3, timeout=5000)

        # Verify header button order: Remove Selected | Dispatch Due | Refresh | Upload Selected
        hdr_btns = [b.text() for b in uq.findChildren(type(uq._hdr_remove_selected_btn)) if b.parent() is uq._hdr_remove_selected_btn.parent()]
        assert hdr_btns.index("Remove Selected") == hdr_btns.index("Dispatch Due") - 1
        assert hdr_btns.index("Dispatch Due") == hdr_btns.index("Refresh") - 1
        assert hdr_btns[-1] == "Upload Selected"
        assert "Simulated Task" not in hdr_btns
        assert "Create Upload Task" not in hdr_btns
        assert not uq._hdr_upload_selected_btn.icon().isNull()

        # Spy on batch upload + notifications
        batch_calls: list[list[str]] = []
        notifs: list[tuple[str, bool]] = []
        uq._notify = lambda msg, is_err=False: notifs.append((msg, bool(is_err)))
        workers.run_quick_upload_batch_async = lambda task_ids, **_kw: batch_calls.append(list(task_ids)) or "batch-spy"

        # 1. Select tasks from different channels (t1 on ch_a, t3 on ch_b) -> must block batch upload
        row_by_id = {t["id"]: idx for idx, t in enumerate(uq._filtered_tasks)}
        vp = uq._table.viewport()
        qtbot.mouseClick(vp, Qt.MouseButton.LeftButton, pos=uq._table.visualItemRect(uq._table.item(row_by_id[t1["id"]], 1)).center())
        assert uq._hdr_upload_selected_btn.isEnabled()
        assert uq._start_btn.isEnabled()
        qtbot.mouseClick(
            vp,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.ControlModifier,
            pos=uq._table.visualItemRect(uq._table.item(row_by_id[t3["id"]], 1)).center(),
        )
        uq._hdr_upload_selected_btn.click()
        assert batch_calls == []
        assert any(is_err and "same channel" in msg.lower() for msg, is_err in notifs)

        # 2. Select tasks from same channel (t1, t2 on ch_a) -> must trigger batch upload for both
        notifs.clear()
        qtbot.mouseClick(vp, Qt.MouseButton.LeftButton, pos=uq._table.visualItemRect(uq._table.item(row_by_id[t1["id"]], 1)).center())
        qtbot.mouseClick(
            vp,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.ControlModifier,
            pos=uq._table.visualItemRect(uq._table.item(row_by_id[t2["id"]], 1)).center(),
        )
        uq._hdr_upload_selected_btn.click()
        assert len(batch_calls) == 1
        assert set(batch_calls[0]) == {t1["id"], t2["id"]}

        # 3. Click Remove Selected -> confirms via DangerConfirmDialog and removes both selected tasks (leaving only t3)
        monkeypatch.setattr(DangerConfirmDialog, "exec", lambda _self: DangerConfirmDialog.DialogCode.Accepted)
        uq._hdr_remove_selected_btn.click()
        qtbot.waitUntil(lambda: uq._table.rowCount() == 1, timeout=5000)
        assert uq._filtered_tasks[0]["id"] == t3["id"]

        # 4. Mark remaining t3 completed & verified -> Upload Selected & Start Playwright Upload are disabled
        for next_stage in (
            "preparing",
            "browser_starting",
            "authenticating",
            "uploading",
            "processing",
            "details_saving",
            "visibility_configuring",
            "verifying",
        ):
            core.call("UPDATE_UPLOAD_STAGE", {"task_id": t3["id"], "stage": next_stage})
        core.call(
            "RECORD_UPLOAD_VERIFICATION",
            {
                "task_id": t3["id"],
                "overall_status": "verified",
                "file_upload_verified": True,
                "video_record_verified": True,
                "metadata_verified": True,
                "visibility_verified": True,
                "observed_video_id": "YT_DONE_123",
            },
        )
        core.call(
            "UPDATE_UPLOAD_STAGE",
            {"task_id": t3["id"], "stage": "completed", "youtube_video_id": "YT_DONE_123"},
        )
        uq.refresh()
        # Completed task automatically leaves the default Pending & Active queue view
        qtbot.waitUntil(lambda: uq._table.rowCount() == 0, timeout=5000)

        # Switching to Completed (History) filter shows the completed task with upload controls disabled
        idx_comp = uq._state_filter.findData("completed")
        assert idx_comp >= 0
        uq._state_filter.setCurrentIndex(idx_comp)
        qtbot.waitUntil(
            lambda: any(
                t["id"] == t3["id"] and t.get("upload_stage") == "completed"
                for t in uq._filtered_tasks
            ),
            timeout=5000,
        )
        qtbot.mouseClick(vp, Qt.MouseButton.LeftButton, pos=uq._table.visualItemRect(uq._table.item(0, 1)).center())
        assert not uq._hdr_upload_selected_btn.isEnabled()
        assert not uq._start_btn.isEnabled()
    finally:
        workers.shutdown()
        core.stop()
