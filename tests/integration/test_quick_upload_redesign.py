"""Acceptance & visual verification tests for the redesigned 3-step Quick Upload & Spotlight Tutorial."""

from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QFont, QFontDatabase
from PySide6.QtWidgets import QApplication, QPushButton

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
DESKTOP_DIR = REPO_ROOT / "apps" / "desktop"
if str(DESKTOP_DIR) not in sys.path:
    sys.path.insert(0, str(DESKTOP_DIR))

from app import load_stylesheet
from services import CoreClient, EventListener, WorkerManager
from tests.fixtures.mock_youtube_studio.multi_channel_server import MultiChannelMockStudioServer
from ui.i18n import apply_language
from ui.main_window import MainWindow
from ui.styles.theme_manager import apply_theme
from ytbs_workers.notifications import InMemoryNotificationSink
from ytbs_workers.security import CredentialStore, InMemoryCredentialBackend

SCREENSHOT_DIR = REPO_ROOT / "docs" / "evidence" / "screenshots"


def _make_valid_png(
    path: Path, width: int = 640, height: int = 360, rgb: tuple[int, int, int] = (46, 84, 150)
) -> Path:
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


def _boot_stack(
    data_dir: Path,
    qtbot: Any,
    *,
    width: int = 1440,
    height: int = 920,
    enable_first_run_tutorial: bool | None = None,
) -> tuple[CoreClient, EventListener, WorkerManager, MainWindow]:
    app = QApplication.instance()
    if app is not None:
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
    workers = WorkerManager(
        core,
        reports_dir,
        credential_store=CredentialStore(InMemoryCredentialBackend()),
        notification_adapter=InMemoryNotificationSink(),
    )
    win = MainWindow(
        core,
        events,
        workers,
        enable_first_run_tutorial=enable_first_run_tutorial,
    )
    win.resize(width, height)
    qtbot.addWidget(win)
    win.show()
    qtbot.wait(80)
    return core, events, workers, win


def _seed_channel(core: CoreClient, data_dir: Path, name: str = "My Awesome Channel") -> dict[str, Any]:
    prof_dir = data_dir / "profiles" / "uc_mock_ch_a_001"
    prof_dir.mkdir(parents=True, exist_ok=True)
    ch = core.call(
        "CREATE_CHANNEL",
        {
            "name": name,
            "url": "https://www.youtube.com/channel/UC_MOCK_CH_A_001",
            "is_enabled": True,
            "profile_dir": str(prof_dir),
            "notes": "Redesign test channel",
        },
    )
    core.call(
        "UPSERT_CHANNEL_UPLOAD_SETTINGS",
        {
            "channel_id": ch["id"],
            "confirmation_mode": "automated_after_explicit_opt_in",
            "thumbnail_policy": "optional",
            "expected_youtube_channel_id": "UC_MOCK_CH_A_001",
            "expected_youtube_channel_handle": "@mockchannela",
            "default_audience": "not_made_for_kids",
            "confirm_unattended_opt_in": True,
        },
    )
    return ch


def _shutdown(win: MainWindow, workers: WorkerManager, core: CoreClient) -> None:
    apply_language("en")
    apply_theme("dark")
    win.close()
    workers.shutdown()
    core.stop()


