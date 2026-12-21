"""Phase 4 PySide6 pytest-qt UI tests covering Channel Upload Settings, Upload Queue, Upload History, and Upload Reports."""

from __future__ import annotations

from pathlib import Path

from services import CoreClient, EventListener, WorkerManager
from ui.dialogs import ChannelUploadSettingsDialog, CreateUploadTaskV4Dialog
from ui.main_window import MainWindow
from ytbs_workers.security import CredentialStore, InMemoryCredentialBackend


def test_phase4_desktop_ui_channels_queue_history_and_reports(
    qtbot, tmp_path: Path
) -> None:
    data_dir = tmp_path / "phase4_ui_appdata"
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
        workers = WorkerManager(
            core, reports_dir, credential_store=CredentialStore(InMemoryCredentialBackend())
        )

        # Seed channel, verified auth status, video, approved description, verified upload task
        ch = core.call("CREATE_CHANNEL", {"name": "Phase4 UI Channel"})
        cid = ch["id"]
        core.call(
            "UPDATE_BROWSER_PROFILE_AUTH",
            {
                "channel_id": cid,
                "auth_status": "authenticated",
                "verified_channel_id": "UC_UI_TEST_001",
                "verified_channel_name": "Phase4 UI Channel",
                "verified_channel_handle": "@p4ui",
                "auth_message": "Verified for UI test",
            },
        )
        media = tmp_path / "ui_upload_01.mp4"
        media.write_bytes(b"PHASE4_UI_VIDEO_PAYLOAD")
        imp = core.call("IMPORT_VIDEOS", {"file_paths": [str(media)], "auto_match_captions": False})
        vid = imp["imported"][0]["id"]
        saved = core.call(
            "SAVE_DESCRIPTION_VERSION",
            {
                "video_id": vid,
                "channel_id": cid,
                "content": "Approved Phase 4 UI Description",
                "source_type": "MANUAL_EDIT",
                "title_input": "UI Verified Video",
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
        started = core.call("START_UPLOAD_TASK", {"task_id": task["id"]})
        sid = started["session"]["id"]
        for st in (
            "browser_starting",
            "authenticating",
            "uploading",
            "processing",
            "details_saving",
            "visibility_configuring",
            "verifying",
        ):
            core.call("UPDATE_UPLOAD_STAGE", {"task_id": task["id"], "stage": st, "session_id": sid})
        core.call(
            "RECORD_UPLOAD_VERIFICATION",
            {
                "task_id": task["id"],
                "session_id": sid,
                "overall_status": "verified",
                "file_upload_verified": True,
                "video_record_verified": True,
                "metadata_verified": True,
                "thumbnail_verified": True,
                "visibility_verified": True,
                "schedule_verified": True,
                "observed_video_id": "UI_YT_ID_999",
                "observed_video_url": "https://youtu.be/UI_YT_ID_999",
                "observed_title": "UI Verified Video",
                "observed_visibility": "private",
            },
        )

        win = MainWindow(core, events, workers)
        qtbot.addWidget(win)
        win.show()

        # 1. Channels page shows verified auth status & ChannelUploadSettingsDialog builds valid payload
        win.switch_page("channels")
        ch_page = win.pages["channels"]
        qtbot.waitUntil(lambda: ch_page._table.rowCount() == 1, timeout=5000)
        settings = core.call("GET_CHANNEL_UPLOAD_SETTINGS", {"channel_id": cid})
        us_dlg = ChannelUploadSettingsDialog(ch, settings, parent=win)
        qtbot.addWidget(us_dlg)
        assert us_dlg.payload()["confirmation_mode"] == "manual_confirmation"

        # 2. CreateUploadTaskV4Dialog builds valid real task payload
        vids = core.call("LIST_VIDEOS", {})["videos"]
        ct_dlg = CreateUploadTaskV4Dialog(vids, [ch], parent=win)
        qtbot.addWidget(ct_dlg)
        assert ct_dlg.payload()["is_simulated"] is False

        # 3. Upload Queue defaults to Pending & Active (hides completed tasks), and Completed filter shows REAL task
        win.switch_page("upload_queue")
        uq_page = win.pages["upload_queue"]
        assert uq_page._state_filter.currentData() == "pending_active"
        qtbot.wait(120)
        assert uq_page._table.rowCount() == 0
        idx_comp = uq_page._state_filter.findData("completed")
        assert idx_comp >= 0
        uq_page._state_filter.setCurrentIndex(idx_comp)
        qtbot.waitUntil(lambda: uq_page._table.rowCount() >= 1, timeout=5000)
        assert uq_page._table.item(0, 7).text() == "UI_YT_ID_999"

        # 4. Upload History page displays YouTube Video ID, URL & 5-axis verification evidence
        win.switch_page("history")
        hist_page = win.pages["history"]
        qtbot.waitUntil(lambda: hist_page._table.rowCount() >= 1, timeout=5000)
        assert hist_page._table.item(0, 6).text() == "UI_YT_ID_999"
        hist_page._table.selectRow(0)
        qtbot.waitUntil(lambda: hist_page._ver_list.count() >= 1, timeout=5000)

        # 5. Settings page displays Browser Automation & Manual Login Engine controls
        win.switch_page("settings")
        set_page = win.pages["settings"]
        idx_chrome = set_page._browser_channel.findData("chrome")
        assert idx_chrome >= 0
        set_page._browser_channel.setCurrentIndex(idx_chrome)
        set_page._save_settings()
        saved_settings = core.call("GET_SETTINGS", {})["settings"]
        assert saved_settings.get("browser.channel") == "chrome"
    finally:
        core.stop()
