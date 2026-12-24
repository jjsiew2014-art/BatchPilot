"""End-to-end tests & visual captures for Batch Upload Presets, Reuse Details & Session Drafts."""

from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from PySide6.QtCore import QDate, QTime
from PySide6.QtWidgets import QApplication

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
DESKTOP_DIR = REPO_ROOT / "apps" / "desktop"
if str(DESKTOP_DIR) not in sys.path:
    sys.path.insert(0, str(DESKTOP_DIR))
WORKERS_DIR = REPO_ROOT / "workers" / "python" / "src"
if str(WORKERS_DIR) not in sys.path:
    sys.path.insert(0, str(WORKERS_DIR))

from app import load_stylesheet
from services import CoreClient, EventListener, WorkerManager
from ui.dialogs import ReuseDetailsDialog, SavePresetDialog
from ui.i18n import apply_language
from ui.main_window import MainWindow
from ui.styles.theme_manager import apply_theme
from ytbs_workers.notifications import InMemoryNotificationSink
from ytbs_workers.security import CredentialStore, InMemoryCredentialBackend

SCREENSHOT_DIR = REPO_ROOT / "docs" / "evidence" / "screenshots"


def _boot_stack(data_dir: Path, qtbot: Any) -> tuple[CoreClient, EventListener, WorkerManager, MainWindow]:
    app = QApplication.instance()
    if app is not None:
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
    win = MainWindow(core, events, workers, enable_first_run_tutorial=False)
    win.resize(1440, 900)
    qtbot.addWidget(win)
    win.show()
    qtbot.wait(60)
    return core, events, workers, win


def _shutdown(win: MainWindow, workers: WorkerManager, core: CoreClient) -> None:
    apply_language("en")
    apply_theme("dark")
    win.close()
    workers.shutdown()
    core.stop()


def _seed_channel(core: CoreClient, data_dir: Path, name: str, cid_suffix: str) -> dict[str, Any]:
    prof_dir = data_dir / "profiles" / f"prof_{cid_suffix}"
    prof_dir.mkdir(parents=True, exist_ok=True)
    ch = core.call(
        "CREATE_CHANNEL",
        {
            "name": name,
            "url": f"https://www.youtube.com/channel/UC_{cid_suffix}",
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
            "expected_youtube_channel_id": f"UC_{cid_suffix}",
            "default_audience": "not_made_for_kids",
            "confirm_unattended_opt_in": True,
        },
    )
    return ch


