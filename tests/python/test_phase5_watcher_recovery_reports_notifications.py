"""Phase 5 Python worker tests: FolderWatcher, RecoveryService, Automated Reporting, and System Notifications."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

from services import CoreClient
from ytbs_workers.notifications import (
    InMemoryNotificationSink,
    MacOSNativeNotificationAdapter,
    NotificationPayload,
    NotificationService,
    WindowsNativeNotificationAdapter,
)
from ytbs_workers.reporting import ReportExporter
from ytbs_workers.watcher import FolderWatcherService, is_temporary_or_ignored_file
from ytbs_workers.youtube_studio.services import UploadRecoveryService


def test_folder_watcher_stabilization_temp_filter_rename_delete_and_disconnect(tmp_path: Path) -> None:
    data_dir = tmp_path / "watcher_appdata"
    core = CoreClient(data_dir=data_dir)
    core.start()
    try:
        ch = core.call("CREATE_CHANNEL", {"name": "Watch Test Channel"})
        core.call(
            "UPSERT_CHANNEL_UPLOAD_SETTINGS",
            {"channel_id": ch["id"], "thumbnail_policy": "optional"},
        )
        watch_dir = tmp_path / "watch_folder"
        watch_dir.mkdir(parents=True, exist_ok=True)

        wf = core.call(
            "CREATE_WATCH_FOLDER",
            {
                "name": "Channel Watch",
                "folder_path": str(watch_dir),
                "channel_id": ch["id"],
                "stability_seconds": 0.3,
                "automation_policy": "watch_import_review",
            },
        )
        watcher = FolderWatcherService(core, poll_interval_sec=0.1)

        # 1. Temp files and non-video files are ignored
        tmp_part = watch_dir / "copying_now.mp4.part"
        tmp_part.write_bytes(b"PARTIAL_DATA")
        assert is_temporary_or_ignored_file(tmp_part) is True
        assert watcher.scan_once() == []

        # 2. Growing file copy waits until stabilized before ingestion
        growing = watch_dir / "new_song.mp4"
        caption = watch_dir / "new_song.txt"
        caption.write_text("Lyrics for new song", encoding="utf-8")
        growing.write_bytes(b"CHUNK_1")
        assert watcher.scan_once() == []  # First observation

        time.sleep(0.15)
        growing.write_bytes(b"CHUNK_1_CHUNK_2")  # Still growing -> stability timer resets!
        assert watcher.scan_once() == []

        time.sleep(0.4)  # Exceeds 0.3s stability_seconds without growth
        res = watcher.scan_once()
        assert len(res) == 1
        assert res[0]["status"] == "review_required"
        assert res[0]["caption"] is not None

        # 3. Duplicate scan produces zero duplicate imports
        assert watcher.scan_once() == []

        # 4. File deletion detected and recorded
        growing.unlink()
        del_res = watcher.scan_once()
        assert any(r.get("status") == "deleted" for r in del_res)

        # 5. Zero-byte invalid file records error without creating video
        zero_vid = watch_dir / "empty_bad.mp4"
        zero_vid.write_bytes(b"")
        time.sleep(0.4)
        assert watcher.scan_once() == []

        # 6. Disconnected folder updates status & recovers when recreated
        import shutil

        shutil.rmtree(watch_dir)
        watcher.scan_once()
        folders = core.call("LIST_WATCH_FOLDERS", {})["watch_folders"]
        assert folders[0]["status"] == "disconnected"

        watch_dir.mkdir(parents=True, exist_ok=True)
        watcher.scan_once()
        folders2 = core.call("LIST_WATCH_FOLDERS", {})["watch_folders"]
        assert folders2[0]["status"] == "watching"

        # Verify watched_file_events recorded in SQLite
        ev_rows = core.call("LIST_WATCH_EVENTS", {"watch_folder_id": wf["id"]})["events"]
        assert any(e["event_type"] == "review_required" for e in ev_rows)
        assert any(e["event_type"] == "deleted" for e in ev_rows)
    finally:
        core.stop()


@pytest.mark.asyncio
async def test_recovery_service_never_matches_by_filename_alone_and_flags_uncertain_title() -> None:
    class _FakeContentPage:
        def __init__(self, rows: list[dict[str, str]]) -> None:
            self._rows = rows

    # Monkeypatch-free stub using an object shaped like Playwright Page via ContentPage
    class _FakeRow:
        def __init__(self, attrs: dict[str, str], text: str) -> None:
            self._attrs = attrs
            self._text = text

        async def get_attribute(self, k: str) -> str | None:
            return self._attrs.get(k)

        async def inner_text(self) -> str:
            return self._text

        def locator(self, _sel: str) -> Any:
            class _Empty:
                @property
                def first(self) -> "_Empty":
                    return self

                async def count(self) -> int:
                    return 0

            return _Empty()

    class _FakeRowsLocator:
        def __init__(self, rows: list[_FakeRow]) -> None:
            self._rows = rows

        async def count(self) -> int:
            return len(self._rows)

        def nth(self, idx: int) -> _FakeRow:
            return self._rows[idx]

    class _FakePage:
        url = "https://studio.youtube.com/channel/UC_TEST_123/videos"

        def __init__(self, rows: list[_FakeRow]) -> None:
            self._rows = rows

        def locator(self, _sel: str) -> _FakeRowsLocator:
            return _FakeRowsLocator(self._rows)

    svc = UploadRecoveryService()

    # Exact Video ID match -> reliable match, safe to resume (not fresh upload)
    p_id = _FakePage(
        [
            _FakeRow(
                {
                    "data-video-id": "YT_EXACT_01",
                    "data-video-title": "Different Title",
                    "data-video-visibility": "private",
                },
                "Different Title",
            )
        ]
    )
    res_id = await svc.inspect_remote_content(
        p_id,
        channel_id="ch-1",
        expected_title="Original Title",
        known_video_id="YT_EXACT_01",
    )
    assert res_id.found_existing_video is True
    assert res_id.reliable_match is True
    assert res_id.uncertain_remote_match is False
    assert res_id.safe_to_fresh_upload is False

    # Title-only match without Video ID -> UNCERTAIN, requires manual intervention
    p_title = _FakePage(
        [
            _FakeRow(
                {
                    "data-video-id": "",
                    "data-video-title": "My Video Title",
                    "data-video-visibility": "private",
                },
                "My Video Title",
            )
        ]
    )
    res_title = await svc.inspect_remote_content(
        p_title,
        channel_id="ch-1",
        expected_title="My Video Title",
        known_video_id=None,
    )
    assert res_title.found_existing_video is True
    assert res_title.reliable_match is False
    assert res_title.uncertain_remote_match is True
    assert res_title.requires_manual_attention is True
    assert res_title.safe_to_fresh_upload is False

    # Filename-only similarity (different title, no Video ID) is NOT treated as an identified match
    p_fname = _FakePage(
        [
            _FakeRow(
                {
                    "data-video-id": "YT_OTHER_99",
                    "data-video-title": "raw_clip_01.mp4",
                    "data-video-visibility": "private",
                },
                "raw_clip_01.mp4",
            )
        ]
    )
    res_fname = await svc.inspect_remote_content(
        p_fname,
        channel_id="ch-1",
        expected_title="Official Song Title",
        known_video_id=None,
    )
    assert res_fname.found_existing_video is False


def test_phase5_report_exporter_all_6_types_and_no_invented_analytics(tmp_path: Path) -> None:
    custom_dir = tmp_path / "custom_reports_out"
    exporter = ReportExporter(tmp_path / "default_reports")

    sample_data = {
        "generated_at": "2026-11-20T06:00:00Z",
        "report_type": "daily_upload",
        "data_source_notice": "Generated strictly from persisted local SQLite operational records.",
        "summary": {
            "matching_records": 1,
            "total_unfiltered": 1,
            "verified_completed": 1,
            "published_count": 1,
            "scheduled_count": 0,
            "failed_count": 0,
            "requires_attention_count": 0,
            "recovered_count": 0,
        },
        "periods": [{"bucket": "2026-11-20", "total": 1, "completed": 1, "issues": 0}],
        "channels": [
            {
                "channel_id": "ch1",
                "channel_name": "Channel One",
                "auth_status": "authenticated",
                "scheduled_tasks": 0,
                "pending_uploads": 0,
                "completed_uploads": 1,
                "failed_uploads": 0,
                "requires_attention": 0,
                "last_successful_upload_at": "2026-11-20T05:55:00Z",
            }
        ],
        "records": [
            {
                "id": "t1",
                "title": "Verified Upload",
                "video_filename": "clip.mp4",
                "video_sha256": "abc123",
                "channel_name": "Channel One",
                "visibility": "private",
                "upload_stage": "completed",
                "verification_status": "verified",
                "recovery_status": "none",
                "youtube_video_id": "MOCK_RPT_1",
                "youtube_video_url": "https://youtu.be/MOCK_RPT_1",
                "retry_count": 0,
                "is_simulated": False,
                "error_code": None,
                "error_message": None,
            }
        ],
        "recovery_events": [],
    }

    for rtype in (
        "daily_upload",
        "weekly_upload",
        "monthly_upload",
        "channel_activity",
        "failed_uploads",
        "recovery",
    ):
        for fmt in ("csv", "json", "html"):
            res = exporter.export_phase5_report(sample_data, fmt, rtype, output_dir=custom_dir)
            out_p = Path(res.file_path)
            assert out_p.is_file()
            assert out_p.parent == custom_dir.resolve()
            text = out_p.read_text(encoding="utf-8")
            assert "Channel One" in text
            # Never invent views, watch time, or subscriber counts
            assert "watch_time" not in text.lower()
            assert "subscriber_count" not in text.lower()

    hist_res = exporter.export_upload_history(
        sample_data["records"], "csv", output_dir=custom_dir
    )
    assert Path(hist_res.file_path).is_file()


def test_notification_service_preferences_all_events_and_safe_adapters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core = CoreClient(data_dir=tmp_path / "notif_appdata")
    core.start()
    sink = InMemoryNotificationSink()
    svc = NotificationService(core, adapter=sink)
    try:
        # 1. All 10 mapped IPC events dispatch when enabled
        mapped_pairs = [
            ("VIDEO_IMPORTED", {"filename": "a.mp4"}),
            ("DESCRIPTION_APPROVED", {"video_id": "v1"}),
            ("UPLOAD_STARTED", {"task_id": "t1", "attempt_number": 1}),
            ("UPLOAD_COMPLETED", {"task_id": "t1", "message": "Done"}),
            ("UPLOAD_VERIFIED", {"task_id": "t1", "message": "Verified"}),
            ("UPLOAD_FAILED", {"task_id": "t1", "message": "Failed"}),
            ("AUTHENTICATION_REQUIRED", {"channel_id": "c1", "message": "Login"}),
            ("UPLOAD_REQUIRES_ATTENTION", {"task_id": "t1", "message": "Attention"}),
            ("UPLOAD_RECOVERY_COMPLETED", {"task_id": "t1", "action": "resume", "new_stage": "queued"}),
            ("REPORT_GENERATED", {"report_type": "daily_upload", "format": "csv", "file_path": "r.csv"}),
        ]
        for ev_name, payload in mapped_pairs:
            svc.handle_ipc_event(ev_name, payload)
        assert svc.flush(timeout=5.0)
        assert len(sink.events) == 10

        # 2. Disabling a specific preference suppresses that notification
        sink.clear()
        core.call("UPDATE_NOTIFICATION_PREFERENCES", {"upload_failed": False})
        svc.handle_ipc_event("UPLOAD_FAILED", {"task_id": "t2", "message": "Suppressed"})
        assert svc.flush(timeout=5.0)
        assert len(sink.events) == 0

        # 3. Verify Windows & macOS native adapters use env/argv (never string interpolation)
        captured_cmds: list[tuple[list[str], dict[str, str] | None]] = []

        def _fake_run(cmd: list[str], **kwargs: Any) -> Any:
            captured_cmds.append((list(cmd), kwargs.get("env")))
            return None

        monkeypatch.setattr("subprocess.run", _fake_run)
        monkeypatch.setattr("platform.system", lambda: "Windows")
        win = WindowsNativeNotificationAdapter()
        assert win.send(
            NotificationPayload(
                event_type="upload_completed",
                title="Done $(whoami)",
                message="File 'bad;rm -rf'",
                silent=True,
            )
        )
        time.sleep(0.15)
        assert len(captured_cmds) == 1
        cmd, env = captured_cmds[0]
        assert "$(whoami)" not in " ".join(cmd)
        assert "ToastGeneric" in " ".join(cmd) and "appLogoOverride" in " ".join(cmd)
        assert env is not None and env["YTBS_NOTIF_TITLE"] == "Done $(whoami)"
        assert env["YTBS_NOTIF_APP_ID"] == "BatchPilot.Desktop.1.0"
        assert env["YTBS_NOTIF_SILENT"] == "1"
        assert env["YTBS_NOTIF_ICON"] and Path(env["YTBS_NOTIF_ICON"]).is_file()

        captured_cmds.clear()
        monkeypatch.setattr("platform.system", lambda: "Darwin")
        mac = MacOSNativeNotificationAdapter()
        assert mac.send(
            NotificationPayload(
                event_type="upload_completed",
                title='Title "quoted"',
                message="Body",
            )
        )
        time.sleep(0.15)
        assert len(captured_cmds) == 1
        mac_cmd, _ = captured_cmds[0]
        assert mac_cmd[0] == "osascript"
        assert mac_cmd[3] == 'Title "quoted"'

        # 4. important_only mode suppresses noisy routine events while keeping critical alerts & batch summary
        core.call(
            "UPDATE_NOTIFICATION_PREFERENCES",
            {"enabled": True, "desktop_enabled": True, "upload_failed": True},
        )
        sink.clear()
        quiet_svc = NotificationService(core, adapter=sink, important_only=True)
        try:
            for ev_name, payload in (
                ("VIDEO_IMPORTED", {"filename": "noisy.mp4"}),
                ("DESCRIPTION_APPROVED", {"video_id": "v1"}),
                ("UPLOAD_STARTED", {"task_id": "t3", "attempt_number": 1}),
                ("UPLOAD_COMPLETED", {"task_id": "t3", "message": "Done"}),
                ("UPLOAD_VERIFIED", {"task_id": "t3", "message": "Verified"}),
                ("REPORT_GENERATED", {"report_type": "daily_upload", "format": "csv", "file_path": "r.csv"}),
            ):
                quiet_svc.handle_ipc_event(ev_name, payload)
            assert quiet_svc.flush(timeout=5.0)
            assert len(sink.events) == 0

            quiet_svc.handle_ipc_event("UPLOAD_FAILED", {"task_id": "t4", "message": "Quota error"})
            quiet_svc.handle_ipc_event("AUTHENTICATION_REQUIRED", {"channel_id": "c1", "message": "Re-auth"})
            quiet_svc.notify_async(
                NotificationPayload(
                    event_type="batch_completed",
                    title="Batch Done",
                    message="2/2 succeeded",
                    severity="success",
                    important=True,
                )
            )
            assert quiet_svc.flush(timeout=5.0)
            assert [e.event_type for e in sink.events] == [
                "upload_failed",
                "authentication_required",
                "batch_completed",
            ]
        finally:
            quiet_svc.stop()
    finally:
        svc.stop()
        core.stop()
