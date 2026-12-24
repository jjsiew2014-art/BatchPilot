"""End-to-End integration & UI acceptance tests (Tests A-E) for Quick Upload Workspace."""

from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QDate, Qt, QTime
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
DESKTOP_DIR = REPO_ROOT / "apps" / "desktop"
if str(DESKTOP_DIR) not in sys.path:
    sys.path.insert(0, str(DESKTOP_DIR))

from app import load_stylesheet
from services import CoreClient, EventListener, WorkerManager
from tests.fixtures.mock_youtube_studio.multi_channel_server import MultiChannelMockStudioServer
from ui.main_window import MainWindow
from ytbs_workers.notifications import InMemoryNotificationSink
from ytbs_workers.security import CredentialStore, InMemoryCredentialBackend

SCREENSHOT_DIR = REPO_ROOT / "docs" / "evidence" / "screenshots"


def _make_valid_png(path: Path, width: int = 1280, height: int = 720, rgb: tuple[int, int, int] = (46, 84, 150)) -> Path:
    def _chunk(ctype: bytes, data: bytes) -> bytes:
        c = ctype + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    r, g, b = rgb
    row = b"\x00" + bytes([r, g, b]) * width
    idat = zlib.compress(row * height, level=1)
    png = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")
    path.write_bytes(png)
    return path


