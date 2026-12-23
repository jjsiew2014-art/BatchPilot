"""Step 1 (Prepare) builder: Video Source, Channel, Media Queue (List/Grid), Batch Settings, Video Inspector."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from ui.components import (
    AutoSizeStackedWidget,
    EmptyStateWidget,
    FlowLayout,
    OverrideBadge,
    SettingTileCard,
    StatPill,
    StatusBadge,
    VideoPreviewPlayer,
    make_divider,
    make_field_group,
    make_icon,
    make_vdivider,
)
from ui.i18n import tr

if TYPE_CHECKING:
    from ui.pages.quick_upload import QuickUploadPage


class _MediaQueueTable(QTableWidget):
    """QTableWidget giving Video File (thumbnail + filename + attribute) extra room over YouTube Title."""

    _MIN_VIDEO_COL = 240
    _MIN_TITLE_COL = 120

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.columnCount() < 9:
            return
        fixed = sum(self.columnWidth(c) for c in (0, 2, 3, 4, 5, 7, 8))
        avail = max(self._MIN_VIDEO_COL + self._MIN_TITLE_COL, self.viewport().width() - fixed - 2)
        extra = max(0, avail - (self._MIN_VIDEO_COL + self._MIN_TITLE_COL))
        vid_w = self._MIN_VIDEO_COL + int(extra * 0.55)
        ttl_w = avail - vid_w
        if self.columnWidth(1) != vid_w:
            self.setColumnWidth(1, vid_w)
        if self.columnWidth(6) != ttl_w:
            self.setColumnWidth(6, ttl_w)


def build_prepare_step(page: QuickUploadPage, subtitle_languages: list[tuple[str, str]]) -> QWidget:
    """Assemble Step 1 (Prepare): Left Asset Workspace (Source/Channel, Media Queue, Batch Settings) + Right Inspector."""
    step_w = QWidget()
    ws_lay = QHBoxLayout(step_w)
    ws_lay.setContentsMargins(16, 12, 16, 10)
    ws_lay.setSpacing(0)

    page._splitter = QSplitter(Qt.Orientation.Horizontal)
    page._splitter.setObjectName("QuickUploadSplitter")
    page._splitter.setChildrenCollapsible(False)
    page._splitter.setHandleWidth(6)

    # --- Left Column: Source + Channel, Media Queue, Batch Settings Tiles ---
    left_scroll = QScrollArea()
    left_scroll.setWidgetResizable(True)
    left_scroll.setFrameShape(QFrame.Shape.NoFrame)
    left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    left_scroll.setMinimumWidth(520)
    page._left_scroll = left_scroll

    left_host = QWidget()
    left_host.setObjectName("QuickScrollHost")
    left_host.setMinimumWidth(0)
    left_lay = QVBoxLayout(left_host)
    left_lay.setContentsMargins(0, 0, 8, 12)
    left_lay.setSpacing(12)

    # Row 1: Top Dual Cards (Video Source | Channel)
    top_cards_row = QHBoxLayout()
    top_cards_row.setContentsMargins(0, 0, 0, 0)
    top_cards_row.setSpacing(12)
    _build_video_source_card(page, top_cards_row)
    _build_channel_card(page, top_cards_row)
    left_lay.addLayout(top_cards_row)

    # Row 2: Media Queue Centerpiece (List / Grid + Search / Filter / Sort)
    _build_media_queue_card(page, left_lay)

    # Row 3: Batch Settings Collapsible Tile Drawer
    _build_batch_settings_card(page, left_lay, subtitle_languages)

    left_scroll.setWidget(left_host)

    # --- Right Column: Docked Tabbed Video Inspector ---
    right_scroll = QScrollArea()
    right_scroll.setWidgetResizable(True)
    right_scroll.setFrameShape(QFrame.Shape.NoFrame)
    right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    right_scroll.setMinimumWidth(340)
    page._right_scroll = right_scroll

    right_host = QWidget()
    right_host.setObjectName("QuickScrollHost")
    right_host.setMinimumWidth(0)
    right_lay = QVBoxLayout(right_host)
    right_lay.setContentsMargins(8, 0, 10, 12)
    right_lay.setSpacing(12)

    _build_video_inspector_card(page, right_lay, subtitle_languages)
    right_lay.addStretch(1)
    right_scroll.setWidget(right_host)

    page._splitter.addWidget(left_scroll)
    page._splitter.addWidget(right_scroll)
    page._splitter.setStretchFactor(0, 68)
    page._splitter.setStretchFactor(1, 32)
    ws_lay.addWidget(page._splitter)
    return step_w


def _build_video_source_card(page: QuickUploadPage, parent_row: QHBoxLayout) -> None:
    card = QFrame()
    card.setObjectName("QuickSectionCard")
    page._source_card = card
    lay = QVBoxLayout(card)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(9)

    hdr = QHBoxLayout()
    hdr.setSpacing(8)
    icon_lbl = QLabel()
    icon_lbl.setPixmap(make_icon("folder", "#8E95FF", 15).pixmap(15, 15))
    ttl = QLabel("Video Source")
    ttl.setObjectName("SectionTitle")
    page._scan_summary_badge = QLabel("No folder")
    page._scan_summary_badge.setObjectName("ChipBadge")
    hdr.addWidget(icon_lbl)
    hdr.addWidget(ttl)
    hdr.addStretch(1)
    hdr.addWidget(page._scan_summary_badge)
    lay.addLayout(hdr)

    row1 = QHBoxLayout()
    row1.setSpacing(6)
    page.folder_path_edit = QLineEdit()
    page.folder_path_edit.setPlaceholderText("Select or paste a folder path (subfolders scanned)…")
    page.folder_path_edit.textChanged.connect(lambda _t: page._update_folder_action_hierarchy())
    page.choose_folder_btn = QPushButton("Browse")
    page.choose_folder_btn.setObjectName("SecondaryButton")
    page.choose_folder_btn.setIcon(make_icon("folder", "#CBD5E1", 14))
    page.choose_folder_btn.clicked.connect(page._browse_folder)

    page.scan_btn = QPushButton("Scan")
    page.scan_btn.setObjectName("PrimaryButton")
    page.scan_btn.setIcon(make_icon("scan", "#FFFFFF", 14))
    page.scan_btn.clicked.connect(lambda: page.scan_folder_async())

    page.rescan_btn = QPushButton()
    page.rescan_btn.setObjectName("IconToolBtn")
    page.rescan_btn.setIcon(make_icon("refresh", "#CBD5E1", 14))
    page.rescan_btn.setToolTip("Rescan current folder")
    page.rescan_btn.clicked.connect(lambda: page.scan_folder_async())

    page.clear_folder_btn = QPushButton()
    page.clear_folder_btn.setObjectName("DangerGhostButton")
    page.clear_folder_btn.setIcon(make_icon("close", "#A3B0C2", 13))
    page.clear_folder_btn.setToolTip("Clear scanned folder and queue")
    page.clear_folder_btn.clicked.connect(page._clear_folder)

    row1.addWidget(page.folder_path_edit, 1)
    row1.addWidget(page.choose_folder_btn)
    row1.addWidget(page.scan_btn)
    row1.addWidget(page.rescan_btn)
    row1.addWidget(page.clear_folder_btn)
    lay.addLayout(row1)

    page._scan_progress = QProgressBar()
    page._scan_progress.setRange(0, 1)
    page._scan_progress.setValue(0)
    page._scan_progress.setVisible(False)
    lay.addWidget(page._scan_progress)

    # Compact empty hint
    page._folder_empty_hint = QFrame()
    page._folder_empty_hint.setObjectName("SubtleGroup")
    eh_lay = QHBoxLayout(page._folder_empty_hint)
    eh_lay.setContentsMargins(10, 7, 10, 7)
    eh_lay.setSpacing(8)
    eh_icon = QLabel()
    eh_icon.setPixmap(make_icon("folder", "#8B95A5", 14).pixmap(14, 14))
    eh_txt = QLabel(
        "Choose a folder with your videos. Thumbnails, .txt descriptions, and .srt subtitles match automatically."
    )
    eh_txt.setWordWrap(True)
    eh_txt.setStyleSheet("font-size: 11px; color: #8B95A5;")
    eh_lay.addWidget(eh_icon, 0, Qt.AlignmentFlag.AlignTop)
    eh_lay.addWidget(eh_txt, 1)
    lay.addWidget(page._folder_empty_hint)

    # Post-scan compact 3x2 StatPills grid
    page._folder_stats_grid_host = QWidget()
    sg_lay = QGridLayout(page._folder_stats_grid_host)
    sg_lay.setContentsMargins(0, 0, 0, 0)
    sg_lay.setSpacing(6)
    page._stat_videos = StatPill("Videos", 0)
    page._stat_thumbs = StatPill("Thumbnails", 0)
    page._stat_txt = StatPill("TXT", 0)
    page._stat_srt = StatPill("SRT", 0)
    page._stat_dups = StatPill("Duplicates", 0)
    page._stat_warns = StatPill("Warnings", 0)
    for idx, pill in enumerate(
        (
            page._stat_videos,
            page._stat_dups,
            page._stat_warns,
            page._stat_thumbs,
            page._stat_txt,
            page._stat_srt,
        )
    ):
        sg_lay.addWidget(pill, idx // 3, idx % 3)
    page._folder_stats_grid_host.setVisible(False)
    lay.addWidget(page._folder_stats_grid_host)

    page._scan_chips_label = QLabel("")
    page._scan_chips_label.setObjectName("MetaText")
    page._scan_chips_label.setWordWrap(True)
    page._scan_chips_label.setVisible(False)
    lay.addWidget(page._scan_chips_label)

    lay.addStretch(1)
    page._update_folder_action_hierarchy()
    parent_row.addWidget(card, 54)


def _build_channel_card(page: QuickUploadPage, parent_row: QHBoxLayout) -> None:
    card = QFrame()
    card.setObjectName("QuickSectionCard")
    page._channel_card = card
    lay = QVBoxLayout(card)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(9)

    hdr = QHBoxLayout()
    hdr.setSpacing(8)
    icon_lbl = QLabel()
    icon_lbl.setPixmap(make_icon("nav_channels", "#38C998", 15).pixmap(15, 15))
    ttl = QLabel("Channel")
    ttl.setObjectName("SectionTitle")
    page._channel_auth_badge = StatusBadge("No Channel", "pending")
    hdr.addWidget(icon_lbl)
    hdr.addWidget(ttl)
    hdr.addStretch(1)
    hdr.addWidget(page._channel_auth_badge)
    lay.addLayout(hdr)

    page._channel_search_edit = QLineEdit()
    page._channel_search_edit.setPlaceholderText("Filter channels…")
    page._channel_search_edit.textChanged.connect(page._filter_channels_combo)
    page._channel_search_edit.setVisible(False)
    lay.addWidget(page._channel_search_edit)

    row = QHBoxLayout()
    row.setSpacing(8)
    page._channel_avatar_lbl = QLabel("YT")
    page._channel_avatar_lbl.setFixedSize(34, 34)
    page._channel_avatar_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    page._channel_avatar_lbl.setStyleSheet(
        "background-color: #1D2340; border: 1px solid #3A4580; color: #C7D2FE; "
        "border-radius: 17px; font-size: 12px; font-weight: 700;"
    )

    page.channel_combo = QComboBox()
    page.channel_combo.currentIndexChanged.connect(page._on_channel_changed)

    page._refresh_channels_btn = QPushButton("Reload")
    page._refresh_channels_btn.setObjectName("SecondaryButton")
    page._refresh_channels_btn.setIcon(make_icon("refresh", "#CBD5E1", 14))
    page._refresh_channels_btn.setToolTip("Reload channel list and authentication state")
    page._refresh_channels_btn.clicked.connect(page.refresh_channels_non_destructive)

    row.addWidget(page._channel_avatar_lbl)
    row.addWidget(page.channel_combo, 1)
    row.addWidget(page._refresh_channels_btn)
    lay.addLayout(row)

    page._channel_meta_label = QLabel(
        "Select a configured YouTube channel to load playlists, templates, and defaults."
    )
    page._channel_meta_label.setWordWrap(True)
    page._channel_meta_label.setObjectName("MetaText")
    lay.addWidget(page._channel_meta_label)

    # Conditional Auth Warning Banner
    page._auth_warning_banner = QFrame()
    page._auth_warning_banner.setObjectName("AuthWarningBanner")
    aw_lay = QVBoxLayout(page._auth_warning_banner)
    aw_lay.setContentsMargins(10, 7, 10, 7)
    aw_lay.setSpacing(6)
    page._auth_warning_text = QLabel(
        "Channel browser profile is not verified yet. Sign in and verify identity before uploading."
    )
    page._auth_warning_text.setWordWrap(True)
    page._auth_warning_text.setStyleSheet("color: #F5C77E; font-size: 11px;")
    aw_btns = QHBoxLayout()
    aw_btns.setSpacing(6)
    page.open_login_btn = QPushButton("Open Browser Login")
    page.open_login_btn.setObjectName("SecondaryButton")
    page.open_login_btn.clicked.connect(page._open_channel_login)
    page.verify_identity_btn = QPushButton("Verify Identity")
    page.verify_identity_btn.setObjectName("SecondaryButton")
    page.verify_identity_btn.clicked.connect(page._verify_channel_identity)
    aw_btns.addWidget(page.open_login_btn)
    aw_btns.addWidget(page.verify_identity_btn)
    aw_btns.addStretch(1)
    aw_lay.addWidget(page._auth_warning_text)
    aw_lay.addLayout(aw_btns)
    page._auth_warning_banner.setVisible(False)
    lay.addWidget(page._auth_warning_banner)

    lay.addStretch(1)
    parent_row.addWidget(card, 46)


def _build_media_queue_card(page: QuickUploadPage, parent_lay: QVBoxLayout) -> None:
    card = QFrame()
    card.setObjectName("QueueCard")
    page._media_queue_card = card
    lay = QVBoxLayout(card)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(10)

    hdr = QHBoxLayout()
    hdr.setSpacing(8)
    ic_lbl = QLabel()
    ic_lbl.setPixmap(make_icon("video", "#8E95FF", 15).pixmap(15, 15))
    ttl = QLabel("Media Queue")
    ttl.setObjectName("SectionTitle")
    page._table_count_label = QLabel("0 / 0 selected")
    page._table_count_label.setObjectName("ChipBadge")
    page._queue_ready_pill = OverrideBadge("0 Ready", "ready")
    page._queue_warn_pill = OverrideBadge("0 Attention", "warning")
    page._queue_warn_pill.setVisible(False)

    page.queue_list_view_btn = QPushButton()
    page.queue_list_view_btn.setObjectName("ViewSegBtn")
    page.queue_list_view_btn.setProperty("active", True)
    page.queue_list_view_btn.setIcon(make_icon("list", "#CBD5E1", 14))
    page.queue_list_view_btn.setToolTip("List View")
    page.queue_list_view_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    page.queue_list_view_btn.clicked.connect(lambda: page._set_queue_view_mode("list"))

    page.queue_grid_view_btn = QPushButton()
    page.queue_grid_view_btn.setObjectName("ViewSegBtn")
    page.queue_grid_view_btn.setProperty("active", False)
    page.queue_grid_view_btn.setIcon(make_icon("grid", "#CBD5E1", 14))
    page.queue_grid_view_btn.setToolTip("Grid View")
    page.queue_grid_view_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    page.queue_grid_view_btn.clicked.connect(lambda: page._set_queue_view_mode("grid"))

    hdr.addWidget(ic_lbl)
    hdr.addWidget(ttl)
    hdr.addWidget(page._table_count_label)
    hdr.addWidget(page._queue_ready_pill)
    hdr.addWidget(page._queue_warn_pill)
    hdr.addStretch(1)
    hdr.addWidget(page.queue_list_view_btn)
    hdr.addWidget(page.queue_grid_view_btn)
    lay.addLayout(hdr)

    # Frame.io Toolbar Row 1: Search + Filter + Sort
    tbar1 = QHBoxLayout()
    tbar1.setSpacing(6)

    page.queue_search_edit = QLineEdit()
    page.queue_search_edit.setPlaceholderText("Search videos…")
    page.queue_search_edit.setClearButtonEnabled(True)
    page.queue_search_edit.addAction(make_icon("search", "#8B95A5", 13), QLineEdit.ActionPosition.LeadingPosition)
    page.queue_search_edit.setMinimumWidth(140)
    page.queue_search_edit.setMaximumWidth(280)
    page.queue_search_edit.textChanged.connect(lambda _t: page._refresh_batch_table())

    page.queue_filter_combo = QComboBox()
    page.queue_filter_combo.setMinimumWidth(130)
    page.queue_filter_combo.addItem("Filter: All", "all")
    page.queue_filter_combo.addItem("Ready", "ready")
    page.queue_filter_combo.addItem("Attention", "attention")
    page.queue_filter_combo.addItem("Duplicates", "duplicate")
    page.queue_filter_combo.addItem("Selected", "selected")
    page.queue_filter_combo.addItem("Excluded", "excluded")
    page.queue_filter_combo.currentIndexChanged.connect(lambda _i: page._refresh_batch_table())

    page.queue_sort_combo = QComboBox()
    page.queue_sort_combo.setMinimumWidth(180)
    page.queue_sort_combo.addItem("Sort: Queue Order", "default")
    page.queue_sort_combo.addItem("Filename (A–Z)", "filename")
    page.queue_sort_combo.addItem("Title (A–Z)", "title")
    page.queue_sort_combo.addItem("Size (Largest)", "size_desc")
    page.queue_sort_combo.addItem("Status", "status")
    page.queue_sort_combo.currentIndexChanged.connect(lambda _i: page._on_queue_sort_changed())

    tbar1.addWidget(page.queue_search_edit, 3)
    tbar1.addWidget(page.queue_filter_combo, 2)
    tbar1.addWidget(page.queue_sort_combo, 2)
    lay.addLayout(tbar1)

    # Frame.io Toolbar Row 2: Selection, Ordering, Batch Rename, Remove
    tbar = QHBoxLayout()
    tbar.setSpacing(6)

    page.select_all_btn = QPushButton("Select All")
    page.select_all_btn.setObjectName("GhostButton")
    page.select_all_btn.setIcon(make_icon("check_all", "#CBD5E1", 13))
    page.select_all_btn.clicked.connect(lambda: page._set_all_selected(True))

    page.deselect_all_btn = QPushButton("Deselect")
    page.deselect_all_btn.setObjectName("GhostButton")
    page.deselect_all_btn.setIcon(make_icon("uncheck_all", "#A3B0C2", 13))
    page.deselect_all_btn.clicked.connect(lambda: page._set_all_selected(False))

    page.move_up_btn = QPushButton()
    page.move_up_btn.setObjectName("IconToolBtn")
    page.move_up_btn.setIcon(make_icon("arrow_up", "#CBD5E1", 13))
    page.move_up_btn.setToolTip("Move focused video up")
    page.move_up_btn.setAccessibleName("Move Up")
    page.move_up_btn.clicked.connect(lambda: page._move_focused_item(-1))

    page.move_down_btn = QPushButton()
    page.move_down_btn.setObjectName("IconToolBtn")
    page.move_down_btn.setIcon(make_icon("arrow_down", "#CBD5E1", 13))
    page.move_down_btn.setToolTip("Move focused video down")
    page.move_down_btn.setAccessibleName("Move Down")
    page.move_down_btn.clicked.connect(lambda: page._move_focused_item(1))

    page.batch_rename_btn = QPushButton("Batch Rename")
    page.batch_rename_btn.setObjectName("SecondaryButton")
    page.batch_rename_btn.setIcon(make_icon("rename", "#CBD5E1", 13))
    page.batch_rename_btn.clicked.connect(page._open_batch_rename_dialog)

    page.remove_item_btn = QPushButton("Remove")
    page.remove_item_btn.setObjectName("DangerGhostButton")
    page.remove_item_btn.setIcon(make_icon("trash", "#F16D75", 13))
    page.remove_item_btn.setToolTip("Remove focused video from this upload batch")
    page.remove_item_btn.clicked.connect(page._remove_focused_item)

    tbar.addWidget(page.select_all_btn)
    tbar.addWidget(page.deselect_all_btn)
    tbar.addWidget(make_vdivider())
    tbar.addWidget(page.move_up_btn)
    tbar.addWidget(page.move_down_btn)
    tbar.addWidget(page.batch_rename_btn)
    tbar.addStretch(1)
    tbar.addWidget(page.remove_item_btn)
    lay.addLayout(tbar)

    # Stack: Empty State (0) | List Table (1) | Grid Wall (2)
    page._queue_stack = QStackedWidget()
    page._queue_empty_state = EmptyStateWidget(
        "video",
        "Your media queue is empty",
        "Select and scan a video folder above to load videos, thumbnails, descriptions, and subtitles.",
        action_text="Choose Video Folder",
        on_action=page._browse_folder,
        compact=False,
    )
    page._queue_stack.addWidget(page._queue_empty_state)

    page.preview_table = _MediaQueueTable(0, 9)
    page.preview_table.setObjectName("VideoQueueTable")
    page.preview_table.setShowGrid(False)
    page.preview_table.setWordWrap(False)
    page.preview_table.setAlternatingRowColors(True)
    page.preview_table.verticalHeader().setVisible(False)
    page.preview_table.verticalHeader().setDefaultSectionSize(60)
    page.preview_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    page.preview_table.setHorizontalHeaderLabels(
        ["", "Video File", "Size", "Duration", "Description", "Subtitles", "YouTube Title", "Status", ""]
    )
    hh = page.preview_table.horizontalHeader()
    hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    hh.setStretchLastSection(False)
    hh.setMinimumSectionSize(28)
    hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
    hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
    hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
    hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
    hh.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
    hh.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
    hh.setSectionResizeMode(6, QHeaderView.ResizeMode.Interactive)
    hh.setSectionResizeMode(7, QHeaderView.ResizeMode.Fixed)
    hh.setSectionResizeMode(8, QHeaderView.ResizeMode.Fixed)
    page.preview_table.setColumnWidth(0, 30)
    page.preview_table.setColumnWidth(1, 248)
    page.preview_table.setColumnWidth(2, 78)
    page.preview_table.setColumnWidth(3, 74)
    page.preview_table.setColumnWidth(4, 86)
    page.preview_table.setColumnWidth(5, 76)
    page.preview_table.setColumnWidth(6, 160)
    page.preview_table.setColumnWidth(7, 98)
    page.preview_table.setColumnWidth(8, 34)
    page.preview_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    page.preview_table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
    page.preview_table.setMinimumHeight(215)
    page.preview_table.currentCellChanged.connect(page._on_table_row_focused)
    page._queue_stack.addWidget(page.preview_table)

    # Grid View Container (index 2)
    page.queue_grid_scroll = QScrollArea()
    page.queue_grid_scroll.setWidgetResizable(True)
    page.queue_grid_scroll.setFrameShape(QFrame.Shape.NoFrame)
    page.queue_grid_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    page.queue_grid_scroll.setMinimumHeight(215)
    grid_host = QWidget()
    grid_host.setObjectName("QuickScrollHost")
    page._queue_grid_flow = FlowLayout(grid_host, margin=4, h_spacing=10, v_spacing=10)
    page.queue_grid_scroll.setWidget(grid_host)
    page._queue_stack.addWidget(page.queue_grid_scroll)

    lay.addWidget(page._queue_stack)
    parent_lay.addWidget(card, 1)
    page._update_queue_toolbar_state()


def _build_batch_settings_card(
    page: QuickUploadPage,
    parent_lay: QVBoxLayout,
    subtitle_languages: list[tuple[str, str]],
) -> None:
    card = QFrame()
    card.setObjectName("QuickSectionCard")
    page._batch_settings_card = card
    lay = QVBoxLayout(card)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(10)

    hdr = QHBoxLayout()
    hdr.setSpacing(8)
    ic_lbl = QLabel()
    ic_lbl.setPixmap(make_icon("sliders", "#8E95FF", 15).pixmap(15, 15))
    title_col = QVBoxLayout()
    title_col.setContentsMargins(0, 0, 0, 0)
    title_col.setSpacing(1)
    ttl = QLabel("Batch Settings")
    ttl.setObjectName("SectionTitle")
    sub = QLabel("Default settings for all videos (click any tile to configure or override per video)")
    sub.setObjectName("MetaText")
    title_col.addWidget(ttl)
    title_col.addWidget(sub)

    page._batch_settings_badge = OverrideBadge("Defaults Active", "ready")
    page._batch_settings_collapse_btn = QPushButton()
    page._batch_settings_collapse_btn.setObjectName("GhostButton")
    page._batch_settings_collapse_btn.setFixedSize(26, 26)
    page._batch_settings_collapse_btn.setIcon(make_icon("chevron_down", "#A3B0C2", 14))
    page._batch_settings_collapse_btn.setToolTip("Collapse or expand Batch Settings drawer")
    page._batch_settings_collapse_btn.clicked.connect(page._toggle_batch_settings_collapse)

    hdr.addWidget(ic_lbl, 0, Qt.AlignmentFlag.AlignTop)
    hdr.addLayout(title_col, 1)
    hdr.addWidget(page._batch_settings_badge)
    hdr.addWidget(page._batch_settings_collapse_btn)
    lay.addLayout(hdr)

    # 3x2 Setting Tiles Grid
    tiles_grid = QGridLayout()
    tiles_grid.setContentsMargins(0, 0, 0, 0)
    tiles_grid.setSpacing(8)

    tile_defs = [
        ("description", "nav_template", "Description", "None"),
        ("playlist", "playlist", "Playlist", "None"),
        ("tags", "tag", "Tags", "0 Tags"),
        ("audience", "users", "Audience", "Not for Kids"),
        ("subtitles", "subtitles", "Subtitles", "Off"),
        ("more", "sparkles", "More Settings", "Script · 5–10s"),
    ]
    page._setting_tiles: dict[str, SettingTileCard] = {}
    for idx, (key, icon_name, t_title, t_sum) in enumerate(tile_defs):
        tile = SettingTileCard(key, icon_name, t_title, t_sum)
        tile.clicked.connect(page.open_batch_setting)
        tiles_grid.addWidget(tile, idx // 3, idx % 3)
        page._setting_tiles[key] = tile
    lay.addLayout(tiles_grid)

    # Inline Expandable Drawer (AutoSizeStackedWidget with 6 compact pages)
    page._batch_settings_drawer = QFrame()
    page._batch_settings_drawer.setObjectName("BatchSettingsDrawer")
    page._batch_settings_drawer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
    drawer_lay = QVBoxLayout(page._batch_settings_drawer)
    drawer_lay.setContentsMargins(14, 10, 14, 12)
    drawer_lay.setSpacing(8)

    drawer_hdr = QHBoxLayout()
    drawer_hdr.setSpacing(8)
    page._batch_drawer_title = QLabel("Description Settings")
    page._batch_drawer_title.setObjectName("SubSectionTitle")
    close_drawer_btn = QPushButton()
    close_drawer_btn.setObjectName("GhostButton")
    close_drawer_btn.setFixedSize(24, 24)
    close_drawer_btn.setIcon(make_icon("chevron_up", "#A3B0C2", 13))
    close_drawer_btn.setToolTip("Collapse drawer")
    close_drawer_btn.clicked.connect(lambda: page.open_batch_setting(None))
    drawer_hdr.addWidget(page._batch_drawer_title)
    drawer_hdr.addStretch(1)
    drawer_hdr.addWidget(close_drawer_btn)
    drawer_lay.addLayout(drawer_hdr)
    drawer_lay.addWidget(make_divider())

    page._batch_settings_stack = AutoSizeStackedWidget()
    page._batch_settings_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    page._batch_drawer_order = ["description", "playlist", "tags", "audience", "subtitles", "more"]
    page._batch_settings_stack.addWidget(_build_drawer_description(page))
    page._batch_settings_stack.addWidget(_build_drawer_playlist(page))
    page._batch_settings_stack.addWidget(_build_drawer_tags(page))
    page._batch_settings_stack.addWidget(_build_drawer_audience(page))
    page._batch_settings_stack.addWidget(_build_drawer_subtitles(page))
    page._batch_settings_stack.addWidget(_build_drawer_more(page, subtitle_languages))
    drawer_lay.addWidget(page._batch_settings_stack)

    page._batch_settings_drawer.setVisible(False)
    page._active_batch_setting_key: str | None = None
    lay.addWidget(page._batch_settings_drawer)

    parent_lay.addWidget(card)


def _fix_chip_size(chip: QLabel) -> QLabel:
    """Prevent QLabel ChipBadge pills from ever stretching vertically inside layouts."""
    chip.setObjectName("ChipBadge")
    chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
    chip.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    return chip


def _build_drawer_description(page: QuickUploadPage) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 2, 0, 0)
    lay.setSpacing(8)

    hdr_row = QHBoxLayout()
    hdr_row.setSpacing(8)
    desc_prompt = QLabel("Choose how video descriptions are populated:")
    desc_prompt.setObjectName("FieldLabel")
    page._desc_status_chip = _fix_chip_size(QLabel("None"))
    hdr_row.addWidget(desc_prompt)
    hdr_row.addStretch(1)
    hdr_row.addWidget(page._desc_status_chip, 0, Qt.AlignmentFlag.AlignVCenter)
    lay.addLayout(hdr_row)

    # Equal-width 3-button row (preserving y/x/width invariants)
    mode_row = QHBoxLayout()
    mode_row.setContentsMargins(0, 0, 0, 0)
    mode_row.setSpacing(6)
    page.desc_mode_none = QRadioButton("None")
    page.desc_mode_template = QRadioButton("Description Template")
    page.desc_mode_txt = QRadioButton("Individual TXT")
    page.desc_mode_none.setChecked(True)
    page._desc_mode_group = QButtonGroup(page)
    for rb in (page.desc_mode_none, page.desc_mode_template, page.desc_mode_txt):
        page._style_segmented_radio(rb)
        rb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        page._desc_mode_group.addButton(rb)
        rb.toggled.connect(page._on_description_config_changed)
        mode_row.addWidget(rb, 1)
    lay.addLayout(mode_row)

    # Missing TXT Warning Strip
    page._txt_warning_bar = QFrame()
    page._txt_warning_bar.setObjectName("SimBanner")
    tw_lay = QVBoxLayout(page._txt_warning_bar)
    tw_lay.setContentsMargins(10, 8, 10, 8)
    tw_lay.setSpacing(6)
    page._txt_warning_label = QLabel("")
    page._txt_warning_label.setObjectName("SimBannerText")
    page._txt_warning_label.setWordWrap(True)
    tw_btns = QHBoxLayout()
    tw_btns.setSpacing(6)
    page._use_tpl_missing_btn = QPushButton("Fill Missing with Template")
    page._use_tpl_missing_btn.setObjectName("SecondaryButton")
    page._use_tpl_missing_btn.clicked.connect(page._fill_missing_txt_with_template)
    page._exclude_missing_txt_btn = QPushButton("Exclude Missing TXT")
    page._exclude_missing_txt_btn.setObjectName("GhostButton")
    page._exclude_missing_txt_btn.clicked.connect(page._exclude_missing_txt_items)
    tw_btns.addWidget(page._use_tpl_missing_btn)
    tw_btns.addWidget(page._exclude_missing_txt_btn)
    tw_btns.addStretch(1)
    tw_lay.addWidget(page._txt_warning_label)
    tw_lay.addLayout(tw_btns)
    page._txt_warning_bar.setVisible(False)
    lay.addWidget(page._txt_warning_bar)

    # Contextual Individual TXT Preview Panel
    page._txt_panel = QFrame()
    page._txt_panel.setObjectName("SubtleGroup")
    txt_lay = QVBoxLayout(page._txt_panel)
    txt_lay.setContentsMargins(10, 8, 10, 8)
    txt_lay.setSpacing(6)
    txt_lbl = QLabel("Matched TXT Description Preview")
    txt_lbl.setObjectName("FieldLabel")
    txt_lay.addWidget(txt_lbl)
    page.txt_preview = QPlainTextEdit()
    page.txt_preview.setReadOnly(True)
    page.txt_preview.setMinimumHeight(104)
    page.txt_preview.setMaximumHeight(165)
    page.txt_preview.setPlaceholderText("Matched .txt description preview for the selected video…")
    txt_lay.addWidget(page.txt_preview)
    lay.addWidget(page._txt_panel)
    page._txt_panel.setVisible(False)

    # Contextual Template Panel
    page._tpl_panel = QFrame()
    page._tpl_panel.setObjectName("SubtleGroup")
    tpl_lay = QVBoxLayout(page._tpl_panel)
    tpl_lay.setContentsMargins(10, 8, 10, 8)
    tpl_lay.setSpacing(8)

    page.template_combo = QComboBox()
    page.template_combo.currentIndexChanged.connect(page._on_description_config_changed)
    tpl_lay.addWidget(make_field_group("Active Template", page.template_combo))

    tpl_btns = QHBoxLayout()
    tpl_btns.setSpacing(6)
    page.apply_tpl_all_btn = QPushButton("Apply to All")
    page.apply_tpl_all_btn.setObjectName("SecondaryButton")
    page.apply_tpl_all_btn.clicked.connect(page._apply_template_to_all)
    page.reset_desc_overrides_btn = QPushButton("Reset Overrides")
    page.reset_desc_overrides_btn.setObjectName("GhostButton")
    page.reset_desc_overrides_btn.clicked.connect(page._reset_description_overrides)
    page.edit_tpl_btn = QPushButton("Edit Template")
    page.edit_tpl_btn.setObjectName("GhostButton")
    page.edit_tpl_btn.clicked.connect(page._open_template_editor)
    tpl_btns.addWidget(page.apply_tpl_all_btn)
    tpl_btns.addWidget(page.reset_desc_overrides_btn)
    tpl_btns.addStretch(1)
    tpl_btns.addWidget(page.edit_tpl_btn)
    tpl_lay.addLayout(tpl_btns)

    page.template_preview = QPlainTextEdit()
    page.template_preview.setReadOnly(True)
    page.template_preview.setMinimumHeight(104)
    page.template_preview.setMaximumHeight(165)
    page.template_preview.setPlaceholderText("Rendered description preview for the selected video…")
    tpl_lay.addWidget(page.template_preview)
    page._tpl_panel.setVisible(False)
    lay.addWidget(page._tpl_panel)

    return w


def _build_drawer_playlist(page: QuickUploadPage) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 2, 0, 0)
    lay.setSpacing(8)

    hdr_row = QHBoxLayout()
    hdr_row.setSpacing(8)
    pl_prompt = QLabel("Assign playlists from the connected YouTube channel:")
    pl_prompt.setObjectName("FieldLabel")
    page._playlist_preview_chip = _fix_chip_size(QLabel("None"))
    hdr_row.addWidget(pl_prompt)
    hdr_row.addStretch(1)
    hdr_row.addWidget(page._playlist_preview_chip, 0, Qt.AlignmentFlag.AlignVCenter)
    lay.addLayout(hdr_row)

    page.playlist_dropdown_btn = QPushButton()
    page.playlist_dropdown_btn.setObjectName("PlaylistDropdownTrigger")
    page.playlist_dropdown_btn.setFixedHeight(36)
    page.playlist_dropdown_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    page.playlist_dropdown_btn.clicked.connect(page._toggle_playlist_dropdown_popup)
    trg_lay = QHBoxLayout(page.playlist_dropdown_btn)
    trg_lay.setContentsMargins(12, 0, 10, 0)
    trg_lay.setSpacing(8)
    page._playlist_trigger_lbl = QLabel(tr("Select"))
    page._playlist_trigger_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    page._playlist_trigger_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    page._playlist_trigger_arrow = QLabel()
    page._playlist_trigger_arrow.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    page._playlist_trigger_arrow.setPixmap(make_icon("chevron_down", "#CBD5E1", 14).pixmap(14, 14))
    trg_lay.addWidget(page._playlist_trigger_lbl, 1)
    trg_lay.addWidget(page._playlist_trigger_arrow, 0, Qt.AlignmentFlag.AlignVCenter)
    lay.addWidget(page.playlist_dropdown_btn)

    # Floating YouTube Studio-style multi-select dropdown popup
    page._playlist_popup = QFrame(page, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
    page._playlist_popup.setObjectName("PlaylistDropdownPopup")
    pop_lay = QVBoxLayout(page._playlist_popup)
    pop_lay.setContentsMargins(12, 12, 12, 10)
    pop_lay.setSpacing(8)

    page._playlist_search_edit = QLineEdit()
    page._playlist_search_edit.setObjectName("PlaylistPopupSearch")
    page._playlist_search_edit.setPlaceholderText("Search for a playlist")
    page._playlist_search_edit.setClearButtonEnabled(True)
    page._playlist_search_edit.addAction(make_icon("search", "#94A3B8", 14), QLineEdit.ActionPosition.LeadingPosition)
    page._playlist_search_edit.textChanged.connect(page._filter_playlists_combo)
    pop_lay.addWidget(page._playlist_search_edit)

    page.playlist_list = QListWidget()
    page.playlist_list.setObjectName("QuickPlaylistList")
    page.playlist_list.setFixedHeight(228)
    page.playlist_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    page.playlist_list.setSelectionMode(QListWidget.SelectionMode.NoSelection)
    page.playlist_list.itemChanged.connect(page._on_playlist_item_changed)
    pop_lay.addWidget(page.playlist_list)
    pop_lay.addWidget(make_divider())

    pop_footer = QHBoxLayout()
    pop_footer.setContentsMargins(0, 2, 0, 0)
    pop_footer.setSpacing(6)
    page._popup_new_playlist_btn = QPushButton("New playlist")
    page._popup_new_playlist_btn.setObjectName("SecondaryButton")
    page._popup_new_playlist_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    page._popup_new_playlist_btn.clicked.connect(page._open_new_playlist_from_popup)

    page._popup_clear_btn = QPushButton("Clear")
    page._popup_clear_btn.setObjectName("GhostButton")
    page._popup_clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    page._popup_clear_btn.setVisible(False)
    page._popup_clear_btn.clicked.connect(page._clear_selected_playlists)

    page._popup_done_btn = QPushButton("Done")
    page._popup_done_btn.setObjectName("PrimaryButton")
    page._popup_done_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    page._popup_done_btn.clicked.connect(page._playlist_popup.close)

    pop_footer.addWidget(page._popup_new_playlist_btn)
    pop_footer.addWidget(page._popup_clear_btn)
    pop_footer.addStretch(1)
    pop_footer.addWidget(page._popup_done_btn)
    pop_lay.addLayout(pop_footer)
    page._apply_playlist_dropdown_theme()

    page._selected_playlists_host = QWidget()
    page._selected_playlists_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
    page._selected_playlists_flow = FlowLayout(page._selected_playlists_host, margin=0, h_spacing=6, v_spacing=6)
    page._selected_playlists_host.setVisible(False)
    lay.addWidget(page._selected_playlists_host)

    # Hidden compat combo
    page.playlist_combo = QComboBox()
    page.playlist_combo.setVisible(False)
    page.playlist_combo.currentIndexChanged.connect(page._on_playlist_combo_compat_changed)
    lay.addWidget(page.playlist_combo)

    pl_btns = QHBoxLayout()
    pl_btns.setSpacing(6)
    page.refresh_playlists_btn = QPushButton("Refresh Playlists")
    page.refresh_playlists_btn.setObjectName("SecondaryButton")
    page.refresh_playlists_btn.setIcon(make_icon("refresh", "#CBD5E1", 14))
    page.refresh_playlists_btn.clicked.connect(page._refresh_playlists)

    page.toggle_new_playlist_btn = QPushButton("+ New Playlist")
    page.toggle_new_playlist_btn.setObjectName("SecondaryButton")
    page.toggle_new_playlist_btn.clicked.connect(page._toggle_new_playlist_form)

    page.apply_playlist_all_btn = QPushButton("Apply to All")
    page.apply_playlist_all_btn.setObjectName("SecondaryButton")
    page.apply_playlist_all_btn.clicked.connect(page._on_playlist_changed)

    pl_btns.addWidget(page.refresh_playlists_btn)
    pl_btns.addWidget(page.toggle_new_playlist_btn)
    pl_btns.addStretch(1)
    pl_btns.addWidget(page.apply_playlist_all_btn)
    lay.addLayout(pl_btns)

    page._new_playlist_frame = QFrame()
    page._new_playlist_frame.setObjectName("SubtleGroup")
    np_lay = QVBoxLayout(page._new_playlist_frame)
    np_lay.setContentsMargins(10, 8, 10, 8)
    np_lay.setSpacing(6)
    np_row1 = QHBoxLayout()
    np_row1.setSpacing(6)
    page.new_playlist_title_edit = QLineEdit()
    page.new_playlist_title_edit.setPlaceholderText("New YouTube playlist title…")
    page.new_playlist_vis_combo = QComboBox()
    page.new_playlist_vis_combo.addItem("Public", "public")
    page.new_playlist_vis_combo.addItem("Unlisted", "unlisted")
    page.new_playlist_vis_combo.addItem("Private", "private")
    np_row1.addWidget(page.new_playlist_title_edit, 1)
    np_row1.addWidget(page.new_playlist_vis_combo)
    np_lay.addLayout(np_row1)

    np_row2 = QHBoxLayout()
    np_row2.setSpacing(6)
    cancel_np_btn = QPushButton("Cancel")
    cancel_np_btn.setObjectName("GhostButton")
    cancel_np_btn.clicked.connect(lambda: page._new_playlist_frame.setVisible(False))
    page.create_playlist_btn = QPushButton("Create in Studio")
    page.create_playlist_btn.setObjectName("PrimaryButton")
    page.create_playlist_btn.clicked.connect(page._create_playlist_in_studio)
    np_row2.addStretch(1)
    np_row2.addWidget(cancel_np_btn)
    np_row2.addWidget(page.create_playlist_btn)
    np_lay.addLayout(np_row2)

    page._new_playlist_frame.setVisible(False)
    lay.addWidget(page._new_playlist_frame)

    page._playlist_status_label = QLabel("")
    page._playlist_status_label.setObjectName("MetaText")
    page._playlist_status_label.setWordWrap(True)
    lay.addWidget(page._playlist_status_label)
    return w


def _build_drawer_tags(page: QuickUploadPage) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 2, 0, 0)
    lay.setSpacing(8)

    tags_hdr = QHBoxLayout()
    tags_hdr.setSpacing(8)
    tags_prompt = QLabel("Default batch tags (comma-separated, YouTube 500-char limit):")
    tags_prompt.setObjectName("FieldLabel")
    page._adv_summary_chip = _fix_chip_size(QLabel("Tags: 0/500 · SRT: Off"))
    page.tags_counter_label = QLabel("0 / 500 chars")
    page.tags_counter_label.setObjectName("MetaText")
    tags_hdr.addWidget(tags_prompt)
    tags_hdr.addStretch(1)
    tags_hdr.addWidget(page.tags_counter_label)
    tags_hdr.addWidget(page._adv_summary_chip, 0, Qt.AlignmentFlag.AlignVCenter)
    lay.addLayout(tags_hdr)

    tag_add_row = QHBoxLayout()
    tag_add_row.setSpacing(6)
    page.tag_input_edit = QLineEdit()
    page.tag_input_edit.setPlaceholderText("Add tags (comma-separated or press Enter)…")
    page.tag_input_edit.returnPressed.connect(page._add_tags_from_input)
    page.add_tag_btn = QPushButton("Add Tag")
    page.add_tag_btn.setObjectName("SecondaryButton")
    page.add_tag_btn.clicked.connect(page._add_tags_from_input)
    tag_add_row.addWidget(page.tag_input_edit, 1)
    tag_add_row.addWidget(page.add_tag_btn)
    lay.addLayout(tag_add_row)

    page._tag_chips_host = QWidget()
    page._tag_chips_flow = FlowLayout(page._tag_chips_host, margin=0, h_spacing=6, v_spacing=6)
    page._tag_chips_host.setVisible(False)
    lay.addWidget(page._tag_chips_host)

    tag_act_row = QHBoxLayout()
    tag_act_row.setSpacing(6)
    page.apply_tags_all_btn = QPushButton("Apply Tags to All")
    page.apply_tags_all_btn.setObjectName("SecondaryButton")
    page.apply_tags_all_btn.clicked.connect(page._apply_tags_to_all)
    page.clear_tags_btn = QPushButton("Clear Tags")
    page.clear_tags_btn.setObjectName("SecondaryButton")
    page.clear_tags_btn.clicked.connect(page._clear_all_tags)
    tag_act_row.addWidget(page.apply_tags_all_btn)
    tag_act_row.addWidget(page.clear_tags_btn)
    tag_act_row.addStretch(1)
    lay.addLayout(tag_act_row)

    # Tag Templates
    tt_frame = QFrame()
    tt_frame.setObjectName("SubtleGroup")
    tt_lay = QVBoxLayout(tt_frame)
    tt_lay.setContentsMargins(10, 8, 10, 8)
    tt_lay.setSpacing(6)
    tt_row = QHBoxLayout()
    tt_row.setSpacing(6)
    page.tag_template_combo = QComboBox()
    page.apply_tag_tpl_btn = QPushButton("Apply Template")
    page.apply_tag_tpl_btn.setObjectName("SecondaryButton")
    page.apply_tag_tpl_btn.clicked.connect(page._apply_selected_tag_template)
    page.save_tag_tpl_btn = QPushButton("Save Tag Template")
    page.save_tag_tpl_btn.setObjectName("SecondaryButton")
    page.save_tag_tpl_btn.clicked.connect(page._save_current_tag_template)
    page.del_tag_tpl_btn = QPushButton("Delete")
    page.del_tag_tpl_btn.setObjectName("DangerGhostButton")
    page.del_tag_tpl_btn.clicked.connect(page._delete_selected_tag_template)
    tt_row.addWidget(page.tag_template_combo, 1)
    tt_row.addWidget(page.apply_tag_tpl_btn)
    tt_row.addWidget(page.save_tag_tpl_btn)
    tt_row.addWidget(page.del_tag_tpl_btn)
    tt_lay.addLayout(tt_row)

    page._tag_tpl_status_label = QLabel("")
    page._tag_tpl_status_label.setObjectName("MetaText")
    page._tag_tpl_status_label.setWordWrap(True)
    page._tag_tpl_status_label.setVisible(False)
    tt_lay.addWidget(page._tag_tpl_status_label)
    lay.addWidget(tt_frame)
    return w


def _build_drawer_audience(page: QuickUploadPage) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(6)

    box = QFrame()
    box.setObjectName("SubtleGroup")
    bl = QVBoxLayout(box)
    bl.setContentsMargins(12, 9, 12, 9)
    bl.setSpacing(8)

    hdr_row = QHBoxLayout()
    hdr_row.setSpacing(8)
    aud_prompt = QLabel("COPPA Audience setting:")
    aud_prompt.setObjectName("FieldLabel")
    page._audience_badge = _fix_chip_size(QLabel("Default: Not Made for Kids"))
    page.apply_audience_all_btn = QPushButton("Apply to All")
    page.apply_audience_all_btn.setObjectName("SecondaryButton")
    page.apply_audience_all_btn.clicked.connect(page._apply_audience_to_all)
    hdr_row.addWidget(aud_prompt)
    hdr_row.addWidget(page._audience_badge, 0, Qt.AlignmentFlag.AlignVCenter)
    hdr_row.addStretch(1)
    hdr_row.addWidget(page.apply_audience_all_btn)
    bl.addLayout(hdr_row)

    aud_grid = QGridLayout()
    aud_grid.setContentsMargins(0, 0, 0, 0)
    aud_grid.setSpacing(8)
    page.audience_not_kids = QRadioButton("No, it's not made for kids")
    page.audience_made_kids = QRadioButton("Yes, it's made for kids")
    page.audience_not_kids.setChecked(True)
    page._audience_group = QButtonGroup(page)
    for idx, rb in enumerate((page.audience_not_kids, page.audience_made_kids)):
        page._style_segmented_radio(rb)
        page._audience_group.addButton(rb)
        rb.toggled.connect(page._on_audience_changed)
        aud_grid.addWidget(rb, 0, idx)
    bl.addLayout(aud_grid)

    note = QLabel("COPPA default applies to all videos unless overridden in Video Inspector.")
    note.setObjectName("MetaText")
    note.setWordWrap(True)
    bl.addWidget(note)

    lay.addWidget(box)
    return w


def _build_drawer_subtitles(page: QuickUploadPage) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(6)

    box = QFrame()
    box.setObjectName("SubtleGroup")
    bl = QHBoxLayout(box)
    bl.setContentsMargins(12, 10, 12, 10)
    bl.setSpacing(12)

    left_col = QVBoxLayout()
    left_col.setContentsMargins(0, 0, 0, 0)
    left_col.setSpacing(4)
    page.subtitles_enabled_cb = QCheckBox("Upload matched SRT subtitles (when available in folder)")
    page.subtitles_enabled_cb.setChecked(False)
    page.subtitles_enabled_cb.toggled.connect(page._recompute_and_refresh_tables)
    sub_note = QLabel(
        "Automatically pairs .srt files sharing a video filename. Per-video overrides remain available in Video Inspector."
    )
    sub_note.setObjectName("MetaText")
    sub_note.setWordWrap(True)
    left_col.addWidget(page.subtitles_enabled_cb)
    left_col.addWidget(sub_note)

    bl.addLayout(left_col, 1)
    lay.addWidget(box)
    return w


def _build_drawer_more(
    page: QuickUploadPage,
    _subtitle_languages: list[tuple[str, str]],
) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(10)

    # Left Card: Simplified / Traditional Chinese Conversion
    zh_box = QFrame()
    zh_box.setObjectName("SubtleGroup")
    zh_lay = QVBoxLayout(zh_box)
    zh_lay.setContentsMargins(12, 9, 12, 9)
    zh_lay.setSpacing(7)

    zh_hdr = QHBoxLayout()
    zh_hdr.setSpacing(6)
    zh_ttl = QLabel("Simplified / Traditional Chinese Conversion")
    zh_ttl.setObjectName("FieldLabel")
    page._zh_conv_status_chip = _fix_chip_size(QLabel("Original"))
    zh_hdr.addWidget(zh_ttl)
    zh_hdr.addStretch(1)
    zh_hdr.addWidget(page._zh_conv_status_chip, 0, Qt.AlignmentFlag.AlignVCenter)
    zh_lay.addLayout(zh_hdr)

    zh_btn_row = QHBoxLayout()
    zh_btn_row.setSpacing(6)
    page.zh_to_trad_btn = QPushButton("To Traditional (繁)")
    page.zh_to_trad_btn.setObjectName("SecondaryButton")
    page.zh_to_trad_btn.setToolTip("Convert all video titles and descriptions in this batch to Traditional Chinese.")
    page.zh_to_trad_btn.clicked.connect(lambda: page.convert_batch_chinese_script("traditional"))

    page.zh_to_simp_btn = QPushButton("To Simplified (简)")
    page.zh_to_simp_btn.setObjectName("SecondaryButton")
    page.zh_to_simp_btn.setToolTip("Convert all video titles and descriptions in this batch to Simplified Chinese.")
    page.zh_to_simp_btn.clicked.connect(lambda: page.convert_batch_chinese_script("simplified"))

    page.zh_restore_btn = QPushButton("Restore Original")
    page.zh_restore_btn.setObjectName("SecondaryButton")
    page.zh_restore_btn.setIcon(make_icon("reset", "#CBD5E1", 13))
    page.zh_restore_btn.setToolTip("Restore all video titles and descriptions to their original text before conversion.")
    page.zh_restore_btn.setEnabled(False)
    page.zh_restore_btn.clicked.connect(page.restore_batch_chinese_script)

    zh_btn_row.addWidget(page.zh_to_trad_btn)
    zh_btn_row.addWidget(page.zh_to_simp_btn)
    zh_btn_row.addWidget(page.zh_restore_btn)
    zh_btn_row.addStretch(1)
    zh_lay.addLayout(zh_btn_row)

    zh_note = QLabel(
        "Convert titles & descriptions without touching source files on disk."
    )
    zh_note.setObjectName("MetaText")
    zh_note.setWordWrap(True)
    zh_lay.addWidget(zh_note)
    lay.addWidget(zh_box, 3)

    # Right Card: Inter-Video Cooldown (moved from Schedule -> More Settings)
    cd_box = QFrame()
    cd_box.setObjectName("SubtleGroup")
    cd_lay = QVBoxLayout(cd_box)
    cd_lay.setContentsMargins(12, 9, 12, 9)
    cd_lay.setSpacing(7)

    cd_lbl = QLabel("Inter-Video Cooldown:")
    cd_lbl.setObjectName("FieldLabel")
    cd_lbl.setToolTip(
        "Wait a randomized number of seconds after each video completes before starting the next "
        "to mimic human pacing and avoid YouTube Studio burst limits."
    )
    cd_lay.addWidget(cd_lbl)

    cd_row = QHBoxLayout()
    cd_row.setSpacing(6)
    page.cooldown_min_spin = QSpinBox()
    page.cooldown_min_spin.setRange(0, 300)
    page.cooldown_min_spin.setValue(5)
    page.cooldown_min_spin.setSuffix(" s")
    page._protect_wheel(page.cooldown_min_spin)
    page.cooldown_min_spin.valueChanged.connect(page._on_cooldown_changed)

    to_lbl = QLabel("to")
    to_lbl.setObjectName("MetaText")

    page.cooldown_max_spin = QSpinBox()
    page.cooldown_max_spin.setRange(0, 600)
    page.cooldown_max_spin.setValue(10)
    page.cooldown_max_spin.setSuffix(" s")
    page._protect_wheel(page.cooldown_max_spin)
    page.cooldown_max_spin.valueChanged.connect(page._on_cooldown_changed)

    cd_row.addWidget(page.cooldown_min_spin, 1)
    cd_row.addWidget(to_lbl)
    cd_row.addWidget(page.cooldown_max_spin, 1)
    cd_lay.addLayout(cd_row)

    cd_note = QLabel(
        "Random pause between consecutive uploads to mimic human pacing."
    )
    cd_note.setObjectName("MetaText")
    cd_note.setWordWrap(True)
    cd_lay.addWidget(cd_note)
    lay.addWidget(cd_box, 2)

    # Third Card: Altered Content (AI / Synthetic Media Disclosure)
    ai_box = QFrame()
    ai_box.setObjectName("SubtleGroup")
    ai_lay = QVBoxLayout(ai_box)
    ai_lay.setContentsMargins(12, 9, 12, 9)
    ai_lay.setSpacing(7)

    ai_lbl = QLabel("Altered Content (AI Disclosure):")
    ai_lbl.setObjectName("FieldLabel")
    ai_lbl.setToolTip(
        "Optionally set YouTube Studio's 'Altered content' declaration for synthetic or realistic AI media."
    )
    ai_lay.addWidget(ai_lbl)

    page.altered_content_combo = QComboBox()
    page.altered_content_combo.addItem("Leave Unset (Studio Default)", "unset")
    page.altered_content_combo.addItem("No — Not altered / synthetic", "no")
    page.altered_content_combo.addItem("Yes — Contains altered / AI content", "yes")
    page._protect_wheel(page.altered_content_combo)
    page.altered_content_combo.currentIndexChanged.connect(page._on_altered_content_changed)
    ai_lay.addWidget(page.altered_content_combo)

    ai_note = QLabel(
        "Applied during YouTube Studio Details step when available."
    )
    ai_note.setObjectName("MetaText")
    ai_note.setWordWrap(True)
    ai_lay.addWidget(ai_note)
    lay.addWidget(ai_box, 2)
    return w


def _build_video_inspector_card(
    page: QuickUploadPage,
    parent_lay: QVBoxLayout,
    subtitle_languages: list[tuple[str, str]],
) -> None:
    page._inspector_card = QFrame()
    page._inspector_card.setObjectName("InspectorCard")
    lay = QVBoxLayout(page._inspector_card)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(10)

    hdr = QHBoxLayout()
    hdr.setSpacing(6)
    page._inspector_toggle_btn = QPushButton()
    page._inspector_toggle_btn.setObjectName("GhostButton")
    page._inspector_toggle_btn.setIcon(make_icon("chevron_down", "#A3B0C2", 14))
    page._inspector_toggle_btn.setFixedSize(26, 26)
    page._inspector_toggle_btn.setToolTip("Collapse or expand Video Inspector")
    page._inspector_toggle_btn.clicked.connect(page._toggle_inspector_collapse)

    ttl = QLabel("Video Inspector")
    ttl.setObjectName("SectionTitle")
    page._inspector_selected_pill = _fix_chip_size(QLabel("No selection"))
    page._inspector_override_badge = OverrideBadge("Inherited", "inherited")
    page._inspector_override_badge.setVisible(False)

    hdr.addWidget(page._inspector_toggle_btn)
    hdr.addWidget(ttl)
    hdr.addStretch(1)
    hdr.addWidget(page._inspector_override_badge)
    hdr.addWidget(page._inspector_selected_pill)
    lay.addLayout(hdr)

    page._inspector_stack = AutoSizeStackedWidget()

    page._inspector_empty = EmptyStateWidget(
        "video",
        "Select a video to inspect",
        "Choose any video from the Media Queue on the left to preview playback or customize its title, thumbnail, description, audience, tags, or subtitles.",
        compact=True,
    )
    page._inspector_stack.addWidget(page._inspector_empty)

    insp_body = QWidget()
    body_lay = QVBoxLayout(insp_body)
    body_lay.setContentsMargins(0, 2, 0, 0)
    body_lay.setSpacing(10)

    # Video Filename & File Meta Header + Embedded Desktop Video Preview Player
    hero_meta = QVBoxLayout()
    hero_meta.setContentsMargins(0, 0, 0, 0)
    hero_meta.setSpacing(2)
    page._inspector_filename = QLabel("No video selected")
    page._inspector_filename.setObjectName("SubSectionTitle")
    page._inspector_filename.setWordWrap(True)
    page._insp_file_meta = QLabel("")
    page._insp_file_meta.setObjectName("MetaText")
    page._insp_file_meta.setWordWrap(True)
    hero_meta.addWidget(page._inspector_filename)
    hero_meta.addWidget(page._insp_file_meta)
    body_lay.addLayout(hero_meta)

    page.insp_video_player = VideoPreviewPlayer(max_height_fraction=0.28, min_viewport_height=148)
    body_lay.addWidget(page.insp_video_player)

    # 4 Pill Tabs: Details | Thumbnail | Subtitles | + More
    tabs_row = QHBoxLayout()
    tabs_row.setSpacing(6)
    page._insp_tab_btns: list[QPushButton] = []
    tab_defs = [
        ("Details", "nav_template"),
        ("Thumbnail", "image"),
        ("Subtitles", "subtitles"),
        ("+ More", "sliders"),
    ]
    for idx, (lbl, ic_name) in enumerate(tab_defs):
        btn = QPushButton(tr(lbl))
        btn.setObjectName("InspectorTabBtn")
        btn.setProperty("active", idx == 0)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setIcon(make_icon(ic_name, "#FFFFFF" if idx == 0 else "#94A0B8", 12))
        btn.clicked.connect(lambda _c=False, i=idx: page._set_inspector_tab(i))
        tabs_row.addWidget(btn, 1)
        page._insp_tab_btns.append(btn)
    body_lay.addLayout(tabs_row)

    page._insp_tabs_stack = AutoSizeStackedWidget()

    # Tab 0: Details (Title, Description Override, Audience, Tags)
    tab_details = QWidget()
    td_lay = QVBoxLayout(tab_details)
    td_lay.setContentsMargins(0, 4, 0, 0)
    td_lay.setSpacing(10)

    page._insp_title_counter_label = QLabel(tr("0 / 100 chars"))
    page._insp_title_counter_label.setObjectName("MetaText")
    page.insp_title_edit = QLineEdit()
    page.insp_title_edit.setMaxLength(100)
    page.insp_title_edit.setPlaceholderText("YouTube video title…")
    page.insp_title_edit.textEdited.connect(page._on_inspector_edited)
    td_lay.addWidget(make_field_group("YouTube Title", page.insp_title_edit, page._insp_title_counter_label))

    # Description Override
    meta_grp = QFrame()
    meta_grp.setObjectName("SubtleGroup")
    meta_lay = QVBoxLayout(meta_grp)
    meta_lay.setContentsMargins(10, 8, 10, 8)
    meta_lay.setSpacing(6)
    d_hdr = QHBoxLayout()
    d_hdr.setSpacing(6)
    d_lbl = QLabel("Description")
    d_lbl.setObjectName("FieldLabel")
    page._insp_desc_state_badge = OverrideBadge("Inherited", "inherited")
    page.insp_txt_cand_combo = QComboBox()
    page.insp_txt_cand_combo.setVisible(False)
    page.insp_txt_cand_combo.currentIndexChanged.connect(page._on_txt_candidate_picked)
    page.insp_reset_desc_btn = QPushButton("Reset")
    page.insp_reset_desc_btn.setObjectName("GhostButton")
    page.insp_reset_desc_btn.setIcon(make_icon("reset", "#A3B0C2", 12))
    page.insp_reset_desc_btn.clicked.connect(page._reset_focused_desc_override)
    d_hdr.addWidget(d_lbl)
    d_hdr.addWidget(page._insp_desc_state_badge)
    d_hdr.addWidget(page.insp_txt_cand_combo)
    d_hdr.addStretch(1)
    d_hdr.addWidget(page.insp_reset_desc_btn)
    meta_lay.addLayout(d_hdr)

    page.insp_desc_edit = QPlainTextEdit()
    page.insp_desc_edit.setMinimumHeight(110)
    page.insp_desc_edit.setMaximumHeight(175)
    page.insp_desc_edit.textChanged.connect(page._on_inspector_desc_edited)
    meta_lay.addWidget(page.insp_desc_edit)
    td_lay.addWidget(meta_grp)

    page._insp_aud_state_badge = OverrideBadge("Inherited", "inherited")
    page.insp_audience_combo = QComboBox()
    page.insp_audience_combo.addItem("Inherit Batch", "")
    page.insp_audience_combo.addItem("Not Made for Kids", "not_made_for_kids")
    page.insp_audience_combo.addItem("Made for Kids", "made_for_kids")
    page.insp_audience_combo.currentIndexChanged.connect(page._on_inspector_edited)
    td_lay.addWidget(make_field_group("Audience", page.insp_audience_combo, page._insp_aud_state_badge))

    page._insp_tags_state_badge = OverrideBadge("Inherited", "inherited")
    page.insp_tags_edit = QLineEdit()
    page.insp_tags_edit.setPlaceholderText("Leave empty to inherit batch tags…")
    page.insp_tags_edit.textEdited.connect(page._on_inspector_edited)
    td_lay.addWidget(make_field_group("Tags", page.insp_tags_edit, page._insp_tags_state_badge))
    td_lay.addStretch(1)
    page._insp_tabs_stack.addWidget(tab_details)

    # Tab 1: Thumbnail
    tab_thumb = QWidget()
    tt_lay = QVBoxLayout(tab_thumb)
    tt_lay.setContentsMargins(0, 4, 0, 0)
    tt_lay.setSpacing(10)

    page._insp_thumb_large_img = QLabel("No Thumbnail")
    page._insp_thumb_large_img.setFixedHeight(164)
    page._insp_thumb_large_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
    page._insp_thumb_large_img.setStyleSheet(
        "background-color: #0B0E17; border: 1px solid #252D45; border-radius: 8px; color: #758398; font-size: 12px;"
    )
    tt_lay.addWidget(page._insp_thumb_large_img)

    page.insp_thumb_cand_combo = QComboBox()
    page.insp_thumb_cand_combo.setVisible(False)
    page.insp_thumb_cand_combo.currentIndexChanged.connect(page._on_thumb_candidate_picked)
    tt_lay.addWidget(page.insp_thumb_cand_combo)

    page.insp_replace_thumb_btn = QPushButton("Replace Thumbnail")
    page.insp_replace_thumb_btn.setObjectName("SecondaryButton")
    page.insp_replace_thumb_btn.setIcon(make_icon("image", "#CBD5E1", 14))
    page.insp_replace_thumb_btn.clicked.connect(page._replace_item_thumbnail)
    tt_lay.addWidget(page.insp_replace_thumb_btn)

    page._insp_thumb_hint = QLabel(
        "Select a custom 16:9 JPG/PNG thumbnail or resolve multiple matching candidates. YouTube Shorts skip custom thumbnails automatically."
    )
    page._insp_thumb_hint.setObjectName("MetaText")
    page._insp_thumb_hint.setWordWrap(True)
    tt_lay.addWidget(page._insp_thumb_hint)
    tt_lay.addStretch(1)
    page._insp_tabs_stack.addWidget(tab_thumb)

    # Tab 2: Subtitles
    tab_srt = QWidget()
    ts_lay = QVBoxLayout(tab_srt)
    ts_lay.setContentsMargins(0, 4, 0, 0)
    ts_lay.setSpacing(8)

    srt_row1 = QHBoxLayout()
    srt_row1.setSpacing(6)
    page._insp_srt_label = QLabel("SRT: None")
    page._insp_srt_label.setObjectName("FieldLabel")
    page._insp_srt_state_badge = OverrideBadge("Inherited", "inherited")
    page.insp_assign_srt_btn = QPushButton("Assign SRT")
    page.insp_assign_srt_btn.setObjectName("SecondaryButton")
    page.insp_assign_srt_btn.setIcon(make_icon("subtitles", "#CBD5E1", 13))
    page.insp_assign_srt_btn.clicked.connect(page._assign_item_srt)
    srt_row1.addWidget(page._insp_srt_label, 1)
    srt_row1.addWidget(page._insp_srt_state_badge)
    srt_row1.addWidget(page.insp_assign_srt_btn)
    ts_lay.addLayout(srt_row1)

    page.insp_srt_cand_combo = QComboBox()
    page.insp_srt_cand_combo.setVisible(False)
    page.insp_srt_cand_combo.currentIndexChanged.connect(page._on_srt_candidate_picked)
    ts_lay.addWidget(page.insp_srt_cand_combo)

    srt_grid = QGridLayout()
    srt_grid.setContentsMargins(0, 0, 0, 0)
    srt_grid.setSpacing(8)
    page.insp_srt_enable_combo = QComboBox()
    page.insp_srt_enable_combo.addItem("Inherit Batch", "inherit")
    page.insp_srt_enable_combo.addItem("Upload SRT", "on")
    page.insp_srt_enable_combo.addItem("Skip SRT", "off")
    page.insp_srt_enable_combo.currentIndexChanged.connect(page._on_inspector_edited)
    srt_grid.addWidget(make_field_group("Subtitle Mode", page.insp_srt_enable_combo), 0, 0)

    page.insp_srt_lang_combo = QComboBox()
    for label, code in subtitle_languages:
        page.insp_srt_lang_combo.addItem(label, code)
    page.insp_srt_lang_combo.currentIndexChanged.connect(page._on_inspector_edited)
    srt_grid.addWidget(make_field_group("Language", page.insp_srt_lang_combo), 0, 1)
    ts_lay.addLayout(srt_grid)

    page._insp_srt_preview = QPlainTextEdit()
    page._insp_srt_preview.setObjectName("SrtPreviewEdit")
    page._insp_srt_preview.setReadOnly(True)
    page._insp_srt_preview.setMinimumHeight(130)
    page._insp_srt_preview.setMaximumHeight(200)
    page._insp_srt_preview.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    ts_lay.addWidget(page._insp_srt_preview)
    ts_lay.addStretch(1)
    page._insp_tabs_stack.addWidget(tab_srt)

    # Tab 3: + More (Duplicate Guard / Allow Re-upload / File Path)
    tab_more = QWidget()
    tm_lay = QVBoxLayout(tab_more)
    tm_lay.setContentsMargins(0, 4, 0, 0)
    tm_lay.setSpacing(10)

    dup_box = QFrame()
    dup_box.setObjectName("SubtleGroup")
    db_lay = QVBoxLayout(dup_box)
    db_lay.setContentsMargins(10, 9, 10, 9)
    db_lay.setSpacing(6)
    page.insp_allow_dup_cb = QCheckBox("Allow Re-upload (bypass duplicate guard for this video)")
    page.insp_allow_dup_cb.toggled.connect(page._on_inspector_edited)
    page._insp_dup_note = QLabel(
        "Protects against accidentally uploading the same video twice to the selected channel."
    )
    page._insp_dup_note.setObjectName("MetaText")
    page._insp_dup_note.setWordWrap(True)
    db_lay.addWidget(page.insp_allow_dup_cb)
    db_lay.addWidget(page._insp_dup_note)
    tm_lay.addWidget(dup_box)

    path_box = QFrame()
    path_box.setObjectName("SubtleGroup")
    pb_lay = QVBoxLayout(path_box)
    pb_lay.setContentsMargins(10, 9, 10, 9)
    pb_lay.setSpacing(4)
    p_lbl = QLabel("Source File Path")
    p_lbl.setObjectName("FieldLabel")
    page._insp_path_lbl = QLabel("—")
    page._insp_path_lbl.setObjectName("MetaText")
    page._insp_path_lbl.setWordWrap(True)
    pb_lay.addWidget(p_lbl)
    pb_lay.addWidget(page._insp_path_lbl)
    tm_lay.addWidget(path_box)
    tm_lay.addStretch(1)
    page._insp_tabs_stack.addWidget(tab_more)

    body_lay.addWidget(page._insp_tabs_stack)

    # Bottom Reset to Batch button
    page.insp_reset_all_btn = QPushButton("Reset to Batch")
    page.insp_reset_all_btn.setObjectName("SecondaryButton")
    page.insp_reset_all_btn.setIcon(make_icon("reset", "#CBD5E1", 13))
    page.insp_reset_all_btn.setToolTip("Clear all per-video overrides on this video and inherit Batch Settings")
    page.insp_reset_all_btn.clicked.connect(page._reset_focused_all_overrides)
    body_lay.addWidget(page.insp_reset_all_btn)

    page._inspector_stack.addWidget(insp_body)
    lay.addWidget(page._inspector_stack)
    parent_lay.addWidget(page._inspector_card)
