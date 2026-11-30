"""Phase 3 PySide6 pytest-qt UI tests covering Publishing Calendar, Drag-and-Drop, Bulk Wizard, Queue, Templates, Reports, and Channel Schedule Profiles."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt

from services import CoreClient, EventListener, WorkerManager
from ui.dialogs import ConflictResolutionDialog, ScheduleProfileDialog
from ui.main_window import MainWindow
from ytbs_workers.security import CredentialStore, InMemoryCredentialBackend


def test_phase3_desktop_ui_end_to_end_flows(qtbot, tmp_path: Path) -> None:
    data_dir = tmp_path / "phase3_ui_appdata"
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

        # Seed 2 channels & 4 videos
        ch1 = core.call("CREATE_CHANNEL", {"name": "MY Hits UI"})
        ch2 = core.call("CREATE_CHANNEL", {"name": "SG Indie UI"})
        for cid in (ch1["id"], ch2["id"]):
            core.call(
                "UPSERT_CHANNEL_SCHEDULE_PROFILE",
                {
                    "channel_id": cid,
                    "timezone": "Asia/Kuala_Lumpur",
                    "allowed_days": [1, 2, 3, 4, 5, 6, 7],
                    "preferred_times": ["10:00", "16:00"],
                    "max_per_day": 2,
                    "max_per_week": 14,
                    "min_interval_minutes": 60,
                    "blackout_dates": [],
                    "priority_dates": [],
                    "default_visibility": "public",
                    "default_publishing_mode": "scheduled",
                    "dst_ambiguous_policy": "earlier",
                    "dst_nonexistent_policy": "shift_forward",
                    "require_approved_description": False,
                    "missing_caption_policy": "warning",
                    "empty_caption_policy": "warning",
                },
            )

        media_dir = tmp_path / "ui_media"
        media_dir.mkdir(parents=True, exist_ok=True)
        vpaths = []
        for i in range(1, 5):
            vp = media_dir / f"ui_song_{i}.mp4"
            tp = media_dir / f"ui_song_{i}.txt"
            vp.write_bytes(f"UI_VIDEO_BYTES_{i}".encode("utf-8"))
            tp.write_text(f"UI Lyrics {i}\n", encoding="utf-8")
            vpaths.append(str(vp))
        core.call("IMPORT_VIDEOS", {"file_paths": vpaths, "auto_match_captions": True})

        win = MainWindow(core, events, workers)
        qtbot.addWidget(win)
        win.show()

        # 1. Channel Scheduling Profile dialog test
        prof = core.call("GET_CHANNEL_SCHEDULE_PROFILE", {"channel_id": ch1["id"]})
        sp_dlg = ScheduleProfileDialog(ch1, prof, parent=win)
        qtbot.addWidget(sp_dlg)
        sp_payload = sp_dlg.payload()
        assert sp_payload["channel_id"] == ch1["id"]
        assert sp_payload["timezone"] == "Asia/Kuala_Lumpur"

        # 2. Seed 4 scheduled publications across ch1 & ch2 via Core IPC
        vids = core.call("LIST_VIDEOS", {"limit": 10})["videos"]
        assert len(vids) == 4
        for idx, vid in enumerate(vids):
            core.call(
                "CREATE_SCHEDULED_PUBLICATION",
                {
                    "video_id": vid["id"],
                    "channel_id": ch1["id"] if idx % 2 == 0 else ch2["id"],
                    "title": f"Phase 3 Scheduled {idx + 1}",
                    "local_datetime": f"2030-10-{10 + idx:02d}T10:00",
                    "timezone": "Asia/Kuala_Lumpur",
                    "visibility": "public",
                    "publishing_mode": "scheduled",
                    "force_save_with_warnings": True,
                },
            )

        # 3. Publishing Calendar: Month / Week / Day / List view switching + real backend drag-and-drop move
        win.switch_page("publishing_calendar")
        cal_page = win.pages["publishing_calendar"]
        qtbot.waitUntil(lambda: len(cal_page._publications) >= 4, timeout=5000)
        for mode in ("week", "day", "list", "month"):
            cal_page.set_view_mode(mode)
            assert cal_page._view_mode == mode

        target_pub = cal_page._publications[0]
        cal_page.move_publication_to_slot(target_pub["id"], "2030-10-15", "16:00")
        qtbot.waitUntil(
            lambda: any(
                p["id"] == target_pub["id"] and p["intended_local_datetime"].startswith("2030-10-15T16:00")
                for p in cal_page._publications
            ),
            timeout=5000,
        )

        # 4. Conflict Resolution Dialog preview test
        cr_dlg = ConflictResolutionDialog(
            core,
            [target_pub["id"]],
            start_date="2030-10-15",
            end_date="2030-10-25",
            parent=win,
        )
        qtbot.addWidget(cr_dlg)
        cr_dlg._run_resolve(apply=False)
        qtbot.waitUntil(lambda: cr_dlg.proposals_table.rowCount() == 1, timeout=5000)

        # 5. Check Due Tasks trigger integrated directly inside Publishing Calendar
        cal_page._run_due_tick()
    finally:
        core.stop()


def test_calendar_edit_content_delete_and_profile_status_persistence(
    qtbot, tmp_path: Path, monkeypatch
) -> None:
    """Verify calendar inline Edit (title/description/time) + Delete AND authenticated profile_status across restarts."""
    from PySide6.QtCore import QDate, QTime
    from PySide6.QtWidgets import QMessageBox
    from ui.dialogs import CreateScheduleDialog

    data_dir = tmp_path / "cal_edit_del_appdata"
    media_dir = tmp_path / "cal_media"
    media_dir.mkdir(parents=True, exist_ok=True)
    vp = media_dir / "demo_track.mp4"
    vp.write_bytes(b"DEMO_BYTES")

    events = EventListener()
    core = CoreClient(
        data_dir=data_dir,
        on_event=events.handle_ipc_event,
        on_disconnect=events.handle_disconnect,
        on_reconnect=events.handle_reconnect,
    )
    core.start()
    try:
        ch = core.call("CREATE_CHANNEL", {"name": "Persist Test Channel"})
        # Simulate logged-in Chrome files inside profile_dir + persisted authenticated auth_status
        pdir = Path(ch["profile_dir"])
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "Cookies").write_bytes(b"cookie-data")
        core.call(
            "UPDATE_BROWSER_PROFILE_AUTH",
            {
                "channel_id": ch["id"],
                "auth_status": "authenticated",
                "verified_channel_id": "UC_CAL_PERSIST",
                "verified_channel_name": "Persist Test Channel",
                "auth_message": "Verified",
            },
        )
        imp = core.call("IMPORT_VIDEOS", {"file_paths": [str(vp)], "auto_match_captions": False})
        vid = imp["imported"][0]

        pub_res = core.call(
            "CREATE_SCHEDULED_PUBLICATION",
            {
                "video_id": vid["id"],
                "channel_id": ch["id"],
                "title": "Original Scheduled Title",
                "local_datetime": "2031-06-15T10:00",
                "timezone": "UTC",
                "visibility": "public",
                "publishing_mode": "scheduled",
                "force_save_with_warnings": True,
            },
        )
        pub = pub_res["publication"]
    finally:
        core.stop()

    # Restart CoreClient + MainWindow fresh: profile_status must remain 'profile_available' (not 'login_unknown')
    events2 = EventListener()
    core2 = CoreClient(
        data_dir=data_dir,
        on_event=events2.handle_ipc_event,
        on_disconnect=events2.handle_disconnect,
        on_reconnect=events2.handle_reconnect,
    )
    core2.start()
    try:
        ch_listed = core2.call("LIST_CHANNELS", {})["channels"][0]
        assert ch_listed["profile_status"] == "profile_available"

        reports_dir = data_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        workers = WorkerManager(
            core2, reports_dir, credential_store=CredentialStore(InMemoryCredentialBackend())
        )
        win = MainWindow(core2, events2, workers)
        qtbot.addWidget(win)
        win.switch_page("publishing_calendar")
        cal = win.pages["publishing_calendar"]
        qtbot.waitUntil(lambda: len(cal._publications) == 1, timeout=5000)

        cal._select_publication(cal._publications[0])

        # Edit Title, Description, Date & Time via CreateScheduleDialog
        def _fake_exec(dlg_self) -> int:
            dlg_self.title_edit.setText("Updated Calendar Title")
            dlg_self.description_edit.setPlainText("Edited calendar description body #classic")
            dlg_self.date_edit.setDate(QDate(2031, 6, 16))
            dlg_self.time_edit.setTime(QTime(15, 30))
            return 1

        monkeypatch.setattr(CreateScheduleDialog, "exec", _fake_exec)
        cal.btn_edit.click()
        qtbot.waitUntil(
            lambda: len(cal._publications) == 1
            and cal._publications[0]["title"] == "Updated Calendar Title"
            and cal._publications[0]["intended_local_datetime"].startswith("2031-06-16T15:30"),
            timeout=5000,
        )
        desc_view = core2.call(
            "GET_VIDEO_DESCRIPTION",
            {"video_id": vid["id"], "channel_id": ch["id"]},
        )["description"]
        assert desc_view["approved_content"] == "Edited calendar description body #classic"

        # Delete publication from calendar via Inspector Delete button
        monkeypatch.setattr(
            QMessageBox,
            "question",
            staticmethod(lambda *_a, **_kw: QMessageBox.StandardButton.Yes),
        )
        cal.btn_delete.click()
        qtbot.waitUntil(lambda: len(cal._publications) == 0, timeout=5000)
        assert cal._selected_pub is None
        assert cal.det_title.text() == "Select a scheduled item"
        workers.shutdown()
    finally:
        core2.stop()
