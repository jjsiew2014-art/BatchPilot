"""Unit and PySide6 live round-trip tests for Simplified Chinese localization (ui.i18n)."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui.components import EmptyStateWidget, OverrideBadge, StatPill, StatusBadge, _TimezoneComboBox
from ui.i18n import apply_language, get_language, normalize_language, tr
from ytbs_workers.scheduling import SYSTEM_TIMEZONE_SENTINEL


def test_i18n_normalize_and_tr_patterns() -> None:
    assert normalize_language(None) == "en"
    assert normalize_language("en") == "en"
    assert normalize_language("zh") == "zh_CN"
    assert normalize_language("zh-cn") == "zh_CN"
    assert normalize_language("zh_CN") == "zh_CN"
    assert normalize_language("简体中文") == "zh_CN"

    # In English mode tr() must be an exact pass-through
    apply_language("en")
    assert tr("Quick Upload") == "Quick Upload"

    try:
        assert apply_language("zh_CN") == "zh_CN"
        assert get_language() == "zh_CN"

        # Exact matches & glossary consistency
        assert tr("Dashboard") == "概览"
        assert tr("Quick Upload") == "快捷上传"
        assert tr("Channel Management") == "频道管理"
        assert tr("Settings") == "设置"
        assert tr("Rust Core Connected") == "核心引擎已连接"

        # Dashboard KPI & Quick Upload newly expanded entries
        assert tr("Videos") == "视频"
        assert tr("Imported library") == "已导入素材库"
        assert tr("Isolated profiles") == "独立浏览器配置"
        assert tr("Awaiting upload") == "等待上传执行"
        assert tr("Planned locally") == "本地定时计划"
        assert tr("Verified uploads") == "已核验上传"
        assert tr("Needs review") == "需人工检查"
        assert tr("Drafts:") == "草稿："
        assert tr("Scan Folder") == "扫描目录"
        assert tr("Your video queue is empty") == "待上传视频列表为空"
        assert tr("Select a video to inspect") == "请选择要查看的视频"
        assert tr("Batch Inherited") == "沿用批量设置"
        assert tr("Custom Overrides") == "已单独覆盖"

        # Dynamic patterns (Quick Upload summary + blocked validation)
        assert tr("Use System Timezone (UTC+08:00 · Asia/Shanghai)") == "跟随系统时区 (UTC+08:00 · Asia/Shanghai)"
        assert tr("5 channels · 12 videos") == "5 个频道 · 12 个视频"
        assert tr("3 / 10 selected") == "已选 3 / 10"
        assert (
            tr("0 video(s) · No channel · Individual TXT · Playlist: None · Not Made for Kids · Private")
            == "0 个视频 · 未选择频道 · 独立 TXT 文案 · 播放列表：无 · 非儿童内容 · 私享"
        )
        assert (
            tr("Blocked: Select an enabled target YouTube channel. · Select at least one video to upload.")
            == "存在阻塞项：请选择一个已启用的目标 YouTube 频道。 · 请至少勾选一个要上传的视频。"
        )
        assert (
            tr("Capacity: 2 slot(s)/day × 3 day(s) = 6 slots (fits 4 video(s)).")
            == "容量：每天 2 个时段 × 3 天 = 共 6 个时段（可容纳 4 个视频）。"
        )
        assert tr("Batch Uploading [2/5] · Demo Video — Uploading") == "正在批量上传 [2/5] · Demo Video — Uploading"
        assert tr("December 2026") == "2026年12月"

        # Brand names, user text, and lowercase backend enums stay untouched
        assert tr("BatchPilot") == "BatchPilot"
        assert tr("My Custom Channel Name") == "My Custom Channel Name"
        assert tr("private") == "private"
        assert tr("manual_confirmation") == "manual_confirmation"
    finally:
        apply_language("en")
        assert get_language() == "en"


def test_i18n_live_widget_roundtrip_en_zh_en(qtbot) -> None:
    app = QApplication.instance()
    assert app is not None
    apply_language("en", app)

    host = QWidget()
    qtbot.addWidget(host)
    lay = QVBoxLayout(host)

    lbl = QLabel("Quick Upload")
    btn = QPushButton("Start Batch Upload")
    edit = QLineEdit("User Typed Video Title")
    edit.setPlaceholderText("Search title or filename…")

    combo = QComboBox()
    combo.addItem("System", "system")
    combo.addItem("Light", "light")
    combo.addItem("Dark", "dark")

    # Machine enum combo must retain raw backend strings
    enum_combo = QComboBox()
    enum_combo.addItems(["private", "unlisted", "public"])

    table = QTableWidget(0, 2)
    table.setHorizontalHeaderLabels(["Channel Name", "Auth Status"])

    status_badge = StatusBadge("Connected", "authenticated")
    override_badge = OverrideBadge("3 Ready", "ready")
    stat_pill = StatPill("Thumbnails", 2)
    empty_state = EmptyStateWidget(
        "video",
        "Your video queue is empty",
        "Select and scan a video folder in the left panel to load videos, thumbnails, descriptions, and subtitles.",
    )
    tz_combo = _TimezoneComboBox()
    tz_combo.populate_timezones()
    tz_combo.set_timezone_value(SYSTEM_TIMEZONE_SENTINEL)

    for w in (lbl, btn, edit, combo, enum_combo, table, status_badge, override_badge, stat_pill, empty_state, tz_combo):
        lay.addWidget(w)

    host.show()
    try:
        # 1. Switch to Simplified Chinese
        assert apply_language("zh_CN", app) == "zh_CN"
        assert lbl.text() == "快捷上传"
        assert btn.text() == "开始批量上传"
        assert edit.placeholderText() == "搜索视频标题或文件名…"
        # Critical safety: QLineEdit user text must NEVER be altered
        assert edit.text() == "User Typed Video Title"
        assert combo.itemText(0) == "跟随系统"
        assert combo.itemText(1) == "浅色"
        assert combo.itemText(2) == "深色"
        assert combo.itemData(0) == "system"
        assert enum_combo.currentText() == "private"
        assert table.horizontalHeaderItem(0).text() == "频道名称"
        assert table.horizontalHeaderItem(1).text() == "登录状态"
        assert status_badge.text() == "已连接"
        assert override_badge.text() == "3 就绪"
        assert any(c.text() == "封面" for c in stat_pill.findChildren(QLabel))
        assert any(c.text() == "待上传视频列表为空" for c in empty_state.findChildren(QLabel))
        assert tz_combo.itemText(0).startswith("跟随系统时区 (")
        assert tz_combo.selected_timezone_value() == SYSTEM_TIMEZONE_SENTINEL

        # Dynamic QTableWidgetItem content safety
        table.setRowCount(1)
        table.setItem(0, 0, QTableWidgetItem("Quick Upload"))
        # User table cell text stays untouched while language stays zh_CN
        assert table.item(0, 0).text() == "Quick Upload"

        # 2. Switch back to English cleanly (lossless round-trip)
        assert apply_language("en", app) == "en"
        assert lbl.text() == "Quick Upload"
        assert btn.text() == "Start Batch Upload"
        assert edit.placeholderText() == "Search title or filename…"
        assert edit.text() == "User Typed Video Title"
        assert combo.itemText(0) == "System"
        assert combo.itemText(1) == "Light"
        assert combo.itemText(2) == "Dark"
        assert table.horizontalHeaderItem(0).text() == "Channel Name"
        assert table.horizontalHeaderItem(1).text() == "Auth Status"
        assert status_badge.text() == "Connected"
        assert override_badge.text() == "3 Ready"
        assert any(c.text() == "Thumbnails" for c in stat_pill.findChildren(QLabel))
        assert any(c.text() == "Your video queue is empty" for c in empty_state.findChildren(QLabel))
        assert tz_combo.itemText(0).startswith("Use System Timezone (")
        assert tz_combo.selected_timezone_value() == SYSTEM_TIMEZONE_SENTINEL
    finally:
        apply_language("en", app)


def test_video_library_caption_badges_cyan_none_and_matched_srt(qtbot, tmp_path) -> None:
    """Video Library shows cyan 'None' when uncaptioned and cyan 'Matched SRT found' when sibling .srt exists."""
    from pathlib import Path
    from ui.components.status_badge import badge_colors_for_status
    from ui.pages.video_library import _has_sibling_srt

    _, _, fg_none = badge_colors_for_status("none")
    _, _, fg_srt = badge_colors_for_status("matched_srt_found")
    assert fg_none == fg_srt and fg_none in ("#22D3EE", "#0E7490")

    v_no_cap = Path(tmp_path) / "Solo_Clip.mp4"
    v_no_cap.write_bytes(b"MP4")
    assert _has_sibling_srt(str(v_no_cap)) is False

    v_with_srt = Path(tmp_path) / "Concert_Live.mp4"
    v_with_srt.write_bytes(b"MP4")
    (Path(tmp_path) / "Concert_Live.en.srt").write_text(
        "1\n00:00:00,000 --> 00:00:02,000\nHello\n", encoding="utf-8"
    )
    assert _has_sibling_srt(str(v_with_srt)) is True

    apply_language("zh_CN")
    try:
        assert tr("None") == "无"
        assert tr("Matched SRT found") == "已匹配 SRT 字幕"
    finally:
        apply_language("en")


def test_video_preview_player_responsive_aspect_and_no_side_bars(qtbot, tmp_path) -> None:
    """_VideoPreviewPlayer scales viewport inside QScrollArea+QSplitter without clipping or distortion."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QFrame, QScrollArea, QSplitter
    from ui.pages.video_library import _VideoPreviewPlayer

    splitter = QSplitter(Qt.Orientation.Horizontal)
    qtbot.addWidget(splitter)
    left_dummy = QFrame()
    left_dummy.setMinimumWidth(360)

    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    host = QWidget()
    lay = QVBoxLayout(host)
    lay.setContentsMargins(14, 12, 14, 12)
    player = _VideoPreviewPlayer()
    lay.addWidget(player)
    lay.addStretch(1)
    scroll.setWidget(host)

    splitter.addWidget(left_dummy)
    splitter.addWidget(scroll)
    splitter.resize(1600, 960)
    splitter.setSizes([820, 780])
    splitter.show()
    qtbot.wait(40)

    player._set_aspect_ratio(1920, 1080)
    qtbot.wait(30)
    w_large = player._viewport_stack.width()
    h_large = player._viewport_stack.height()
    assert w_large >= 700
    assert abs(w_large - (player.width() - 2)) <= 2
    assert abs((w_large / h_large) - (16.0 / 9.0)) < 0.05

    # Drag splitter narrower: right QScrollArea MUST shrink player & viewport proportionally (never clip!)
    splitter.setSizes([1160, 440])
    qtbot.wait(40)
    w_small = player._viewport_stack.width()
    h_small = player._viewport_stack.height()
    assert w_small <= 440
    assert abs(w_small - (player.width() - 2)) <= 2
    assert h_small < h_large
    assert abs((w_small / h_small) - (16.0 / 9.0)) < 0.05

    # Drag splitter wider again: viewport enlarges smoothly back up
    splitter.setSizes([800, 800])
    qtbot.wait(40)
    w_regrown = player._viewport_stack.width()
    assert w_regrown >= 720
    assert abs(w_regrown - (player.width() - 2)) <= 2

    # Portrait video keeps 9:16 viewport ratio within height budget
    player._set_aspect_ratio(1080, 1920)
    qtbot.wait(30)
    assert player._viewport_stack.height() <= int(splitter.height() * 0.56) + 2
    assert player._viewport_stack.width() < player._viewport_stack.height()


