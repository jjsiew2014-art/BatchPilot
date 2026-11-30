"""Phase 4 Playwright + Rust Core End-to-End Integration Tests using local Mock YouTube Studio fixtures."""

from __future__ import annotations

import asyncio
import functools
import http.server
import json
import struct
import threading
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from services import CoreClient, EventListener
from ytbs_workers.browser import (
    BrowserAuthStatus,
    BrowserManager,
    BrowserProfileManager,
    BrowserResourceManager,
)
from ytbs_workers.reporting import ReportExporter
from ytbs_workers.youtube_studio.services import (
    StudioUploadConfig,
    YouTubeStudioUploadService,
    convert_utc_to_studio_local_parts,
    validate_thumbnail_file,
)

MOCK_STUDIO_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "mock_youtube_studio"


def _make_valid_png(path: Path, width: int = 1280, height: int = 720) -> Path:
    """Create a minimal standards-compliant PNG file of arbitrary width/height."""
    def _chunk(ctype: bytes, data: bytes) -> bytes:
        c = ctype + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw_scanline = b"\x00" + b"\x00\x00\x00" * min(width, 4)
    idat = zlib.compress(raw_scanline)
    png = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")
    path.write_bytes(png)
    return path


class _LocalMockServer:
    def __init__(self, directory: Path) -> None:
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(directory))
        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> str:
        self._thread.start()
        return f"http://127.0.0.1:{self.port}"

    def __exit__(self, *_args) -> None:
        self._server.shutdown()
        self._server.server_close()


def test_thumbnail_validator_and_timezone_conversion(tmp_path: Path) -> None:
    good = _make_valid_png(tmp_path / "good_1280x720.png", 1280, 720)
    res_good = validate_thumbnail_file(good)
    assert res_good.is_valid
    assert res_good.mime_type == "image/png"
    assert res_good.width == 1280 and res_good.height == 720

    too_small = _make_valid_png(tmp_path / "tiny_320x180.png", 320, 180)
    res_small = validate_thumbnail_file(too_small)
    assert not res_small.is_valid

    bad_bytes = tmp_path / "corrupt.png"
    bad_bytes.write_bytes(b"NOT_AN_IMAGE_AT_ALL")
    assert not validate_thumbnail_file(bad_bytes).is_valid

    # Single conversion UTC -> Asia/Kuala_Lumpur (UTC+8) without double conversion
    d_str, t_str = convert_utc_to_studio_local_parts("2030-06-15T04:30:00Z", "Asia/Kuala_Lumpur")
    assert (d_str, t_str) == ("2030-06-15", "12:30")