def test_preset_full_roundtrip_selective_reuse_and_no_overwrite(qtbot, tmp_path: Path) -> None:
    """Verify full Batch Preset save, non-destructive apply to a new folder, selective reuse, and submit safety."""
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    data_dir = tmp_path / "appdata_presets"
    folder_a = tmp_path / "folder_a"
    folder_b = tmp_path / "folder_b"
    folder_a.mkdir(parents=True)
    folder_b.mkdir(parents=True)

    (folder_a / "rain_night_01.mp4").write_bytes(b"VID_A1" * 20)
    (folder_a / "rain_night_01.txt").write_text("雨声助眠专辑第一集", encoding="utf-8")

    (folder_b / "forest_morning.mp4").write_bytes(b"VID_B1" * 20)
    (folder_b / "ocean_breeze.mp4").write_bytes(b"VID_B2" * 20)

    core, _ev, workers, win = _boot_stack(data_dir, qtbot)
    try:
        ch = _seed_channel(core, data_dir, "LoFi Ambient", "LOFI_01")
        tpl = core.call(
            "CREATE_DESCRIPTION_TEMPLATE",
            {
                "name": "LoFi Standard Desc",
                "category": "Music",
                "content": "Listen to {{title}} on {{channel_name}}.",
                "channel_id": ch["id"],
            },
        )
        core.call(
            "UPSERT_CHANNEL_PLAYLISTS",
            {
                "channel_id": ch["id"],
                "playlists": [
                    {"title": "Rain Sounds", "visibility": "public"},
                    {"title": "Sleep Ambient", "visibility": "public"},
                ],
            },
        )

        win.switch_page("quick_upload")
        quick = win.pages["quick_upload"]
        quick.refresh()
        qtbot.wait(40)

        # Configure full batch settings on folder_a
        quick.scan_folder(str(folder_a), stability_ms=10)
        qtbot.wait(30)
        quick.channel_combo.setCurrentIndex(quick.channel_combo.findData(ch["id"]))
        quick.desc_mode_template.setChecked(True)
        quick.template_combo.setCurrentIndex(quick.template_combo.findData(tpl["id"]))
        quick._populate_playlists_combo(["Rain Sounds", "Sleep Ambient"], filter_query="")
        quick._update_playlist_preview_chip()
        quick._tags = ["lofi", "ambient", "sleep"]
        quick._rebuild_tag_chips()
        quick.subtitles_enabled_cb.setChecked(True)
        quick.altered_content_combo.setCurrentIndex(quick.altered_content_combo.findData("yes"))
        quick.vis_schedule.setChecked(True)
        quick.sched_start_date.setDate(QDate.currentDate().addDays(5))
        quick.sched_end_date.setDate(QDate.currentDate().addDays(7))
        quick.sched_first_time.setTime(QTime(20, 30))
        quick.sched_interval_hours.setValue(3)
        quick.sched_interval_mins.setValue(0)
        quick.sched_max_per_day.setValue(2)
        quick.set_as_premiere_cb.setChecked(True)
        quick.cooldown_min_spin.setValue(7)
        quick.cooldown_max_spin.setValue(15)
        quick.auto_upload_enable_cb.setChecked(True)
        quick.auto_upload_date.setDate(QDate.currentDate().addDays(1))
        quick.auto_upload_time.setTime(QTime(23, 0))
        quick.apply_batch_rename(fixed_prefix_01="[LoFi] ", suffix=" | 4K", selected_only=False)
        quick.convert_batch_chinese_script("traditional")

        # Save as Preset via SavePresetDialog
        cfg = quick.current_config()
        save_dlg = SavePresetDialog(
            cfg=cfg,
            channel_name=cfg.channel_name,
            template_name=cfg.template_name,
            rename_rule=quick._last_batch_rename_rule,
            chinese_script_mode=quick._zh_conv_mode,
            items_count=len(quick._items),
            overrides_count=quick._count_item_overrides(),
            default_kind="preset",
            parent=quick,
        )
        save_dlg.name_edit.setText("Rain LoFi Preset")
        save_dlg.category_combo.setCurrentText("Music")
        save_dlg.pin_cb.setChecked(True)
        save_dlg.notes_edit.setText("4K sleep videos template")
        # Screenshot SavePresetDialog (Dark & Light)
        save_dlg.show()
        qtbot.wait(40)
        save_dlg.grab().save(str(SCREENSHOT_DIR / "save_preset_dialog_dark.png"))
        save_dlg.close()

        preset_rec = quick._save_preset_or_draft_payload(save_dlg.result_payload())
        assert preset_rec is not None
        assert preset_rec["kind"] == "preset"
        assert preset_rec["is_pinned"] is True
        assert preset_rec["category"] == "Music"
        assert preset_rec["folder_path"] == ""
        assert json.loads(preset_rec["items_json"]) == []

        # Save a SECOND preset while first is active -> SavePresetDialog must default to "Save as New"!
        save_dlg2 = SavePresetDialog(
            cfg=quick.current_config(),
            channel_name=cfg.channel_name,
            template_name=cfg.template_name,
            rename_rule=quick._last_batch_rename_rule,
            chinese_script_mode=quick._zh_conv_mode,
            items_count=len(quick._items),
            overrides_count=0,
            active_preset=preset_rec,
            default_kind="preset",
            parent=quick,
        )
        assert save_dlg2.save_new_radio.isChecked() is True
        save_dlg2.name_edit.setText("Second Music Preset")
        preset_rec2 = quick._save_preset_or_draft_payload(save_dlg2.result_payload())
        assert preset_rec2 is not None
        assert preset_rec2["id"] != preset_rec["id"]

        # Switch to a brand-new folder (folder_b) and reset settings
        quick.scan_folder(str(folder_b), stability_ms=10)
        qtbot.wait(30)
        quick.reset_batch_titles(selected_only=False)
        quick._tags = ["keep_this_tag"]
        quick._rebuild_tag_chips()
        quick.altered_content_combo.setCurrentIndex(quick.altered_content_combo.findData("unset"))
        quick.set_as_premiere_cb.setChecked(False)
        quick.auto_upload_enable_cb.setChecked(False)
        quick.cooldown_min_spin.setValue(2)
        quick.cooldown_max_spin.setValue(4)
        quick.vis_private.setChecked(True)

        # Open ReuseDetailsDialog -> pick first preset, uncheck "tags" (selective reuse!)
        drafts = core.call("LIST_QUICK_UPLOAD_DRAFTS", {})["drafts"]
        reuse_dlg = ReuseDetailsDialog(
            drafts=drafts,
            history_tasks=[],
            channels=quick._channels,
            description_templates=quick._description_templates,
            current_channel_id=ch["id"],
            current_channel_playlists=["Rain Sounds", "Sleep Ambient"],
            has_scanned_videos=True,
            parent=quick,
        )
        # Find Rain LoFi Preset row
        target_row = 0
        for i in range(reuse_dlg.source_list.count()):
            it_data = reuse_dlg.source_list.item(i).data(0x0100)  # Qt.ItemDataRole.UserRole
            if it_data and it_data[1].get("id") == preset_rec["id"]:
                target_row = i
                break
        reuse_dlg.source_list.setCurrentRow(target_row)
        reuse_dlg._section_cbs["tags"].setChecked(False)
        qtbot.wait(40)
        # Verify button & window renamed to "Batch Presets"
        assert quick.reuse_details_btn.text() == "Batch Presets"
        assert reuse_dlg.windowTitle() == "Batch Presets"
        # Capture Dark screenshot of ReuseDetailsDialog
        reuse_dlg.show()
        qtbot.wait(40)
        reuse_dlg.grab().save(str(SCREENSHOT_DIR / "reuse_details_dialog_dark.png"))
        reuse_dlg.close()

        # Also capture Light theme screenshots
        apply_theme("light")
        qtbot.wait(40)
        reuse_light = ReuseDetailsDialog(
            drafts=drafts,
            history_tasks=[],
            channels=quick._channels,
            description_templates=quick._description_templates,
            current_channel_id=ch["id"],
            current_channel_playlists=["Rain Sounds", "Sleep Ambient"],
            has_scanned_videos=True,
            parent=quick,
        )
        reuse_light.source_list.setCurrentRow(target_row)
        reuse_light.show()
        qtbot.wait(40)
        reuse_light.grab().save(str(SCREENSHOT_DIR / "reuse_details_dialog_light.png"))
        reuse_light.close()

        save_light = SavePresetDialog(
            cfg=quick.current_config(),
            channel_name=cfg.channel_name,
            template_name=cfg.template_name,
            rename_rule=quick._last_batch_rename_rule,
            chinese_script_mode=quick._zh_conv_mode,
            items_count=len(quick._items),
            overrides_count=0,
            active_preset=preset_rec,
            default_kind="preset",
            parent=quick,
        )
        save_light.show()
        qtbot.wait(40)
        save_light.grab().save(str(SCREENSHOT_DIR / "save_preset_dialog_light.png"))
        save_light.close()
        apply_theme("dark")

        # Apply selected sections from preset onto folder_b
        cfg_data = json.loads(preset_rec["config_json"])
        quick.apply_reuse_config(
            cfg_data,
            sections=reuse_dlg.selected_sections(),
            source_kind="preset",
            source_record=preset_rec,
        )
        core.call("MARK_QUICK_UPLOAD_DRAFT_USED", {"id": preset_rec["id"]})

        # Assert folder_b videos were KEPT (not replaced by folder_a!)
        assert Path(quick.folder_path_edit.text()) == folder_b
        assert len(quick._items) == 2
        titles = [it["title"] for it in quick._items]
        assert all(t.startswith("[LoFi] ") and t.endswith(" | 4K") for t in titles)

        # Assert unchecked "tags" was preserved!
        assert quick._tags == ["keep_this_tag"]

        # Assert checked sections restored cleanly
        assert quick.desc_mode_template.isChecked() is True
        assert quick._selected_playlists == ["Rain Sounds", "Sleep Ambient"]
        assert quick.altered_content_combo.currentData() == "yes"
        assert quick.vis_schedule.isChecked() is True
        assert quick.set_as_premiere_cb.isChecked() is True
        assert quick.sched_start_date.date() == QDate.currentDate().addDays(1)
        assert quick.sched_end_date.date() == QDate.currentDate().addDays(3)
        assert quick.auto_upload_enable_cb.isChecked() is True
        assert quick.auto_upload_time.time() == QTime(23, 0)
        assert quick.cooldown_min_spin.value() == 7
        assert quick.cooldown_max_spin.value() == 15
        assert quick._active_preset_badge.isVisible() is True
        assert "Rain LoFi Preset" in quick._active_preset_badge.text()

        # Verify use_count incremented & submitting batch NEVER marks preset as 'submitted'
        after_use = core.call("GET_QUICK_UPLOAD_DRAFT", {"id": preset_rec["id"]})
        assert after_use["use_count"] == 1
        assert after_use["status"] == "draft"

        quick.vis_private.setChecked(True)
        quick.auto_upload_enable_cb.setChecked(False)
        built = quick._build_submit_batch_request()
        assert built is not None
        _cfg_sub, submit_payload = built
        assert submit_payload["draft_id"] is None
        core.call("SUBMIT_QUICK_UPLOAD_BATCH", submit_payload)
        after_sub = core.call("GET_QUICK_UPLOAD_DRAFT", {"id": preset_rec["id"]})
        assert after_sub["status"] == "draft"

        # Capture updated Batch Upload header screenshot
        quick.set_step(0)
        qtbot.wait(40)
        win.grab().save(str(SCREENSHOT_DIR / "batch_upload_presets_header_dark.png"))
    finally:
        _shutdown(win, workers, core)