def test_upload_queue_table_fills_fullscreen_width(qtbot, tmp_path) -> None:
    """UploadQueuePage._table fills entire viewport width without trailing blank space in maximized mode."""
    from PySide6.QtWidgets import QHeaderView
    from ui.pages.upload_queue import UploadQueuePage

    class _DummyCore:
        def call_async(self, *_a, **_kw) -> None:
            pass

    class _DummyWorkers:
        def get_browser_resource_snapshot(self) -> dict[str, int]:
            return {"active_uploads": 0, "max_concurrent_uploads": 1, "max_active_browsers": 2}

    page = UploadQueuePage(_DummyCore(), _DummyWorkers(), lambda *_a, **_kw: None)  # type: ignore[arg-type]
    qtbot.addWidget(page)
    page.resize(1680, 960)
    page.show()
    qtbot.wait(40)

    tbl = page._table
    hh = tbl.horizontalHeader()
    assert hh.stretchLastSection() is True
    assert hh.sectionResizeMode(1) == QHeaderView.ResizeMode.Stretch
    assert hh.sectionResizeMode(9) == QHeaderView.ResizeMode.Stretch
    total_col_w = sum(tbl.columnWidth(c) for c in range(tbl.columnCount()))
    assert abs(total_col_w - tbl.viewport().width()) <= 4