def test_redesign_3_step_flow_list_grid_batch_tiles_and_inspector(qtbot, tmp_path: Path, monkeypatch) -> None:
    """Verify Prepare (List/Grid, Search/Filter, 6 Batch Tiles, 4-Tab Inspector), Schedule (Immediate vs Scheduled), and Publish."""
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    data_dir = tmp_path / "appdata_redesign"
    media_dir = tmp_path / "media_redesign"
    media_dir.mkdir(parents=True)

    stems = [
        ("MV_001_Alpine_Lake", (42, 92, 165)),
        ("MV_002_Sunset_Dream", (190, 96, 62)),
        ("MV_003_City_Lights", (62, 72, 128)),
        ("MV_004_Ocean_Vibes", (34, 134, 148)),
    ]
    for idx, (stem, rgb) in enumerate(stems, start=1):
        (media_dir / f"{stem}.mp4").write_bytes(f"VIDEO_REDESIGN_{idx}".encode() * 64)
        _make_valid_png(media_dir / f"{stem}.png", rgb=rgb)
        (media_dir / f"{stem}.txt").write_text(f"Description for {stem}", encoding="utf-8")
        (media_dir / f"{stem}.en.srt").write_text(
            f"1\n00:00:00,000 --> 00:00:03,000\nLine 1 for {stem}\n", encoding="utf-8"
        )

    core, _ev, workers, win = _boot_stack(data_dir, qtbot)
    try:
        ch = _seed_channel(core, data_dir)
        tpl = core.call(
            "CREATE_DESCRIPTION_TEMPLATE",
            {
                "name": "Standard",
                "category": "Music",
                "content": "Watch {{title}} on {{channel_name}}!\n\n{{lyrics}}",
                "channel_id": ch["id"],
            },
        )

        win.switch_page("quick_upload")
        quick = win.pages["quick_upload"]
        quick.refresh()
        quick.scan_folder(str(media_dir), stability_ms=10)
        qtbot.wait(60)

        # 0. Empty-state media icons must be horizontally centered (Media Queue + Video Inspector)
        for es in (quick._queue_empty_state, quick._inspector_empty):
            es.resize(600, 400)
            es.show()
            qtbot.wait(30)
            ic = es._icon_lbl
            ic_center = ic.mapTo(es, ic.rect().center()).x()
            assert abs(ic_center - es.width() // 2) <= 3, f"empty-state icon off-center: {ic_center} vs {es.width() // 2}"

        # 1. Step 0 (Prepare): Page renamed to Batch Upload + Batch Settings 6 tiles & accordion drawer
        assert win.sidebar._buttons["quick_upload"].text() == "Batch Upload"
        assert quick._current_step == 0
        assert set(quick._setting_tiles.keys()) == {
            "description",
            "playlist",
            "tags",
            "audience",
            "subtitles",
            "more",
        }
        quick.open_batch_setting("description")
        assert quick._batch_settings_drawer.isVisible() is True
        tpl_idx = quick.template_combo.findData(tpl["id"])
        quick.template_combo.setCurrentIndex(tpl_idx)
        quick.desc_mode_template.setChecked(True)
        qtbot.wait(30)
        assert quick._setting_tiles["description"]._raw_summary == "Template: Standard"

        # Clicking another tile (Playlist) compacts drawer without giant blank void from tallest hidden tab
        quick.open_batch_setting("playlist")
        qtbot.wait(30)
        assert quick._batch_settings_drawer.isVisible() is True
        pl_drawer_h = quick._batch_settings_drawer.height()

        quick.open_batch_setting("description")
        qtbot.wait(30)
        desc_drawer_h = quick._batch_settings_drawer.height()
        assert desc_drawer_h > pl_drawer_h

        # Inter-Video Cooldown now lives under Batch Settings -> More Settings
        quick.open_batch_setting("more")
        qtbot.wait(30)
        assert quick.cooldown_min_spin.isVisibleTo(quick) is True
        assert quick.cooldown_max_spin.isVisibleTo(quick) is True
        assert quick.cooldown_min_spin.value() == 5
        assert quick.cooldown_max_spin.value() == 10

        # Clicking active tile collapses drawer
        quick.open_batch_setting("more")
        assert quick._batch_settings_drawer.isVisible() is False

        # 2. Dedicated Size & Duration columns + centered menu column (10 columns)
        assert quick.preview_table.columnCount() == 9
        assert quick.preview_table.horizontalHeaderItem(2).text() == "Size"
        assert quick.preview_table.horizontalHeaderItem(3).text() == "Duration"
        assert "B" in quick.preview_table.item(0, 2).text()
        assert "·" not in quick.preview_table.item(0, 2).text()
        menu_wrap = quick.preview_table.cellWidget(0, 8)
        assert menu_wrap is not None and menu_wrap.layout() is not None

        # 3. Video Inspector embedded VideoPreviewPlayer + 4 tabs + per-video override + Reset
        assert hasattr(quick, "insp_video_player")
        assert quick.insp_video_player.isVisibleTo(quick) is True
        quick._set_inspector_tab(0)
        quick.insp_desc_edit.setPlainText("Custom per-video description override")
        qtbot.wait(30)
        assert quick._setting_tiles["description"]._override_count == 1

        quick._set_inspector_tab(2)
        assert quick._insp_tabs_stack.currentIndex() == 2
        assert "MV_001_Alpine_Lake.en.srt" in quick._insp_srt_label.text()

        quick._set_inspector_tab(0)
        quick.insp_reset_all_btn.click()
        qtbot.wait(30)
        assert quick._setting_tiles["description"]._override_count == 0

        # Verify redesigned BatchRenameDialog opens cleanly and renders screenshot
        from ui.dialogs import BatchRenameDialog

        rename_dlg = BatchRenameDialog(quick._items, parent=quick)
        rename_dlg.show()
        qtbot.wait(40)
        assert rename_dlg.preview_table.rowCount() == 4
        rename_dlg.grab().save(str(SCREENSHOT_DIR / "redesign_batch_rename_dark.png"))
        rename_dlg.close()

        # Expand More Settings & Playlist scrolled into view to visually verify compact drawer
        quick.open_batch_setting("playlist")
        qtbot.wait(40)
        quick._left_scroll.ensureWidgetVisible(quick._batch_settings_drawer, 16, 16)
        qtbot.wait(40)
        quick._batch_settings_card.grab().save(str(SCREENSHOT_DIR / "redesign_playlist_drawer_dark.png"))

        quick.open_batch_setting("audience")
        qtbot.wait(40)
        quick._left_scroll.ensureWidgetVisible(quick._batch_settings_drawer, 16, 16)
        qtbot.wait(40)
        quick._batch_settings_card.grab().save(str(SCREENSHOT_DIR / "redesign_audience_drawer_dark.png"))

        quick.open_batch_setting("subtitles")
        qtbot.wait(40)
        quick._left_scroll.ensureWidgetVisible(quick._batch_settings_drawer, 16, 16)
        qtbot.wait(40)
        quick._batch_settings_card.grab().save(str(SCREENSHOT_DIR / "redesign_subtitles_drawer_dark.png"))

        quick.open_batch_setting("more")
        qtbot.wait(40)
        quick._left_scroll.ensureWidgetVisible(quick._batch_settings_drawer, 16, 16)
        qtbot.wait(40)
        quick._batch_settings_card.grab().save(str(SCREENSHOT_DIR / "redesign_more_drawer_dark.png"))
        quick.open_batch_setting("more")

        quick._left_scroll.verticalScrollBar().setValue(0)
        # Verify Excluded & Ready badges render cleanly without clipping in both EN and ZH fullscreen
        quick._items[1]["selected"] = False
        quick._recompute_and_refresh_tables()
        win.resize(1920, 1040)
        qtbot.wait(50)
        assert quick.preview_table.columnWidth(7) >= 88
        win.grab().save(str(SCREENSHOT_DIR / "redesign_prepare_fullscreen_dark.png"))
        apply_language("zh_CN")
        qtbot.wait(50)
        win.grab().save(str(SCREENSHOT_DIR / "redesign_prepare_fullscreen_zh_dark.png"))
        apply_language("en")
        quick._items[1]["selected"] = True
        quick._recompute_and_refresh_tables()
        win.resize(1380, 860)
        qtbot.wait(40)
        win.grab().save(str(SCREENSHOT_DIR / "redesign_prepare_dark.png"))

        # 3. Queue List/Grid toggle + Search Filter
        quick.queue_grid_view_btn.click()
        qtbot.wait(40)
        assert quick._queue_stack.currentIndex() == 2
        assert len(quick._grid_cards) == 4

        quick.queue_search_edit.setText("Sunset")
        qtbot.wait(30)
        assert len(quick._grid_cards) == 1
        quick.queue_search_edit.clear()
        quick.queue_list_view_btn.click()
        qtbot.wait(30)
        assert quick._queue_stack.currentIndex() == 1
        assert quick.preview_table.rowCount() == 4

        # 4. Step 1 (Visibility): Private/Unlisted/Public hide Schedule Timing & Calendar; Schedule reveals them
        assert quick.stepper_bar._nodes[1]._raw_title == "Visibility"
        assert quick.continue_schedule_btn.text() == "Continue to Visibility >"
        assert quick.back_schedule_btn.text() == "< Back to Visibility"
        quick.continue_schedule_btn.click()
        qtbot.wait(40)
        assert quick._current_step == 1
        assert quick.vis_private.isChecked() is True
        assert quick.schedule_card.isVisible() is False
        assert quick.schedule_monthly_calendar.isVisible() is False
        assert hasattr(quick, "_adv_sched_card") is False
        assert quick._schedule_right_stack.currentIndex() == 0  # Immediate Publish Summary
        assert quick._imm_table.rowCount() == 4

        for vis_btn in (quick.vis_unlisted, quick.vis_public):
            vis_btn.setChecked(True)
            qtbot.wait(20)
            assert quick.schedule_monthly_calendar.isVisible() is False

        # Seed a real scheduled publication in Rust Core so GET_CALENDAR_EVENTS populates Monthly Calendar
        from datetime import date, timedelta
        imp_res = core.call("IMPORT_VIDEOS", {"file_paths": [str(media_dir / "MV_001_Alpine_Lake.mp4")], "auto_match_captions": False})
        seeded_vid = imp_res["imported"][0]["id"]
        next_day = (date.today() + timedelta(days=1)).isoformat()
        core.call(
            "CREATE_SCHEDULED_PUBLICATION",
            {
                "video_id": seeded_vid,
                "channel_id": ch["id"],
                "title": "MV_001_Alpine_Lake (Previously Scheduled)",
                "local_datetime": f"{next_day}T14:00",
                "timezone": "Asia/Kuala_Lumpur",
                "visibility": "public",
                "publishing_mode": "scheduled",
                "allow_duplicate": True,
                "force_save_with_warnings": True,
            },
        )

        quick.vis_schedule.setChecked(True)
        qtbot.waitUntil(
            lambda: quick.schedule_monthly_calendar.isVisible()
            and len(quick.schedule_monthly_calendar._publications) >= 1,
            timeout=5000,
        )
        assert quick.schedule_card.isVisible() is True
        assert quick.sched_interval_hours.isVisibleTo(quick) is True
        assert quick.sched_max_per_day.isVisibleTo(quick) is True
        assert quick._schedule_right_stack.currentIndex() == 1  # Schedule Preview
        assert quick.schedule_table.rowCount() == 4
        win.grab().save(str(SCREENSHOT_DIR / "redesign_schedule_dark.png"))
        win.resize(1920, 1080)
        qtbot.wait(50)
        quick._schedule_left_scroll.ensureWidgetVisible(quick.schedule_monthly_calendar, 16, 16)
        qtbot.wait(30)
        win.grab().save(str(SCREENSHOT_DIR / "redesign_schedule_fullscreen_dark.png"))
        win.resize(1380, 860)
        qtbot.wait(30)

        # 5. Step 2 (Publish): Real mock batch execution -> Donut 100%, Live Activity, honest local notice
        quick.vis_private.setChecked(True)
        qtbot.wait(30)
        quick.set_step(2)
        qtbot.wait(20)
        assert "Keep BatchPilot open" in quick._publish_summary_note.text()
        quick.set_step(1)
        qtbot.wait(20)
        with MultiChannelMockStudioServer() as server:
            quick._studio_url_override = server.base_url
            quick._headless_override = True
            quick.cooldown_min_spin.setValue(0)
            quick.cooldown_max_spin.setValue(0)
            quick.start_batch_btn.click()
            qtbot.waitUntil(
                lambda: quick._active_batch_run_id is None
                and not quick._submitting
                and len(quick._active_task_ids) == 4
                and quick.bottom_progress_bar.value() == 100,
                timeout=90000,
            )

        assert quick._current_step == 2
        assert quick.live_progress_bar.value() == 100
        assert "4 succeeded" in quick._publish_summary_note.text()
        assert len(quick.live_activity_feed._rows) >= 2
        # Verify 7-column Publish Queue + clickable URL button + right-click menu
        assert quick.progress_table.columnCount() == 7
        assert hasattr(quick, "resume_batch_btn")
        assert quick.progress_table.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu
        url_item = quick.progress_table.item(0, 5)
        expected_url = str(url_item.data(Qt.ItemDataRole.UserRole) or "") if url_item else ""
        assert expected_url.startswith("https://")
        url_wrap = quick.progress_table.cellWidget(0, 5)
        assert url_wrap is not None
        url_btn = url_wrap.findChild(QPushButton, "QueueUrlLinkButton")
        assert url_btn is not None and url_btn.text() == expected_url
        opened_urls: list[str] = []
        monkeypatch.setattr(
            QDesktopServices,
            "openUrl",
            lambda u: opened_urls.append(u.toString()) or True,
        )
        url_btn.click()
        assert opened_urls == [expected_url]
        win.grab().save(str(SCREENSHOT_DIR / "redesign_publish_dark.png"))

        # Mixed-state Studio Bento preview (Completed + Uploading + Pending)
        tids = list(quick._active_task_ids)
        if len(tids) >= 4:
            quick._task_rows[tids[0]].update({"upload_stage": "completed", "progress_percent": 100, "youtube_video_url": "https://youtu.be/abc123", "_live_msg": "Published successfully"})
            quick._task_rows[tids[1]].update({"upload_stage": "completed", "progress_percent": 100, "youtube_video_url": "https://youtu.be/def456", "_live_msg": "Published successfully"})
            quick._task_rows[tids[2]].update({"upload_stage": "uploading", "progress_percent": 72, "youtube_video_url": "", "youtube_video_id": "", "_live_msg": "Uploading to YouTube…"})
            quick._task_rows[tids[3]].update({"upload_stage": "queued", "progress_percent": 0, "youtube_video_url": "", "youtube_video_id": "", "_live_msg": "Waiting in queue"})
            quick._refresh_progress_panel()
            qtbot.wait(30)
            win.grab().save(str(SCREENSHOT_DIR / "redesign_publish_mixed_dark.png"))

            # Light Mode Publish preview
            apply_theme("light")
            qtbot.wait(40)
            win.grab().save(str(SCREENSHOT_DIR / "redesign_publish_light.png"))
        else:
            apply_theme("light")
            qtbot.wait(40)

        # 6. Light Mode + Chinese localization smoke check (Prepare step)
        quick.set_step(0)
        qtbot.wait(40)
        win.grab().save(str(SCREENSHOT_DIR / "redesign_prepare_light.png"))

        apply_language("zh_CN")
        qtbot.wait(40)
        assert quick.tutorial_btn.text() == "使用教程"
        assert quick.preview_table.horizontalHeaderItem(3).text() == "时长"
    finally:
        _shutdown(win, workers, core)


def test_redesign_spotlight_tutorial_first_run_persistence_and_replay(qtbot, tmp_path: Path) -> None:
    """Verify Decision 1A: first launch lands on Quick Upload + opens 7-step Tutorial, persists to SQLite, second launch lands on Dashboard, and Tutorial button replays."""
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    data_dir = tmp_path / "appdata_tutorial"

    # Launch 1: First-run user -> lands on Quick Upload & starts 8-step Spotlight Tutorial
    core1, _ev1, workers1, win1 = _boot_stack(
        data_dir, qtbot, enable_first_run_tutorial=True
    )
    try:
        assert win1._current_page_key == "quick_upload"
        quick1 = win1.pages["quick_upload"]
        qtbot.waitUntil(
            lambda: quick1._tutorial_overlay is not None and quick1._tutorial_overlay.is_active(),
            timeout=5000,
        )
        ov = quick1._tutorial_overlay
        assert ov.step_count() == 8
        assert ov.current_index() == 0
        qtbot.wait(60)
        win1.grab().save(str(SCREENSHOT_DIR / "redesign_tutorial_step1.png"))

        # Verify TutorialOverlay fits cleanly across normal, wide-short, and compact window sizes
        for w, h in ((1380, 860), (2000, 560), (1120, 700)):
            win1.resize(w, h)
            qtbot.wait(90)
            pop_geo = ov._popover.geometry()
            assert ov.rect().contains(pop_geo), f"Popover clipped at {w}x{h}: {pop_geo} vs {ov.rect()}"
            assert not ov._spotlight_rect.isEmpty()
            assert not pop_geo.intersects(ov._spotlight_rect), f"Popover overlaps spotlight at {w}x{h}"

        # Advance through steps 1..6 -> step 6 (index 5) switches to Step 1 (Schedule)
        for _ in range(5):
            ov._next_btn.click()
            qtbot.wait(80)
            assert ov.rect().contains(ov._popover.geometry())
        assert ov.current_index() == 5
        assert quick1._current_step == 1
        assert not ov._spotlight_rect.isEmpty()

        # Step 7 (index 6) stays on Step 1 (Visibility) & spotlights Auto-Upload Start Time card
        ov._next_btn.click()
        qtbot.wait(80)
        assert ov.current_index() == 6
        assert quick1._current_step == 1
        assert not ov._spotlight_rect.isEmpty()
        pop_geo_au = ov._popover.geometry()
        assert ov.rect().contains(pop_geo_au), f"Auto-Upload popover clipped: {pop_geo_au} vs {ov.rect()}"
        assert not pop_geo_au.intersects(ov._spotlight_rect), f"Auto-Upload popover overlaps spotlight"

        # Step 8 (index 7) switches back to Step 0 (Prepare) & targets Tutorial button
        ov._next_btn.click()
        qtbot.wait(30)
        assert ov.current_index() == 7
        assert quick1._current_step == 0

        # Click "Get Started" -> finishes & persists setting in Rust Core
        ov._next_btn.click()
        qtbot.wait(40)
        assert ov.is_active() is False

        saved = (core1.call("GET_SETTINGS", {}) or {}).get("settings") or {}
        assert saved.get("ui.quick_upload_tutorial_v1_done") is True
    finally:
        _shutdown(win1, workers1, core1)

    # Launch 2: Returning user -> lands on Dashboard without auto-launching tutorial
    core2, _ev2, workers2, win2 = _boot_stack(
        data_dir, qtbot, enable_first_run_tutorial=True
    )
    try:
        assert win2._current_page_key == "dashboard"
        qtbot.wait(450)
        quick2 = win2.pages["quick_upload"]
        assert quick2._tutorial_overlay is None or quick2._tutorial_overlay.is_active() is False

        # Clicking top-right Tutorial button replays the tour anytime
        win2.switch_page("quick_upload")
        qtbot.wait(30)
        quick2.tutorial_btn.click()
        qtbot.wait(40)
        assert quick2._tutorial_overlay is not None
        assert quick2._tutorial_overlay.is_active() is True
        assert quick2._tutorial_overlay.current_index() == 0

        # Pressing Skip cleanly closes it
        quick2._tutorial_overlay._skip_btn.click()
        qtbot.wait(30)
        assert quick2._tutorial_overlay.is_active() is False
    finally:
        _shutdown(win2, workers2, core2)


def test_light_mode_global_audit_and_toggle_speed(qtbot, tmp_path: Path) -> None:
    """Verify Light Mode renders light chips & white text on PrimaryButton across pages, and toggling Dark<->Light is fast."""
    import time
    from datetime import date, timedelta
    from PySide6.QtWidgets import QApplication, QLabel, QPushButton
    from ui.pages.publishing_calendar import _DraggableEventChip
    from ui.styles.theme_manager import build_light_stylesheet

    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    media_dir = tmp_path / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    (media_dir / "Light_Audit_01.mp4").write_bytes(b"LIGHT_AUDIT_VIDEO" * 64)

    data_dir = tmp_path / "appdata_light_audit"
    core, _ev, workers, win = _boot_stack(data_dir, qtbot, enable_first_run_tutorial=False)
    try:
        # Verify Sidebar already has its themed QSS immediately on initial startup
        assert win.sidebar.styleSheet() != ""
        assert "NavButton" in win.sidebar.styleSheet()
        ch = _seed_channel(core, data_dir)
        imp = core.call(
            "IMPORT_VIDEOS",
            {"file_paths": [str(media_dir / "Light_Audit_01.mp4")], "auto_match_captions": False},
        )
        vid_id = imp["imported"][0]["id"]
        today_iso = date.today().isoformat()
        tomorrow_iso = (date.today() + timedelta(days=1)).isoformat()
        for idx, day_iso in enumerate((today_iso, tomorrow_iso)):
            core.call(
                "CREATE_SCHEDULED_PUBLICATION",
                {
                    "video_id": vid_id,
                    "channel_id": ch["id"],
                    "title": f"Light Mode Test Video {idx + 1}",
                    "local_datetime": f"{day_iso}T10:00",
                    "timezone": "Asia/Kuala_Lumpur",
                    "visibility": "public",
                    "publishing_mode": "scheduled",
                    "allow_duplicate": True,
                    "force_save_with_warnings": True,
                },
            )

        win.switch_page("publishing_calendar")
        cal = win.pages["publishing_calendar"]
        qtbot.waitUntil(lambda: len(cal._chips_by_pub_id) >= 2, timeout=5000)

        # Measure Light <-> Dark toggle speed
        t0 = time.perf_counter()
        apply_theme("light")
        t_light = time.perf_counter() - t0

        t1 = time.perf_counter()
        apply_theme("dark")
        t_dark = time.perf_counter() - t1

        apply_theme("light")
        qtbot.wait(50)

        print(f"Theme toggle timings: light={t_light:.3f}s, dark={t_dark:.3f}s")
        assert t_light < 0.8, f"Light toggle too slow: {t_light:.3f}s"
        assert t_dark < 0.8, f"Dark toggle too slow: {t_dark:.3f}s"

        # Verify PublishingCalendar chips switched to Light Mode
        chips = cal.findChildren(_DraggableEventChip)
        assert len(chips) >= 2
        for chip in chips:
            assert chip._light is True
            assert chip._tint in ("#EEF2FF", "#ECFDF5", "#EFF6FF", "#FFFBEB", "#FEF2F2", "#F1F5F9")
            assert "#0F172A" in "".join(lbl.styleSheet() for lbl in chip.findChildren(QLabel))

        # Verify PrimaryButton in Light QSS keeps #FFFFFF text on all pages
        light_qss = build_light_stylesheet()
        assert "QWidget#PublishingCalendarPage QPushButton#PrimaryButton" in light_qss
        assert "QWidget#DashboardPage QPushButton#PrimaryButton" in light_qss
        assert "QWidget#SettingsPage QPushButton#PrimaryButton" in light_qss

        # Capture screenshots across key pages in Light Mode
        win.grab().save(str(SCREENSHOT_DIR / "light_publishing_calendar.png"))
        for page_key, fname in (
            ("dashboard", "light_dashboard.png"),
            ("quick_upload", "light_batch_upload.png"),
            ("settings", "light_settings.png"),
        ):
            win.switch_page(page_key)
            qtbot.wait(40)
            win.grab().save(str(SCREENSHOT_DIR / fname))
    finally:
        apply_theme("dark")
        _shutdown(win, workers, core)

