"""Section 5 Final End-to-End Automated Acceptance Test (Steps 1-16).

Exercises the complete integrated architecture:
PySide6 MainWindow -> Rust Core (ytbs-core) -> JSON Lines IPC -> Python Workers
(FolderWatcherService, DescriptionGenerationEngine, Playwright Chromium,
UploadRecoveryService, ReportExporter, NotificationService) -> SQLite -> UI updates.
"""

from __future__ import annotations

import asyncio
import csv
import json
import struct
import sys
import time
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from services import CoreClient, EventListener, WorkerManager
from tests.fixtures.mock_youtube_studio.multi_channel_server import MultiChannelMockStudioServer
from ui.main_window import MainWindow
from ytbs_workers.browser import (
    BrowserManager,
    BrowserProfileManager,
    BrowserResourceManager,
)
from ytbs_workers.description import GenerationJobParams, create_default_ai_service
from ytbs_workers.notifications import InMemoryNotificationSink
from ytbs_workers.security import CredentialStore, InMemoryCredentialBackend
from ytbs_workers.youtube_studio.services import StudioUploadConfig, YouTubeStudioUploadService


def _make_valid_png(path: Path, width: int = 1280, height: int = 720) -> Path:
    def _chunk(ctype: bytes, data: bytes) -> bytes:
        c = ctype + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw_scanline = b"\x00" + b"\x00\x00\x00" * min(width, 4)
    idat = zlib.compress(raw_scanline)
    png = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")
    path.write_bytes(png)
    return path


def _boot_stack(
    data_dir: Path,
    sink: InMemoryNotificationSink,
    qtbot: Any,
) -> tuple[CoreClient, EventListener, WorkerManager, MainWindow]:
    events = EventListener()
    core = CoreClient(
        data_dir=data_dir,
        on_event=events.handle_ipc_event,
        on_disconnect=events.handle_disconnect,
        on_reconnect=events.handle_reconnect,
    )
    core.start()
    reports_dir = data_dir / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    workers = WorkerManager(
        core,
        reports_dir,
        credential_store=CredentialStore(InMemoryCredentialBackend()),
        notification_adapter=sink,
    )
    events.raw_event.connect(workers.notification_service.handle_ipc_event)
    win = MainWindow(core, events, workers)
    qtbot.addWidget(win)
    win.show()
    return core, events, workers, win