def test_reuse_details_from_recent_upload_history(qtbot, tmp_path: Path) -> None:
    """Verify Reuse Details Tab 2 applies settings from a previous upload history record."""
    data_dir = tmp_path / "appdata_hist_reuse"
    new_folder = tmp_path / "new_batch"
    new_folder.mkdir(parents=True)
    (new_folder / "episode_02.mp4").write_bytes(b"EP_02_BYTES" * 20)

    core, _ev, workers, win = _boot_stack(data_dir, qtbot)
    try:
        ch = _seed_channel(core, data_dir, "Tech Tips", "TECH_01")
        hist_vid = tmp_path / "episode_01.mp4"
        hist_vid.write_bytes(b"EP_01_BYTES" * 20)
        hist_srt = tmp_path / "episode_01.en.srt"
        hist_srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nHello world\n", encoding="utf-8")

        # Seed a real upload task in Rust Core
        sub_res = core.call(
            "SUBMIT_QUICK_UPLOAD_BATCH",
            {
                "quick_batch_id": "hist-seed-001",
                "channel_id": ch["id"],
                "draft_id": None,
                "cooldown_min_sec": 8,
                "cooldown_max_sec": 16,
                "items": [
                    {
                        "item_key": str(hist_vid),
                        "video_path": str(hist_vid),
                        "title": "Episode 01 — Fast Setup",
                        "description": "Reusable history description body.",
                        "description_source": "custom",
                        "audience_setting": "made_for_kids",
                        "tags": ["tech", "setup", "tips"],
                        "playlist_names": ["Tech Series", "Beginners"],
                        "subtitle_enabled": True,
                        "subtitle_path": str(hist_srt),
                        "subtitle_language": "en",
                        "visibility": "unlisted",
                        "altered_content": "no",
                        "is_simulated": False,
                        "allow_reupload": False,
                    }
                ],
            },
        )
        assert len(sub_res["tasks"]) == 1

        history_tasks = core.call("GET_UPLOAD_HISTORY", {"limit": 50})["tasks"]
        assert len(history_tasks) >= 1

        win.switch_page("quick_upload")
        quick = win.pages["quick_upload"]
        quick.refresh()
        quick.scan_folder(str(new_folder), stability_ms=10)
        qtbot.wait(30)

        dlg = ReuseDetailsDialog(
            drafts=[],
            history_tasks=history_tasks,
            channels=quick._channels,
            description_templates=quick._description_templates,
            current_channel_id=ch["id"],
            current_channel_playlists=[],
            has_scanned_videos=True,
            parent=quick,
        )
        dlg.tab_history_btn.setChecked(True)
        qtbot.wait(20)
        assert dlg.source_list.count() >= 1
        assert dlg.selected_source_kind() == "history"

        quick.apply_reuse_config(
            dlg.selected_config(),
            sections=dlg.selected_sections(),
            source_kind="history",
            source_record=dlg.selected_record(),
        )

        # New video preserved, history settings reused!
        assert Path(quick.folder_path_edit.text()) == new_folder
        assert quick._selected_playlists == ["Tech Series", "Beginners"]
        assert quick._tags == ["tech", "setup", "tips"]
        assert quick.audience_made_kids.isChecked() is True
        assert quick.subtitles_enabled_cb.isChecked() is True
        assert quick.altered_content_combo.currentData() == "no"
        assert quick.vis_unlisted.isChecked() is True
        assert quick.cooldown_min_spin.value() == 8
        assert quick.cooldown_max_spin.value() == 16
        assert quick._items[0]["description_override"] == "Reusable history description body."
    finally:
        _shutdown(win, workers, core)