def _boot_styled_stack(
    data_dir: Path,
    qtbot: Any,
    *,
    width: int = 1440,
    height: int = 920,
) -> tuple[CoreClient, EventListener, WorkerManager, MainWindow]:
    app = QApplication.instance()
    if app is not None:
        # Ensure real TrueType fonts render cleanly even when QT_QPA_PLATFORM=offscreen
        for font_path in (r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\segoeuib.ttf"):
            if Path(font_path).is_file():
                fid = QFontDatabase.addApplicationFont(font_path)
                if fid >= 0:
                    fams = QFontDatabase.applicationFontFamilies(fid)
                    if fams:
                        app.setFont(QFont(fams[0], 10))
        qss = load_stylesheet()
        if qss:
            app.setStyleSheet(qss)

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
    sink = InMemoryNotificationSink()
    workers = WorkerManager(
        core,
        reports_dir,
        credential_store=CredentialStore(InMemoryCredentialBackend()),
        notification_adapter=sink,
    )
    events.raw_event.connect(workers.notification_service.handle_ipc_event)
    win = MainWindow(core, events, workers)
    win.resize(width, height)
    qtbot.addWidget(win)
    win.show()
    qtbot.wait(80)
    return core, events, workers, win


def _seed_channel(
    core: CoreClient,
    data_dir: Path,
    *,
    name: str = "Channel Alpha Mock",
    uc_id: str = "UC_MOCK_CH_A_001",
    confirmation_mode: str = "automated_after_explicit_opt_in",
) -> dict[str, Any]:
    prof_dir = data_dir / "profiles" / uc_id.lower()
    prof_dir.mkdir(parents=True, exist_ok=True)
    ch = core.call(
        "CREATE_CHANNEL",
        {
            "name": name,
            "url": f"https://www.youtube.com/channel/{uc_id}",
            "is_enabled": True,
            "profile_dir": str(prof_dir),
            "notes": "Quick Upload E2E Mock Channel",
        },
    )
    core.call(
        "UPSERT_CHANNEL_UPLOAD_SETTINGS",
        {
            "channel_id": ch["id"],
            "confirmation_mode": confirmation_mode,
            "thumbnail_policy": "optional",
            "expected_youtube_channel_id": uc_id,
            "expected_youtube_channel_handle": "@mockchannela",
            "default_audience": "not_made_for_kids",
            "confirm_unattended_opt_in": confirmation_mode == "automated_after_explicit_opt_in",
        },
    )
    return ch


def _shutdown_stack(win: MainWindow, workers: WorkerManager, core: CoreClient) -> None:
    win.close()
    workers.shutdown()
    core.stop()


def test_a_quick_upload_folder_scanning(qtbot, tmp_path: Path) -> None:
    """Test A: Automatic folder matching (MP4/PNG/JPG/TXT/SRT), optional SRT, unsupported files, and ambiguity."""
    data_dir = tmp_path / "appdata_a"
    media_dir = tmp_path / "folder_a"
    media_dir.mkdir(parents=True)

    # Full match with language hint SRT
    (media_dir / "Song_A.mp4").write_bytes(b"VIDEO_A_PAYLOAD_001")
    _make_valid_png(media_dir / "Song_A.png")
    (media_dir / "Song_A.txt").write_text("Song A official lyrics & notes", encoding="utf-8")
    (media_dir / "Song_A.en.srt").write_text(
        "1\n00:00:00,000 --> 00:00:03,000\nWelcome to Song A\n", encoding="utf-8"
    )

    # Video missing optional SRT
    (media_dir / "Song_C.mp4").write_bytes(b"VIDEO_C_PAYLOAD_002")
    _make_valid_png(media_dir / "Song_C.jpg")
    (media_dir / "Song_C.txt").write_text("Song C description without SRT", encoding="utf-8")

    # Ambiguous multiple thumbnails for same normalized basename
    (media_dir / "Song_Amb.mp4").write_bytes(b"VIDEO_AMB_PAYLOAD_003")
    _make_valid_png(media_dir / "Song_Amb.png")
    _make_valid_png(media_dir / "Song_Amb.jpg")
    (media_dir / "Song_Amb.txt").write_text("Song Amb description", encoding="utf-8")

    # Nested subfolder with video + PNG + TXT (tests recursive subfolder scanning)
    sub_dir = media_dir / "Subfolder_Mix"
    sub_dir.mkdir()
    (sub_dir / "Nested_Track.mp4").write_bytes(b"VIDEO_NESTED_PAYLOAD_004")
    _make_valid_png(sub_dir / "Nested_Track.png")
    (sub_dir / "Nested_Track.txt").write_text("Nested subfolder track description", encoding="utf-8")

    # Video with NO thumbnail, NO TXT, and NO SRT (must scan as READY with zero warnings)
    (media_dir / "Bare_Track.mp4").write_bytes(b"VIDEO_BARE_PAYLOAD_005")

    # Unsupported file ignored cleanly
    (media_dir / "Notes.pdf").write_bytes(b"%PDF-1.4 mock")

    core, _events, workers, win = _boot_styled_stack(data_dir, qtbot)
    try:
        quick = win.pages["quick_upload"]
        assert quick.desc_mode_none.isChecked() is True
        summary = quick.scan_folder(str(media_dir), stability_ms=10)
        assert summary is not None
        assert summary["videos_found"] == 5
        assert any("Notes.pdf" in p for p in summary["unsupported_files"])

        quick.desc_mode_txt.setChecked(True)
        qtbot.wait(20)

        by_name = {it["filename"]: it for it in quick._items}
        res_by_name = {
            Path(r["video_path"]).name: r for r in quick._resolved_items
        }
        assert "Nested_Track.mp4" in res_by_name
        assert res_by_name["Nested_Track.mp4"]["desc_label"] == "Matched TXT"

        assert res_by_name["Song_A.mp4"]["computed_status"] == "READY"
        assert res_by_name["Song_A.mp4"]["subtitle_language"] == "en"
        # Missing SRT (or missing thumbnail/txt) must NOT produce WARNING; SRT defaults to Off
        assert res_by_name["Song_C.mp4"]["computed_status"] == "READY"
        assert res_by_name["Song_C.mp4"]["selected"] is True
        assert res_by_name["Song_C.mp4"]["warnings"] == []
        assert res_by_name["Song_C.mp4"]["srt_label"] == "Off"

        scan_by_name = {it["filename"]: it for it in summary["items"]}
        assert scan_by_name["Bare_Track.mp4"]["status"] == "READY"
        assert scan_by_name["Bare_Track.mp4"]["warnings"] == []
        # Under None description mode, bare video with no thumb/txt/srt is READY
        quick.desc_mode_none.setChecked(True)
        qtbot.wait(20)
        res_after_none = {Path(r["video_path"]).name: r for r in quick._resolved_items}
        assert res_after_none["Bare_Track.mp4"]["computed_status"] == "READY"
        assert res_after_none["Bare_Track.mp4"]["desc_label"] == "None"
        assert res_after_none["Bare_Track.mp4"]["thumb_status"] == "None"
        assert res_after_none["Bare_Track.mp4"]["srt_label"] == "Off"

        assert by_name["Song_Amb.mp4"]["thumbnail_ambiguous"] is True
        assert len(by_name["Song_Amb.mp4"]["thumbnail_candidates"]) == 2
        assert res_by_name["Song_Amb.mp4"]["computed_status"] == "INVALID"
        assert res_by_name["Song_Amb.mp4"]["thumb_status"] == "Ambiguous"

        # Scanning must NOT trigger or create any upload tasks
        tasks = core.call("GET_UPLOAD_QUEUE", {})["tasks"]
        assert tasks == []
    finally:
        _shutdown_stack(win, workers, core)


def test_b_quick_upload_ui_config_playlists_audience_tags_srt_and_screenshots(
    qtbot, tmp_path: Path, monkeypatch
) -> None:
    """Test B: Navigation redesign, channel defaults, TXT/Template, real Studio playlists, audience, tags, SRT, and styled screenshots."""
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    data_dir = tmp_path / "appdata_b"
    media_dir = tmp_path / "folder_b"
    media_dir.mkdir(parents=True)

    for idx, stem in enumerate(("Midnight_Rain", "Velvet_Horizon", "City_Lights"), start=1):
        (media_dir / f"{stem}.mp4").write_bytes(f"VIDEO_B_{idx}".encode())
        _make_valid_png(media_dir / f"{stem}.png", rgb=(36 + idx * 18, 72 + idx * 12, 138))
        (media_dir / f"{stem}.txt").write_text(
            f"{stem.replace('_', ' ')} — Official Audio Description #{idx}", encoding="utf-8"
        )
        (media_dir / f"{stem}.en.srt").write_text(
            f"1\n00:00:00,000 --> 00:00:02,000\nLine 1 for {stem}\n", encoding="utf-8"
        )

    core, _events, workers, win = _boot_styled_stack(data_dir, qtbot)
    try:
        # 1. Default landing page is Dashboard and sidebar shows streamlined 7 Primary + Settings without + Advanced
        from ui.components.sidebar import ADVANCED_NAV_ITEMS, PRIMARY_NAV_ITEMS

        assert [k for k, _ in PRIMARY_NAV_ITEMS[:2]] == ["dashboard", "quick_upload"]
        assert "channels" in [k for k, _ in PRIMARY_NAV_ITEMS]
        assert "descriptions" in [k for k, _ in PRIMARY_NAV_ITEMS]
        assert "video_library" not in [k for k, _ in PRIMARY_NAV_ITEMS]
        assert "publishing_calendar" in [k for k, _ in PRIMARY_NAV_ITEMS]
        assert ADVANCED_NAV_ITEMS == []
        assert getattr(win, "_current_page_key") == "dashboard"

        # Verify all streamlined workspace pages switch cleanly
        expected_pages = [
            "quick_upload",
            "channels",
            "descriptions",
            "upload_queue",
            "publishing_calendar",
            "history",
            "settings",
        ]
        for pk in expected_pages:
            win.switch_page(pk)
            assert getattr(win, "_current_page_key") == pk

        win.switch_page("quick_upload")

        # 2. Seed channel + description template
        ch = _seed_channel(core, data_dir)
        tpl = core.call(
            "CREATE_DESCRIPTION_TEMPLATE",
            {
                "name": "Channel Release Template",
                "category": "Music",
                "content": "Listen to {{title}} on {{channel_name}}!\n\nNotes: {{lyrics}}\n\nSubtitles:\n{{srt}}",
                "channel_id": ch["id"],
            },
        )

        quick = win.pages["quick_upload"]
        quick.refresh()
        quick.scan_folder(str(media_dir), stability_ms=10)

        # Default audience must be Not Made for Kids
        assert quick.audience_not_kids.isChecked() is True
        assert quick.current_config().audience == "not_made_for_kids"

        # Verify Approved Description option removed and remaining 3 options laid out equally on a single row (None -> Template -> TXT)
        quick.open_batch_setting("description")
        qtbot.wait(20)
        assert not hasattr(quick, "desc_mode_approved")
        assert quick.desc_mode_none.y() == quick.desc_mode_template.y() == quick.desc_mode_txt.y()
        assert quick.desc_mode_none.x() < quick.desc_mode_template.x() < quick.desc_mode_txt.x()
        assert abs(quick.desc_mode_none.width() - quick.desc_mode_template.width()) <= 2
        assert abs(quick.desc_mode_template.width() - quick.desc_mode_txt.width()) <= 2

        # Verify Template mode preview using our created template
        tpl_idx = quick.template_combo.findData(tpl["id"])
        assert tpl_idx >= 0
        quick.template_combo.setCurrentIndex(tpl_idx)
        quick.desc_mode_template.setChecked(True)
        qtbot.wait(20)
        assert "Channel Alpha Mock" in quick.template_preview.toPlainText()
        assert "City_Lights" in quick.template_preview.toPlainText()
        assert "Line 1 for City_Lights" in quick.template_preview.toPlainText()
        assert "00:00:00,000 -->" not in quick.template_preview.toPlainText()

        # Verify None description mode
        quick.desc_mode_none.setChecked(True)
        qtbot.wait(20)
        assert all(r["desc_label"] == "None" and r["description"] == "" for r in quick._resolved_items)

        # Verify SRT upload toggle (visible directly in Section 06; OFF by default)
        assert quick.subtitles_enabled_cb.isChecked() is False
        assert all(r["subtitle_enabled"] is False and r["srt_label"] == "Skipped" for r in quick._resolved_items)
        quick.subtitles_enabled_cb.setChecked(True)
        qtbot.wait(20)
        assert all(r["subtitle_enabled"] is True and r["srt_label"].startswith("Matched") for r in quick._resolved_items)
        quick.subtitles_enabled_cb.setChecked(False)
        qtbot.wait(20)
        assert all(r["subtitle_enabled"] is False and r["srt_label"] == "Skipped" for r in quick._resolved_items)

        quick.desc_mode_txt.setChecked(True)

        # 3. Verify real Playwright playlist refresh + creation against Mock Studio
        with MultiChannelMockStudioServer() as server:
            quick._studio_url_override = server.base_url
            quick._headless_override = True

            quick.refresh_playlists_btn.click()
            qtbot.waitUntil(lambda: quick.playlist_combo.count() >= 3, timeout=25000)
            titles = [quick.playlist_combo.itemData(i) for i in range(quick.playlist_combo.count())]
            assert "Ambient Mixes" in titles
            assert "Chill Beats" in titles

            quick.toggle_new_playlist_btn.click()
            quick.new_playlist_title_edit.setText("Nighttime Focus")
            quick.create_playlist_btn.click()
            qtbot.waitUntil(
                lambda: quick.playlist_combo.currentData() == "Nighttime Focus",
                timeout=25000,
            )

        # 4. Tags tile opens inline drawer + 500-char validation + cooldown moved to Step 2 Schedule
        quick.open_batch_setting("tags")
        qtbot.wait(20)
        assert not hasattr(quick, "advanced_body")
        assert not hasattr(quick, "end_screens_notice")
        assert not hasattr(quick, "cards_notice")
        assert quick.tag_input_edit.isVisible() is True
        assert quick.cooldown_min_spin.value() == 5
        assert quick.cooldown_max_spin.value() == 10

        quick.tag_input_edit.setText("ambient, chill, lofi")
        quick.add_tag_btn.click()
        assert quick._tags == ["ambient", "chill", "lofi"]

        # Capture Screenshot 1: Clean Quick Upload Overview (default Private)
        qtbot.wait(60)
        win.grab().save(str(SCREENSHOT_DIR / "quick_upload_overview.png"))

        # Test >500-char tag validation blocks launch honestly (never truncates)
        long_tag = "x" * 510
        quick.tag_input_edit.setText(long_tag)
        quick.add_tag_btn.click()
        assert long_tag in quick._tags
        assert quick.start_batch_btn.isEnabled() is False
        assert "500" in quick.review_validation_label.text()
        quick._remove_tag(long_tag)
        assert quick.start_batch_btn.isEnabled() is True

        # Enable Schedule for Screenshot 2
        quick.set_step(1)
        quick.vis_schedule.setChecked(True)
        tomorrow = QDate.currentDate().addDays(1)
        quick.sched_start_date.setDate(tomorrow)
        quick.sched_end_date.setDate(tomorrow.addDays(2))
        quick.sched_max_per_day.setValue(4)
        qtbot.wait(60)
        win.grab().save(str(SCREENSHOT_DIR / "quick_upload_advanced_and_schedule.png"))

        # 5. Verify Send to Upload Queue button queues tasks into Upload Queue without launching Playwright
        assert quick.send_to_queue_btn.isEnabled() is True
        quick.send_to_queue_btn.click()
        qtbot.waitUntil(
            lambda: getattr(win, "_current_page_key") == "upload_queue",
            timeout=10000,
        )
        queued_tasks = core.call("GET_UPLOAD_QUEUE", {})["tasks"]
        assert len(queued_tasks) == 3
        assert all(t["upload_stage"] == "queued" for t in queued_tasks)
    finally:
        _shutdown_stack(win, workers, core)


def test_c_quick_upload_scheduling_modes_and_overrides(qtbot, tmp_path: Path) -> None:
    """Test C: Same Day, Multi-Day Range (12 videos), Specific Dates, Daily Window, Timezone, Reorder, Manual Override."""
    data_dir = tmp_path / "appdata_c"
    media_dir = tmp_path / "folder_c"
    media_dir.mkdir(parents=True)

    for i in range(1, 13):
        stem = f"Track_{i:02d}"
        (media_dir / f"{stem}.mp4").write_bytes(f"VIDEO_C_{i}".encode())
        _make_valid_png(media_dir / f"{stem}.png")
        (media_dir / f"{stem}.txt").write_text(f"Track {i} notes", encoding="utf-8")

    core, _events, workers, win = _boot_styled_stack(data_dir, qtbot)
    try:
        _seed_channel(core, data_dir)
        quick = win.pages["quick_upload"]
        quick.refresh()
        quick.scan_folder(str(media_dir), stability_ms=10)

        quick.vis_schedule.setChecked(True)
        quick.sched_timezone_combo.setCurrentText("Asia/Kuala_Lumpur")
        quick.sched_mode_multi_day.setChecked(True)
        quick.sched_start_date.setDate(QDate(2027, 5, 1))
        quick.sched_end_date.setDate(QDate(2027, 5, 3))
        quick.sched_first_time.setTime(QTime(10, 0))
        quick.sched_interval_hours.setValue(2)
        quick.sched_interval_mins.setValue(0)
        quick.sched_max_per_day.setValue(4)
        quick.sched_window_start.setTime(QTime(8, 0))
        quick.sched_window_end.setTime(QTime(20, 0))

        prev = quick._schedule_preview
        assert prev is not None
        assert prev["valid_count"] == 12
        assert prev["days_used"] == 3
        assert prev["rows"][0]["local_datetime"] == "2027-05-01T10:00"
        assert prev["rows"][3]["local_datetime"] == "2027-05-01T16:00"
        assert prev["rows"][4]["local_datetime"] == "2027-05-02T10:00"
        assert quick.start_batch_btn.isEnabled() is True

        # Window exhaustion -> unscheduled items block upload
        quick.sched_window_end.setTime(QTime(13, 0))
        assert quick._schedule_preview["unscheduled_count"] > 0
        assert quick.start_batch_btn.isEnabled() is False

        # Restore wide window + test manual override & video reorder
        quick.sched_window_end.setTime(QTime(22, 0))
        quick.schedule_table.selectRow(0)
        quick.manual_sched_date.setDate(QDate(2027, 5, 1))
        quick.manual_sched_time.setTime(QTime(21, 15))
        quick.apply_manual_sched_btn.click()
        assert quick._schedule_preview["rows"][0]["local_datetime"] == "2027-05-01T21:15"
        assert quick._schedule_preview["rows"][0]["is_manual_override"] is True

        # Reordering rows recalculates order cleanly while preserving manual override on that video item
        first_key = quick._items[0]["item_key"]
        quick._focused_item_key = first_key
        quick.move_down_btn.click()
        assert quick._items[1]["item_key"] == first_key
        assert quick._schedule_preview["rows"][1]["local_datetime"] == "2027-05-01T21:15"

        # Specific Dates insufficient dates (1 preserved manual + 4 auto slots on 2027-08-01 = 5 valid, 7 unscheduled)
        quick.sched_mode_specific.setChecked(True)
        quick.specific_date_picker.setDate(QDate(2027, 8, 1))
        quick.add_specific_date_btn.click()
        assert quick._schedule_preview["valid_count"] == 5
        assert quick._schedule_preview["unscheduled_count"] == 7
        assert quick.start_batch_btn.isEnabled() is False

        # Clear manual override (moved to row 1) and re-verify capacity == 4
        quick.schedule_table.setCurrentCell(1, 0)
        quick.clear_manual_sched_btn.click()
        assert quick._schedule_preview["valid_count"] == 4
        assert quick._schedule_preview["unscheduled_count"] == 8

        quick.sched_mode_same_day.setChecked(True)
        quick.sched_start_date.setDate(QDate(2027, 9, 1))
        quick.sched_max_per_day.setValue(12)
        quick.sched_interval_hours.setValue(0)
        quick.sched_interval_mins.setValue(30)
        assert quick._schedule_preview["valid_count"] == 12
        assert quick._schedule_preview["days_used"] == 1
        assert quick.start_batch_btn.isEnabled() is True
    finally:
        _shutdown_stack(win, workers, core)


def test_d_quick_upload_e2e_playwright_mock_batch_upload(qtbot, tmp_path: Path) -> None:
    """Test D: End-to-End Quick Upload execution via Playwright Chromium against Mock YouTube Studio."""
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    data_dir = tmp_path / "appdata_d"
    media_dir = tmp_path / "folder_d"
    media_dir.mkdir(parents=True)

    (media_dir / "Alpha_One.mp4").write_bytes(b"MOCK_MP4_ALPHA_ONE_BYTES")
    _make_valid_png(media_dir / "Alpha_One.png", rgb=(30, 120, 190))
    (media_dir / "Alpha_One.txt").write_text("Description for Alpha One", encoding="utf-8")
    (media_dir / "Alpha_One.en.srt").write_text(
        "1\n00:00:00,000 --> 00:00:02,000\nEnglish subtitle line\n", encoding="utf-8"
    )

    (media_dir / "Alpha_Two.mp4").write_bytes(b"MOCK_MP4_ALPHA_TWO_BYTES")
    _make_valid_png(media_dir / "Alpha_Two.png", rgb=(120, 60, 190))
    (media_dir / "Alpha_Two.txt").write_text("Description for Alpha Two", encoding="utf-8")
    (media_dir / "Alpha_Two.ms.srt").write_text(
        "1\n00:00:00,000 --> 00:00:02,000\nSarikata Bahasa Melayu\n", encoding="utf-8"
    )

    core, _events, workers, win = _boot_styled_stack(data_dir, qtbot)
    try:
        # Even with channel default = manual_confirmation, Quick Upload Start Batch Upload completes directly
        # without waiting for any Confirm Publication button.
        _seed_channel(core, data_dir, confirmation_mode="manual_confirmation")
        quick = win.pages["quick_upload"]
        assert not hasattr(quick, "confirm_pub_btn")
        quick.refresh()
        quick.desc_mode_txt.setChecked(True)
        quick.scan_folder(str(media_dir), stability_ms=10)

        with MultiChannelMockStudioServer() as server:
            quick._studio_url_override = server.base_url
            quick._headless_override = True

            # Sync playlists & select Ambient Mixes
            quick.refresh_playlists_btn.click()
            qtbot.waitUntil(lambda: quick.playlist_combo.count() >= 3, timeout=25000)
            idx_pl = quick.playlist_combo.findData("Ambient Mixes")
            assert idx_pl >= 0
            quick.playlist_combo.setCurrentIndex(idx_pl)

            # Audience: Not Made for Kids
            quick.audience_not_kids.setChecked(True)

            # Tags
            quick.tag_input_edit.setText("ambient, sleep")
            quick.add_tag_btn.click()

            # Subtitles default to OFF; explicitly enable for this SRT upload E2E
            assert quick.subtitles_enabled_cb.isChecked() is False
            quick.subtitles_enabled_cb.setChecked(True)

            # Visibility: Scheduled
            quick.vis_schedule.setChecked(True)
            tomorrow = QDate.currentDate().addDays(1)
            quick.sched_start_date.setDate(tomorrow)
            quick.sched_end_date.setDate(tomorrow.addDays(1))
            quick.sched_timezone_combo.setCurrentText("America/New_York")
            quick.sched_first_time.setTime(QTime(14, 0))
            quick.sched_interval_hours.setValue(2)

            # Default randomized human-pacing cooldown is 5-10s; zero out in mock E2E for speed
            assert quick.cooldown_min_spin.value() == 5
            assert quick.cooldown_max_spin.value() == 10
            quick.cooldown_min_spin.setValue(0)
            quick.cooldown_max_spin.setValue(0)

            assert quick.start_batch_btn.isEnabled() is True

            # Spy on BrowserManager to verify single-browser reuse across the 2-video batch
            from ytbs_workers.browser.browser_manager import BrowserManager

            orig_open = BrowserManager.open_channel_context
            orig_close_ctx = BrowserManager.close_channel_context
            orig_close_all = BrowserManager.close_all
            new_context_launches = 0
            close_ctx_calls = 0
            close_all_calls = 0

            async def _spy_open(self, channel_id: str, *args, **kwargs):
                nonlocal new_context_launches
                if channel_id not in self._contexts:
                    new_context_launches += 1
                return await orig_open(self, channel_id, *args, **kwargs)

            async def _spy_close_ctx(self, channel_id: str):
                nonlocal close_ctx_calls
                close_ctx_calls += 1
                return await orig_close_ctx(self, channel_id)

            async def _spy_close_all(self):
                nonlocal close_all_calls
                close_all_calls += 1
                return await orig_close_all(self)

            BrowserManager.open_channel_context = _spy_open  # type: ignore[assignment]
            BrowserManager.close_channel_context = _spy_close_ctx  # type: ignore[assignment]
            BrowserManager.close_all = _spy_close_all  # type: ignore[assignment]
            win.switch_page("quick_upload")
            observed_progress_vals: list[int] = []
            quick.bottom_progress_bar.valueChanged.connect(observed_progress_vals.append)
            assert quick.bottom_progress_container.isVisible() is False

            try:
                quick.start_batch_btn.click()
                assert quick.bottom_progress_container.isVisible() is True

                qtbot.waitUntil(
                    lambda: len(quick._active_task_ids) == 2 and quick._active_batch_run_id is None,
                    timeout=45000,
                )
                qtbot.wait(100)
            finally:
                BrowserManager.open_channel_context = orig_open  # type: ignore[assignment]
                BrowserManager.close_channel_context = orig_close_ctx  # type: ignore[assignment]
                BrowserManager.close_all = orig_close_all  # type: ignore[assignment]

            assert quick.bottom_progress_container.isVisible() is True
            assert quick.bottom_progress_bar.value() == 100
            assert any(0 < v < 100 for v in observed_progress_vals), f"Expected intermediate live progress, got {observed_progress_vals}"
            assert "2/2 succeeded" in quick.bottom_progress_label.text()
            assert "100%" in quick.bottom_progress_stats_label.text()

            assert new_context_launches == 1, f"Expected 1 browser launch for batch, got {new_context_launches}"
            # close_all() calls close_channel_context once at the very end of the batch (not per video)
            assert close_ctx_calls == 1, f"Expected 1 context close at batch end, got {close_ctx_calls}"
            assert close_all_calls == 1

            # Assert Rust Core / SQLite records
            for tid in quick._active_task_ids:
                st = core.call("GET_UPLOAD_STATUS", {"task_id": tid})
                t = st["task"]
                assert t["upload_stage"] == "completed", (
                    f"Task {tid} failed: code={t.get('error_code')} msg={t.get('error_message')}"
                )
                assert t["verification_status"] == "verified"
                assert t["subtitle_enabled"] is True
                assert t["subtitle_verified"] is True
                assert t["description_version_id"]
                assert t["scheduled_publication_id"]
                assert t["youtube_video_id"].startswith("MOCK_YT_CH_A_")
                assert t["playlist_name"] == "Ambient Mixes"
                assert t["audience_setting"] == "not_made_for_kids"

            # Assert Mock YouTube Studio received exact metadata, playlist, audience, tags, subtitles & schedule
            uploaded_by_title = {
                v["title"]: v for v in server.channels["UC_MOCK_CH_A_001"].videos
            }
            assert set(uploaded_by_title.keys()) == {"Alpha_One", "Alpha_Two"}
            one = uploaded_by_title["Alpha_One"]
            two = uploaded_by_title["Alpha_Two"]

            assert one["description"] == "Description for Alpha One"
            assert one["playlist"] == "Ambient Mixes"
            assert one["audience"] == "not_made_for_kids"
            assert one["tags"] == "ambient, sleep"
            assert one["subtitle_saved"] is True
            assert one["subtitle_filename"] == "Alpha_One.en.srt"
            assert one["subtitle_language"] == "en"
            assert one["visibility"] == "scheduled"
            assert one["schedule_text"]

            assert two["subtitle_saved"] is True
            assert two["subtitle_filename"] == "Alpha_Two.ms.srt"
            assert two["subtitle_language"] == "ms"

            # Capture Screenshot 3: Expanded Advanced Sidebar + Live Batch Progress Panel
            if hasattr(win.sidebar, "set_advanced_expanded"):
                win.sidebar.set_advanced_expanded(True)
            quick._right_scroll.verticalScrollBar().setValue(
                quick._right_scroll.verticalScrollBar().maximum()
            )
            qtbot.wait(80)
            win.grab().save(str(SCREENSHOT_DIR / "quick_upload_navigation_and_progress.png"))
    finally:
        _shutdown_stack(win, workers, core)


def test_e_quick_upload_draft_save_restart_and_reload(qtbot, tmp_path: Path, monkeypatch) -> None:
    """Test E: Save draft, close window + restart CoreClient fresh, reload draft & verify full restoration."""
    data_dir = tmp_path / "appdata_e"
    media_dir = tmp_path / "folder_e"
    media_dir.mkdir(parents=True)

    (media_dir / "Draft_Track.mp4").write_bytes(b"DRAFT_VIDEO_BYTES")
    _make_valid_png(media_dir / "Draft_Track.png")
    (media_dir / "Draft_Track.txt").write_text("Original file txt", encoding="utf-8")

    saved_draft_id: str | None = None
    core1, _e1, w1, win1 = _boot_styled_stack(data_dir, qtbot)
    try:
        ch = _seed_channel(core1, data_dir)
        core1.call(
            "UPSERT_CHANNEL_PLAYLISTS",
            {
                "channel_id": ch["id"],
                "playlists": [
                    {
                        "youtube_playlist_id": "PL_DRAFT_1",
                        "title": "Draft Playlist",
                        "visibility": "unlisted",
                        "source": "studio_synced",
                    }
                ],
                "replace_synced": True,
            },
        )
        q1 = win1.pages["quick_upload"]
        q1.refresh()
        q1.scan_folder(str(media_dir), stability_ms=10)

        pl_idx = q1.playlist_combo.findData("Draft Playlist")
        assert pl_idx >= 0
        q1.playlist_combo.setCurrentIndex(pl_idx)
        q1.audience_made_kids.setChecked(True)
        q1.tag_input_edit.setText("tag_alpha, tag_beta")
        q1.add_tag_btn.click()
        idx_l = q1.insp_srt_lang_combo.findData("zh")
        q1.insp_srt_lang_combo.setCurrentIndex(idx_l)

        q1.vis_schedule.setChecked(True)
        q1.cooldown_min_spin.setValue(12)
        q1.cooldown_max_spin.setValue(25)
        q1.sched_timezone_combo.setCurrentText("Asia/Tokyo")
        q1.sched_start_date.setDate(QDate(2028, 3, 15))
        q1.sched_end_date.setDate(QDate(2028, 3, 25))
        q1.insp_title_edit.setText("Draft Custom Title")
        q1._on_inspector_edited()
        q1.insp_desc_edit.setPlainText("Custom overridden description in draft")
        q1.schedule_table.setCurrentCell(0, 0)
        q1.manual_sched_date.setDate(QDate(2028, 3, 20))
        q1.manual_sched_time.setTime(QTime(19, 45))
        q1.apply_manual_sched_btn.click()

        from ui.dialogs import SavePresetDialog

        monkeypatch.setattr(
            SavePresetDialog,
            "exec",
            lambda _self: SavePresetDialog.DialogCode.Accepted,
        )
        monkeypatch.setattr(
            SavePresetDialog,
            "result_payload",
            lambda _self: {
                "id": None,
                "kind": "draft",
                "name": "Saved Restart Draft",
                "category": "General",
                "notes": "",
                "is_pinned": False,
                "schedule_date_strategy": "fixed_dates",
                "auto_upload_strategy": "off",
                "auto_upload_local_time": "",
            },
        )
        q1.header_save_draft_btn.click()
        saved_draft_id = q1._active_draft_id
        assert saved_draft_id is not None
    finally:
        _shutdown_stack(win1, w1, core1)

    # Full restart on same SQLite database
    core2, _e2, w2, win2 = _boot_styled_stack(data_dir, qtbot)
    try:
        q2 = win2.pages["quick_upload"]
        q2.load_draft_by_id(saved_draft_id)

        assert q2.folder_path_edit.text() == str(media_dir)
        assert q2.playlist_combo.currentData() == "Draft Playlist"
        assert q2.audience_made_kids.isChecked() is True
        assert q2._tags == ["tag_alpha", "tag_beta"]
        assert q2.insp_srt_lang_combo.currentData() == "zh"
        assert q2.vis_schedule.isChecked() is True
        assert q2.cooldown_min_spin.value() == 12
        assert q2.cooldown_max_spin.value() == 25
        assert q2.sched_timezone_combo.selected_timezone_value() == "Asia/Tokyo"
        assert "(UTC+09:00) Asia/Tokyo" in q2.sched_timezone_combo.currentText()
        assert q2._items[0]["title"] == "Draft Custom Title"
        assert q2._items[0]["description_override"] == "Custom overridden description in draft"
        assert q2._items[0]["manual_date"] == "2028-03-20"
        assert q2._items[0]["manual_time"] == "19:45"
        assert q2._schedule_preview["rows"][0]["local_datetime"] == "2028-03-20T19:45"
    finally:
        _shutdown_stack(win2, w2, core2)


def test_f_quick_upload_batch_rename(qtbot, tmp_path: Path) -> None:
    """Test F: Custom batch rename with prefix/suffix, text removal, strip leading numbers, and reset."""
    from ui.pages.quick_upload import BatchRenameDialog

    data_dir = tmp_path / "appdata_f"
    media_dir = tmp_path / "folder_f"
    media_dir.mkdir(parents=True)

    (media_dir / "01_阿飘.mp4").write_bytes(b"VID_01_BYTES")
    (media_dir / "02_阿布.mp4").write_bytes(b"VID_02_BYTES")

    core, _events, workers, win = _boot_styled_stack(data_dir, qtbot)
    try:
        quick = win.pages["quick_upload"]
        quick.scan_folder(str(media_dir), stability_ms=10)
        assert [it["title"] for it in quick._items] == ["01_阿飘", "02_阿布"]

        # Verify BatchRenameDialog starts completely blank with no example/e.g. hints,
        # then verify live preview with Fixed Prefix 01 + Fixed Prefix 02
        dlg = BatchRenameDialog(quick._items, parent=quick)
        for line_edit in (
            dlg.prefix_01_edit,
            dlg.prefix_02_edit,
            dlg.suffix_edit,
            dlg.remove_edit,
            dlg.replace_edit,
        ):
            assert line_edit.text() == ""
            assert line_edit.placeholderText() == ""
        from PySide6.QtWidgets import QCheckBox, QLabel

        for widget in [*dlg.findChildren(QLabel), *dlg.findChildren(QCheckBox)]:
            wtext = widget.text()
            assert "e.g." not in wtext
            assert "Example:" not in wtext

        dlg.prefix_01_edit.setText("龙飘飘")
        dlg.prefix_02_edit.setText(" - ")
        dlg.suffix_edit.setText(" [Original Music Video]")
        dlg.strip_numbers_cb.setChecked(True)
        qtbot.wait(10)
        assert dlg.preview_table.item(0, 1).text() == "龙飘飘 - 阿飘 [Original Music Video]"
        assert dlg.preview_table.item(1, 1).text() == "龙飘飘 - 阿布 [Original Music Video]"
        dlg.close()

        # Apply batch rename via QuickUploadPage
        cnt = quick.apply_batch_rename(
            fixed_prefix_01="龙飘飘",
            fixed_prefix_02=" - ",
            suffix=" [Original Music Video]",
            strip_leading_numbers=True,
        )
        assert cnt == 2
        assert [it["title"] for it in quick._items] == [
            "龙飘飘 - 阿飘 [Original Music Video]",
            "龙飘飘 - 阿布 [Original Music Video]",
        ]
        assert [r["title"] for r in quick._resolved_items] == [
            "龙飘飘 - 阿飘 [Original Music Video]",
            "龙飘飘 - 阿布 [Original Music Video]",
        ]

        # Create a Description Template using {{ fixed_prefix_01 }}, #{{ fixed_prefix_02 }}, {{ clean_title }}, {{ fixed_suffix }}
        ch = _seed_channel(core, data_dir)
        tpl = core.call(
            "CREATE_DESCRIPTION_TEMPLATE",
            {
                "name": "Batch Rename Vars Template",
                "category": "Music",
                "content": "Classic Studio推出{{ fixed_prefix_01 }}的好歌：{{ clean_title }}。#{{ fixed_prefix_02 }}{{ fixed_suffix }}",
                "channel_id": ch["id"],
            },
        )
        quick.refresh()
        t_idx = quick.template_combo.findData(tpl["id"])
        assert t_idx >= 0
        quick.template_combo.setCurrentIndex(t_idx)
        quick.desc_mode_template.setChecked(True)
        qtbot.wait(20)

        assert quick._resolved_items[0]["description"] == "Classic Studio推出龙飘飘的好歌：阿飘。# -  [Original Music Video]"
        assert quick._resolved_items[1]["description"] == "Classic Studio推出龙飘飘的好歌：阿布。# -  [Original Music Video]"
        assert "Classic Studio推出龙飘飘的好歌：阿飘。# -  [Original Music Video]" in quick.template_preview.toPlainText()

        # Test literal remove_text (must preserve existing fixed_prefix_01 / fixed_prefix_02!)
        quick.apply_batch_rename(remove_text=" [Original Music Video]")
        assert [it["title"] for it in quick._items] == ["龙飘飘 - 阿飘", "龙飘飘 - 阿布"]
        assert quick._items[0]["fixed_prefix_01"] == "龙飘飘"
        assert quick._items[0]["fixed_prefix_02"] == " - "
        assert "Classic Studio推出龙飘飘的好歌：阿飘。# -  [Original Music Video]" in quick._resolved_items[0]["description"]

        # Test Batch Rename when focused item is unselected (must auto-focus first updated item for preview)
        quick._items[0]["selected"] = False
        quick._focused_item_key = quick._items[0]["item_key"]
        quick.apply_batch_rename(fixed_prefix_01="新歌手", fixed_prefix_02="金曲")
        assert quick._focused_item_key == quick._items[1]["item_key"]
        assert "新歌手" in quick.template_preview.toPlainText()
        assert "#金曲" in quick.template_preview.toPlainText()
        quick._items[0]["selected"] = True

        # Test reset back to original filename stems (clears fixed_prefix_01 / fixed_prefix_02 / fixed_suffix)
        quick.reset_batch_titles()
        assert [it["title"] for it in quick._items] == ["01_阿飘", "02_阿布"]
        assert all(
            it.get("fixed_prefix_01", "") == ""
            and it.get("fixed_prefix_02", "") == ""
            and it.get("fixed_suffix", "") == ""
            for it in quick._items
        )
    finally:
        _shutdown_stack(win, workers, core)


def test_g_quick_upload_cooldown_and_soft_limit_guardrails(qtbot, tmp_path: Path, monkeypatch) -> None:
    """Test G: Soft batch/daily limit (>10) warning prompt + randomized inter-video cooldown."""
    import time

    from ui.pages.quick_upload_helpers import SAFE_BATCH_SOFT_LIMIT, validate_quick_batch
    from ytbs_workers.youtube_studio.services.upload_service import StudioUploadOutcome, YouTubeStudioUploadService

    data_dir = tmp_path / "appdata_g"
    media_dir = tmp_path / "folder_g"
    media_dir.mkdir(parents=True)
    for idx in range(1, SAFE_BATCH_SOFT_LIMIT + 2):  # 11 videos > SAFE_BATCH_SOFT_LIMIT (10)
        (media_dir / f"Track_{idx:02d}.mp4").write_bytes(f"VIDEO_{idx}".encode("utf-8"))
        (media_dir / f"Track_{idx:02d}.txt").write_text(f"Desc {idx}", encoding="utf-8")

    core, _events, workers, win = _boot_styled_stack(data_dir, qtbot)
    try:
        ch = _seed_channel(core, data_dir)
        win.switch_page("quick_upload")
        quick = win.pages["quick_upload"]
        quick.show()
        quick._studio_url_override = "http://127.0.0.1:1"
        quick.refresh()
        quick.scan_folder(str(media_dir), stability_ms=10)

        assert quick.cooldown_min_spin.value() == 5
        assert quick.cooldown_max_spin.value() == 10

        cfg = quick.current_config()
        assert cfg.cooldown_min_sec == 5
        assert cfg.cooldown_max_sec == 10
        ok, blocking, warnings = validate_quick_batch(quick._resolved_items, cfg, ch, None)
        assert ok is True
        assert blocking == []
        assert any(f"{SAFE_BATCH_SOFT_LIMIT}" in w and "Schedule" in w for w in warnings)
        assert "warnings" in quick.review_validation_label.text().lower()

        # Declining the soft-limit safety prompt aborts batch launch before Core submission
        prompts: list[tuple[str, str]] = []

        def _decline_prompt(_parent, title: str, text: str, *_args, **_kwargs):
            prompts.append((title, text))
            return QMessageBox.StandardButton.No

        monkeypatch.setattr(QMessageBox, "question", staticmethod(_decline_prompt))
        quick.start_batch_btn.click()
        assert len(prompts) == 1
        assert prompts[0][0] == "Batch Upload Safety Recommendation"
        assert "11" in prompts[0][1]
        assert quick._active_batch_run_id is None
        assert quick._active_task_ids == []

        # Verify worker_manager executes randomized inter-video cooldown cleanly (between item 0 & 1 only)
        from ytbs_workers.browser.browser_manager import BrowserManager

        async def _noop_close_all(self):
            return None

        async def _fake_execute_task(self, task_id: str, **_kwargs):
            return StudioUploadOutcome(
                task_id=task_id,
                session_id="sess_mock",
                success=True,
                final_stage="completed",
                summary=f"Mock uploaded {task_id}",
                youtube_video_id=f"YT_{task_id[:6]}",
                youtube_video_url=f"https://youtu.be/{task_id[:6]}",
            )

        monkeypatch.setattr(BrowserManager, "close_all", _noop_close_all)
        monkeypatch.setattr(YouTubeStudioUploadService, "execute_task", _fake_execute_task)

        progress_events: list[dict[str, Any]] = []
        done_summary: list[dict[str, Any]] = []
        t0 = time.monotonic()
        workers.run_quick_upload_batch_async(
            ["task_1", "task_2"],
            min_delay_sec=0.15,
            max_delay_sec=0.25,
            on_task_progress=progress_events.append,
            on_success=done_summary.append,
        )
        qtbot.waitUntil(lambda: len(done_summary) == 1, timeout=5000)
        elapsed = time.monotonic() - t0

        cooldown_events = [ev for ev in progress_events if ev.get("stage") == "cooldown"]
        assert len(cooldown_events) == 1
        assert cooldown_events[0]["task_id"] == "task_2"
        assert "safety cooldown" in cooldown_events[0]["message"].lower()
        assert 0.12 <= elapsed < 2.0
        assert done_summary[0]["cancelled"] is False
        assert len(done_summary[0]["outcomes"]) == 2
    finally:
        _shutdown_stack(win, workers, core)


def test_h_quick_upload_fixes_verification(qtbot, tmp_path: Path, monkeypatch) -> None:
    """Test H: Batch schedule auto-fit for 20 videos, Tag template save/overwrite, Inspector cursor, and Stop Upload."""
    from PySide6.QtTest import QTest
    from ytbs_workers.youtube_studio.services.upload_service import StudioUploadOutcome, YouTubeStudioUploadService

    data_dir = tmp_path / "appdata_h"
    media_dir = tmp_path / "folder_h"
    media_dir.mkdir(parents=True)
    for idx in range(1, 21):  # 20 videos matching user scenario
        (media_dir / f"{idx:02d}_Song.mp4").write_bytes(f"VID_{idx}".encode("utf-8"))
        (media_dir / f"{idx:02d}_Song.txt").write_text(f"Lyrics {idx}", encoding="utf-8")

    core, _events, workers, win = _boot_styled_stack(data_dir, qtbot)
    try:
        ch = _seed_channel(core, data_dir)
        win.switch_page("quick_upload")
        quick = win.pages["quick_upload"]
        quick.show()
        quick._studio_url_override = "http://127.0.0.1:1"
        quick.refresh()
        quick.scan_folder(str(media_dir), stability_ms=10)

        # 1. Batch Schedule auto-fit for 20 videos
        quick.vis_schedule.setChecked(True)
        assert quick._schedule_preview is not None
        assert quick._schedule_preview["valid_count"] == 20
        assert quick._schedule_preview["unscheduled_count"] == 0

        # Reduce max_per_day=3 & interval=3h (capacity=3/day, 5 current days -> 15 < 20) then click Auto-Fit Dates
        quick.sched_start_date.setDate(QDate(2028, 11, 24))
        quick.sched_end_date.setDate(QDate(2028, 11, 27))  # 4 days * 3 = 12 < 20
        quick.sched_first_time.setTime(QTime(10, 0))
        quick.sched_interval_hours.setValue(3)
        quick.sched_max_per_day.setValue(3)
        quick.sched_window_start.setTime(QTime(8, 0))
        quick.sched_window_end.setTime(QTime(18, 0))
        assert quick._schedule_preview["unscheduled_count"] == 8
        assert "12 slots < 20" in quick._sched_capacity_label.text()

        quick.sched_auto_fit_btn.click()
        assert quick.sched_end_date.date() == QDate(2028, 11, 30)  # 7 days * 3 = 21 >= 20
        assert quick._schedule_preview["valid_count"] == 20
        assert quick._schedule_preview["unscheduled_count"] == 0
        assert quick._schedule_preview["days_used"] == 7

        # 2. Save Tag Template auto-commits typed tags and supports overwrite cleanly
        quick.tag_input_edit.setText("classic, mandopop, 80s")
        monkeypatch.setattr(
            QInputDialog,
            "getText",
            staticmethod(lambda *_a, **_kw: ("Oldies Mix", True)),
        )
        quick.save_tag_tpl_btn.click()
        assert quick._tags == ["classic", "mandopop", "80s"]
        assert "Oldies Mix" in quick._tag_tpl_status_label.text()
        tt_list = core.call("LIST_TAG_TEMPLATES", {"channel_id": ch["id"]})["tag_templates"]
        assert len(tt_list) == 1
        assert tt_list[0]["name"] == "Oldies Mix"

        # Overwrite same name with updated tags
        quick.tag_input_edit.setText("retro")
        quick.add_tag_btn.click()
        monkeypatch.setattr(
            QMessageBox,
            "question",
            staticmethod(lambda *_a, **_kw: QMessageBox.StandardButton.Yes),
        )
        quick.save_tag_tpl_btn.click()
        tt_after = core.call("LIST_TAG_TEMPLATES", {"channel_id": ch["id"]})["tag_templates"]
        assert len(tt_after) == 1
        assert "retro" in tt_after[0]["tags_json"]

        # 3. Video Inspector title editing keeps cursor mid-string & preserves spaces
        quick.show()
        quick.insp_title_edit.setFocus()
        QApplication.processEvents()
        quick.insp_title_edit.setCursorPosition(3)  # Right after '01_' in '01_Song'
        QTest.keyClicks(quick.insp_title_edit, "Live ")
        assert quick.insp_title_edit.text() == "01_Live Song"
        assert quick.insp_title_edit.cursorPosition() == 8  # Did NOT jump to end (12)

        # 4. Prominent Stop Upload button in sticky footer cancels running batch cleanly
        assert quick.stop_batch_btn.text() == "Stop Upload"
        assert quick.cancel_batch_btn.text() == "Stop Upload"
        assert quick.stop_batch_btn.isEnabled() is False

        # Start batch with 2 selected items and click Stop Upload mid-execution
        for it in quick._items[2:]:
            it["selected"] = False
        quick._recompute_and_refresh_tables()
        quick.vis_private.setChecked(True)
        quick.cooldown_min_spin.setValue(0)
        quick.cooldown_max_spin.setValue(0)

        import asyncio

        started_ev = []

        async def _slow_task(self, task_id: str, *, cancel_event=None, **_kwargs):
            started_ev.append(task_id)
            while cancel_event is not None and not cancel_event.is_set():
                await asyncio.sleep(0.05)
            return StudioUploadOutcome(
                task_id=task_id,
                session_id="sess_stop",
                final_stage="cancelled",
                summary="Cancelled by user",
                error_code="USER_CANCELLED",
                error_message="Cancelled by user",
            )

        monkeypatch.setattr(YouTubeStudioUploadService, "execute_task", _slow_task)
        quick.start_batch_btn.click()
        qtbot.waitUntil(lambda: len(started_ev) == 1 and quick.stop_batch_btn.isEnabled(), timeout=5000)
        quick.stop_batch_btn.click()
        qtbot.waitUntil(lambda: quick._active_batch_run_id is None, timeout=5000)
        assert quick._batch_status_badge.text() == "Stopped"
    finally:
        _shutdown_stack(win, workers, core)


def test_i_quick_upload_start_date_year_and_first_time_interval(qtbot, tmp_path: Path) -> None:
    """Test I: Multi-Day Start Date stays valid (>= today, immune to unfocused wheel/2022 drafts) & First Time 10:00 + 2h -> 12:00."""
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtGui import QWheelEvent

    data_dir = tmp_path / "appdata_i"
    media_dir = tmp_path / "folder_i"
    media_dir.mkdir(parents=True)

    for i in range(1, 5):
        stem = f"Song_{i:02d}"
        (media_dir / f"{stem}.mp4").write_bytes(f"VIDEO_I_{i}".encode())
        _make_valid_png(media_dir / f"{stem}.png")
        (media_dir / f"{stem}.txt").write_text(f"Notes {i}", encoding="utf-8")

    core, _events, workers, win = _boot_styled_stack(data_dir, qtbot)
    try:
        ch = _seed_channel(core, data_dir)
        quick = win.pages["quick_upload"]
        quick.refresh()
        quick.scan_folder(str(media_dir), stability_ms=10)
        quick.vis_schedule.setChecked(True)
        quick.sched_mode_multi_day.setChecked(True)

        today = QDate.currentDate()
        assert quick.sched_start_date.date() >= today
        assert quick.sched_start_date.date().year() == today.addDays(1).year()
        assert quick.sched_start_date.minimumDate() == today
        assert quick.sched_end_date.minimumDate() == today

        # Unfocused wheel scroll over Start Date must NOT decrement year toward 2022
        before_date = quick.sched_start_date.date()
        quick.sched_start_date.clearFocus()
        wheel_ev = QWheelEvent(
            QPointF(10, 10),
            QPointF(10, 10),
            QPoint(0, -120),
            QPoint(0, -120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(quick.sched_start_date, wheel_ev)
        assert quick.sched_start_date.date() == before_date

        # Loading a stale draft with 2022 start_date/end_date clamps cleanly to >= today
        saved = core.call(
            "SAVE_QUICK_UPLOAD_DRAFT",
            {
                "name": "Stale 2022 Draft",
                "channel_id": ch["id"],
                "folder_path": str(media_dir),
                "items_json": [],
                "config_json": {
                    "channel_id": ch["id"],
                    "folder_path": str(media_dir),
                    "visibility": "scheduled",
                    "schedule_mode": "multi_day",
                    "start_date": "2022-01-01",
                    "end_date": "2022-01-03",
                    "first_time": "10:00",
                    "interval_minutes": 120,
                    "max_per_day": 4,
                    "window_start": "08:00",
                    "window_end": "22:00",
                },
            },
        )
        quick.load_draft_by_id(saved["id"])
        assert quick.sched_start_date.date() >= today
        assert quick.sched_end_date.date() >= quick.sched_start_date.date()

        # Even if Window Start was raised to 11:00 first, setting First Time=10:00 & Interval=2h
        # yields Video 1 @ 10:00, Video 2 @ 12:00, Video 3 @ 14:00
        quick.sched_start_date.setDate(today.addDays(1))
        quick.sched_end_date.setDate(today.addDays(3))
        quick.sched_window_start.setTime(QTime(11, 0))
        quick.sched_first_time.setTime(QTime(10, 0))
        quick.sched_interval_hours.setValue(2)
        quick.sched_interval_mins.setValue(0)
        quick.sched_max_per_day.setValue(4)
        quick.sched_window_end.setTime(QTime(22, 0))
        qtbot.wait(30)

        assert quick.sched_window_start.time() == QTime(10, 0)
        day1 = today.addDays(1).toString("yyyy-MM-dd")
        rows = quick._schedule_preview["rows"]
        assert len(rows) == 4
        assert rows[0]["local_datetime"] == f"{day1}T10:00"
        assert rows[1]["local_datetime"] == f"{day1}T12:00"
        assert rows[2]["local_datetime"] == f"{day1}T14:00"
        assert rows[3]["local_datetime"] == f"{day1}T16:00"
    finally:
        _shutdown_stack(win, workers, core)


def test_i_playlist_persistence_across_restart_and_video_elements_ui_defaults(
    tmp_path: Path, qtbot
) -> None:
    """
    Verifies:
      - Section 06 header is 'Video Elements' (renamed from 'Tags, SRT Subtitles && Video Elements')
      - Default Inter-Video Cooldown is 5s - 10s
      - Synced playlists (including >10 playlists), active channel selection, and chosen playlist
        persist across full app + Rust Core restarts without clicking Refresh Playlists again.
    """
    from PySide6.QtWidgets import QLabel

    data_dir = tmp_path / "appdata_persist_pl"
    core1, _ev1, workers1, win1 = _boot_styled_stack(data_dir, qtbot)
    try:
        # Create two channels so channel 0 has 0 playlists and channel 1 has 15 playlists
        _ch1 = _seed_channel(core1, data_dir, name="Personal Empty Channel", uc_id="UC_PERS_001")
        ch2 = _seed_channel(core1, data_dir, name="Classic Melody Studio", uc_id="UC_DEMO_002")

        seeded_playlists = [
            {
                "youtube_playlist_id": f"PL_MJ_{idx:02d}",
                "title": f"Classic Hits Vol. {idx:02d}輯",
                "visibility": "public" if idx % 2 == 1 else "unlisted",
            }
            for idx in range(1, 16)
        ]
        core1.call(
            "UPSERT_CHANNEL_PLAYLISTS",
            {
                "channel_id": ch2["id"],
                "playlists": seeded_playlists,
                "replace_synced": True,
            },
        )

        win1.switch_page("quick_upload")
        quick1 = win1.pages["quick_upload"]
        quick1.refresh()

        # Verify Batch Settings tiles & 5s-10s cooldown defaults
        label_texts = [lbl.text() for lbl in quick1.findChildren(QLabel)]
        assert "Batch Settings" in label_texts
        assert "Tags" in label_texts
        assert "Subtitles" in label_texts
        assert "Tags, SRT Subtitles && Video Elements" not in label_texts
        assert quick1.cooldown_min_spin.value() == 5
        assert quick1.cooldown_max_spin.value() == 10

        # User switches to Channel 2 and picks playlist #14 (beyond top-10 recent!)
        idx_ch2 = quick1.channel_combo.findData(ch2["id"])
        assert idx_ch2 == 1
        quick1.channel_combo.setCurrentIndex(idx_ch2)
        qtbot.wait(30)

        assert quick1.playlist_combo.count() == 16  # "(None)" + 15 playlists
        idx_pl14 = quick1.playlist_combo.findData("Classic Hits Vol. 14輯")
        assert idx_pl14 > 0
        quick1.playlist_combo.setCurrentIndex(idx_pl14)
        qtbot.wait(30)
        assert quick1._playlist_preview_chip.text() == "Classic Hits Vol. 14輯"
    finally:
        _shutdown_stack(win1, workers1, core1)

    # Full cold restart on the same data_dir WITHOUT touching Refresh Playlists
    core2, _ev2, workers2, win2 = _boot_styled_stack(data_dir, qtbot)
    try:
        win2.switch_page("quick_upload")
        quick2 = win2.pages["quick_upload"]
        assert quick2.channel_combo.currentData() == ch2["id"]
        assert quick2.playlist_combo.count() == 16
        assert quick2.playlist_combo.currentData() == "Classic Hits Vol. 14輯"
        assert quick2._playlist_preview_chip.text() == "Classic Hits Vol. 14輯"
        assert "15" in quick2._playlist_status_label.text()
    finally:
        _shutdown_stack(win2, workers2, core2)


def test_j_lit_playlist_picker_enter_search_and_mid_upload_stop_button(
    tmp_path: Path, qtbot
) -> None:
    """
    Regression E2E covering:
      1. 2026 YouTube Studio `ytcp-playlist-dialog` with `tp-yt-iron-list` (35 playlists),
         `input#search-input` that filters ONLY on `Enter`, and `label.ytcp-checkbox-label` +
         `ytcp-checkbox-lit[test-id='PL...']` that toggles ONLY on trusted Playwright clicks.
      2. Clicking `Stop Upload` (`stop_batch_btn`) while Video 1 is actively mid-upload in
         Playwright immediately aborts the task (<3s despite a 25s Studio hang), closes the
         browser, and marks all remaining batch tasks as `cancelled`.
    """
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import json
    import threading
    import time
    import urllib.parse

    data_dir = tmp_path / "appdata_pl_stop"
    media_dir = tmp_path / "folder_j"
    media_dir.mkdir(parents=True)
    for idx in range(1, 4):
        (media_dir / f"Song_{idx:02d}.mp4").write_bytes(f"VIDEO_J_{idx}".encode("utf-8"))
        (media_dir / f"Song_{idx:02d}.txt").write_text(f"Lyrics {idx}", encoding="utf-8")

    all_playlists = [
        {"id": f"PL_REAL_{i:02d}", "title": f"黃泳勝 - 經典專輯 Vol.{i:02d}"}
        for i in range(1, 35)
    ]
    all_playlists.append({"id": "PL_TARGET_35", "title": "溫美妮 - 異國風情"})

    srv_state: dict[str, Any] = {
        "hang_upload": False,
        "published": [],
        "upload_started_count": 0,
        "page_gets": 0,
    }

    def _render_2026_upload_studio() -> str:
        return f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><title>YouTube Studio</title></head>
<body>
  <div id="entity-name" data-ytbs-channel-id="UC_MOCK_CH_A_001">Channel Alpha Mock</div>
  <div id="channel-handle">@mockchannela</div>
  <ytcp-header>
    <ytcp-button class="ytcpAppHeaderCreateIcon">
      <ytcp-button-shape>
        <button type="button" aria-label="Create" onclick="document.getElementById('cmenu').style.display='block'">Create</button>
      </ytcp-button-shape>
    </ytcp-button>
  </ytcp-header>
  <div id="cmenu" style="display:none;">
    <tp-yt-paper-item id="text-item-0" test-id="upload" onclick="openUpload()">Upload videos</tp-yt-paper-item>
  </div>

  <!-- Exact 2026 YouTube Studio trap: outer <ytcp-uploads-dialog> is a 0x0 inline custom-element host! -->
  <ytcp-uploads-dialog id="up-dlg" style="display:inline; width:0; height:0;">
    <tp-yt-paper-dialog id="dialog" style="display:none; position:fixed; top:40px; left:80px; width:640px; background:#181818;">
      <input type="file" name="Filedata" onchange="onFile(this)" />
      <span class="progress-label" id="prog"></span>
      <a id="vid-url" href="" style="display:none;"></a>

      <div id="step-1" style="display:none;">
        <div id="title-textarea"><div id="textbox" contenteditable="true"></div></div>
        <div id="description-textarea"><div id="textbox" contenteditable="true"></div></div>
        <tp-yt-paper-radio-button name="VIDEO_MADE_FOR_KIDS_NOT_MFK" aria-checked="false"
          onclick="this.setAttribute('aria-checked','true')">No</tp-yt-paper-radio-button>
        <ytcp-video-metadata-playlists>
          <ytcp-text-dropdown-trigger class="dropdown" onclick="openPlPicker()">
            <ytcp-dropdown-trigger role="button" aria-label="Select playlists" id="pl-trig-txt">Select</ytcp-dropdown-trigger>
          </ytcp-text-dropdown-trigger>
        </ytcp-video-metadata-playlists>
      </div>
      <div id="step-2" style="display:none;"><p>Elements</p></div>
      <div id="step-3" style="display:none;"><p class="results-description">Checks complete</p></div>
      <div id="step-4" style="display:none;">
        <tp-yt-paper-radio-button name="PRIVATE" aria-checked="false" onclick="this.setAttribute('aria-checked','true')">Private</tp-yt-paper-radio-button>
      </div>
      <ytcp-button id="next-button" style="display:none;"><ytcp-button-shape><button type="button" onclick="goNext()">Next</button></ytcp-button-shape></ytcp-button>
      <ytcp-button id="done-button" style="display:none;"><ytcp-button-shape><button type="button" onclick="finishUpload()">Save</button></ytcp-button-shape></ytcp-button>
    </tp-yt-paper-dialog>
  </ytcp-uploads-dialog>

  <ytcp-playlist-dialog id="pl-host" style="display:inline; width:0; height:0;">
    <tp-yt-paper-dialog id="pl-inner-dlg" style="display:none; position:fixed; top:60px; left:120px; width:420px; background:#222;">
      <ytcp-search-bar>
        <input id="search-input" type="text" placeholder="Search for a playlist" onkeydown="onSearchKey(event, this.value)" />
      </ytcp-search-bar>
      <tp-yt-iron-list style="display:block; height:220px; overflow-y:auto;" id="iron-list"></tp-yt-iron-list>
      <ytcp-button class="done-button"><ytcp-button-shape><button type="button" aria-label="Done" onclick="closePlPicker()">Done</button></ytcp-button-shape></ytcp-button>
    </tp-yt-paper-dialog>
  </ytcp-playlist-dialog>

  <ytcp-video-share-dialog id="share-dlg" style="display:none;">
    <p>Video saved</p>
    <a id="share-url" href=""></a>
  </ytcp-video-share-dialog>

  <script>
    const ALL_PL = {json.dumps(all_playlists)};
    const HANG_UPLOAD = {json.dumps(srv_state["hang_upload"])};
    let step = 0;
    let curVid = "";
    let chosenPl = [];
    let activeFilter = "";

    function openUpload() {{
      document.getElementById("cmenu").style.display = "none";
      document.querySelector("#up-dlg #dialog").style.display = "block";
      document.getElementById("share-dlg").style.display = "none";
      chosenPl = [];
      activeFilter = "";
      step = 0;
    }}

    async function onFile(inp) {{
      const r = await fetch("/api/start_up", {{method: "POST"}});
      const d = await r.json();
      curVid = d.vid;
      if (d.hang) {{
        document.getElementById("prog").textContent = "Uploading 15% ...";
        return; // Simulates a long 30s+ upload in progress so user clicks Stop Upload!
      }}
      document.getElementById("prog").textContent = "Upload complete · Checks complete";
      const lk = document.getElementById("vid-url");
      lk.href = "https://youtu.be/" + curVid;
      lk.textContent = lk.href;
      lk.style.display = "inline";
      step = 1;
      document.getElementById("step-1").style.display = "block";
      document.getElementById("next-button").style.display = "inline-block";
    }}

    function openPlPicker() {{
      activeFilter = "";
      document.getElementById("search-input").value = "";
      document.getElementById("pl-inner-dlg").style.display = "block";
      renderIronList();
    }}

    function onSearchKey(ev, val) {{
      // Exact 2026 YouTube Studio behavior: filters ONLY when Enter is pressed!
      if (ev.key === "Enter") {{
        activeFilter = (val || "").trim().toLowerCase();
        renderIronList();
      }}
    }}

    function renderIronList() {{
      const host = document.getElementById("iron-list");
      host.innerHTML = "";
      // Virtualized: without Enter search filter, only first 8 items are mounted in DOM!
      const items = activeFilter
        ? ALL_PL.filter(p => p.title.toLowerCase().includes(activeFilter))
        : ALL_PL.slice(0, 8);
      items.forEach((p, idx) => {{
        const ve = document.createElement("ytcp-ve");
        ve.className = "row-content";
        const isChecked = chosenPl.includes(p.title);
        ve.innerHTML = `
          <label class="ytcp-checkbox-label compact" id="checkbox-item-${{idx}}">
            <ytcp-checkbox-lit id="checkbox-${{idx}}" test-id="${{p.id}}">
              <div id="root-container">
                <div id="checkbox" role="checkbox" aria-checked="${{isChecked ? 'true' : 'false'}}"></div>
                <input slot="hidden-input" type="checkbox" />
              </div>
            </ytcp-checkbox-lit>
            <span class="checkbox-label" id="checkbox-label-${{idx}}">${{p.title}}</span>
          </label>
        `;
        const lbl = ve.querySelector("label.ytcp-checkbox-label");
        lbl.addEventListener("click", (ev) => {{
          ev.preventDefault();
          // Require genuine trusted Playwright click on label (synthetic JS div#checkbox.click fails!)
          if (!ev.isTrusted) return;
          const cb = lbl.querySelector("#checkbox");
          const next = cb.getAttribute("aria-checked") !== "true";
          cb.setAttribute("aria-checked", next ? "true" : "false");
          if (next && !chosenPl.includes(p.title)) chosenPl.push(p.title);
        }});
        host.appendChild(ve);
      }});
    }}

    function closePlPicker() {{
      document.getElementById("pl-inner-dlg").style.display = "none";
      if (chosenPl.length > 0) document.getElementById("pl-trig-txt").textContent = chosenPl.join(", ");
    }}

    function goNext() {{
      document.getElementById("step-" + step).style.display = "none";
      step += 1;
      document.getElementById("step-" + step).style.display = "block";
      if (step === 4) {{
        document.getElementById("next-button").style.display = "none";
        document.getElementById("done-button").style.display = "inline-block";
      }}
    }}

    async function finishUpload() {{
      const title = document.querySelector("#title-textarea #textbox").textContent.trim();
      await fetch("/api/done_up", {{
        method: "POST",
        headers: {{"Content-Type": "application/json"}},
        body: JSON.stringify({{vid: curVid, title, playlists: chosenPl}})
      }});
      document.querySelector("#up-dlg #dialog").style.display = "none";
      const sd = document.getElementById("share-dlg");
      const su = document.getElementById("share-url");
      su.href = "https://youtu.be/" + curVid;
      su.textContent = su.href;
      sd.style.display = "block";
    }}
  </script>
</body>
</html>"""

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if not self.path.endswith("/favicon.ico"):
                srv_state["page_gets"] += 1
            body = _render_2026_upload_studio().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length).decode("utf-8") if length else "{}"
            payload = json.loads(raw or "{}")
            if self.path == "/api/start_up":
                srv_state["upload_started_count"] += 1
                vid = f"VID_J_{srv_state['upload_started_count']:02d}"
                resp = json.dumps({"vid": vid, "hang": bool(srv_state["hang_upload"])}).encode("utf-8")
            elif self.path == "/api/done_up":
                srv_state["published"].append(payload)
                resp = json.dumps({"ok": True}).encode("utf-8")
            else:
                resp = b"{}"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(resp)

        def log_message(self, *_args):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    studio_root = f"http://127.0.0.1:{srv.server_address[1]}"

    core, _events, workers, win = _boot_styled_stack(data_dir, qtbot)
    try:
        ch = _seed_channel(core, data_dir)
        core.call(
            "UPSERT_CHANNEL_PLAYLISTS",
            {
                "channel_id": ch["id"],
                "playlists": [
                    {"youtube_playlist_id": p["id"], "title": p["title"], "visibility": "public"}
                    for p in all_playlists
                ],
                "replace_synced": True,
            },
        )

        win.switch_page("quick_upload")
        quick = win.pages["quick_upload"]
        quick._studio_url_override = studio_root
        quick._headless_override = True
        quick.refresh()

        # Part 1: Upload 1 video with playlist #35 ('溫美妮 - 異國風情') -> must press Enter in search & click label!
        quick.scan_folder(str(media_dir), stability_ms=10)
        quick._items[1]["selected"] = False
        quick._items[2]["selected"] = False
        quick._recompute_and_refresh_tables()

        idx_pl = quick.playlist_combo.findData("溫美妮 - 異國風情")
        assert idx_pl > 0
        quick.playlist_combo.setCurrentIndex(idx_pl)
        quick.vis_private.setChecked(True)
        quick.cooldown_min_spin.setValue(0)
        quick.cooldown_max_spin.setValue(0)

        quick.start_batch_btn.click()
        qtbot.waitUntil(lambda: quick._active_batch_run_id is None, timeout=30000)
        assert len(srv_state["published"]) == 1
        assert srv_state["published"][0]["playlists"] == ["溫美妮 - 異國風情"]
        # Browser loaded Studio Home ONCE and NEVER reloaded at the Publish/Schedule step!
        assert srv_state["page_gets"] == 1

        # Verify Start Date & End Date calendar dropdown single-click commit (even with HiDPI jitter)
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QTableView

        quick.vis_schedule.setChecked(True)
        qtbot.wait(50)
        target_start = QDate.currentDate().addDays(5)
        target_end = QDate.currentDate().addDays(9)
        for editor, want_date in ((quick.sched_start_date, target_start), (quick.sched_end_date, target_end)):
            QTest.mouseClick(
                editor,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
                QPoint(editor.width() - 10, editor.height() // 2),
            )
            qtbot.wait(60)
            cal = editor.calendarWidget()
            cal.setCurrentPage(want_date.year(), want_date.month())
            qtbot.wait(40)
            view = cal.findChild(QTableView, "qt_calendar_calendarview")
            assert view is not None
            model = view.model()
            clicked_cell = False
            for r in range(1, model.rowCount()):
                for c in range(model.columnCount()):
                    idx = model.index(r, c)
                    if str(model.data(idx)) == str(want_date.day()) and bool(
                        model.flags(idx) & Qt.ItemFlag.ItemIsEnabled
                    ):
                        center = view.visualRect(idx).center()
                        # Simulate HiDPI press + 2px jitter before release
                        QTest.mousePress(
                            view.viewport(),
                            Qt.MouseButton.LeftButton,
                            Qt.KeyboardModifier.NoModifier,
                            center,
                        )
                        QTest.mouseMove(view.viewport(), center + QPoint(2, 1))
                        QTest.mouseRelease(
                            view.viewport(),
                            Qt.MouseButton.LeftButton,
                            Qt.KeyboardModifier.NoModifier,
                            center + QPoint(2, 1),
                        )
                        clicked_cell = True
                        break
                if clicked_cell:
                    break
            qtbot.wait(80)
            assert editor.date() == want_date
            assert cal.window().isVisible() is False
        assert quick.sched_start_date.date() == target_start
        assert quick.sched_end_date.date() == target_end
        quick.vis_private.setChecked(True)

        # Part 2: Enable all 3 videos, stall Video 1 mid-upload in Studio, and click Stop Upload!
        srv_state["hang_upload"] = True
        srv_state["upload_started_count"] = 0
        for it in quick._items:
            it["selected"] = True
            it["allow_reupload"] = True
        quick._recompute_and_refresh_tables()

        quick.start_batch_btn.click()
        # Wait until Video 1 is actively inside the live Playwright upload loop
        qtbot.waitUntil(lambda: srv_state["upload_started_count"] >= 1, timeout=20000)
        assert quick.stop_batch_btn.isEnabled() is True

        t0 = time.monotonic()
        quick.stop_batch_btn.click()
        qtbot.waitUntil(lambda: quick._active_batch_run_id is None, timeout=8000)
        elapsed = time.monotonic() - t0
        assert elapsed < 6.0

        # Video 1 was aborted mid-upload and Videos 2 & 3 never started and were marked cancelled!
        assert srv_state["upload_started_count"] == 1
        assert quick.start_batch_btn.isEnabled() is True
        assert "Stopped" in quick.bottom_progress_label.text()
        for tid in quick._active_task_ids:
            st = core.call("GET_UPLOAD_STATUS", {"task_id": tid})["task"]
            assert st["upload_stage"] == "cancelled"
    finally:
        srv.shutdown()
        _shutdown_stack(win, workers, core)


def test_k_remember_last_folder_and_schedule_start_date_guards(qtbot, tmp_path: Path, monkeypatch) -> None:
    """Test K: Choose Folder remembers last selected directory across restarts; Schedule Start Date
    defaults to exact tomorrow and ignores wheel events even when focused (preventing 2026 -> 2027 drift)."""
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication, QFileDialog

    data_dir = tmp_path / "appdata_k"
    folder_one = tmp_path / "Videos_Batch_Alpha"
    folder_one.mkdir(parents=True)
    (folder_one / "clip_01.mp4").write_bytes(b"VID_ALPHA_01")

    captured_initial_dirs: list[str] = []

    def _fake_get_dir_pick_first(_parent, _caption: str, start_dir: str = "", *_args, **_kwargs) -> str:
        captured_initial_dirs.append(start_dir)
        return str(folder_one)

    core1, _e1, w1, win1 = _boot_styled_stack(data_dir, qtbot)
    try:
        q1 = win1.pages["quick_upload"]
        monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(_fake_get_dir_pick_first))
        q1.choose_folder_btn.click()
        qtbot.wait(30)
        assert len(captured_initial_dirs) == 1
        assert Path(q1.folder_path_edit.text()).resolve() == folder_one.resolve()

        # Verify Start Date defaults to exact tomorrow and stays immune to wheel scrolling when focused
        tomorrow = QDate.currentDate().addDays(1)
        q1.vis_schedule.setChecked(True)
        qtbot.wait(30)
        assert q1.sched_start_date.date() == tomorrow
        cal = q1.sched_start_date.calendarWidget()
        assert cal.yearShown() == tomorrow.year()
        assert cal.monthShown() == tomorrow.month()

        q1.sched_start_date.setFocus()
        qtbot.wait(20)
        wheel_ev = QWheelEvent(
            QPointF(10, 10),
            QPointF(10, 10),
            QPoint(0, 0),
            QPoint(0, 120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(q1.sched_start_date, wheel_ev)
        qtbot.wait(30)
        assert q1.sched_start_date.date() == tomorrow
    finally:
        _shutdown_stack(win1, w1, core1)

    # Full restart: clicking Choose Folder must open at folder_one, not Path.home()
    captured_after_restart: list[str] = []

    def _fake_get_dir_cancel(_parent, _caption: str, start_dir: str = "", *_args, **_kwargs) -> str:
        captured_after_restart.append(start_dir)
        return ""

    core2, _e2, w2, win2 = _boot_styled_stack(data_dir, qtbot)
    try:
        q2 = win2.pages["quick_upload"]
        monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(_fake_get_dir_cancel))
        q2.choose_folder_btn.click()
        qtbot.wait(20)
        assert len(captured_after_restart) == 1
        assert Path(captured_after_restart[0]).resolve() == folder_one.resolve()

        # Default Start Date after restart must still be tomorrow
        q2.vis_schedule.setChecked(True)
        qtbot.wait(20)
        assert q2.sched_start_date.date() == QDate.currentDate().addDays(1)
    finally:
        _shutdown_stack(win2, w2, core2)


def test_l_queue_scroll_preserved_and_schedule_date_step_buttons(qtbot, tmp_path: Path) -> None:
    """Test L: Selecting/deselecting videos in Video Queue preserves scroll position; Schedule QDateEdits expose working Up/Down step buttons."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QCheckBox

    data_dir = tmp_path / "appdata_l"
    media_dir = tmp_path / "videos_l"
    media_dir.mkdir(parents=True)
    for idx in range(1, 26):
        (media_dir / f"track_{idx:02d}.mp4").write_bytes(f"VID_{idx:02d}".encode())

    core, _events, workers, win = _boot_styled_stack(data_dir, qtbot)
    try:
        win.switch_page("quick_upload")
        quick = win.pages["quick_upload"]
        quick.scan_folder(str(media_dir), stability_ms=10)
        qtbot.wait(50)

        assert quick.preview_table.rowCount() == 25
        vbar = quick.preview_table.verticalScrollBar()
        assert vbar.maximum() > 0

        # Scroll down near bottom of Video Queue
        target_scroll = vbar.maximum()
        vbar.setValue(target_scroll)
        qtbot.wait(20)
        assert vbar.value() == target_scroll

        # Deselect & re-select row 20 via its TableRowCheckBox -> scroll position MUST stay fixed
        row_20_wrap = quick.preview_table.cellWidget(20, 0)
        assert row_20_wrap is not None
        cb_20 = row_20_wrap.findChild(QCheckBox, "TableRowCheckBox")
        assert cb_20 is not None
        assert cb_20.isChecked() is True

        cb_20.click()
        qtbot.wait(20)
        assert quick._items[20]["selected"] is False
        assert vbar.value() == target_scroll

        cb_20.click()
        qtbot.wait(20)
        assert quick._items[20]["selected"] is True
        assert vbar.value() == target_scroll

        # Deselect All & Select All must also preserve scroll position
        quick.deselect_all_btn.click()
        qtbot.wait(20)
        assert vbar.value() == target_scroll
        quick.select_all_btn.click()
        qtbot.wait(20)
        assert vbar.value() == target_scroll

        # Schedule QDateEdit controls must expose visible, working Up/Down date adjustment buttons
        quick.set_step(1)
        quick.vis_schedule.setChecked(True)
        qtbot.wait(40)

        editors = [
            quick.sched_start_date,
            quick.sched_end_date,
            quick.specific_date_picker,
            quick.manual_sched_date,
        ]
        for ed in editors:
            assert hasattr(ed, "step_up_btn") and hasattr(ed, "step_down_btn")
            assert ed.step_up_btn.geometry().width() > 0
            assert ed.step_down_btn.geometry().width() > 0

        assert quick.sched_start_date.step_up_btn.isVisible() is True
        assert quick.sched_start_date.step_down_btn.isVisible() is True
        assert quick.sched_end_date.step_up_btn.isVisible() is True
        assert quick.sched_end_date.step_down_btn.isVisible() is True
        assert quick.manual_sched_date.step_up_btn.isVisible() is True
        assert quick.manual_sched_date.step_down_btn.isVisible() is True

        d0 = quick.sched_start_date.date()
        quick.sched_start_date.step_up_btn.click()
        qtbot.wait(20)
        assert quick.sched_start_date.date() == d0.addDays(1)
        quick.sched_start_date.step_down_btn.click()
        qtbot.wait(20)
        assert quick.sched_start_date.date() == d0

        e0 = quick.sched_end_date.date()
        quick.sched_end_date.step_up_btn.click()
        qtbot.wait(20)
        assert quick.sched_end_date.date() == e0.addDays(1)
    finally:
        _shutdown_stack(win, workers, core)


def test_m_resubmit_scheduled_after_failure_or_delete_no_unique_error(tmp_path: Path) -> None:
    """Regression: re-submitting a scheduled Quick Upload after execution_failed or DELETE_TASK must never hit UNIQUE constraint 2067."""
    from datetime import datetime, timedelta, timezone

    data_dir = tmp_path / "appdata_m"
    media_dir = tmp_path / "folder_m"
    media_dir.mkdir(parents=True)
    vpath = media_dir / "01_Sample_Track.mp4"
    vpath.write_bytes(b"VID_M_BYTES")

    core = CoreClient(data_dir=data_dir)
    core.start()
    try:
        ch = core.call("CREATE_CHANNEL", {"name": "Schedule Retry Channel"})
        sched_utc = (datetime.now(timezone.utc) + timedelta(days=3)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        sched_local = (datetime.now(timezone.utc) + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M")

        def _submit(batch_id: str) -> dict:
            return core.call(
                "SUBMIT_QUICK_UPLOAD_BATCH",
                {
                    "quick_batch_id": batch_id,
                    "channel_id": ch["id"],
                    "items": [
                        {
                            "item_key": "item-1",
                            "video_path": str(vpath),
                            "title": "Sample Holiday Mix - Track 01",
                            "description": "Test description",
                            "description_source": "manual",
                            "visibility": "scheduled",
                            "scheduled_publish_utc": sched_utc,
                            "scheduled_local_datetime": sched_local,
                            "scheduled_timezone": "Asia/Kuala_Lumpur",
                            "allow_reupload": False,
                        }
                    ],
                },
            )

        # 1. First submit succeeds and creates both upload task & scheduled publication
        r1 = _submit("qb-1")
        assert len(r1["tasks"]) == 1
        assert len(r1["scheduled_publications"]) == 1
        t1_id = r1["tasks"][0]["id"]

        # 2. Simulate upload failure (leaving scheduled_publication as execution_failed) + user removing failed task
        core.call("UPDATE_UPLOAD_STAGE", {"task_id": t1_id, "stage": "preparing"})
        core.call("UPDATE_UPLOAD_STAGE", {"task_id": t1_id, "stage": "failed", "error_code": "PLAYLIST_SELECTION_FAILED", "error_message": "Simulated failure"})
        core.call("DELETE_TASK", {"id": t1_id})

        # 3. Re-submit the exact same video on the same channel with allow_reupload=False -> must succeed cleanly!
        r2 = _submit("qb-2")
        assert len(r2["tasks"]) == 1
        assert len(r2["scheduled_publications"]) == 1
        assert r2["errors"] == []

        # 4. Also test deleting a queued (never failed) task cancels its linked scheduled_publication so re-submit works
        t2_id = r2["tasks"][0]["id"]
        core.call("DELETE_TASK", {"id": t2_id})
        r3 = _submit("qb-3")
        assert len(r3["tasks"]) == 1
        assert len(r3["scheduled_publications"]) == 1
        assert r3["errors"] == []
    finally:
        core.stop()


def test_n_channel_scoped_duplicate_and_dynamic_selection_dedup(qtbot, tmp_path: Path) -> None:
    """Test N: Unuploaded library videos are NOT marked duplicate; duplicate status is per-channel and dynamic for folder copies."""
    data_dir = tmp_path / "appdata_n"
    media_dir = tmp_path / "folder_n"
    media_dir.mkdir(parents=True)

    # Video 1 & Video 2 (distinct) + Video 2 Copy (identical bytes to Video 2)
    (media_dir / "Track_01.mp4").write_bytes(b"TRACK_01_UNIQUE_BYTES_AAA")
    (media_dir / "Track_01.txt").write_text("Track 01 desc", encoding="utf-8")
    (media_dir / "Track_02.mp4").write_bytes(b"TRACK_02_SHARED_BYTES_BBB")
    (media_dir / "Track_02.txt").write_text("Track 02 desc", encoding="utf-8")
    (media_dir / "Track_02_Copy.mp4").write_bytes(b"TRACK_02_SHARED_BYTES_BBB")
    (media_dir / "Track_02_Copy.txt").write_text("Track 02 copy desc", encoding="utf-8")

    core, _events, workers, win = _boot_styled_stack(data_dir, qtbot)
    try:
        ch_a = core.call("CREATE_CHANNEL", {"name": "Channel A", "url": "https://youtube.com/@cha"})
        ch_b = core.call("CREATE_CHANNEL", {"name": "Channel B", "url": "https://youtube.com/@chb"})

        # Pre-import entire folder into Video Library without uploading anything
        core.call("IMPORT_FOLDER", {"folder_path": str(media_dir), "recursive": False, "auto_match_captions": False})

        quick = win.pages["quick_upload"]
        quick.refresh()
        idx_a = quick.channel_combo.findData(ch_a["id"])
        assert idx_a >= 0
        quick.channel_combo.setCurrentIndex(idx_a)
        qtbot.wait(30)

        summary = quick.scan_folder(str(media_dir), stability_ms=10)
        assert summary is not None
        res_by_name = {Path(r["video_path"]).name: r for r in quick._resolved_items}

        # Track_01 & Track_02 were only imported (never uploaded) -> READY and selected!
        assert res_by_name["Track_01.mp4"]["computed_status"] == "READY"
        assert res_by_name["Track_01.mp4"]["selected"] is True
        assert res_by_name["Track_02.mp4"]["computed_status"] == "READY"
        assert res_by_name["Track_02.mp4"]["selected"] is True
        # Track_02_Copy shares SHA-256 with Track_02 -> initially unselected
        assert res_by_name["Track_02_Copy.mp4"]["selected"] is False

        # Dynamic selection dedup: uncheck Track_02 and check Track_02_Copy -> Track_02_Copy becomes READY!
        for it in quick._items:
            if it["filename"] == "Track_02.mp4":
                it["selected"] = False
            elif it["filename"] == "Track_02_Copy.mp4":
                it["selected"] = True
        quick._recompute_and_refresh_tables()
        res_dyn = {Path(r["video_path"]).name: r for r in quick._resolved_items}
        assert res_dyn["Track_02_Copy.mp4"]["computed_status"] == "READY"
        assert res_dyn["Track_02_Copy.mp4"]["is_duplicate"] is False

        # Submit ONLY Track_01 to Channel A
        core.call(
            "SUBMIT_QUICK_UPLOAD_BATCH",
            {
                "quick_batch_id": "test-n-batch-1",
                "channel_id": ch_a["id"],
                "items": [
                    {
                        "item_key": str(media_dir / "Track_01.mp4"),
                        "video_path": str(media_dir / "Track_01.mp4"),
                        "title": "Track 01",
                        "description": "Track 01 desc",
                        "description_source": "custom",
                        "visibility": "private",
                        "allow_reupload": False,
                    }
                ],
            },
        )

        # Re-scan on Channel A: Track_01 is now queued_on_channel (DUPLICATE / unselected), Track_02 is still READY
        quick.scan_folder(str(media_dir), stability_ms=10)
        res_a = {Path(r["video_path"]).name: r for r in quick._resolved_items}
        assert res_a["Track_01.mp4"]["queued_on_channel"] is True
        assert res_a["Track_01.mp4"]["is_duplicate"] is True
        assert res_a["Track_02.mp4"]["is_duplicate"] is False

        # Switch to Channel B without rescanning: Track_01 automatically refreshes to READY!
        idx_b = quick.channel_combo.findData(ch_b["id"])
        assert idx_b >= 0
        quick.channel_combo.setCurrentIndex(idx_b)
        qtbot.wait(50)
        res_b = {Path(r["video_path"]).name: r for r in quick._resolved_items}
        assert res_b["Track_01.mp4"]["queued_on_channel"] is False
        assert res_b["Track_01.mp4"]["is_duplicate"] is False
        assert res_b["Track_01.mp4"]["computed_status"] == "READY"
        assert "Channel A" in res_b["Track_01.mp4"]["uploaded_channel_names"]
    finally:
        workers.shutdown()
        win.close()
        core.stop()


def test_o_quick_upload_local_timezone_default_persistence_and_mismatch_warning(qtbot, tmp_path: Path) -> None:
    """Test O: Quick Upload defaults to Use System Timezone, lists international UTC zones, warns on mismatch, and persists."""
    from ytbs_workers.scheduling import (
        SYSTEM_TIMEZONE_SENTINEL,
        detect_system_iana_timezone,
        timezones_have_same_offset,
    )

    data_dir = tmp_path / "appdata_o"
    core, _events, workers, win = _boot_styled_stack(data_dir, qtbot)
    try:
        ch = core.call("CREATE_CHANNEL", {"name": "Channel Local TZ", "url": "https://youtube.com/@tz"})
        win.switch_page("quick_upload")
        quick = win.pages["quick_upload"]
        quick.refresh()
        idx = quick.channel_combo.findData(ch["id"])
        assert idx >= 0
        quick.channel_combo.setCurrentIndex(idx)
        qtbot.wait(30)

        sys_tz = detect_system_iana_timezone()
        assert quick.sched_timezone_combo.count() >= 51
        assert quick.sched_timezone_combo.selected_timezone_value() == SYSTEM_TIMEZONE_SENTINEL
        assert quick.sched_timezone_combo.currentText().startswith("Use System Timezone (")
        assert quick.current_config().timezone == sys_tz
        assert "(UTC" in quick.sched_timezone_combo.itemText(1)

        quick.set_step(1)
        quick.vis_schedule.setChecked(True)
        quick.sched_first_time.setTime(QTime(10, 0))
        qtbot.wait(20)

        mismatch_tz = "UTC" if not timezones_have_same_offset(sys_tz, "UTC") else "Asia/Kuala_Lumpur"
        quick.sched_timezone_combo.setCurrentText(mismatch_tz)
        qtbot.wait(20)

        assert quick.use_local_tz_btn.isVisible() is True
        assert mismatch_tz in quick._tz_notice_label.text()
        assert "local time in YouTube Studio" in quick._tz_notice_label.text()

        # Clicking "Use System TZ" reverts back to SYSTEM_TIMEZONE_SENTINEL and hides the button
        quick.use_local_tz_btn.click()
        qtbot.wait(20)
        assert quick.sched_timezone_combo.selected_timezone_value() == SYSTEM_TIMEZONE_SENTINEL
        assert quick.current_config().timezone == sys_tz
        assert quick.use_local_tz_btn.isVisible() is False

        # Selecting an explicit timezone persists across channel context reload
        quick.sched_timezone_combo.setCurrentText("Asia/Tokyo")
        qtbot.wait(20)
        quick._load_channel_context(ch["id"], apply_defaults=True)
        qtbot.wait(20)
        assert quick.sched_timezone_combo.selected_timezone_value() == "Asia/Tokyo"
        assert "(UTC+09:00) Asia/Tokyo" in quick.sched_timezone_combo.currentText()
        assert quick.current_config().timezone == "Asia/Tokyo"
    finally:
        workers.shutdown()
        win.close()
        core.stop()


def test_p_youtube_title_100_char_limit_and_upload_freeze_state(
    qtbot, tmp_path: Path, monkeypatch
) -> None:
    """Test P: Enforce 100-char YouTube title limit and freeze Quick Upload UI during batch upload."""
    import asyncio
    from PySide6.QtTest import QTest
    from ui.dialogs import BatchRenameDialog
    from ui.pages.quick_upload_helpers import MAX_YOUTUBE_TITLE_CHARS, validate_quick_batch
    from ytbs_workers.youtube_studio.services.upload_service import StudioUploadOutcome, YouTubeStudioUploadService

    data_dir = tmp_path / "appdata_p"
    media_dir = tmp_path / "folder_p"
    media_dir.mkdir(parents=True)
    long_stem = "A" * 105
    (media_dir / f"{long_stem}.mp4").write_bytes(b"VID_LONG")
    (media_dir / "Short_Song.mp4").write_bytes(b"VID_SHORT")

    core, _events, workers, win = _boot_styled_stack(data_dir, qtbot)
    try:
        ch = _seed_channel(core, data_dir)
        win.switch_page("quick_upload")
        quick = win.pages["quick_upload"]
        quick.show()
        quick._studio_url_override = "http://127.0.0.1:1"
        quick.refresh()
        quick.scan_folder(str(media_dir), stability_ms=10)

        # 1. Scanned 105-char title is flagged INVALID & blocks upload
        assert MAX_YOUTUBE_TITLE_CHARS == 100
        res_by_name = {Path(r["video_path"]).name: r for r in quick._resolved_items}
        long_res = res_by_name[f"{long_stem}.mp4"]
        assert long_res["computed_status"] == "INVALID"
        assert any("100" in err for err in long_res["errors"])
        ok, blocking, _ = validate_quick_batch(quick._resolved_items, quick.current_config(), ch, None)
        assert ok is False
        assert any("100" in b for b in blocking)

        # Deselect long item; focus Short_Song and verify Inspector enforces 100-char cap
        for idx, it in enumerate(quick._items):
            if it["filename"] == f"{long_stem}.mp4":
                it["selected"] = False
            else:
                it["selected"] = True
                short_row = idx
        quick._recompute_and_refresh_tables()
        quick.preview_table.selectRow(short_row)
        qtbot.wait(20)

        assert quick.insp_title_edit.maxLength() == 100
        quick.insp_title_edit.clear()
        quick.insp_title_edit.setFocus()
        QTest.keyClicks(quick.insp_title_edit, "X" * 108)
        assert len(quick.insp_title_edit.text()) == 100
        assert "100 / 100" in quick._insp_title_counter_label.text()

        # BatchRenameDialog blocks applying a rename that exceeds 100 chars
        dlg = BatchRenameDialog(quick._items, parent=quick)
        dlg.prefix_01_edit.setText("P" * 20)
        qtbot.wait(10)
        assert dlg.apply_btn.isEnabled() is False
        assert "100" in dlg._error_lbl.text()
        dlg.close()

        # 2. Freeze Quick Upload UI during batch upload, keeping only bottom progress + Stop Upload operable
        quick.vis_private.setChecked(True)
        quick.cooldown_min_spin.setValue(0)
        quick.cooldown_max_spin.setValue(0)

        # Pre-check unfrozen state
        assert quick._splitter.isEnabled() is True
        assert quick.reuse_details_btn.isEnabled() is True
        assert quick.header_save_draft_btn.isEnabled() is True
        assert quick.stop_batch_btn.isEnabled() is False

        started_ev = []

        async def _slow_task(self, task_id: str, *, cancel_event=None, **_kwargs):
            started_ev.append(task_id)
            while cancel_event is not None and not cancel_event.is_set():
                await asyncio.sleep(0.05)
            return StudioUploadOutcome(
                task_id=task_id,
                session_id="sess_freeze",
                final_stage="cancelled",
                summary="Cancelled by user",
                error_code="USER_CANCELLED",
                error_message="Cancelled by user",
            )

        monkeypatch.setattr(YouTubeStudioUploadService, "execute_task", _slow_task)
        quick.start_batch_btn.click()
        qtbot.waitUntil(lambda: len(started_ev) == 1 and quick.stop_batch_btn.isEnabled(), timeout=5000)

        # Frozen state assertions during active upload
        assert quick._splitter.isEnabled() is False
        assert quick.reuse_details_btn.isEnabled() is False
        assert quick.header_save_draft_btn.isEnabled() is False
        assert quick.send_to_queue_btn.isEnabled() is False
        assert quick.start_batch_btn.isEnabled() is False
        assert quick.bottom_progress_container.isVisible() is True
        assert quick.bottom_progress_container.isEnabled() is True
        assert quick.bottom_progress_bar.isEnabled() is True
        assert quick.stop_batch_btn.isVisible() is True
        assert quick.stop_batch_btn.isEnabled() is True

        # Click Stop Upload -> batch stops and UI unfreezes
        quick.stop_batch_btn.click()
        qtbot.waitUntil(lambda: quick._active_batch_run_id is None, timeout=5000)
        assert quick._splitter.isEnabled() is True
        assert quick.reuse_details_btn.isEnabled() is True
        assert quick.header_save_draft_btn.isEnabled() is True
        assert quick.stop_batch_btn.isEnabled() is False
    finally:
        _shutdown_stack(win, workers, core)


def test_q_quick_upload_chinese_script_conversion_and_restore(qtbot, tmp_path: Path) -> None:
    """Test Q: 08 Advanced Settings Simplified/Traditional Chinese conversion + one-click restore."""
    data_dir = tmp_path / "appdata_q"
    media_dir = tmp_path / "folder_q"
    media_dir.mkdir(parents=True)
    (media_dir / "01_经典专辑.mp4").write_bytes(b"VID_Q1")
    (media_dir / "01_经典专辑.txt").write_text("这是简体中文歌词与制作说明。", encoding="utf-8")
    (media_dir / "02_異國風情.mp4").write_bytes(b"VID_Q2")
    (media_dir / "02_異國風情.txt").write_text("這是繁體中文歌詞與發行說明。", encoding="utf-8")

    core, _events, workers, win = _boot_styled_stack(data_dir, qtbot)
    try:
        _seed_channel(core, data_dir)
        win.switch_page("quick_upload")
        quick = win.pages["quick_upload"]
        quick.show()
        quick.refresh()
        quick.scan_folder(str(media_dir), stability_ms=10)
        quick.desc_mode_txt.setChecked(True)
        qtbot.wait(20)

        assert quick.zh_to_trad_btn.isEnabled() is True
        assert quick.zh_to_simp_btn.isEnabled() is True
        assert quick.zh_restore_btn.isEnabled() is False
        assert quick._zh_conv_status_chip.text() == "Original"

        # Convert all Video Titles and Descriptions to Traditional Chinese
        quick.zh_to_trad_btn.click()
        qtbot.wait(20)
        assert quick.zh_restore_btn.isEnabled() is True
        assert quick._zh_conv_status_chip.text() == "Traditional"
        assert quick._resolved_items[0]["title"] == "01_經典專輯"
        assert quick._resolved_items[0]["description"] == "這是簡體中文歌詞與制作說明。"
        assert quick.insp_title_edit.text() == "01_經典專輯"
        assert quick.insp_desc_edit.toPlainText() == "這是簡體中文歌詞與制作說明。"

        # Convert back to Simplified Chinese
        quick.zh_to_simp_btn.click()
        qtbot.wait(20)
        assert quick.zh_restore_btn.isEnabled() is True
        assert quick._zh_conv_status_chip.text() == "Simplified"
        assert quick._resolved_items[0]["title"] == "01_经典专辑"
        assert quick._resolved_items[0]["description"] == "这是简体中文歌词与制作说明。"
        assert quick._resolved_items[1]["title"] == "02_异国风情"
        assert quick._resolved_items[1]["description"] == "这是繁体中文歌词与发行说明。"

        # One-click Restore Original brings back mixed original scripts and clears overrides
        quick.zh_restore_btn.click()
        qtbot.wait(20)
        assert quick.zh_restore_btn.isEnabled() is False
        assert quick._zh_conv_status_chip.text() == "Original"
        assert quick._resolved_items[0]["title"] == "01_经典专辑"
        assert quick._resolved_items[0]["description"] == "这是简体中文歌词与制作说明。"
        assert quick._resolved_items[1]["title"] == "02_異國風情"
        assert quick._resolved_items[1]["description"] == "這是繁體中文歌詞與發行說明。"
        assert quick._items[0].get("description_override") is None
        assert quick._items[1].get("description_override") is None
    finally:
        _shutdown_stack(win, workers, core)