def test_phase5_6_full_end_to_end_acceptance(qtbot, tmp_path: Path) -> None:
    data_dir = tmp_path / "full_e2e_appdata"
    watch_a = tmp_path / "watch_channel_a"
    watch_b = tmp_path / "watch_channel_b"
    watch_a.mkdir(parents=True, exist_ok=True)
    watch_b.mkdir(parents=True, exist_ok=True)

    sink = InMemoryNotificationSink()
    checklist: dict[str, str] = {}
    evidence_log: list[str] = []

    def _rec(step: str, msg: str) -> None:
        evidence_log.append(f"[{step}] {msg}")

    with MultiChannelMockStudioServer() as mock_studio:
        # === Step 1 — Application Startup ===
        core, events, workers, win = _boot_stack(data_dir, sink, qtbot)
        try:
            ping = core.call("PING", {})
            assert ping["pong"] is True
            sys_info = core.call("GET_SYSTEM_INFO", {})
            assert sys_info["app_version"] == "1.0.1"
            assert sys_info["db_migration_version"] == 13
            integ = core.call("CHECK_DATABASE_INTEGRITY", {})
            assert integ["integrity_ok"] is True
            checklist["application_startup"] = "PASS"
            checklist["rust_core"] = "PASS"
            checklist["python_worker"] = "PASS"
            checklist["ipc"] = "PASS"
            checklist["sqlite"] = "PASS"
            _rec("Step 1", f"Startup verified: version={sys_info['app_version']} db_v={sys_info['db_migration_version']}")

            # === Step 2 — Channel Setup (Channel A & Channel B isolated) ===
            ch_a = core.call("CREATE_CHANNEL", {"name": "Channel Alpha Mock", "url": "https://youtube.com/@mockchannela"})
            ch_b = core.call("CREATE_CHANNEL", {"name": "Channel Beta Mock", "url": "https://youtube.com/@mockchannelb"})
            assert ch_a["id"] != ch_b["id"]
            assert ch_a["profile_dir"] != ch_b["profile_dir"]
            assert Path(ch_a["profile_dir"]).is_dir() and Path(ch_b["profile_dir"]).is_dir()

            core.call(
                "UPSERT_CHANNEL_UPLOAD_SETTINGS",
                {
                    "channel_id": ch_a["id"],
                    "default_visibility": "scheduled",
                    "default_audience": "not_made_for_kids",
                    "default_tags": ["alpha", "e2e"],
                    "default_playlist": "Alpha Hits",
                    "thumbnail_policy": "required",
                    "confirmation_mode": "manual_confirmation",
                    "expected_youtube_channel_id": "UC_MOCK_CH_A_001",
                    "expected_youtube_channel_handle": "@mockchannela",
                    "upload_concurrency": 1,
                },
            )
            core.call(
                "UPSERT_CHANNEL_UPLOAD_SETTINGS",
                {
                    "channel_id": ch_b["id"],
                    "default_visibility": "private",
                    "default_audience": "not_made_for_kids",
                    "default_tags": ["beta", "e2e"],
                    "default_playlist": "Beta Vault",
                    "thumbnail_policy": "required",
                    "confirmation_mode": "automated_after_explicit_opt_in",
                    "confirm_unattended_opt_in": True,
                    "expected_youtube_channel_id": "UC_MOCK_CH_B_001",
                    "expected_youtube_channel_handle": "@mockchannelb",
                    "upload_concurrency": 1,
                },
            )
            for cid, tz in ((ch_a["id"], "Asia/Kuala_Lumpur"), (ch_b["id"], "UTC")):
                core.call(
                    "UPSERT_CHANNEL_SCHEDULE_PROFILE",
                    {
                        "channel_id": cid,
                        "timezone": tz,
                        "allowed_days": [1, 2, 3, 4, 5, 6, 7],
                        "preferred_times": ["14:00"],
                        "max_per_day": 5,
                        "max_per_week": 20,
                        "min_interval_minutes": 5,
                        "blackout_dates": [],
                        "priority_dates": [],
                        "default_visibility": "public",
                        "default_publishing_mode": "scheduled",
                        "dst_ambiguous_policy": "earlier",
                        "dst_nonexistent_policy": "shift_forward",
                        "require_approved_description": True,
                        "missing_caption_policy": "warning",
                        "empty_caption_policy": "warning",
                    },
                )
            checklist["channel_isolation"] = "PASS"
            _rec("Step 2", f"Channels A ({ch_a['id']}) & B ({ch_b['id']}) isolated")

            # === Step 3 & Step 4 — Folder Monitoring, Partial Copy Stabilization & Automatic Import ===
            core.call(
                "CREATE_WATCH_FOLDER",
                {
                    "name": "Watch A",
                    "folder_path": str(watch_a),
                    "channel_id": ch_a["id"],
                    "stability_seconds": 0.3,
                    "automation_policy": "watch_import_review",
                },
            )
            core.call(
                "CREATE_WATCH_FOLDER",
                {
                    "name": "Watch B",
                    "folder_path": str(watch_b),
                    "channel_id": ch_b["id"],
                    "stability_seconds": 0.3,
                    "automation_policy": "watch_import_review",
                },
            )

            # Sidecar TXT descriptions & PNG thumbnails placed before video stabilizes
            (watch_a / "alpha_song.txt").write_text("Alpha channel lyrics line 1\nLine 2\n", encoding="utf-8")
            _make_valid_png(watch_a / "alpha_song.png", 1280, 720)
            (watch_b / "beta_song.txt").write_text("Beta channel lyrics line 1\nLine 2\n", encoding="utf-8")
            _make_valid_png(watch_b / "beta_song.png", 1280, 720)

            workers.folder_watcher._poll_interval = 0.1
            workers.start_folder_watcher()

            # Simulate incomplete file copying (growing files) -> watcher must wait until stable!
            vid_a_file = watch_a / "alpha_song.mp4"
            vid_b_file = watch_b / "beta_song.mp4"
            vid_a_file.write_bytes(b"ALPHA_PART_1_")
            vid_b_file.write_bytes(b"BETA_PART_1_")
            time.sleep(0.15)
            # Not imported yet while actively growing
            assert len(core.call("LIST_VIDEOS", {})["videos"]) == 0
            vid_a_file.write_bytes(b"ALPHA_PART_1_COMPLETE_VIDEO_PAYLOAD_A")
            vid_b_file.write_bytes(b"BETA_PART_1_COMPLETE_VIDEO_PAYLOAD_B")

            qtbot.waitUntil(lambda: len(core.call("LIST_VIDEOS", {})["videos"]) == 2, timeout=8000)
            workers.stop_folder_watcher()

            videos = core.call("LIST_VIDEOS", {})["videos"]
            va = next(v for v in videos if v["filename"] == "alpha_song.mp4")
            vb = next(v for v in videos if v["filename"] == "beta_song.mp4")
            assert len(va["sha256"]) == 64 and len(vb["sha256"]) == 64
            assert va["caption_status"] in ("matched", "manually_assigned")
            assert vb["caption_status"] in ("matched", "manually_assigned")
            assert core.call("GET_VIDEO_THUMBNAIL", {"video_id": va["id"]})["thumbnail"] is not None
            assert core.call("GET_VIDEO_THUMBNAIL", {"video_id": vb["id"]})["thumbnail"] is not None
            checklist["folder_monitoring"] = "PASS"
            checklist["video_importing"] = "PASS"
            checklist["sha256"] = "PASS"
            checklist["description_matching"] = "PASS"
            checklist["thumbnail_matching"] = "PASS"
            _rec("Step 3-4", f"Watched & imported videos A={va['id']} B={vb['id']} with SHA-256, TXT & PNG")

            # === Step 5 — Description Studio (Channel-specific templates & Mock AI, zero leakage) ===
            tpl_a = core.call(
                "CREATE_DESCRIPTION_TEMPLATE",
                {
                    "name": "Alpha Template",
                    "category": "Music",
                    "content": "ALPHA_TPL {{ title }}\n{{ lyrics }}",
                    "channel_id": ch_a["id"],
                },
            )
            tpl_b = core.call(
                "CREATE_DESCRIPTION_TEMPLATE",
                {
                    "name": "Beta Template",
                    "category": "Music",
                    "content": "BETA_TPL {{ title }}\n{{ lyrics }}",
                    "channel_id": ch_b["id"],
                },
            )
            core.call("UPDATE_CHANNEL", {"id": ch_a["id"], "default_template_id": tpl_a["id"]})
            core.call("UPDATE_CHANNEL", {"id": ch_b["id"], "default_template_id": tpl_b["id"]})

            gen_svc = workers._generation_engine  # uses Mock AI Provider from SQLite seed
            out_a = asyncio.run(
                gen_svc.generate_single(
                    GenerationJobParams(
                        video_id=va["id"],
                        channel_id=ch_a["id"],
                        title_override="Alpha Song Official",
                        template_id=tpl_a["id"],
                        source_type="AI_GENERATED",
                    )
                )
            )
            out_b = asyncio.run(
                gen_svc.generate_single(
                    GenerationJobParams(
                        video_id=vb["id"],
                        channel_id=ch_b["id"],
                        title_override="Beta Song Official",
                        template_id=tpl_b["id"],
                        source_type="AI_GENERATED",
                    )
                )
            )
            ver_a_id = out_a.version_record["id"]
            ver_b_id = out_b.version_record["id"]
            assert ver_a_id and ver_b_id
            core.call("APPROVE_DESCRIPTION", {"video_id": va["id"], "channel_id": ch_a["id"], "version_id": ver_a_id})
            core.call("APPROVE_DESCRIPTION", {"video_id": vb["id"], "channel_id": ch_b["id"], "version_id": ver_b_id})
            desc_a = core.call("GET_VIDEO_DESCRIPTION", {"video_id": va["id"], "channel_id": ch_a["id"]})["description"]
            desc_b = core.call("GET_VIDEO_DESCRIPTION", {"video_id": vb["id"], "channel_id": ch_b["id"]})["description"]
            assert desc_a["approved_version_id"] == ver_a_id
            assert desc_b["approved_version_id"] == ver_b_id
            assert desc_a["approved_content"] != desc_b["approved_content"]
            assert "Alpha" in (desc_a["approved_content"] or "")
            assert "Beta" in (desc_b["approved_content"] or "")
            _rec("Step 5", f"Channel-isolated Description Versions approved: A={ver_a_id}, B={ver_b_id}")

            # === Step 6 & Step 7 — Scheduler & Upload Queue ===
            soon_kl = (datetime.now(ZoneInfo("Asia/Kuala_Lumpur")) + timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M")
            pub_a = core.call(
                "CREATE_SCHEDULED_PUBLICATION",
                {
                    "video_id": va["id"],
                    "channel_id": ch_a["id"],
                    "title": "Alpha Song Official",
                    "local_datetime": soon_kl,
                    "timezone": "Asia/Kuala_Lumpur",
                    "visibility": "public",
                    "publishing_mode": "scheduled",
                    "force_save_with_warnings": True,
                },
            )
            tick_now = (datetime.now(timezone.utc) + timedelta(minutes=25)).isoformat().replace("+00:00", "Z")
            tick_res = core.call("RUN_LOCAL_SCHEDULER_TICK", {"now_utc": tick_now})
            assert pub_a["publication"]["id"] in tick_res["moved_to_execution_pending"]

            disp_1 = core.call("DISPATCH_DUE_SCHEDULED_PUBLICATIONS", {"limit": 10})
            assert len(disp_1["dispatched"]) == 1
            task_a = disp_1["dispatched"][0]
            # Duplicate dispatch prevention (idempotent)
            disp_2 = core.call("DISPATCH_DUE_SCHEDULED_PUBLICATIONS", {"limit": 10})
            assert disp_2["dispatched"] == []
            assert len(core.call("GET_UPLOAD_QUEUE", {"channel_id": ch_a["id"]})["tasks"]) == 1

            task_b = core.call(
                "CREATE_UPLOAD_TASK_V4",
                {
                    "video_id": vb["id"],
                    "channel_id": ch_b["id"],
                    "visibility": "private",
                    "is_simulated": False,
                },
            )
            assert task_a["description_version_id"] == ver_a_id
            assert task_b["description_version_id"] == ver_b_id
            assert task_a["thumbnail_asset_id"] and task_b["thumbnail_asset_id"]
            checklist["scheduler"] = "PASS"
            checklist["upload_queue"] = "PASS"
            _rec("Step 6-7", f"Scheduler dispatched task_a={task_a['id']}; queued task_b={task_b['id']}")

            # === Step 8, 9 & 10 — Browser Automation, Upload Simulation & 5-Axis Verification ===
            pm = BrowserProfileManager(data_dir / "profiles")
            bm = BrowserManager(pm)
            rm = BrowserResourceManager(bm, max_concurrent_uploads=1, max_active_browsers=2)
            uploader = YouTubeStudioUploadService(
                core,
                rm,
                config=StudioUploadConfig(
                    studio_base_url=mock_studio.base_url,
                    headless=True,
                    progress_poll_interval_sec=0.05,
                    diagnostics_dir=str(data_dir / "diagnostics"),
                ),
            )

            async def _run_two_uploads() -> tuple[Any, Any]:
                try:
                    confirm_a = asyncio.Event()

                    def _on_stage_a(st: str, _m: str, _p: int | None) -> None:
                        if st == "awaiting_confirmation":
                            confirm_a.set()

                    res_a = await uploader.execute_task(task_a["id"], confirm_event=confirm_a, on_stage=_on_stage_a)
                    res_b = await uploader.execute_task(task_b["id"])
                    return res_a, res_b
                finally:
                    await bm.close_all()

            out_up_a, out_up_b = asyncio.run(_run_two_uploads())
            assert out_up_a.final_stage == "completed"
            assert out_up_a.youtube_video_id == "MOCK_YT_CH_A_001"
            assert out_up_a.youtube_video_url == "https://youtu.be/MOCK_YT_CH_A_001"
            assert out_up_a.verification and out_up_a.verification.overall_status == "verified"

            assert out_up_b.final_stage == "completed"
            assert out_up_b.youtube_video_id == "MOCK_YT_CH_B_001"
            assert out_up_b.youtube_video_url == "https://youtu.be/MOCK_YT_CH_B_001"
            assert out_up_b.verification and out_up_b.verification.overall_status == "verified"

            # Verify mock server state received exact per-channel metadata
            srv_a = mock_studio.channels["UC_MOCK_CH_A_001"].videos[0]
            srv_b = mock_studio.channels["UC_MOCK_CH_B_001"].videos[0]
            assert srv_a["visibility"] == "scheduled" and srv_a["schedule_text"] != ""
            assert srv_b["visibility"] == "private"
            assert "Alpha" in srv_a["description"] and "Beta" in srv_b["description"]

            checklist["playwright_mock_automation"] = "PASS"
            checklist["upload_simulation"] = "PASS"
            checklist["metadata_saving"] = "PASS"
            checklist["visibility_configuration"] = "PASS"
            checklist["upload_verification"] = "PASS"
            _rec("Step 8-10", "Channel A (MOCK_YT_CH_A_001) & Channel B (MOCK_YT_CH_B_001) verified across 5 axes")

            # === Step 11 — Failure, Forced App/Worker Restart & Safe Recovery ===
            # 11a. Start a third upload on Channel A that creates a remote draft & captures Video ID, then interrupt mid-flight!
            task_rec = core.call(
                "CREATE_UPLOAD_TASK_V4",
                {
                    "video_id": va["id"],
                    "channel_id": ch_a["id"],
                    "title": "Alpha Interrupted Recovery Test",
                    "visibility": "private",
                    "allow_reupload": True,
                    "is_simulated": False,
                },
            )
            # Also create an uncertain task that stopped at uploading WITHOUT Video ID to prove duplicate-prevention guard
            task_uncertain = core.call(
                "CREATE_UPLOAD_TASK_V4",
                {
                    "video_id": vb["id"],
                    "channel_id": ch_b["id"],
                    "title": "Beta Uncertain No-ID Guard",
                    "visibility": "private",
                    "allow_reupload": True,
                    "is_simulated": False,
                },
            )
            st_unc = core.call("START_UPLOAD_TASK", {"task_id": task_uncertain["id"], "worker_owner": "sim-crash"})
            for stg in ("browser_starting", "authenticating", "uploading"):
                core.call("UPDATE_UPLOAD_STAGE", {"task_id": task_uncertain["id"], "stage": stg, "session_id": st_unc["session"]["id"]})

            async def _run_and_interrupt_with_draft() -> None:
                cancel_ev = asyncio.Event()

                def _on_stage_int(st: str, _m: str, _p: int | None) -> None:
                    # As soon as upload creates draft & enters processing, interrupt
                    if st == "processing":
                        cancel_ev.set()

                bm_int = BrowserManager(pm)
                rm_int = BrowserResourceManager(bm_int, max_concurrent_uploads=1, max_active_browsers=1)
                try:
                    up_int = YouTubeStudioUploadService(
                        core,
                        rm_int,
                        config=StudioUploadConfig(
                            studio_base_url=mock_studio.base_url,
                            headless=True,
                            progress_poll_interval_sec=0.05,
                        ),
                    )
                    await up_int.execute_task(task_rec["id"], cancel_event=cancel_ev, on_stage=_on_stage_int)
                finally:
                    await bm_int.close_all()

            asyncio.run(_run_and_interrupt_with_draft())
            # Force task_rec into active `details_saving` + lock_owner in SQLite? No: Python never writes SQLite!
            # Instead, simulate an active session left mid-flight on `task_uncertain` (which is still locked in `uploading`!)
            # and forcibly kill `core._proc` to simulate crash/restart!
            assert core._proc is not None
            core._proc.kill()
            core._proc.wait(timeout=5)
            workers.shutdown()
            win.close()

            # Restart Rust Core + Workers + PySide6 UI against same SQLite DB!
            core, events, workers, win = _boot_stack(data_dir, sink, qtbot)

            # Verify startup recovery detected active locked `task_uncertain` cleanly
            unc_status = core.call("GET_UPLOAD_STATUS", {"task_id": task_uncertain["id"]})
            assert unc_status["task"]["upload_stage"] == "requires_attention"
            assert unc_status["task"]["recovery_status"] == "interrupted"

            # Verify duplicate-prevention guard rejects blind retry on `task_uncertain`
            diag_unc = core.call("RUN_RECOVERY_DIAGNOSTIC", {"task_id": task_uncertain["id"]})
            assert diag_unc["recommendation"] == "inspect_remote_studio_required"
            try:
                core.call("EXECUTE_RECOVERY_ACTION", {"task_id": task_uncertain["id"], "action": "retry", "remote_check_confirmed": False})
                raise AssertionError("Expected blind retry to be rejected!")
            except Exception as err:
                assert "Duplicate-upload protection" in str(err) or "CONFLICT" in str(err)

            # Verify `task_rec` preserved MOCK_YT_CH_A_002 draft ID across restart and can resume WITHOUT re-uploading file!
            rec_status_before = core.call("GET_UPLOAD_STATUS", {"task_id": task_rec["id"]})
            assert rec_status_before["task"]["youtube_video_id"] == "MOCK_YT_CH_A_002"
            diag_rec = core.call("RUN_RECOVERY_DIAGNOSTIC", {"task_id": task_rec["id"]})
            assert diag_rec["sha256_verified"] is True
            assert diag_rec["known_youtube_video_id"] == "MOCK_YT_CH_A_002"
            assert diag_rec["recommendation"] == "resume_existing_video_id"

            # Allow resume from cancelled/interrupted -> queued preserving Video ID
            resumed = core.call(
                "EXECUTE_RECOVERY_ACTION",
                {
                    "task_id": task_rec["id"],
                    "action": "resume",
                    "remote_check_confirmed": True,
                },
            )
            assert resumed["task"]["upload_stage"] == "queued"
            assert resumed["task"]["youtube_video_id"] == "MOCK_YT_CH_A_002"

            uploads_before_resume = len(mock_studio.upload_file_events)

            async def _resume_existing_draft() -> Any:
                confirm_res = asyncio.Event()

                def _on_st(st: str, _m: str, _p: int | None) -> None:
                    if st == "awaiting_confirmation":
                        confirm_res.set()

                bm_res = BrowserManager(BrowserProfileManager(data_dir / "profiles"))
                rm_res = BrowserResourceManager(bm_res, max_concurrent_uploads=1, max_active_browsers=1)
                try:
                    svc_res = YouTubeStudioUploadService(
                        core,
                        rm_res,
                        config=StudioUploadConfig(
                            studio_base_url=mock_studio.base_url,
                            headless=True,
                            progress_poll_interval_sec=0.05,
                        ),
                    )
                    return await svc_res.execute_task(task_rec["id"], confirm_event=confirm_res, on_stage=_on_st)
                finally:
                    await bm_res.close_all()

            resumed_out = asyncio.run(_resume_existing_draft())
            assert resumed_out.final_stage == "completed"
            assert resumed_out.youtube_video_id == "MOCK_YT_CH_A_002"
            assert len(mock_studio.upload_file_events) == uploads_before_resume, "Resume MUST NOT re-upload video file!"

            final_rec_bundle = core.call("GET_UPLOAD_STATUS", {"task_id": task_rec["id"]})
            assert final_rec_bundle["task"]["recovery_status"] == "recovered"
            assert len(final_rec_bundle["recovery_events"]) >= 2

            checklist["failure_recovery"] = "PASS"
            checklist["duplicate_prevention"] = "PASS"
            _rec("Step 11", f"Interrupted task resumed draft MOCK_YT_CH_A_002 with zero duplicate file upload; uncertain blind retry blocked")

            # === Step 12 — Upload History Center Verification (UI + Backend) ===
            win.switch_page("history")
            hist_page = win.pages["history"]
            qtbot.waitUntil(lambda: hist_page._table.rowCount() >= 4, timeout=5000)
            hist_page.search_input.setText("MOCK_YT_CH_A_001")
            qtbot.waitUntil(lambda: hist_page._table.rowCount() == 1, timeout=5000)
            hist_page._table.selectRow(0)
            qtbot.waitUntil(lambda: "SHA-256" in hist_page._details_text.toPlainText(), timeout=5000)
            assert hist_page._milestone_badges["final_verification_completed"].text().endswith("YES")
            hist_page.search_input.setText("")
            qtbot.waitUntil(lambda: hist_page._table.rowCount() >= 4, timeout=5000)

            win.switch_page("recovery_center")
            rc_page = win.pages["recovery_center"]
            qtbot.waitUntil(lambda: rc_page._table.rowCount() >= 2, timeout=5000)
            checklist["upload_history"] = "PASS"
            _rec("Step 12", "History Center & Recovery Center verified with live UI queries")

            # === Step 13 — Reporting (CSV, JSON, HTML matching SQLite DB) ===
            exported_paths: dict[str, Path] = {}
            for fmt in ("csv", "json", "html"):
                holder: list[Any] = []
                workers.generate_phase5_report_async(
                    "channel_activity",
                    fmt,
                    filters={"include_simulated": True},
                    on_success=holder.append,
                    on_error=lambda e: (_ for _ in ()).throw(e),
                )
                qtbot.waitUntil(lambda: len(holder) == 1, timeout=5000)
                fp = Path(holder[0].file_path)
                assert fp.is_file()
                exported_paths[fmt] = fp

            rep_json = json.loads(exported_paths["json"].read_text(encoding="utf-8"))
            assert rep_json["summary"]["matching_records"] == 4
            assert rep_json["summary"]["verified_completed"] == 3
            with exported_paths["csv"].open("r", encoding="utf-8-sig") as fh:
                csv_text = fh.read()
                assert "MOCK_YT_CH_A_001" in csv_text and "MOCK_YT_CH_B_001" in csv_text
            assert "Channel Alpha Mock" in exported_paths["html"].read_text(encoding="utf-8")
            checklist["report_generation"] = "PASS"
            _rec("Step 13", "CSV, JSON, and HTML reports generated and matched SQLite")

            # === Step 14 — Notifications ===
            assert workers.notification_service.flush(timeout=5.0)
            ev_types = {e.event_type for e in sink.events}
            for expected_ev in (
                "new_video_imported",
                "upload_started",
                "upload_completed",
                "video_published",
                "manual_attention_required",
                "recovery_completed",
                "report_generated",
            ):
                assert expected_ev in ev_types, f"Missing notification event '{expected_ev}' in {ev_types}"
            checklist["notification_event_delivery"] = "PASS"
            _rec("Step 14", f"InMemoryNotificationSink verified events: {sorted(ev_types)}")

            # === Step 15 — Final Persistence Test (Graceful Shutdown -> Restart -> Reopen) ===
            workers.shutdown()
            win.close()
            core.stop()

            core2, events2, workers2, win2 = _boot_stack(data_dir, sink, qtbot)
            try:
                assert len(core2.call("LIST_CHANNELS", {})["channels"]) == 2
                assert len(core2.call("LIST_WATCH_FOLDERS", {})["watch_folders"]) == 2
                assert len(core2.call("LIST_REPORTS", {})["reports"]) >= 3
                assert len(core2.call("LIST_RECOVERY_EVENTS", {})["events"]) >= 2
                hist_after = core2.call("GET_UPLOAD_HISTORY", {"limit": 50})
                assert len(hist_after["tasks"]) == 4
                assert core2.call("GET_NOTIFICATION_PREFERENCES", {})["id"] == "default"
                assert core2.call("CHECK_DATABASE_INTEGRITY", {})["integrity_ok"] is True

                win2.switch_page("history")
                qtbot.waitUntil(lambda: win2.pages["history"]._table.rowCount() == 4, timeout=5000)

                checklist["application_restart"] = "PASS"
                checklist["database_persistence"] = "PASS"
                _rec("Step 15", "Graceful restart & SQLite persistence verified across all entities")
            finally:
                workers2.shutdown()
                win2.close()
                core2.stop()

            # === Step 16 — Final E2E Assertion ===
            expected_keys = [
                "application_startup",
                "rust_core",
                "python_worker",
                "ipc",
                "sqlite",
                "channel_isolation",
                "folder_monitoring",
                "video_importing",
                "sha256",
                "description_matching",
                "thumbnail_matching",
                "scheduler",
                "upload_queue",
                "playwright_mock_automation",
                "upload_simulation",
                "metadata_saving",
                "visibility_configuration",
                "upload_verification",
                "failure_recovery",
                "duplicate_prevention",
                "upload_history",
                "report_generation",
                "notification_event_delivery",
                "application_restart",
                "database_persistence",
            ]
            for k in expected_keys:
                assert checklist.get(k) == "PASS", f"E2E checklist criterion '{k}' failed"

            ev_dir = REPO_ROOT / "docs" / "evidence"
            ev_dir.mkdir(parents=True, exist_ok=True)
            (ev_dir / "e2e_acceptance_result.json").write_text(
                json.dumps(
                    {
                        "executed_at_utc": datetime.now(timezone.utc).isoformat(),
                        "overall_status": "PASS",
                        "checklist": checklist,
                        "logs": evidence_log,
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        finally:
            try:
                workers.shutdown()
            except Exception:
                pass
            try:
                core.stop()
            except Exception:
                pass