def test_reuse_recent_upload_description_template_choice(qtbot, tmp_path: Path) -> None:
    """Verify Recent Uploads exposes the video's Description Template and lets users choose Template vs Text."""
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    data_dir = tmp_path / "appdata_hist_tpl"
    new_folder = tmp_path / "new_tpl_batch"
    new_folder.mkdir(parents=True)
    (new_folder / "track_new.mp4").write_bytes(b"NEW_TRACK_BYTES" * 20)

    core, _ev, workers, win = _boot_stack(data_dir, qtbot)
    try:
        ch = _seed_channel(core, data_dir, "Ambient Lab", "AMB_01")
        tpl = core.call(
            "CREATE_DESCRIPTION_TEMPLATE",
            {
                "name": "Ambient Standard Template",
                "category": "Music",
                "content": "Enjoy {{title}} on {{channel_name}}!",
                "channel_id": ch["id"],
            },
        )
        hist_vid = tmp_path / "track_old.mp4"
        hist_vid.write_bytes(b"OLD_TRACK_BYTES" * 20)

        sub_res = core.call(
            "SUBMIT_QUICK_UPLOAD_BATCH",
            {
                "quick_batch_id": "hist-tpl-001",
                "channel_id": ch["id"],
                "draft_id": None,
                "items": [
                    {
                        "item_key": str(hist_vid),
                        "video_path": str(hist_vid),
                        "title": "Old Ambient Video",
                        "description": "Rendered text from Ambient Standard Template.",
                        "description_source": "template",
                        "template_id": tpl["id"],
                        "audience_setting": "not_made_for_kids",
                        "tags": ["ambient"],
                        "visibility": "private",
                        "altered_content": "no",
                        "is_simulated": False,
                        "allow_reupload": False,
                    }
                ],
            },
        )
        assert len(sub_res["tasks"]) == 1

        history_tasks = core.call("GET_UPLOAD_HISTORY", {"limit": 50})["tasks"]
        assert history_tasks[0]["description_template_id"] == tpl["id"]
        assert history_tasks[0]["description_template_name"] == "Ambient Standard Template"

        win.switch_page("quick_upload")
        quick = win.pages["quick_upload"]
        quick.refresh()
        quick.scan_folder(str(new_folder), stability_ms=10)
        qtbot.wait(30)

        # Dark screenshot showing Tab 2 with Description Template radio choice
        dlg = ReuseDetailsDialog(
            drafts=[],
            history_tasks=history_tasks,
            channels=quick._channels,
            description_templates=quick._description_templates,
            current_channel_id=ch["id"],
            current_channel_playlists=[],
            has_scanned_videos=True,
            parent=quick,
        )
        dlg.tab_history_btn.setChecked(True)
        qtbot.wait(30)
        assert dlg.windowTitle() == "Batch Presets"
        assert not dlg._hist_desc_mode_wrap.isHidden()
        assert dlg.hist_desc_template_radio.isChecked() is True
        assert "Ambient Standard Template" in dlg.hist_desc_template_radio.text()
        assert dlg.history_description_mode() == "template"

        dlg.show()
        qtbot.wait(40)
        dlg.grab().save(str(SCREENSHOT_DIR / "batch_presets_history_tpl_dark.png"))
        dlg.close()

        # Light screenshot
        apply_theme("light")
        qtbot.wait(30)
        dlg_light = ReuseDetailsDialog(
            drafts=[],
            history_tasks=history_tasks,
            channels=quick._channels,
            description_templates=quick._description_templates,
            current_channel_id=ch["id"],
            current_channel_playlists=[],
            has_scanned_videos=True,
            parent=quick,
        )
        dlg_light.tab_history_btn.setChecked(True)
        dlg_light.show()
        qtbot.wait(40)
        dlg_light.grab().save(str(SCREENSHOT_DIR / "batch_presets_history_tpl_light.png"))
        dlg_light.close()
        apply_theme("dark")

        # Apply with "template" mode -> selects template, does NOT stamp raw text override
        quick.apply_reuse_config(
            dlg.selected_config(),
            sections=dlg.selected_sections(),
            source_kind="history",
            source_record=dlg.selected_record(),
            history_desc_mode=dlg.history_description_mode(),
        )
        assert quick.desc_mode_template.isChecked() is True
        assert quick.template_combo.currentData() == tpl["id"]
        assert quick._items[0].get("description_override") in (None, "")

        # Now switch to "text" mode -> stamps exact rendered text override
        dlg.hist_desc_text_radio.setChecked(True)
        assert dlg.history_description_mode() == "text"
        quick.apply_reuse_config(
            dlg.selected_config(),
            sections={"description"},
            source_kind="history",
            source_record=dlg.selected_record(),
            history_desc_mode=dlg.history_description_mode(),
        )
        assert quick._items[0]["description_override"] == "Rendered text from Ambient Standard Template."
    finally:
        _shutdown(win, workers, core)
