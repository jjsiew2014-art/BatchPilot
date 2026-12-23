"""Tests for the redesigned Premium Dark Channel Management page & widgets."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from PySide6.QtCore import Qt

from services import CoreClient, EventListener
from ui.components import (
    DangerConfirmDialog,
    channel_connection_state,
    format_compact_number,
    resolve_channel_handle,
    resolve_youtube_url,
)
from ui.i18n import apply_language
from ui.pages.channels import ChannelsPage
from ui.styles.theme_manager import apply_theme
from ytbs_workers.youtube_studio.pages.studio_home_page import (
    build_public_channel_about_url,
    extract_channel_metadata_from_yt_initial_data,
    extract_yt_initial_data_from_html,
    merge_channel_metadata,
    parse_compact_metric,
)


def test_parse_compact_metric() -> None:
    assert parse_compact_metric(None) is None
    assert parse_compact_metric("—") is None
    assert parse_compact_metric("No subscribers") == 0
    assert parse_compact_metric("暂无订阅者") == 0
    assert parse_compact_metric("856") == 856
    assert parse_compact_metric("1,234 views") == 1234
    assert parse_compact_metric("2.3K subscribers") == 2300
    assert parse_compact_metric("1.2M views") == 1_200_000
    assert parse_compact_metric("1.5万 订阅") == 15_000
    assert parse_compact_metric("2.1亿") == 210_000_000
    assert parse_compact_metric("1\u202f234\u00a0views") == 1234
    assert parse_compact_metric("No videos") == 0
    assert parse_compact_metric("No views") == 0
    assert parse_compact_metric("3.2萬") == 32_000


def test_yt_initial_data_about_extraction_and_merge() -> None:
    assert build_public_channel_about_url(channel_id="UC1234567890ABCD") == (
        "https://www.youtube.com/channel/UC1234567890ABCD/about"
    )
    assert build_public_channel_about_url(channel_handle="@demo_ch") == "https://www.youtube.com/@demo_ch/about"
    assert build_public_channel_about_url(channel_url="https://studio.youtube.com/channel/UC1234567890ABCD") == (
        "https://www.youtube.com/channel/UC1234567890ABCD/about"
    )
    assert build_public_channel_about_url(channel_url="https://www.youtube.com/@music_hub") == (
        "https://www.youtube.com/@music_hub/about"
    )
    assert build_public_channel_about_url() is None

    # Modern 2024-2026 YouTube /about HTML with semicolon inside description string
    html = (
        '<script nonce="abc">var ytInitialData = {"onResponseReceivedEndpoints":[{"appendContinuationItemsAction":'
        '{"continuationItems":[{"aboutChannelRenderer":{"metadata":{"aboutChannelViewModel":{'
        '"subscriberCountText":"2.34K subscribers","videoCountText":"428 videos",'
        '"viewCountText":"1,234,567 views","description":"Hello; welcome to our channel!"}}}}]}}],'
        '"metadata":{"channelMetadataRenderer":{"avatar":{"thumbnails":['
        '{"url":"https://yt3.googleusercontent.com/small.jpg","width":88},'
        '{"url":"https://yt3.googleusercontent.com/large.jpg","width":900}'
        ']},"description":"Fallback bio"}}};</script>'
    )
    data = extract_yt_initial_data_from_html(html)
    assert data is not None
    meta = extract_channel_metadata_from_yt_initial_data(data)
    assert meta["subscriber_count"] == 2340
    assert meta["video_count"] == 428
    assert meta["total_views"] == 1_234_567
    assert meta["avatar_url"] == "https://yt3.googleusercontent.com/large.jpg"
    assert meta["channel_description"] == "Hello; welcome to our channel!"

    # Merge preserves primary Studio values while backfilling missing video_count & total_views
    primary = {
        "avatar_url": None,
        "subscriber_count": 2350,
        "video_count": None,
        "total_views": None,
        "channel_description": None,
    }
    merged = merge_channel_metadata(primary, meta)
    assert merged["subscriber_count"] == 2350
    assert merged["video_count"] == 428
    assert merged["total_views"] == 1_234_567
    assert merged["avatar_url"] == "https://yt3.googleusercontent.com/large.jpg"


def test_channel_widget_helpers() -> None:
    assert format_compact_number(0) == "0"
    assert format_compact_number(856) == "856"
    assert format_compact_number(2300) == "2.3K"
    assert format_compact_number(1_250_000) == "1.2M"
    assert format_compact_number(None) == "—"

    ch = {"id": "c1", "name": "Alpha", "url": "https://www.youtube.com/@alpha_beats", "is_enabled": True}
    assert resolve_channel_handle(ch, {}, {}) == "@alpha_beats"
    assert resolve_channel_handle(ch, {"verified_channel_handle": "real_handle"}, {}) == "@real_handle"
    assert resolve_youtube_url({"id": "c2", "name": "B", "url": ""}, {"verified_channel_id": "UC123456789012"}, {}) == (
        "https://www.youtube.com/channel/UC123456789012"
    )
    assert resolve_youtube_url({"id": "c3", "name": "C", "url": ""}, {"verified_channel_handle": "@mych"}, {}) == (
        "https://www.youtube.com/@mych"
    )

    _, lbl, key = channel_connection_state({"is_enabled": True}, {"auth_status": "authenticated"}, {})
    assert (lbl, key) == ("Connected", "connected")
    _, lbl, key = channel_connection_state({"is_enabled": False}, {"auth_status": "authenticated"}, {})
    assert (lbl, key) == ("Disabled", "disabled")
    _, lbl, key = channel_connection_state({"is_enabled": True}, {"auth_status": "not_configured"}, {})
    assert (lbl, key) == ("Disconnected", "idle")


def test_danger_confirm_dialog_typed_guard(qtbot) -> None:
    dlg = DangerConfirmDialog(
        title="Delete Channel",
        heading="Permanently delete 'Demo'?",
        message="Linked tasks: 3",
        confirm_button_text="Delete Permanently",
        require_exact_text="Demo",
    )
    qtbot.addWidget(dlg)
    assert not dlg._confirm_btn.isEnabled()
    dlg._confirm_input.setText("Wrong")
    assert not dlg._confirm_btn.isEnabled()
    dlg._confirm_input.setText("Demo")
    assert dlg._confirm_btn.isEnabled()


def test_channel_dialog_redesign_validation_and_payload(qtbot) -> None:
    from ui.dialogs import ChannelDialog

    dlg = ChannelDialog(existing_account_groups=["MainGroup"])
    qtbot.addWidget(dlg)
    dlg.show()
    assert dlg.objectName() == "ChannelDialog"
    assert dlg._group_mode_badge.text() == "Isolated"
    assert not dlg._error_lbl.isVisible()

    # Empty name triggers inline error instead of accepting
    dlg._validate_and_accept()
    assert dlg._error_lbl.isVisible()

    # Typing name clears error & typing group flips badge to Shared Session
    dlg._name.setText("JJ Studio")
    assert not dlg._error_lbl.isVisible()
    dlg._url.setText("https://www.youtube.com/@jjstudio")
    dlg._notes.setPlainText("Daily creative tips.")
    dlg._account_group.setCurrentText("MainGroup")
    assert dlg._group_mode_badge.text() == "Shared Session"
    assert dlg._notes_counter.text() == "20 / 1000"

    pl = dlg.payload()
    assert pl["name"] == "JJ Studio"
    assert pl["url"] == "https://www.youtube.com/@jjstudio"
    assert pl["notes"] == "Daily creative tips."
    assert pl["account_group"] == "MainGroup"
    assert pl["is_enabled"] is True


def test_upload_settings_and_schedule_profile_dialogs_redesign(qtbot) -> None:
    from ui.dialogs import ChannelUploadSettingsDialog, ScheduleProfileDialog

    ch = {"id": "ch-1", "name": "JJ Studio"}
    # 1. UploadSettingsDialog: friendly labels map back to exact backend enums + collapsible legacy defaults preserve values
    us_dlg = ChannelUploadSettingsDialog(
        ch,
        {
            "default_visibility": "unlisted",
            "default_audience": "not_made_for_kids",
            "thumbnail_policy": "required",
            "confirmation_mode": "manual_confirmation",
            "upload_concurrency": 2,
            "default_tags_json": '["music", "relax"]',
            "default_playlist": "Chill Mix",
        },
        templates=[{"id": "t1", "name": "Default Bio"}],
        verified_channel_id="UC_VER_1234567890",
        verified_channel_handle="@jjstudio",
    )
    qtbot.addWidget(us_dlg)
    us_dlg.show()
    assert us_dlg.objectName() == "UploadSettingsDialog"
    assert not us_dlg._legacy_card.isVisible()
    assert not us_dlg._opt_in_strip.isVisible()

    # One-click Use Verified Identity populates both lock fields
    us_dlg._use_verified_btn.click()
    assert us_dlg.exp_id_edit.text() == "UC_VER_1234567890"
    assert us_dlg.exp_handle_edit.text() == "@jjstudio"

    # Switching Confirmation Mode to Automated reveals Opt-In strip
    idx_auto = us_dlg.confirm_mode_combo.findData("automated_after_explicit_opt_in")
    us_dlg.confirm_mode_combo.setCurrentIndex(idx_auto)
    assert us_dlg._opt_in_strip.isVisible()

    pl_us = us_dlg.payload()
    assert pl_us["default_visibility"] == "unlisted"
    assert pl_us["default_audience"] == "not_made_for_kids"
    assert pl_us["thumbnail_policy"] == "required"
    assert pl_us["upload_concurrency"] == 2
    assert pl_us["default_tags"] == ["music", "relax"]
    assert pl_us["default_playlist"] == "Chill Mix"
    assert pl_us["confirmation_mode"] == "automated_after_explicit_opt_in"

    # 2. ScheduleProfileDialog: no duplicate visibility combo, weekday pills toggle, DST enums preserved
    sp_dlg = ScheduleProfileDialog(
        ch,
        {
            "id": "sp-1",
            "timezone": "Asia/Kuala_Lumpur",
            "allowed_days_json": "[1, 3, 5]",
            "preferred_times_json": '["09:00", "18:00"]',
            "max_per_day": 2,
            "max_per_week": 6,
            "min_interval_minutes": 180,
            "default_visibility": "private",
            "missing_caption_policy": "blocked",
            "dst_nonexistent_policy": "reject",
        },
    )
    qtbot.addWidget(sp_dlg)
    sp_dlg.show()
    assert sp_dlg.objectName() == "ScheduleProfileDialog"
    assert not hasattr(sp_dlg, "visibility_combo")
    assert not sp_dlg._adv_card.isVisible()
    assert sp_dlg._day_checks[1].isChecked()
    assert not sp_dlg._day_checks[2].isChecked()
    sp_dlg._day_checks[2].setChecked(True)

    pl_sp = sp_dlg.payload()
    assert pl_sp["timezone"] == "Asia/Kuala_Lumpur"
    assert pl_sp["allowed_days"] == [1, 2, 3, 5]
    assert pl_sp["preferred_times"] == ["09:00", "18:00"]
    assert pl_sp["max_per_day"] == 2
    assert pl_sp["default_visibility"] == "private"
    assert pl_sp["missing_caption_policy"] == "blocked"
    assert pl_sp["dst_nonexistent_policy"] == "reject"


def test_channels_page_kpis_search_filter_sort_tabs_and_inline_edit(qtbot, tmp_path: Path) -> None:
    data_dir = tmp_path / "ch_redesign_appdata"
    events = EventListener()
    core = CoreClient(
        data_dir=data_dir,
        on_event=events.handle_ipc_event,
        on_disconnect=events.handle_disconnect,
        on_reconnect=events.handle_reconnect,
    )
    core.start()
    try:
        c1 = core.call(
            "CREATE_CHANNEL",
            {
                "name": "Zeta Music",
                "url": "https://www.youtube.com/@zeta_music",
                "notes": "Ambient piano tracks",
                "account_group": "SharedMain",
            },
        )
        c2 = core.call(
            "CREATE_CHANNEL",
            {
                "name": "Alpha Nature",
                "url": "https://www.youtube.com/@alpha_nature",
                "notes": "Forest rain sounds",
                "is_enabled": False,
                "account_group": "SharedMain",
            },
        )
        c3 = core.call(
            "CREATE_CHANNEL",
            {
                "name": "Beta Tech",
                "url": "https://www.youtube.com/@beta_tech",
                "notes": "Hardware reviews",
            },
        )
        core.call(
            "UPDATE_BROWSER_PROFILE_AUTH",
            {
                "channel_id": c3["id"],
                "auth_status": "authenticated",
                "verified_channel_id": "UC_BETA_TECH_9999",
                "verified_channel_handle": "@beta_tech",
                "auth_message": "Verified",
            },
        )

        notes: list[tuple[str, bool]] = []
        page = ChannelsPage(core, lambda msg, is_err=False: notes.append((msg, bool(is_err))), workers=MagicMock())
        qtbot.addWidget(page)
        page.resize(1360, 860)
        page.show()
        page.refresh()

        qtbot.waitUntil(lambda: len(page._channel_cards) == 3, timeout=5000)

        # KPI counts reflect live status
        assert page._kpi_total._value_lbl.text() == "3"
        assert page._kpi_connected._value_lbl.text() == "1"
        assert page._kpi_disconnected._value_lbl.text() == "2"

        # Default sort is Name (A-Z)
        assert [c["name"] for c in page._filtered_channels] == ["Alpha Nature", "Beta Tech", "Zeta Music"]

        # Sort Z-A
        idx_za = page._sort_combo.findData("name_desc")
        page._sort_combo.setCurrentIndex(idx_za)
        assert [c["name"] for c in page._filtered_channels] == ["Zeta Music", "Beta Tech", "Alpha Nature"]

        # Search by @handle
        page._search_edit.setText("@beta_tech")
        assert [c["id"] for c in page._filtered_channels] == [c3["id"]]
        assert page._clear_filters_btn.isVisible()

        # Reset & KPI click filter
        page._reset_filters()
        assert len(page._filtered_channels) == 3
        page._on_kpi_clicked("connected")
        assert [c["id"] for c in page._filtered_channels] == [c3["id"]]
        page._on_kpi_clicked("disconnected")
        assert {c["id"] for c in page._filtered_channels} == {c1["id"], c2["id"]}
        page._on_kpi_clicked("all")
        assert len(page._filtered_channels) == 3

        # Inspector 3-tab switching
        page._switch_inspector_tab(1)
        assert page._insp_stack.currentIndex() == 1
        assert "SharedMain" in page._danger_hint_lbl.text() or page._selected_channel_id == c3["id"]
        page._switch_inspector_tab(2)
        assert page._insp_stack.currentIndex() == 2
        page._switch_inspector_tab(0)
        assert page._insp_stack.currentIndex() == 0

        # Inline edit in Basic Info shows Save/Discard and persists to SQLite
        page._select_channel_by_id(c1["id"])
        assert not page._inline_save_row.isVisible()
        page._basic_notes_edit.setPlainText("Updated ambient piano tracks")
        assert page._inline_save_row.isVisible()
        page._save_inline_basic_changes()
        qtbot.waitUntil(
            lambda: next(c for c in core.call("LIST_CHANNELS", {})["channels"] if c["id"] == c1["id"])["notes"]
            == "Updated ambient piano tracks",
            timeout=5000,
        )

        # Shared group warning appears in Settings Danger Zone for c1 (SharedMain has 2 channels)
        page._switch_inspector_tab(1)
        assert "SharedMain" in page._danger_hint_lbl.text()
        assert "2" in page._danger_hint_lbl.text()

        # Live i18n and theme switches do not crash
        apply_language("zh_CN")
        page.refresh_language()
        assert page.title_label.text() == "频道管理"
        assert page._tab_btns[0].text() == "基本信息"
        assert page._tab_btns[1].text() == "设置"
        assert page._tab_btns[2].text() == "数据统计"

        apply_theme("light")
        page.refresh_theme()
        apply_theme("dark")
        page.refresh_theme()
    finally:
        apply_language("en")
        core.stop()


def test_phase2_channel_metadata_sync_persistence_and_ui(qtbot, tmp_path: Path) -> None:
    from PySide6.QtGui import QColor, QImage

    # Create a real local avatar PNG to verify circular avatar caching renders cleanly
    avatar_file = tmp_path / "avatar_beta.png"
    img = QImage(96, 96, QImage.Format.Format_ARGB32)
    img.fill(QColor("#38C998"))
    assert img.save(str(avatar_file))

    data_dir = tmp_path / "ch_phase2_appdata"
    events = EventListener()
    core = CoreClient(
        data_dir=data_dir,
        on_event=events.handle_ipc_event,
        on_disconnect=events.handle_disconnect,
        on_reconnect=events.handle_reconnect,
    )
    core.start()
    try:
        c1 = core.call("CREATE_CHANNEL", {"name": "Channel One", "url": "https://www.youtube.com/@one"})
        c2 = core.call("CREATE_CHANNEL", {"name": "Channel Two", "url": "https://www.youtube.com/@two"})

        # Sync rich Phase 2 metadata for both channels
        core.call(
            "UPDATE_BROWSER_PROFILE_AUTH",
            {
                "channel_id": c1["id"],
                "auth_status": "authenticated",
                "verified_channel_id": "UC_ONE_1111111111",
                "verified_channel_handle": "@one",
                "auth_message": "Verified",
                "avatar_cache_path": str(avatar_file),
                "subscriber_count": 2300,
                "video_count": 428,
                "total_views": 1_200_000,
                "channel_description": "Synced YouTube bio for channel one.",
                "metadata_synced_at": "2026-12-21T03:30:00+00:00",
            },
        )
        core.call(
            "UPDATE_BROWSER_PROFILE_AUTH",
            {
                "channel_id": c2["id"],
                "auth_status": "authenticated",
                "verified_channel_id": "UC_TWO_2222222222",
                "verified_channel_handle": "@two",
                "auth_message": "Verified",
                "subscriber_count": 1100,
                "video_count": 245,
                "total_views": 450_000,
                "metadata_synced_at": "2026-12-21T03:31:00+00:00",
            },
        )

        # Partial update without metadata must preserve previously cached values (COALESCE)
        core.call(
            "UPDATE_BROWSER_PROFILE_AUTH",
            {
                "channel_id": c1["id"],
                "auth_status": "authenticated",
                "auth_message": "Re-verified",
            },
        )
        ov_rows = {r["channel_id"]: r for r in core.call("GET_CHANNEL_MANAGEMENT_OVERVIEW", {})["channels"]}
        assert ov_rows[c1["id"]]["subscriber_count"] == 2300
        assert ov_rows[c1["id"]]["video_count"] == 428
        assert ov_rows[c1["id"]]["total_views"] == 1_200_000
        assert ov_rows[c1["id"]]["avatar_cache_path"] == str(avatar_file)
        assert ov_rows[c1["id"]]["channel_description"] == "Synced YouTube bio for channel one."

        page = ChannelsPage(core, lambda _m, _e=False: None, workers=MagicMock())
        qtbot.addWidget(page)
        page.resize(1380, 840)
        page.show()
        page.refresh()

        qtbot.waitUntil(
            lambda: len(page._channel_cards) == 2 and page._kpi_subscribers._value_lbl.text() == "3.4K",
            timeout=5000,
        )
        # Hero summary displays synced YouTube metrics for selected channel (Channel One)
        page._select_channel_by_id(c1["id"])
        assert page._insp_avatar._pixmap is not None
        assert page._hero_stat_comp["value"].text() == "2.3K"
        assert page._hero_stat_comp["label"].text() == "Subscribers"
        assert page._hero_stat_pend["value"].text() == "428"
        assert page._hero_stat_sched["value"].text() == "1.2M"
        assert page._an_yt_subs_lbl.text() == "2.3K"
        assert page._an_yt_videos_lbl.text() == "428"
        assert page._an_yt_views_lbl.text() == "1.2M"

        # Sort by Subscribers puts Channel One (2300) ahead of Channel Two (1100)
        idx_sub = page._sort_combo.findData("subscribers_desc")
        page._sort_combo.setCurrentIndex(idx_sub)
        assert [c["id"] for c in page._filtered_channels] == [c1["id"], c2["id"]]

        # Verify Batch Upload (QuickUploadPage) picks up the exact same channel avatar icon & pixmap
        from services import WorkerManager
        from ui.pages.quick_upload import QuickUploadPage
        from ytbs_workers.notifications import InMemoryNotificationSink
        from ytbs_workers.security import CredentialStore, InMemoryCredentialBackend

        reports_dir = data_dir / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        real_workers = WorkerManager(
            core,
            reports_dir,
            credential_store=CredentialStore(InMemoryCredentialBackend()),
            notification_adapter=InMemoryNotificationSink(),
        )
        try:
            qu_page = QuickUploadPage(core, real_workers, lambda _m, _e=False: None)
            qtbot.addWidget(qu_page)
            qu_page.refresh_channels_non_destructive()
            idx_c1 = qu_page.channel_combo.findData(c1["id"])
            assert idx_c1 >= 0
            assert not qu_page.channel_combo.itemIcon(idx_c1).isNull()
            assert not hasattr(qu_page, "_header_channel_combo")
            qu_page.channel_combo.setCurrentIndex(idx_c1)
            assert qu_page._channel_avatar_lbl.pixmap() is not None
            assert not qu_page._channel_avatar_lbl.pixmap().isNull()
            assert qu_page._channel_avatar_lbl.text() == ""
        finally:
            real_workers.shutdown()
    finally:
        core.stop()