@pytest.mark.asyncio
async def test_phase4_playwright_e2e_full_upload_challenge_mismatch_and_selector_failure(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "phase4_e2e_appdata"
    events = EventListener()
    core = CoreClient(
        data_dir=data_dir,
        on_event=events.handle_ipc_event,
        on_disconnect=events.handle_disconnect,
        on_reconnect=events.handle_reconnect,
    )
    core.start()

    profile_mgr = BrowserProfileManager(data_dir / "profiles")
    browser_mgr = BrowserManager(profile_mgr)
    resource_mgr = BrowserResourceManager(
        browser_mgr, max_concurrent_uploads=1, max_active_browsers=2
    )

    try:
        with _LocalMockServer(MOCK_STUDIO_DIR) as base_url:
            # 1. Seed Channel, Upload Settings, Schedule Profile, Video, Approved Description & Valid Thumbnail
            ch = core.call("CREATE_CHANNEL", {"name": "MY Retro Channel"})
            cid = ch["id"]

            core.call(
                "UPSERT_CHANNEL_UPLOAD_SETTINGS",
                {
                    "channel_id": cid,
                    "default_visibility": "scheduled",
                    "default_audience": "not_made_for_kids",
                    "default_tags": ["retro", "mv"],
                    "default_playlist": "Classic Hits",
                    "thumbnail_policy": "required",
                    "confirmation_mode": "manual_confirmation",
                    "confirm_unattended_opt_in": False,
                    "expected_youtube_channel_id": "UC_MOCK_CHANNEL_001",
                    "expected_youtube_channel_handle": "@myretro",
                },
            )
            core.call(
                "UPSERT_CHANNEL_SCHEDULE_PROFILE",
                {
                    "channel_id": cid,
                    "timezone": "Asia/Kuala_Lumpur",
                    "allowed_days": [1, 2, 3, 4, 5, 6, 7],
                    "preferred_times": ["12:00"],
                    "max_per_day": 5,
                    "max_per_week": 30,
                    "min_interval_minutes": 10,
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

            media_dir = tmp_path / "media"
            media_dir.mkdir(parents=True, exist_ok=True)
            vpath = media_dir / "retro_hit_01.mp4"
            tpath = media_dir / "retro_hit_01.txt"
            vpath.write_bytes(b"MOCK_MP4_PAYLOAD_FOR_PLAYWRIGHT_PHASE4")
            tpath.write_text("Retro lyrics line 1\nLine 2\n", encoding="utf-8")
            imp = core.call("IMPORT_VIDEOS", {"file_paths": [str(vpath)], "auto_match_captions": True})
            vid = imp["imported"][0]["id"]

            # Approve per-channel description
            saved = core.call(
                "SAVE_DESCRIPTION_VERSION",
                {
                    "video_id": vid,
                    "channel_id": cid,
                    "content": "Approved Phase 4 Lyrics Description for MY Retro Channel",
                    "source_type": "MANUAL_EDIT",
                    "title_input": "Retro Hit 01 — Restored",
                    "confirm_overwrite_approved": True,
                },
            )
            core.call(
                "APPROVE_DESCRIPTION",
                {"video_id": vid, "channel_id": cid, "version_id": saved["version"]["id"]},
            )

            # Assign validated 1280x720 PNG thumbnail
            thumb_file = _make_valid_png(media_dir / "retro_hit_01.png", 1280, 720)
            core.call(
                "ASSIGN_THUMBNAIL",
                {
                    "video_id": vid,
                    "file_path": str(thumb_file),
                    "mime_type": "image/png",
                    "width": 1280,
                    "height": 720,
                    "is_valid": True,
                    "is_manual": True,
                },
            )

            # Create Phase 3 scheduled publication -> due tick -> Phase 4 dispatch!
            from zoneinfo import ZoneInfo

            soon_kl = (datetime.now(ZoneInfo("Asia/Kuala_Lumpur")) + timedelta(minutes=10)).strftime(
                "%Y-%m-%dT%H:%M"
            )
            pub = core.call(
                "CREATE_SCHEDULED_PUBLICATION",
                {
                    "video_id": vid,
                    "channel_id": cid,
                    "title": "Retro Hit 01 — Restored",
                    "local_datetime": soon_kl,
                    "timezone": "Asia/Kuala_Lumpur",
                    "visibility": "public",
                    "publishing_mode": "scheduled",
                    "force_save_with_warnings": True,
                },
            )
            pub_id = pub["publication"]["id"]
            tick_now = (datetime.now(timezone.utc) + timedelta(minutes=25)).isoformat().replace("+00:00", "Z")
            core.call("RUN_LOCAL_SCHEDULER_TICK", {"now_utc": tick_now})
            disp = core.call("DISPATCH_DUE_SCHEDULED_PUBLICATIONS", {"limit": 10})
            assert len(disp["dispatched"]) == 1
            task_id = disp["dispatched"][0]["id"]

            # 2. Execute REAL Playwright Chromium upload with MANUAL_CONFIRMATION auto-confirmed via asyncio.Event
            confirm_ev = asyncio.Event()
            stages_seen: list[str] = []

            def _on_stage(st: str, _msg: str, _pct: int | None) -> None:
                stages_seen.append(st)
                if st == "awaiting_confirmation":
                    confirm_ev.set()

            uploader = YouTubeStudioUploadService(
                core,
                resource_mgr,
                config=StudioUploadConfig(
                    studio_base_url=f"{base_url}/index.html",
                    headless=True,
                    progress_poll_interval_sec=0.05,
                    diagnostics_dir=str(data_dir / "diagnostics"),
                ),
            )
            outcome = await uploader.execute_task(
                task_id, confirm_event=confirm_ev, on_stage=_on_stage
            )
            assert outcome.final_stage == "completed"
            assert outcome.youtube_video_id == "YTBS4MOCK01"
            assert outcome.youtube_video_url == "https://youtu.be/YTBS4MOCK01"
            assert "awaiting_confirmation" in stages_seen
            assert outcome.verification is not None and outcome.verification.overall_status == "verified"

            # Verify Browser Profile auth updated to authenticated & Phase 3 publication synced to handed_off
            bprof = core.call("GET_BROWSER_PROFILE_INFO", {"channel_id": cid})
            assert bprof["auth_status"] == BrowserAuthStatus.AUTHENTICATED.value
            assert bprof["verified_channel_id"] == "UC_MOCK_CHANNEL_001"

            cal = core.call("GET_PUBLISHING_QUEUE", {"limit": 10})
            p_row = next(p for p in cal["publications"] if p["id"] == pub_id)
            assert p_row["status"] == "handed_off"

            # 3. Security Challenge test (challenge.html) -> halts BEFORE upload with requires_attention!
            t_chal = core.call(
                "CREATE_UPLOAD_TASK_V4",
                {
                    "video_id": vid,
                    "channel_id": cid,
                    "visibility": "private",
                    "allow_reupload": True,
                },
            )
            chal_uploader = YouTubeStudioUploadService(
                core,
                resource_mgr,
                config=StudioUploadConfig(
                    studio_base_url=f"{base_url}/challenge.html",
                    headless=True,
                    diagnostics_dir=str(data_dir / "diagnostics"),
                ),
            )
            chal_out = await chal_uploader.execute_task(t_chal["id"])
            assert chal_out.final_stage == "requires_attention"
            assert chal_out.error_code == "SESSION_EXPIRED"

            # 4. Selector Failure test (broken_layout.html) -> captures diagnostic screenshot & halts safely!
            t_broken = core.call(
                "CREATE_UPLOAD_TASK_V4",
                {
                    "video_id": vid,
                    "channel_id": cid,
                    "visibility": "private",
                    "allow_reupload": True,
                },
            )
            broken_uploader = YouTubeStudioUploadService(
                core,
                resource_mgr,
                config=StudioUploadConfig(
                    studio_base_url=f"{base_url}/broken_layout.html",
                    headless=True,
                    diagnostics_dir=str(data_dir / "diagnostics"),
                ),
            )
            broken_out = await broken_uploader.execute_task(t_broken["id"])
            assert broken_out.final_stage == "requires_attention"
            assert broken_out.error_code == "STUDIO_SELECTOR_CHANGED"
            arts = core.call("LIST_UPLOAD_ARTIFACTS", {"task_id": t_broken["id"]})["artifacts"]
            assert len(arts) >= 1 and Path(arts[0]["file_path"]).is_file()

            # 5. Channel Mismatch test -> stops BEFORE file selection!
            core.call(
                "UPSERT_CHANNEL_UPLOAD_SETTINGS",
                {
                    "channel_id": cid,
                    "expected_youtube_channel_id": "UC_DIFFERENT_CHANNEL_999",
                },
            )
            t_mis = core.call(
                "CREATE_UPLOAD_TASK_V4",
                {
                    "video_id": vid,
                    "channel_id": cid,
                    "visibility": "private",
                    "allow_reupload": True,
                },
            )
            mis_out = await uploader.execute_task(t_mis["id"])
            assert mis_out.final_stage == "requires_attention"
            assert mis_out.error_code == "CHANNEL_MISMATCH"

            # 6. Upload Report Summary + CSV/JSON/HTML Export from real SQLite data
            rep = core.call("GET_UPLOAD_REPORT_SUMMARY", {})
            assert rep["total_uploads"] == 4
            assert rep["completed_verified"] == 1
            assert rep["requires_attention"] == 3
            exporter = ReportExporter(data_dir / "reports")
            for fmt in ("csv", "json", "html"):
                out_f = exporter.export_upload_report(rep, fmt)
                assert Path(out_f.file_path).is_file()
    finally:
        await browser_mgr.close_all()
        core.stop()


@pytest.mark.asyncio
async def test_native_browser_login_and_direct_studio_url(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify native browser detection, direct /channel/UC... URL building, lock checks, and native login launcher."""
    import os
    from ytbs_workers.browser.browser_manager import (
        BrowserManager,
        build_target_studio_url,
        detect_system_browsers,
        extract_expected_channel_id,
        is_profile_locked,
        resolve_browser_engine,
        wait_for_profile_lock_release,
    )

    # 1. Expected UC... channel ID extraction & direct Studio URL
    assert extract_expected_channel_id("UC_BRAND_1234567890", None) == "UC_BRAND_1234567890"
    assert (
        extract_expected_channel_id(
            None, "https://www.youtube.com/channel/UCabcdefghijklmnopqrstuvwxyz"
        )
        == "UCabcdefghijklmnopqrstuvwxyz"
    )
    assert (
        build_target_studio_url("https://studio.youtube.com", "UC_BRAND_1234567890")
        == "https://studio.youtube.com/channel/UC_BRAND_1234567890"
    )
    assert (
        build_target_studio_url(
            "https://studio.youtube.com",
            None,
            "https://studio.youtube.com/channel/UC_FROM_URL_123456",
        )
        == "https://studio.youtube.com/channel/UC_FROM_URL_123456"
    )
    # Preserves .html mock fixtures
    assert (
        build_target_studio_url("http://127.0.0.1:9000/index.html", "UC_BRAND_1234567890")
        == "http://127.0.0.1:9000/index.html"
    )

    # 2. Browser detection & engine resolution
    detected = detect_system_browsers()
    assert isinstance(detected, dict)
    ch, exe = resolve_browser_engine("chromium")
    assert ch == "chromium" and exe is None

    # 3. Profile lock detection and release waiting
    pdir = tmp_path / "profile_01"
    pdir.mkdir(parents=True, exist_ok=True)
    assert is_profile_locked(pdir) is False
    lock_f = pdir / "SingletonLock"
    with lock_f.open("w", encoding="utf-8") as held_handle:
        held_handle.write("locked")
        held_handle.flush()
        if os.name == "nt":
            assert is_profile_locked(pdir) is True
    if lock_f.exists():
        lock_f.unlink()
    assert wait_for_profile_lock_release(pdir, timeout_sec=1.0) is True

    # 4. Pure native browser manual login launch (zero Playwright flags)
    launched_cmds: list[list[str]] = []

    class _FakeProc:
        def wait(self) -> int:
            return 0

    def _fake_popen(cmd: list[str], **_kwargs: object) -> _FakeProc:
        launched_cmds.append(list(cmd))
        return _FakeProc()

    fake_exe = tmp_path / "chrome.exe"
    fake_exe.write_bytes(b"MZ")
    monkeypatch.setattr("subprocess.Popen", _fake_popen)

    bm = BrowserManager(BrowserProfileManager(tmp_path / "profiles"))
    res = await bm.launch_native_browser_for_login(
        channel_id="ch_native_01",
        profile_dir=pdir,
        target_url=build_target_studio_url("https://studio.youtube.com", "UC_BRAND_1234567890"),
        preferred_channel="custom",
        custom_executable_path=str(fake_exe),
    )
    assert res.used_native_subprocess is True
    assert res.lock_released is True
    assert res.target_url == "https://studio.youtube.com/channel/UC_BRAND_1234567890"
    assert len(launched_cmds) == 1
    assert any(arg.startswith("--user-data-dir=") for arg in launched_cmds[0])
    assert "--enable-automation" not in launched_cmds[0]


@pytest.mark.asyncio
async def test_shared_google_account_switch_channel_via_studio_menu(tmp_path: Path) -> None:
    """Verify same Google Account Group shares browser session and switches Brand Channels via Avatar -> Switch account."""
    from services.core_client import CoreClient
    from tests.fixtures.mock_youtube_studio.multi_channel_server import MultiChannelMockStudioServer
    from ytbs_workers.browser import (
        BrowserAuthStatus,
        BrowserManager,
        BrowserProfileManager,
        BrowserResourceManager,
    )
    from ytbs_workers.youtube_studio.services import StudioUploadConfig, YouTubeStudioUploadService
    from ytbs_workers.youtube_studio.services.identity_verifier import ChannelIdentityVerifier

    data_dir = tmp_path / "appdata_shared"
    core = CoreClient(data_dir=data_dir)
    core.start()
    try:
        with MultiChannelMockStudioServer(require_menu_switch=True) as server:
            # 1. Create two channels in the SAME Google Account Group
            ch_a = core.call(
                "CREATE_CHANNEL",
                {
                    "name": "Channel Alpha Mock",
                    "url": "https://studio.youtube.com/channel/UC_MOCK_CH_A_001",
                    "account_group": "Google_Account_01",
                },
            )
            ch_b = core.call(
                "CREATE_CHANNEL",
                {
                    "name": "Channel Beta Mock",
                    "url": "https://studio.youtube.com/channel/UC_MOCK_CH_B_001",
                    "account_group": "Google_Account_01",
                },
            )
            assert ch_a["profile_dir"] == ch_b["profile_dir"]

            for cid in (ch_a["id"], ch_b["id"]):
                core.call(
                    "UPSERT_CHANNEL_UPLOAD_SETTINGS",
                    {
                        "channel_id": cid,
                        "default_visibility": "private",
                        "default_audience": "not_made_for_kids",
                        "thumbnail_policy": "optional",
                        "confirmation_mode": "automated_after_explicit_opt_in",
                        "confirm_unattended_opt_in": True,
                    },
                )

            vid_a = tmp_path / "alpha.mp4"
            vid_b = tmp_path / "beta.mp4"
            vid_a.write_bytes(b"ALPHA_VIDEO_001")
            vid_b.write_bytes(b"BETA_VIDEO_002")
            imp = core.call("IMPORT_VIDEOS", {"file_paths": [str(vid_a), str(vid_b)], "auto_match_captions": False})
            v_a_id = imp["imported"][0]["id"]
            v_b_id = imp["imported"][1]["id"]

            for vid, cid in ((v_a_id, ch_a["id"]), (v_b_id, ch_b["id"])):
                saved = core.call(
                    "SAVE_DESCRIPTION_VERSION",
                    {"video_id": vid, "channel_id": cid, "content": "Shared account desc", "source_type": "MANUAL_EDIT"},
                )
                core.call("APPROVE_DESCRIPTION", {"video_id": vid, "channel_id": cid, "version_id": saved["version"]["id"]})

            t_a = core.call("CREATE_UPLOAD_TASK_V4", {"video_id": v_a_id, "channel_id": ch_a["id"], "visibility": "private"})
            t_b = core.call("CREATE_UPLOAD_TASK_V4", {"video_id": v_b_id, "channel_id": ch_b["id"], "visibility": "private"})
            assert t_b["channel_url"] == "https://studio.youtube.com/channel/UC_MOCK_CH_B_001"
            assert t_b["account_group"] == "Google_Account_01"

            bm = BrowserManager(BrowserProfileManager(data_dir / "profiles"))
            rm = BrowserResourceManager(bm, max_concurrent_uploads=1, max_active_browsers=2)
            svc = YouTubeStudioUploadService(
                core,
                rm,
                config=StudioUploadConfig(
                    studio_base_url=server.base_url,
                    headless=True,
                    close_browser_on_complete=False,
                    diagnostics_dir=str(data_dir / "diag"),
                ),
            )
            try:
                out_a = await svc.execute_task(t_a["id"])
                assert out_a.final_stage == "completed", out_a.error_message

                # Second channel reuses SAME open context and switches to UC_MOCK_CH_B_001 via Avatar -> Switch account!
                out_b = await svc.execute_task(t_b["id"])
                assert out_b.final_stage == "completed", out_b.error_message

                assert "UC_MOCK_CH_B_001" in server.menu_switch_calls
                assert len(server.channels["UC_MOCK_CH_A_001"].videos) == 1
                assert len(server.channels["UC_MOCK_CH_B_001"].videos) == 1
                assert server.channels["UC_MOCK_CH_A_001"].videos[0]["title"] == "alpha"
                assert server.channels["UC_MOCK_CH_B_001"].videos[0]["title"] == "beta"

                # Mismatched channel not present in Switch account menu MUST still fail with CHANNEL_MISMATCH
                ch_missing = core.call(
                    "CREATE_CHANNEL",
                    {
                        "name": "Missing Channel",
                        "url": "https://studio.youtube.com/channel/UC_MISSING_999",
                        "account_group": "Google_Account_01",
                    },
                )
                page = await bm.get_or_create_page(ch_b["id"])
                bad = await ChannelIdentityVerifier().verify_channel(
                    page,
                    internal_channel_id=ch_missing["id"],
                    expected_channel_name="Missing Channel",
                    expected_youtube_channel_id="UC_MISSING_999",
                    studio_url=server.base_url,
                    navigate=False,
                )
                assert bad.verified is False
                assert bad.auth_status == BrowserAuthStatus.CHANNEL_MISMATCH
            finally:
                await bm.close_all()
    finally:
        core.stop()


@pytest.mark.asyncio
async def test_polymer_schedule_picker_and_upload_playlist_creation(tmp_path: Path) -> None:
    """Regression: real Studio datepicker ('24 Nov 2026' format + close before time) & playlist creation."""
    from playwright.async_api import async_playwright

    from ytbs_workers.youtube_studio.pages.video_details_page import VideoDetailsPage, VisibilityPage
    from ytbs_workers.youtube_studio.services.playlist_service import PlaylistStudioService

    data_dir = tmp_path / "poly_appdata"
    core = CoreClient(data_dir=data_dir)
    core.start()
    try:
        ch = core.call(
            "CREATE_CHANNEL",
            {
                "name": "Channel Alpha Mock",
                "url": "https://studio.youtube.com/channel/UC_POLY_001",
            },
        )
        Path(ch["profile_dir"]).mkdir(parents=True, exist_ok=True)
        core.call(
            "UPSERT_CHANNEL_UPLOAD_SETTINGS",
            {
                "channel_id": ch["id"],
                "expected_youtube_channel_id": "UC_POLY_001",
                "expected_youtube_channel_handle": "@poly_ch",
            },
        )

        # Serve realistic Studio Polymer DOM for schedule picker, upload playlist dialog & + Create menu
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import threading

        html_doc = """<!doctype html>
<html>
<head><title>Channel dashboard - YouTube Studio</title></head>
<body>
  <div data-ytbs-channel-id="UC_POLY_001" data-testid="studio-channel-name">Channel Alpha Mock</div>
  <div data-testid="studio-channel-handle">@poly_ch</div>
  <button id="create-icon" aria-label="Create" onclick="document.getElementById('create-menu').style.display='block'">Create</button>
  <div id="create-menu" style="display:none;">
    <tp-yt-paper-item role="menuitem" onclick="openCreatePlaylistDialog()">New playlist</tp-yt-paper-item>
  </div>

  <div id="schedule-panel">
    <button id="datepicker-trigger" onclick="openDatePicker()">24 Nov 2026</button>
    <ytcp-date-picker style="display:none;">
      <tp-yt-paper-dialog id="dp-dialog">
        <input id="dp-input" value="24 Nov 2026" oninput="validateDate(this.value)" onkeydown="if(event.key==='Enter'){validateDate(this.value);}" />
        <div id="dp-err" class="error-message" style="display:none;">Invalid date</div>
      </tp-yt-paper-dialog>
    </ytcp-date-picker>
    <div id="time-of-day-container">
      <input id="time-input" value="00:00" />
    </div>
  </div>

  <ytcp-video-metadata-playlists>
    <ytcp-text-dropdown-trigger onclick="document.getElementById('pl-dlg').style.display='block'">Select</ytcp-text-dropdown-trigger>
  </ytcp-video-metadata-playlists>
  <ytcp-playlist-dialog id="pl-dlg" style="display:none;">
    <div id="pl-items">
      <tp-yt-paper-checkbox aria-checked="false" onclick="toggleCb(this)">Old List</tp-yt-paper-checkbox>
    </div>
    <ytcp-button class="new-playlist-button" onclick="openCreatePlaylistDialog()">New playlist</ytcp-button>
    <ytcp-button class="done-button" onclick="window.plDone = true; document.getElementById('pl-dlg').style.display='none'">Done</ytcp-button>
  </ytcp-playlist-dialog>

  <ytcp-playlist-creation-dialog id="create-pl-dlg" style="display:none;">
    <div id="title-textarea"><div id="textbox" contenteditable="true"></div></div>
    <ytcp-text-dropdown-trigger id="vis-trig" onclick="document.getElementById('vis-opts').style.display='block'">Public</ytcp-text-dropdown-trigger>
    <div id="vis-opts" style="display:none;">
      <tp-yt-paper-item onclick="window.pickedVis='Unlisted'">Unlisted</tp-yt-paper-item>
      <tp-yt-paper-item onclick="window.pickedVis='Public'">Public</tp-yt-paper-item>
    </div>
    <ytcp-button id="create-button" onclick="confirmCreatePlaylist()">Create</ytcp-button>
  </ytcp-playlist-creation-dialog>

  <table id="pl-table"><tbody id="pl-tbody"></tbody></table>

  <div style="display:none;"><ytcp-button id="done-button">Hidden Template</ytcp-button></div>
  <ytcp-uploads-dialog id="uploads-dlg" role="dialog">
    <tp-yt-paper-radio-button name="PUBLIC" aria-checked="false" onclick="this.setAttribute('aria-checked','true'); window.pubChecked=true;">Public</tp-yt-paper-radio-button>
    <ytcp-button id="done-button"><button type="button" onclick="onDoneClicked()">Publish</button></ytcp-button>
  </ytcp-uploads-dialog>
  <ytcp-uploads-still-processing-dialog id="still-proc-dlg" style="display:none;">
    <p>We're still checking your video</p>
    <ytcp-button id="publish-button" onclick="onConfirmPublishAnyway()">Publish anyway</ytcp-button>
  </ytcp-uploads-still-processing-dialog>
  <ytcp-video-share-dialog id="share-dlg" style="display:none;">
    <p>Video published</p>
    <a href="https://youtu.be/PUBREAL12345">https://youtu.be/PUBREAL12345</a>
  </ytcp-video-share-dialog>

  <script>
    window.pickedVis = 'Public';
    window.plDone = false;
    window.pubChecked = false;
    function onDoneClicked() {
      document.getElementById('still-proc-dlg').style.display = 'block';
    }
    function onConfirmPublishAnyway() {
      document.getElementById('still-proc-dlg').style.display = 'none';
      setTimeout(() => {
        document.getElementById('uploads-dlg').style.display = 'none';
        document.getElementById('share-dlg').style.display = 'block';
      }, 250);
    }
    function openDatePicker() {
      const dp = document.querySelector('ytcp-date-picker');
      dp.style.display = 'block';
      document.getElementById('dp-dialog').style.display = 'block';
      document.getElementById('dp-input').focus();
    }
    function validateDate(v) {
      const ok = /^\\d{1,2}\\s+[A-Za-z]{3}\\s+\\d{4}$/.test((v || '').trim());
      document.getElementById('dp-err').style.display = ok ? 'none' : 'block';
      if (ok) document.getElementById('datepicker-trigger').textContent = v.trim();
    }
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        const dp = document.querySelector('ytcp-date-picker');
        dp.style.display = 'none';
        document.getElementById('dp-dialog').style.display = 'none';
      }
    });
    function toggleCb(el) {
      el.setAttribute('aria-checked', el.getAttribute('aria-checked') === 'true' ? 'false' : 'true');
    }
    function openCreatePlaylistDialog() {
      document.getElementById('create-menu').style.display = 'none';
      document.getElementById('title-textarea').querySelector('#textbox').textContent = '';
      document.getElementById('create-pl-dlg').style.display = 'block';
    }
    function confirmCreatePlaylist() {
      const name = document.getElementById('title-textarea').querySelector('#textbox').textContent.trim();
      const cb = document.createElement('tp-yt-paper-checkbox');
      cb.setAttribute('aria-checked', 'true');
      cb.textContent = name;
      document.getElementById('pl-items').appendChild(cb);

      const tr = document.createElement('ytcp-table-row');
      tr.innerHTML = `<a href="https://studio.youtube.com/playlist/PL_REAL_POLY_1">${name}</a>`;
      document.getElementById('pl-tbody').appendChild(tr);

      document.getElementById('create-pl-dlg').style.display = 'none';
    }
  </script>
</body>
</html>"""

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                body = html_doc.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                pass

        srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        base_root = f"http://127.0.0.1:{srv.server_address[1]}"
        base_url = f"{base_root}/channel/UC_POLY_001"
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                page = await browser.new_page()
                await page.goto(base_url, wait_until="domcontentloaded")

                # 1. Schedule picker must select '26 Nov 2026', dismiss popup, and write '10:00' ONLY into #time-input
                vis_page = VisibilityPage(page, ch["id"])
                await vis_page.set_schedule_local("2026-11-26", "10:00")
                assert await page.locator("#dp-input").input_value() == "26 Nov 2026"
                assert await page.locator("#dp-err").is_visible() is False
                assert await page.locator("#dp-dialog").is_visible() is False
                assert await page.locator("#time-input").input_value() == "10:00"

                # 2. Upload wizard set_playlist creates missing playlist & clicks Done
                det_page = VideoDetailsPage(page, ch["id"])
                await det_page.set_playlist("My 2026 Mix")
                assert await page.evaluate("() => window.plDone") is True
                checked = await page.locator("#pl-items tp-yt-paper-checkbox").last.get_attribute("aria-checked")
                assert checked == "true"

                # 2b. Publish confirmation must NOT falsely treat unclosed ytcp-uploads-dialog role='dialog' as published,
                # must handle 'Publish anyway' secondary dialog, and wait for ytcp-video-share-dialog.
                from ytbs_workers.youtube_studio.components import ConfirmationDialogComponent

                pre_conf = await ConfirmationDialogComponent(page, ch["id"]).read_confirmation()
                assert pre_conf["visible"] is False
                await vis_page.select_visibility("public")
                assert await page.evaluate("() => window.pubChecked") is True
                await vis_page.click_done_or_publish()
                post_conf = await ConfirmationDialogComponent(page, ch["id"]).read_confirmation()
                assert post_conf["visible"] is True
                assert post_conf["video_id"] == "PUBREAL12345"
                await browser.close()

            # 3. Studio + Create -> New playlist creation via PlaylistStudioService
            bm = BrowserManager(BrowserProfileManager(data_dir / "profiles"))
            try:
                res = await PlaylistStudioService().create_playlist(
                    core,
                    bm,
                    ch,
                    title="Festival Hits",
                    visibility="unlisted",
                    studio_url=base_root,
                    headless=True,
                )
                assert res.created_playlist is not None
                assert res.created_playlist["title"] == "Festival Hits"
                assert res.created_playlist["youtube_playlist_id"] == "PL_REAL_POLY_1"
            finally:
                await bm.close_all()
        finally:
            srv.shutdown()
    finally:
        core.stop()


@pytest.mark.asyncio
async def test_escape_safe_batch_schedule_and_paginated_content_playlists(tmp_path: Path) -> None:
    """Verify Escape never dismisses ytcp-uploads-dialog into Draft, /content/playlists paginates all playlists,
    ytcp-checkbox-lit + search selects playlists cleanly, and scheduled uploads verify via /videos when no share modal appears."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import json
    import threading
    import urllib.parse

    from ytbs_workers.youtube_studio.services import (
        PlaylistStudioService,
        StudioUploadConfig,
        YouTubeStudioUploadService,
    )

    data_dir = tmp_path / "appdata_esc_batch"
    core = CoreClient(data_dir=data_dir)
    core.start()
    try:
        prof_dir = data_dir / "profiles" / "uc_esc_001"
        prof_dir.mkdir(parents=True, exist_ok=True)
        ch = core.call(
            "CREATE_CHANNEL",
            {
                "name": "Celebrity Classics",
                "url": "https://www.youtube.com/channel/UC_ESC_BATCH_001",
                "is_enabled": True,
                "profile_dir": str(prof_dir),
            },
        )
        core.call(
            "UPSERT_CHANNEL_UPLOAD_SETTINGS",
            {
                "channel_id": ch["id"],
                "confirmation_mode": "automated_after_explicit_opt_in",
                "thumbnail_policy": "optional",
                "expected_youtube_channel_id": "UC_ESC_BATCH_001",
                "expected_youtube_channel_handle": "@celebrityclassics",
                "default_audience": "not_made_for_kids",
                "confirm_unattended_opt_in": True,
            },
        )

        state: dict[str, Any] = {
            "counter": 0,
            "escape_pressed": 0,
            "videos": [],
            "playlists_p1": [
                {"id": "PL_CNY_01", "title": "迎春接福精选", "vis": "Public"},
                {"id": "PL_CNY_02", "title": "经典民乐合集", "vis": "Unlisted"},
            ],
            "playlists_p2": [
                {"id": "PL_CNY_03", "title": "古筝贺岁特辑", "vis": "Private"},
            ],
        }

        def _render_studio_page(path: str) -> str:
            is_content_playlists = path.endswith("/content/playlists")
            is_videos = path.endswith("/videos")
            all_pls = state["playlists_p1"] + state["playlists_p2"]
            return f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><title>YouTube Studio</title></head>
<body>
  <div id="entity-name" data-ytbs-channel-id="UC_ESC_BATCH_001">Celebrity Classics</div>
  <div id="channel-handle">@celebrityclassics</div>
  <ytcp-button id="create-icon"><button type="button" onclick="openUploadModal()">Create</button></ytcp-button>

  <section id="playlists-section" style="display:{'block' if is_content_playlists else 'none'};">
    <div id="pl-rows"></div>
    <ytcp-table-footer>
      <ytcp-icon-button id="navigate-after"><button id="next-page-btn" type="button" onclick="nextPlPage()">Next</button></ytcp-icon-button>
    </ytcp-table-footer>
  </section>

  <section id="videos-section" style="display:{'block' if is_videos else 'none'};">
    <div id="video-rows"></div>
  </section>

  <ytcp-uploads-dialog id="uploads-dlg" style="display:none;">
    <input type="file" name="Filedata" onchange="startUpload(this)" />
    <span class="progress-label" id="prog-lbl"></span>
    <a id="vid-link" href="" style="display:none;"></a>

    <div id="step-1" style="display:none;">
      <div id="title-textarea"><div id="textbox" contenteditable="true"></div></div>
      <div id="description-textarea"><div id="textbox" contenteditable="true"></div></div>
      <tp-yt-paper-radio-button name="VIDEO_MADE_FOR_KIDS_NOT_MFK" aria-checked="false"
        onclick="this.setAttribute('aria-checked','true')">No</tp-yt-paper-radio-button>

      <ytcp-video-metadata-playlists>
        <ytcp-text-dropdown-trigger onclick="openPlDialog()">Select playlists</ytcp-text-dropdown-trigger>
      </ytcp-video-metadata-playlists>
      <ytcp-button id="toggle-button"><button type="button" onclick="document.getElementById('tags-container').style.display='block'">Show more</button></ytcp-button>
      <ytcp-form-input-container id="tags-container" style="display:none;">
        <input id="text-input" type="text" />
      </ytcp-form-input-container>
    </div>

    <div id="step-2" style="display:none;"><p>Elements</p></div>
    <div id="step-3" style="display:none;"><p class="results-description">Checks complete</p></div>

    <div id="step-4" style="display:none;">
      <tp-yt-paper-radio-button id="schedule-radio-button" name="SCHEDULE" aria-checked="false"
        onclick="activateSchedule()">Schedule</tp-yt-paper-radio-button>
      <div id="second-container" style="display:none;">
        <div id="datepicker-trigger" onclick="openDp()">25 Nov 2026</div>
        <ytcp-date-picker id="dp-wrap" style="display:none;">
          <tp-yt-paper-dialog id="dp-dlg">
            <input id="dp-inp" value="25 Nov 2026" oninput="onDateInput(this.value)" />
            <div id="dp-err" class="error-message" style="display:none;">Invalid date</div>
          </tp-yt-paper-dialog>
        </ytcp-date-picker>
        <div id="time-of-day-container">
          <input id="time-inp" value="00:00" />
        </div>
      </div>
    </div>

    <ytcp-button id="next-button" style="display:none;"><button type="button" onclick="goNext()">Next</button></ytcp-button>
    <ytcp-button id="done-button" style="display:none;"><button id="done-inner" type="button" onclick="clickDone()">Save</button></ytcp-button>
  </ytcp-uploads-dialog>

  <ytcp-playlist-dialog id="pl-dlg" style="display:none;">
    <tp-yt-paper-spinner-lite id="pl-spin" active></tp-yt-paper-spinner-lite>
    <div id="search-container"><input id="search-input" type="text" oninput="renderDialogPlaylists(this.value)" /></div>
    <ul id="playlists-list"></ul>
    <ytcp-button class="done-button"><button type="button" onclick="closePlDialog()">Done</button></ytcp-button>
  </ytcp-playlist-dialog>

  <script>
    const P1 = {json.dumps(state["playlists_p1"])};
    const P2 = {json.dumps(state["playlists_p2"])};
    const ALL_PL = {json.dumps(all_pls)};
    const VIDEOS = {json.dumps(state["videos"])};
    let plPage = 1;
    let step = 0;
    let curVid = "";
    let curVis = "private";
    let pickedPlaylists = [];

    // Real YouTube Studio trap: Escape anywhere dismisses ytcp-uploads-dialog leaving a Draft!
    document.addEventListener("keydown", (ev) => {{
      if (ev.key === "Escape") {{
        fetch("/api/escape_hit", {{method: "POST"}});
        document.getElementById("uploads-dlg").style.display = "none";
      }}
    }});

    function renderPlaylistTable() {{
      const host = document.getElementById("pl-rows");
      if (!host) return;
      host.innerHTML = "";
      const items = plPage === 1 ? P1 : P2;
      for (const p of items) {{
        const row = document.createElement("ytcp-playlist-row");
        // Thumbnail anchor comes FIRST with empty text (exact real YouTube Studio DOM trap!)
        row.innerHTML = `
          <a id="thumbnail-anchor" href="/playlist/${{p.id}}/videos"></a>
          <a id="video-title" href="/playlist/${{p.id}}/videos">${{p.title}}</a>
          <div class="tablecell-visibility">${{p.vis}}</div>
        `;
        host.appendChild(row);
      }}
      const nextBtn = document.getElementById("next-page-btn");
      if (plPage >= 2) {{
        nextBtn.disabled = true;
        document.getElementById("navigate-after").setAttribute("aria-disabled", "true");
      }}
    }}
    renderPlaylistTable();

    function nextPlPage() {{
      plPage = 2;
      renderPlaylistTable();
    }}

    function renderVideoRows() {{
      const host = document.getElementById("video-rows");
      if (!host) return;
      host.innerHTML = "";
      for (const v of VIDEOS) {{
        const r = document.createElement("ytcp-video-row");
        r.innerHTML = `
          <a id="video-title" href="/video/${{v.video_id}}/edit">${{v.title}}</a>
          <div class="tablecell-visibility">${{v.vis_label}}</div>
          <div class="tablecell-date">${{v.sched_text}}</div>
        `;
        host.appendChild(r);
      }}
    }}
    renderVideoRows();

    function openUploadModal() {{
      step = 0;
      curVis = "private";
      pickedPlaylists = [];
      document.getElementById("uploads-dlg").style.display = "block";
      document.getElementById("step-1").style.display = "none";
      document.getElementById("step-2").style.display = "none";
      document.getElementById("step-3").style.display = "none";
      document.getElementById("step-4").style.display = "none";
      document.getElementById("next-button").style.display = "none";
      document.getElementById("done-button").style.display = "none";
      document.getElementById("done-inner").textContent = "Save";
      document.getElementById("schedule-radio-button").setAttribute("aria-checked", "false");
      document.getElementById("second-container").style.display = "none";
    }}

    async function startUpload(inp) {{
      const fn = inp.files[0].name;
      const r = await fetch("/api/new_draft", {{
        method: "POST",
        headers: {{"Content-Type": "application/json"}},
        body: JSON.stringify({{filename: fn}})
      }});
      const d = await r.json();
      curVid = d.video_id;
      document.getElementById("prog-lbl").textContent = "Upload complete · Checks complete";
      const lk = document.getElementById("vid-link");
      lk.href = "https://youtu.be/" + curVid;
      lk.textContent = lk.href;
      lk.style.display = "inline";
      step = 1;
      document.getElementById("step-1").style.display = "block";
      document.getElementById("next-button").style.display = "inline-block";
    }}

    function openPlDialog() {{
      const dlg = document.getElementById("pl-dlg");
      dlg.style.display = "block";
      const sp = document.getElementById("pl-spin");
      sp.setAttribute("active", "");
      sp.style.display = "block";
      document.getElementById("playlists-list").innerHTML = "";
      // Simulate async playlist fetch inside ytcp-playlist-dialog
      setTimeout(() => {{
        sp.removeAttribute("active");
        sp.style.display = "none";
        // Initially virtualized: only first 2 items rendered until user searches!
        renderDialogPlaylists("");
      }}, 180);
    }}

    function renderDialogPlaylists(q) {{
      const ul = document.getElementById("playlists-list");
      ul.innerHTML = "";
      const pool = q ? ALL_PL.filter(p => p.title.toLowerCase().includes(q.toLowerCase())) : ALL_PL.slice(0, 2);
      for (const p of pool) {{
        const li = document.createElement("li");
        const checked = pickedPlaylists.includes(p.title);
        li.innerHTML = `
          <label class="checkbox-label">
            <ytcp-checkbox-lit role="checkbox" aria-checked="${{checked ? 'true' : 'false'}}">
              <div id="checkbox"></div>
            </ytcp-checkbox-lit>
            <span class="label">${{p.title}}</span>
          </label>
        `;
        li.querySelector("label").onclick = (e) => {{
          e.preventDefault();
          const cb = li.querySelector("ytcp-checkbox-lit");
          const next = cb.getAttribute("aria-checked") !== "true";
          cb.setAttribute("aria-checked", next ? "true" : "false");
          if (next && !pickedPlaylists.includes(p.title)) pickedPlaylists.push(p.title);
        }};
        ul.appendChild(li);
      }}
    }}

    function closePlDialog() {{
      document.getElementById("pl-dlg").style.display = "none";
    }}

    function goNext() {{
      if (step === 1) {{
        document.getElementById("step-1").style.display = "none";
        document.getElementById("step-2").style.display = "block";
        step = 2;
      }} else if (step === 2) {{
        document.getElementById("step-2").style.display = "none";
        document.getElementById("step-3").style.display = "block";
        step = 3;
      }} else if (step === 3) {{
        document.getElementById("step-3").style.display = "none";
        document.getElementById("step-4").style.display = "block";
        document.getElementById("next-button").style.display = "none";
        document.getElementById("done-button").style.display = "inline-block";
        step = 4;
      }}
    }}

    function activateSchedule() {{
      curVis = "scheduled";
      document.getElementById("schedule-radio-button").setAttribute("aria-checked", "true");
      document.getElementById("second-container").style.display = "block";
      document.getElementById("done-inner").textContent = "Schedule";
    }}

    function openDp() {{
      const w = document.getElementById("dp-wrap");
      w.style.display = "block";
      const d = document.getElementById("dp-dlg");
      d.style.display = "block";
      d.close = () => {{ d.style.display = "none"; w.style.display = "none"; }};
    }}

    function onDateInput(val) {{
      const ok = /^\\d{{1,2}}\\s+[A-Za-z]{{3}}\\s+\\d{{4}}$/.test((val || "").trim());
      document.getElementById("dp-err").style.display = ok ? "none" : "block";
      if (ok) document.getElementById("datepicker-trigger").textContent = val.trim();
    }}

    async function clickDone() {{
      const title = document.querySelector("#title-textarea #textbox").textContent.trim();
      const sdate = document.getElementById("dp-inp").value.trim();
      const stime = document.getElementById("time-inp").value.trim();
      await fetch("/api/finalize", {{
        method: "POST",
        headers: {{"Content-Type": "application/json"}},
        body: JSON.stringify({{
          video_id: curVid,
          title: title,
          vis: curVis,
          sched_text: sdate + " " + stime,
          playlists: pickedPlaylists
        }})
      }});
      // Close ytcp-uploads-dialog directly WITHOUT opening ytcp-video-share-dialog (real Studio scheduled behavior)
      document.getElementById("uploads-dlg").style.display = "none";
    }}
  </script>
</body>
</html>"""

        class _StudioHandler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                parsed = urllib.parse.urlparse(self.path)
                body = _render_studio_page(parsed.path).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):  # noqa: N802
                length = int(self.headers.get("Content-Length") or "0")
                data = json.loads((self.rfile.read(length) if length else b"{}").decode("utf-8") or "{}")
                if self.path == "/api/escape_hit":
                    state["escape_pressed"] += 1
                    resp = b'{"ok":true}'
                elif self.path == "/api/new_draft":
                    state["counter"] += 1
                    vid = f"REAL_SCHED_{state['counter']:03d}"
                    entry = {
                        "video_id": vid,
                        "title": data.get("filename", ""),
                        "vis_label": "Draft",
                        "sched_text": "",
                        "playlists": [],
                    }
                    state["videos"].insert(0, entry)
                    resp = json.dumps(entry).encode("utf-8")
                elif self.path == "/api/finalize":
                    vid = data["video_id"]
                    for v in state["videos"]:
                        if v["video_id"] == vid:
                            v["title"] = data["title"]
                            v["vis_label"] = "Scheduled" if data["vis"] == "scheduled" else "Private"
                            v["sched_text"] = data["sched_text"]
                            v["playlists"] = data["playlists"]
                    resp = b'{"ok":true}'
                else:
                    resp = b"{}"
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(resp)

            def log_message(self, *_args):
                pass

        srv = ThreadingHTTPServer(("127.0.0.1", 0), _StudioHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        studio_root = f"http://127.0.0.1:{srv.server_address[1]}"

        try:
            bm = BrowserManager(BrowserProfileManager(data_dir / "profiles"))
            rm = BrowserResourceManager(bm, max_concurrent_uploads=1, max_active_browsers=2)
            try:
                # 1. Refresh playlists must navigate to /content/playlists, ignore empty #thumbnail-anchor,
                #    and paginate across pages 1 & 2 to read all 3 playlists!
                sync_res = await PlaylistStudioService().refresh_playlists(
                    core,
                    bm,
                    ch,
                    studio_url=studio_root,
                    headless=True,
                )
                titles = [p["title"] for p in sync_res.playlists]
                assert set(titles) == {"迎春接福精选", "经典民乐合集", "古筝贺岁特辑"}
                assert len(titles) == 3
                vis_by_title = {p["title"]: p["visibility"] for p in sync_res.playlists}
                assert vis_by_title["古筝贺岁特辑"] == "private"
                assert vis_by_title["经典民乐合集"] == "unlisted"

                # 2. Submit a 3-video scheduled batch (10:00, 12:00, 14:00) selecting virtualized page-2 playlist
                media_dir = tmp_path / "batch_vids"
                media_dir.mkdir(parents=True, exist_ok=True)
                submit_items = []
                for idx, hh in enumerate(("10:00", "12:00", "14:00"), start=1):
                    vp = media_dir / f"Track_{idx:02d}.mp4"
                    vp.write_bytes(f"BATCH_PAYLOAD_{idx}".encode())
                    submit_items.append(
                        {
                            "item_key": f"k_{idx}",
                            "video_path": str(vp),
                            "title": f"古筝贺岁 第{idx}首",
                            "description": f"Desc {idx}",
                            "description_source": "txt",
                            "audience_setting": "not_made_for_kids",
                            "tags": ["cny", "guzheng"],
                            "playlist_name": "古筝贺岁特辑",
                            "subtitle_enabled": False,
                            "visibility": "scheduled",
                            "scheduled_publish_utc": f"2026-12-01T{hh}:00+00:00",
                            "scheduled_timezone": "UTC",
                            "scheduled_local_datetime": f"2026-12-01T{hh}",
                            "is_simulated": False,
                            "allow_reupload": False,
                        }
                    )

                sub_res = core.call(
                    "SUBMIT_QUICK_UPLOAD_BATCH",
                    {
                        "quick_batch_id": "batch_esc_safe_001",
                        "channel_id": ch["id"],
                        "items": submit_items,
                    },
                )
                tasks = sub_res["tasks"]
                assert len(tasks) == 3

                svc = YouTubeStudioUploadService(
                    core,
                    rm,
                    config=StudioUploadConfig(
                        studio_base_url=studio_root,
                        headless=True,
                        close_browser_on_complete=False,
                    ),
                )
                outcomes = [await svc.execute_task(t["id"]) for t in tasks]

                # Zero Escape presses, zero 30s timeouts, zero Drafts — all 3 scheduled & verified!
                assert state["escape_pressed"] == 0
                assert all(o.final_stage == "completed" for o in outcomes), [
                    (o.final_stage, o.error_code, o.summary) for o in outcomes
                ]
                assert all(o.verification is not None and o.verification.overall_status == "verified" for o in outcomes)
                assert [v["vis_label"] for v in state["videos"]] == ["Scheduled", "Scheduled", "Scheduled"]
                assert all("古筝贺岁特辑" in v["playlists"] for v in state["videos"])
            finally:
                await bm.close_all()
        finally:
            srv.shutdown()
    finally:
        core.stop()


@pytest.mark.asyncio
async def test_virtualized_all_playlists_sync_and_create_playlist_oops_recovery(tmp_path: Path) -> None:
    """
    Regression E2E covering:
      1. Refresh Playlists reads ALL playlists across virtualized scroll (>10 rows on page 1)
         plus multi-page pagination (page 2), rather than stopping at the initial 10 'recent' rows.
      2. Cold GET to `/channel/UC.../content/playlists` returning YouTube Studio's
         'Oops, something went wrong' is avoided via SPA Content -> Playlists navigation.
      3. When creating a playlist on a Brand Account whose Studio session initially points to
         another channel (triggering 'Oops, something went wrong' on first Create submit),
         `create_playlist` self-heals via the account switcher menu, retries cleanly, creates
         the playlist, and persists all playlists to SQLite.
    """
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import json
    import threading
    import urllib.parse

    from ytbs_workers.youtube_studio.services import PlaylistStudioService

    data_dir = tmp_path / "appdata_pl_oops"
    core = CoreClient(data_dir=data_dir)
    core.start()
    try:
        prof_dir = data_dir / "profiles" / "uc_ming_jiang"
        prof_dir.mkdir(parents=True, exist_ok=True)
        ch = core.call(
            "CREATE_CHANNEL",
            {
                "name": "Classic Melody Studio",
                "url": "https://www.youtube.com/channel/UC_CLASSIC_DEMO_01",
                "is_enabled": True,
                "profile_dir": str(prof_dir),
            },
        )
        core.call(
            "UPSERT_CHANNEL_UPLOAD_SETTINGS",
            {
                "channel_id": ch["id"],
                "confirmation_mode": "manual_confirmation",
                "thumbnail_policy": "optional",
                "expected_youtube_channel_id": "UC_CLASSIC_DEMO_01",
                "expected_youtube_channel_handle": "@mingjiangclassics",
                "default_audience": "not_made_for_kids",
                "confirm_unattended_opt_in": False,
            },
        )

        state: dict[str, Any] = {
            "delegated_channel": "UC_OTHER_BRAND_99",  # Starts unsynced until account switcher used!
            "oops_count": 0,
            "cold_content_playlists_hits": 0,
            "wrong_upload_icon_clicks": 0,
            "playlists_p1": [
                {
                    "id": f"PL_MJ_P1_{idx:02d}",
                    "title": f"Classic Hits Vol.{idx:02d}",
                    "vis": "Public" if idx % 3 != 0 else "Unlisted",
                }
                for idx in range(1, 19)  # 18 rows on page 1; only 10 mounted before scrolling!
            ],
            "playlists_p2": [
                {
                    "id": f"PL_MJ_P2_{idx:02d}",
                    "title": f"經典民歌珍藏 Vol.{idx:02d}",
                    "vis": "Public",
                }
                for idx in range(19, 23)  # 4 rows on page 2 -> 22 total existing playlists
            ],
        }

        def _render_oops_page() -> str:
            return """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>YouTube Studio</title></head>
<body>
  <ytcp-error-section>
    <h1>Oops, something went wrong</h1>
  </ytcp-error-section>
</body></html>"""

        def _render_studio_home() -> str:
            return f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><title>YouTube Studio</title></head>
<body>
  <ytcp-header>
    <ytcp-button class="ytcpAppHeaderCreateIcon">
      <ytcp-button-shape>
        <button type="button" aria-label="Create" onclick="document.getElementById('create-menu').style.display='block'">Create</button>
      </ytcp-button-shape>
    </ytcp-button>
    <button id="account-button" type="button" onclick="document.getElementById('acct-menu').style.display='block'">Account</button>
  </ytcp-header>
  <div id="acct-menu" style="display:none;">
    <tp-yt-paper-item onclick="openSwitchMenu()">Switch account</tp-yt-paper-item>
  </div>
  <ytd-multi-page-menu-renderer id="switch-menu" style="display:none;">
    <ytd-account-item-renderer onclick="selectBrand('UC_CLASSIC_DEMO_01')">
      <span>Classic Melody Studio</span>
      <span>@mingjiangclassics</span>
    </ytd-account-item-renderer>
  </ytd-multi-page-menu-renderer>

  <div id="entity-name" data-ytbs-channel-id="UC_CLASSIC_DEMO_01">Classic Melody Studio</div>
  <div id="channel-handle">@mingjiangclassics</div>

  <nav>
    <a id="menu-item-1" href="#content" onclick="openContent(event)">Content</a>
  </nav>

  <!-- 2026 Dashboard quick-actions trap: #upload-icon opens Upload videos, NOT the Create menu! -->
  <ytcp-icon-button id="upload-icon" aria-label="Upload videos" role="button" onclick="hitWrongUploadIcon()">Upload</ytcp-icon-button>

  <div id="create-menu" style="display:none;">
    <tp-yt-paper-item id="text-item-0" test-id="upload">Upload videos</tp-yt-paper-item>
    <tp-yt-paper-item id="text-item-3" test-id="new-playlist" role="menuitem" onclick="openCreatePlaylistDialog()">New playlist</tp-yt-paper-item>
  </div>

  <div id="content-tabs" style="display:none;">
    <tp-yt-paper-tab id="video-list-uploads-tab" role="tab">Videos</tp-yt-paper-tab>
    <tp-yt-paper-tab id="playlist-list-tab" role="tab" onclick="openPlaylistsTab()">Playlists</tp-yt-paper-tab>
  </div>

  <section id="playlists-view" style="display:none;">
    <div id="pl-scroll" style="height:260px; overflow-y:auto;" onscroll="onPlScroll(this)">
      <div style="height:1400px;">
        <div id="pl-rows"></div>
      </div>
    </div>
    <ytcp-table-footer>
      <ytcp-icon-button id="navigate-after"><button id="next-page-btn" type="button" onclick="nextPlPage()">Next</button></ytcp-icon-button>
    </ytcp-table-footer>
  </section>

  <ytcp-playlist-creation-dialog id="create-pl-dlg" style="display:none;">
    <ytcp-social-suggestion-input id="title-textarea">
      <div id="textbox" contenteditable="true" oninput="window._typedTitle = this.textContent"></div>
    </ytcp-social-suggestion-input>
    <div id="visibility-container">
      <ytcp-text-dropdown-trigger id="vis-trig" onclick="document.getElementById('vis-menu').style.display='block'">Public</ytcp-text-dropdown-trigger>
    </div>
    <tp-yt-paper-listbox id="vis-menu" style="display:none;">
      <tp-yt-paper-item onclick="pickVis('Public')">Public</tp-yt-paper-item>
      <tp-yt-paper-item onclick="pickVis('Unlisted')">Unlisted</tp-yt-paper-item>
      <tp-yt-paper-item onclick="pickVis('Private')">Private</tp-yt-paper-item>
    </tp-yt-paper-listbox>
    <ytcp-button id="create-playlist-button"><button type="button" onclick="submitNewPlaylist()">Create</button></ytcp-button>
  </ytcp-playlist-creation-dialog>

  <div id="oops-overlay" style="display:none;">
    <h1>Oops, something went wrong</h1>
  </div>

  <script>
    let P1 = {json.dumps(state["playlists_p1"])};
    let P2 = {json.dumps(state["playlists_p2"])};
    let plPage = 1;
    let maxVisibleCount = 10;
    let chosenVis = "Public";
    window._typedTitle = "";

    function openSwitchMenu() {{
      document.getElementById("switch-menu").style.display = "block";
    }}

    async function hitWrongUploadIcon() {{
      await fetch("/api/wrong_upload_icon", {{method: "POST"}});
    }}

    async function selectBrand(ucId) {{
      await fetch("/api/switch_brand", {{
        method: "POST",
        headers: {{"Content-Type": "application/json"}},
        body: JSON.stringify({{uc_id: ucId}})
      }});
      window.location.href = "/channel/" + ucId;
    }}

    function openContent(ev) {{
      ev.preventDefault();
      document.getElementById("content-tabs").style.display = "block";
    }}

    function openPlaylistsTab() {{
      plPage = 1;
      maxVisibleCount = 10; // Virtualized: only 10 rows mounted until scrolled!
      document.getElementById("playlists-view").style.display = "block";
      document.getElementById("pl-scroll").scrollTop = 0;
      renderPlaylists();
    }}

    function onPlScroll(el) {{
      if (plPage === 1 && el.scrollTop >= 200) {{
        maxVisibleCount = P1.length;
        renderPlaylists();
      }}
    }}

    function renderPlaylists() {{
      const host = document.getElementById("pl-rows");
      host.innerHTML = "";
      const src = plPage === 1 ? P1.slice(0, maxVisibleCount) : P2;
      for (const p of src) {{
        const row = document.createElement("ytcp-playlist-row");
        row.innerHTML = `
          <a id="thumbnail-anchor" href="/playlist/${{p.id}}/videos"></a>
          <a id="video-title" href="/playlist/${{p.id}}/videos">${{p.title}}</a>
          <div class="tablecell-visibility">${{p.vis}}</div>
        `;
        host.appendChild(row);
      }}
      const nextBtn = document.getElementById("next-page-btn");
      if (plPage >= 2) {{
        nextBtn.disabled = true;
        document.getElementById("navigate-after").setAttribute("aria-disabled", "true");
      }} else {{
        nextBtn.disabled = false;
        document.getElementById("navigate-after").removeAttribute("aria-disabled");
      }}
    }}

    function nextPlPage() {{
      plPage = 2;
      renderPlaylists();
    }}

    function openCreatePlaylistDialog() {{
      document.getElementById("create-menu").style.display = "none";
      document.getElementById("create-pl-dlg").style.display = "block";
      chosenVis = "Public";
      document.getElementById("vis-trig").textContent = "Public";
      document.querySelector("#title-textarea #textbox").textContent = "";
    }}

    function pickVis(v) {{
      chosenVis = v;
      document.getElementById("vis-trig").textContent = v;
      document.getElementById("vis-menu").style.display = "none";
    }}

    async function submitNewPlaylist() {{
      const title = (document.querySelector("#title-textarea #textbox").textContent || "").trim();
      const res = await fetch("/api/create_playlist", {{
        method: "POST",
        headers: {{"Content-Type": "application/json"}},
        body: JSON.stringify({{title, vis: chosenVis}})
      }});
      const data = await res.json();
      if (!data.ok) {{
        document.getElementById("create-pl-dlg").style.display = "none";
        document.getElementById("oops-overlay").style.display = "block";
        return;
      }}
      P1.unshift(data.playlist);
      document.getElementById("create-pl-dlg").style.display = "none";
      if (document.getElementById("playlists-view").style.display === "block") {{
        renderPlaylists();
      }}
    }}
  </script>
</body>
</html>"""

        class _OopsStudioHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path.endswith("/content/playlists"):
                    state["cold_content_playlists_hits"] += 1
                    body = _render_oops_page().encode("utf-8")
                else:
                    body = _render_studio_home().encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length).decode("utf-8") if length else "{}"
                payload = json.loads(raw or "{}")
                if self.path == "/api/switch_brand":
                    state["delegated_channel"] = payload["uc_id"]
                    resp = json.dumps({"ok": True}).encode("utf-8")
                elif self.path == "/api/wrong_upload_icon":
                    state["wrong_upload_icon_clicks"] += 1
                    resp = json.dumps({"ok": True}).encode("utf-8")
                elif self.path == "/api/create_playlist":
                    if state["delegated_channel"] != "UC_CLASSIC_DEMO_01":
                        state["oops_count"] += 1
                        resp = json.dumps({"ok": False, "error": "DELEGATION_MISMATCH"}).encode("utf-8")
                    else:
                        new_pl = {
                            "id": f"PL_NEW_{len(state['playlists_p1']) + 100}",
                            "title": payload["title"],
                            "vis": payload["vis"],
                        }
                        state["playlists_p1"].insert(0, new_pl)
                        resp = json.dumps({"ok": True, "playlist": new_pl}).encode("utf-8")
                else:
                    resp = b"{}"
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(resp)

            def log_message(self, *_args):
                pass

        srv = ThreadingHTTPServer(("127.0.0.1", 0), _OopsStudioHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        studio_root = f"http://127.0.0.1:{srv.server_address[1]}"

        try:
            bm = BrowserManager(BrowserProfileManager(data_dir / "profiles"))
            try:
                svc = PlaylistStudioService()

                # 1. Refresh playlists harvests all 18 virtualized page-1 rows + 4 page-2 rows = 22 playlists
                sync_res = await svc.refresh_playlists(
                    core,
                    bm,
                    ch,
                    studio_url=studio_root,
                    headless=True,
                )
                assert state["cold_content_playlists_hits"] == 0
                assert len(sync_res.playlists) == 22
                synced_titles = {p["title"] for p in sync_res.playlists}
                assert "Classic Hits Vol.01" in synced_titles
                assert "Classic Hits Vol.18" in synced_titles  # Beyond top-10 recent!
                assert "經典民歌珍藏 Vol.22" in synced_titles  # Page 2!

                # 2. Create playlist encounters 'Oops, something went wrong' on attempt 1 due to
                #    Brand Account delegation mismatch, self-heals via Switch account, and succeeds!
                create_res = await svc.create_playlist(
                    core,
                    bm,
                    ch,
                    title="2026 賀歲精選輯",
                    visibility="unlisted",
                    studio_url=studio_root,
                    headless=True,
                )
                assert state["oops_count"] == 1
                assert state["wrong_upload_icon_clicks"] == 0
                assert state["delegated_channel"] == "UC_CLASSIC_DEMO_01"
                assert state["cold_content_playlists_hits"] == 0
                assert any(
                    p["title"] == "2026 賀歲精選輯" and p["visibility"] == "unlisted"
                    for p in create_res.playlists
                )
                assert len(create_res.playlists) == 23

                # Confirm persisted in SQLite channel_playlists
                ctx = core.call("GET_CHANNEL_QUICK_CONTEXT", {"channel_id": ch["id"]})
                persisted_titles = {p["title"] for p in ctx["playlists"]}
                assert "2026 賀歲精選輯" in persisted_titles
                assert len(persisted_titles) == 23
            finally:
                await bm.close_all()
        finally:
            srv.shutdown()
    finally:
        core.stop()


@pytest.mark.asyncio
async def test_post_schedule_processing_dialog_recognized_and_consistent_light_theme(tmp_path: Path) -> None:
    """Verify BrowserManager locks a consistent light color_scheme and click_done_or_publish recognizes
    YouTube Studio's post-schedule 'Upload complete ... Processing will begin shortly' + Close modal
    as a successful publish/schedule (never throwing PUBLISH_SAVE_DID_NOT_COMPLETE)."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from ytbs_workers.browser.browser_manager import (
        BrowserManager,
        _sanitize_youtube_pref_cookie_value,
    )
    from ytbs_workers.browser.profile_manager import BrowserProfileManager
    from ytbs_workers.youtube_studio.components import ConfirmationDialogComponent
    from ytbs_workers.youtube_studio.pages import StudioHomePage, VisibilityPage
    from ytbs_workers.youtube_studio.services.verification_service import UploadVerificationService

    html_doc = """<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><title>YouTube Studio Mock Post-Schedule</title></head>
<body>
  <ytcp-uploads-dialog id="uploads-dlg" style="display:inline; width:0; height:0;">
    <tp-yt-paper-dialog id="dialog" style="display:block; width:640px; height:420px; border:1px solid #ccc;">
      <div id="wizard-body">
        <div id="title-textarea"><div id="textbox" contenteditable="true">Scheduled Hit Song</div></div>
        <ytcp-button id="done-button"><button type="button" onclick="onScheduleSubmit()">Schedule</button></ytcp-button>
      </div>
      <div id="post-schedule-body" style="display:none;">
        <h3>Video processing</h3>
        <p>Upload complete ... Processing will begin shortly</p>
        <a href="https://youtu.be/MaOed0NXxhs">https://youtu.be/MaOed0NXxhs</a>
        <ytcp-button id="close-button"><button type="button" onclick="onCloseSummary()">Close</button></ytcp-button>
      </div>
    </tp-yt-paper-dialog>
  </ytcp-uploads-dialog>
  <script>
    window.summaryClosed = false;
    function onScheduleSubmit() {
      document.getElementById('wizard-body').style.display = 'none';
      document.getElementById('post-schedule-body').style.display = 'block';
    }
    function onCloseSummary() {
      window.summaryClosed = true;
      document.getElementById('dialog').style.display = 'none';
    }
  </script>
</body>
</html>"""

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            body = html_doc.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    studio_url = f"http://127.0.0.1:{srv.server_address[1]}/channel/UC_POST_SCHED"

    bm = BrowserManager(BrowserProfileManager(tmp_path / "profiles"))
    try:
        await bm.open_channel_context(
            "ch_post_sched",
            tmp_path / "profiles" / "ch_post_sched",
            headless=True,
        )
        page = await bm.get_or_create_page("ch_post_sched")
        await page.goto(studio_url, wait_until="domcontentloaded")

        # 1. Appearance must stay consistently locked to light (no dark/light flickering)
        prefs_file = tmp_path / "profiles" / "ch_post_sched" / "Default" / "Preferences"
        assert prefs_file.is_file()
        prefs_data = json.loads(prefs_file.read_text(encoding="utf-8"))
        assert prefs_data["browser"]["color_scheme2"] == 1
        assert prefs_data["webkit"]["webprefs"]["force_dark_mode_enabled"] is False

        assert _sanitize_youtube_pref_cookie_value("tz=Asia.Kuala_Lumpur&f6=400") == "tz=Asia.Kuala_Lumpur&f6=8"
        assert _sanitize_youtube_pref_cookie_value("f6=4408") == "f6=4008"

        scheme_info = await page.evaluate(
            """() => ({
                light: window.matchMedia('(prefers-color-scheme: light)').matches,
                dark: window.matchMedia('(prefers-color-scheme: dark)').matches,
                colorScheme: getComputedStyle(document.documentElement).colorScheme
            })"""
        )
        assert scheme_info["light"] is True
        assert scheme_info["dark"] is False
        assert "light" in scheme_info["colorScheme"]

        # Verify Light Mode persists across subsequent navigations and newly opened tabs
        await page.goto(studio_url + "#second", wait_until="domcontentloaded")
        nav_scheme = await page.evaluate(
            """() => ({
                light: window.matchMedia('(prefers-color-scheme: light)').matches,
                dark: window.matchMedia('(prefers-color-scheme: dark)').matches
            })"""
        )
        assert nav_scheme == {"light": True, "dark": False}

        tab2 = await page.context.new_page()
        await tab2.goto(studio_url, wait_until="domcontentloaded")
        tab2_scheme = await tab2.evaluate(
            """() => ({
                light: window.matchMedia('(prefers-color-scheme: light)').matches,
                dark: window.matchMedia('(prefers-color-scheme: dark)').matches,
                colorScheme: getComputedStyle(document.documentElement).colorScheme
            })"""
        )
        assert tab2_scheme["light"] is True
        assert tab2_scheme["dark"] is False
        assert "light" in tab2_scheme["colorScheme"]
        await tab2.close()

        # 2. Before clicking Schedule, upload wizard is open
        vis = VisibilityPage(page, "ch_post_sched")
        assert await vis.is_uploads_dialog_open() is True

        # 3. Clicking Schedule replaces wizard with 'Upload complete ... Processing will begin shortly' + Close
        #    inside ytcp-uploads-dialog -> must succeed (return True) instead of PUBLISH_SAVE_DID_NOT_COMPLETE!
        published = await vis.click_done_or_publish(expected_visibility="scheduled")
        assert published is True
        assert await vis.is_uploads_dialog_open() is False

        conf = await ConfirmationDialogComponent(page, "ch_post_sched").read_confirmation()
        assert conf["visible"] is True
        assert conf["video_id"] == "MaOed0NXxhs"

        ver = await UploadVerificationService().verify_upload(
            page,
            channel_id="ch_post_sched",
            expected_title="Scheduled Hit Song",
            expected_visibility="scheduled",
            expected_schedule_date="2026-12-03 10:00",
            file_upload_completed=True,
            metadata_confirmed=True,
            thumbnail_required=False,
            thumbnail_uploaded=False,
            known_video_id="MaOed0NXxhs",
            known_video_url="https://youtu.be/MaOed0NXxhs",
            studio_url="https://studio.youtube.com/channel/UC_POST_SCHED",
            publish_submitted_and_closed=published,
        )
        assert ver.overall_status == "verified"
        assert ver.visibility_verified is True
        assert ver.schedule_verified is True

        # 4. Dismissing post-publish summary clicks Close cleanly for the next batch item
        await StudioHomePage(page, "ch_post_sched").dismiss_post_publish_dialogs()
        assert await page.evaluate("() => window.summaryClosed") is True
    finally:
        await bm.close_all()
        srv.shutdown()


@pytest.mark.asyncio
async def test_playlist_selection_waits_for_async_rows_and_ignores_hidden_duplicate_dialog() -> None:
    """Regression: set_playlist must ignore stale hidden ytcp-playlist-dialog, wait for async rows (not 'New playlist' footer), and never falsely click New playlist."""
    from playwright.async_api import async_playwright
    from ytbs_workers.youtube_studio.pages.video_details_page import VideoDetailsPage

    html = """<!doctype html><html><body>
    <!-- Stale hidden ytcp-playlist-dialog from a prior video in the same batch -->
    <ytcp-playlist-dialog id="stale-hidden" style="display:none">
      <tp-yt-paper-dialog style="display:none">
        <div id="playlists-list"></div>
        <ytcp-button class="new-playlist-button"><button>New playlist</button></ytcp-button>
      </tp-yt-paper-dialog>
    </ytcp-playlist-dialog>

    <ytcp-video-metadata-playlists>
      <ytcp-dropdown-trigger id="pl-trigger" aria-label="Select playlists" style="display:inline-block;padding:8px 16px;">Select</ytcp-dropdown-trigger>
    </ytcp-video-metadata-playlists>

    <!-- Active visible playlist dialog whose footer renders immediately while rows arrive asynchronously 450ms later -->
    <ytcp-playlist-dialog id="active-dlg" style="display:none">
      <tp-yt-paper-dialog id="dialog" style="display:block;width:360px;height:360px;background:#fff;">
        <input id="search-input" type="text" placeholder="Search for a playlist" />
        <div id="playlists-list" style="height:220px;overflow-y:auto;"></div>
        <div class="footer">
          <ytcp-button class="new-playlist-button"><button id="new-pl-btn">New playlist</button></ytcp-button>
          <ytcp-button class="done-button"><button id="done-pl-btn">Done</button></ytcp-button>
        </div>
      </tp-yt-paper-dialog>
    </ytcp-playlist-dialog>

    <script>
      window.newPlaylistClicked = false;
      window.doneClicked = false;
      window.targetChecked = false;
      document.getElementById('new-pl-btn').addEventListener('click', () => { window.newPlaylistClicked = true; });
      document.getElementById('done-pl-btn').addEventListener('click', () => {
        window.doneClicked = true;
        document.getElementById('active-dlg').style.display = 'none';
      });
      document.getElementById('pl-trigger').addEventListener('click', () => {
        const dlg = document.getElementById('active-dlg');
        const list = dlg.querySelector('#playlists-list');
        list.innerHTML = '';
        dlg.style.display = 'block';
        setTimeout(() => {
          const li = document.createElement('li');
          li.style.cssText = 'display:flex;align-items:center;width:320px;height:36px;';
          li.innerHTML = `
            <label class="ytcp-checkbox-label" style="display:flex;align-items:center;gap:8px;">
              <ytcp-checkbox-lit test-id="PL_DEMO_PLAYLIST_01" aria-checked="false" style="display:inline-block;width:18px;height:18px;border:1px solid #333;"></ytcp-checkbox-lit>
              <span class="checkbox-label">Sample Holiday Hits Mix</span>
            </label>
          `;
          const cb = li.querySelector('ytcp-checkbox-lit');
          cb.addEventListener('click', () => {
            cb.setAttribute('aria-checked', 'true');
            window.targetChecked = true;
          });
          list.appendChild(li);
        }, 450);
      });
    </script>
    </body></html>"""

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            await page.set_content(html, wait_until="domcontentloaded")
            details = VideoDetailsPage(page, "ch_pl_race")
            await details.set_playlist("Sample Holiday Hits Mix", playlist_id="PL_DEMO_PLAYLIST_01")
            assert await page.evaluate("() => window.targetChecked") is True
            assert await page.evaluate("() => window.doneClicked") is True
            assert await page.evaluate("() => window.newPlaylistClicked") is False
        finally:
            await browser.close()


@pytest.mark.asyncio
async def test_youtube_shorts_url_extraction_and_thumbnail_skip_detection() -> None:
    """Verify /shorts/ URL extraction, confirmation parsing, and Shorts disabled-thumbnail detection."""
    from playwright.async_api import async_playwright
    from ytbs_workers.youtube_studio.components import (
        ConfirmationDialogComponent,
        ThumbnailUploaderComponent,
    )
    from ytbs_workers.youtube_studio.pages.upload_page import (
        UploadPage,
        extract_youtube_video_id,
    )

    assert extract_youtube_video_id("https://youtube.com/shorts/AbCdEf12345") == "AbCdEf12345"
    assert extract_youtube_video_id("https://www.youtube.com/shorts/XY_98765432?feature=share") == "XY_98765432"

    html = """<!doctype html><html><body>
      <ytcp-uploads-dialog>
        <div class="video-info">
          <a class="style-scope ytcp-video-info" href="https://youtube.com/shorts/SHRT_DEMO_01">https://youtube.com/shorts/SHRT_DEMO_01</a>
        </div>
        <div class="thumbnail-section">
          For now, you can't change the thumbnail on your Short.
        </div>
      </ytcp-uploads-dialog>
      <ytcp-video-share-dialog style="display:block;">
        <div>Video published</div>
        <a href="https://youtube.com/shorts/SHRT_DEMO_01">https://youtube.com/shorts/SHRT_DEMO_01</a>
      </ytcp-video-share-dialog>
    </body></html>"""

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            await page.set_content(html, wait_until="domcontentloaded")
            vid, vurl = await UploadPage(page, "ch_short").read_video_url_and_id()
            assert vid == "SHRT_DEMO_01"
            assert vurl == "https://youtube.com/shorts/SHRT_DEMO_01"

            assert await ThumbnailUploaderComponent(page, "ch_short").is_shorts_thumbnail_disabled() is True

            conf = await ConfirmationDialogComponent(page, "ch_short").read_confirmation()
            assert conf["visible"] is True
            assert conf["video_id"] == "SHRT_DEMO_01"
            assert conf["video_url"] == "https://youtube.com/shorts/SHRT_DEMO_01"
        finally:
            await browser.close()





