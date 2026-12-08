"""Quick Upload V3 Workstation — Modern Desktop Media Batch Upload Experience."""

from __future__ import annotations

import json
import math
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from PySide6.QtCore import (
    QDate,
    QEvent,
    QItemSelectionModel,
    QObject,
    QRect,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    QTime,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QPalette, QPen, QPixmap, QTextCharFormat
from PySide6.QtWidgets import (
    QButtonGroup,
    QCalendarWidget,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDateEdit,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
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
    QTableWidgetItem,
    QTimeEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from services.core_client import CoreClient
from services.worker_manager import WorkerManager
from ui.components import (
    QU_TOKENS,
    EmptyStateWidget,
    FlowLayout,
    OverrideBadge,
    StatPill,
    StatusBadge,
    _CalendarPopupCommitFilter,
    _IgnoreUnfocusedWheelFilter,
    _ScheduleDateEdit,
    _ThumbBatchDecodeRunnable,
    _ThumbBatchDecodeSignals,
    _TimezoneComboBox,
    format_file_size,
    make_divider,
    make_field_group,
    make_icon,
    make_page_title_icon,
    make_vdivider,
)
from ui.dialogs import BatchRenameDialog
from ui.i18n import get_language, tr
from ui.styles.theme_manager import is_light_theme
from ytbs_workers.scheduling import (
    SYSTEM_TIMEZONE_SENTINEL,
    detect_system_iana_timezone,
    extract_iana_timezone,
    format_timezone_label,
    format_utc_offset,
    list_international_timezone_entries,
    resolve_timezone_value,
    timezones_have_same_offset,
    validate_timezone_name,
)
from ytbs_workers.youtube_studio.services.subtitle_validator import validate_subtitle_file

from .quick_upload_helpers import (
    MAX_YOUTUBE_TAGS_CHARS,
    SAFE_BATCH_SOFT_LIMIT,
    QuickBatchConfig,
    analyze_batch_safety_warnings,
    apply_batch_rename_rule,
    compute_selected_duplicate_keys,
    compute_tags_char_count,
    parse_tags_text,
    render_quick_template,
    resolve_item_effective,
    validate_quick_batch,
)

_COMMON_TIMEZONES = [
    "UTC",
    "Asia/Kuala_Lumpur",
    "Asia/Singapore",
    "Asia/Shanghai",
    "Asia/Tokyo",
    "Asia/Seoul",
    "America/New_York",
    "America/Los_Angeles",
    "America/Chicago",
    "Europe/London",
    "Europe/Berlin",
    "Australia/Sydney",
]

_SUBTITLE_LANGUAGES = [
    ("Auto (Filename Hint / Unset)", ""),
    ("English (en)", "en"),
    ("Chinese (zh)", "zh"),
    ("Malay (ms)", "ms"),
    ("Spanish (es)", "es"),
    ("Japanese (ja)", "ja"),
    ("Korean (ko)", "ko"),
    ("Indonesian (id)", "id"),
    ("French (fr)", "fr"),
    ("German (de)", "de"),
]


class QuickUploadPage(QWidget):
    """Streamlined Quick Upload V3 workstation coordinating Rust Core & Python Workers."""

    def __init__(
        self,
        core: CoreClient,
        workers: WorkerManager,
        notify_fn,
        open_page_fn=None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("QuickUploadPage")
        self._core = core
        self._workers = workers
        self._notify = notify_fn
        self._open_page = open_page_fn

        self._updating_ui = False
        self._system_timezone = detect_system_iana_timezone()
        self._user_edited_schedule_dates = False
        self._submitting = False
        self._scanning_folder = False
        self._batch_stopped_by_user = False
        self._inflight_status_syncs: set[str] = set()
        self._initial_split_applied = False
        self._studio_url_override: str | None = None
        self._headless_override: bool | None = None

        self._channels: list[dict[str, Any]] = []
        self._channel_ctx: dict[str, Any] | None = None
        self._description_templates: list[dict[str, Any]] = []
        self._tag_templates: list[dict[str, Any]] = []
        self._playlists: list[dict[str, Any]] = []
        self._approved_by_video: dict[str, dict[str, Any]] = {}
        self._drafts: list[dict[str, Any]] = []

        self._scan_summary: dict[str, Any] | None = None
        self._items: list[dict[str, Any]] = []
        self._resolved_items: list[dict[str, Any]] = []
        self._focused_item_key: str | None = None
        self._tags: list[str] = []
        self._specific_dates: list[str] = []
        self._schedule_preview: dict[str, Any] | None = None

        self._active_draft_id: str | None = None
        self._active_batch_id: str | None = None
        self._active_batch_run_id: str | None = None
        self._active_task_ids: list[str] = []
        self._task_rows: dict[str, dict[str, Any]] = {}
        self._inspector_collapsed = False
        self._draft_subtitle_required = False
        self._draft_default_subtitle_language = ""
        self._thumb_decode_gen = 0
        self._active_thumb_runnables: set[_ThumbBatchDecodeRunnable] = set()
        self._thumb_labels_by_path: dict[str, list[QLabel]] = {}

        self._build_ui()
        self.refresh()

    # --- Helper factories ---
    @staticmethod
    def _make_section_card(step_num: str, title_text: str) -> tuple[QFrame, QVBoxLayout, QHBoxLayout]:
        card = QFrame()
        card.setObjectName("QuickSectionCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        step = QLabel(step_num)
        step.setObjectName("SectionStepNum")
        ttl = QLabel(title_text)
        ttl.setObjectName("SectionTitle")
        hdr.addWidget(step)
        hdr.addWidget(ttl)
        hdr.addStretch(1)
        lay.addLayout(hdr)
        return card, lay, hdr

    @staticmethod
    def _style_segmented_radio(rb: QRadioButton) -> None:
        rb.setObjectName("SegmentedOption")
        rb.setCursor(Qt.CursorShape.PointingHandCursor)

    # --- UI Assembly ---
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # A. Compact Application Header Bar
        header_bar = QFrame()
        header_bar.setObjectName("QuickHeaderBar")
        hb_lay = QHBoxLayout(header_bar)
        hb_lay.setContentsMargins(20, 11, 20, 11)
        hb_lay.setSpacing(12)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(10)
        title = QLabel("Quick Upload")
        title.setObjectName("PageTitle")
        title_row.addWidget(make_page_title_icon("nav_upload"), 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addWidget(title)
        title_row.addStretch(1)
        self._header_sub = QLabel("Select a folder, confirm channel, review settings, and publish your batch")
        self._header_sub.setObjectName("PageSubtitle")
        title_col.addLayout(title_row)
        title_col.addWidget(self._header_sub)
        hb_lay.addLayout(title_col, 1)

        draft_lbl = QLabel("Drafts:")
        draft_lbl.setObjectName("FieldLabel")
        self._drafts_combo = QComboBox()
        self._drafts_combo.setMinimumWidth(168)
        self._drafts_combo.setMaximumWidth(240)
        self._drafts_combo.setToolTip("Select a saved Quick Upload draft to load or delete.")
        self._drafts_combo.currentIndexChanged.connect(self._update_draft_buttons_state)

        self.load_draft_btn = QPushButton("Load Draft")
        self.load_draft_btn.setObjectName("SecondaryButton")
        self.load_draft_btn.setToolTip("Restore configuration and per-video overrides from the selected draft.")
        self.load_draft_btn.clicked.connect(self._load_selected_draft)

        self.delete_draft_btn = QPushButton("Delete Draft")
        self.delete_draft_btn.setObjectName("DangerGhostButton")
        self.delete_draft_btn.setIcon(make_icon("trash", "#A3B0C2", 14))
        self.delete_draft_btn.setToolTip("Delete the selected saved draft.")
        self.delete_draft_btn.clicked.connect(self._delete_selected_draft)

        self._batch_status_badge = StatusBadge("Idle", "idle")
        self._batch_status_badge.setToolTip("Current Quick Upload session state.")

        hb_lay.addWidget(draft_lbl)
        hb_lay.addWidget(self._drafts_combo)
        hb_lay.addWidget(self.load_draft_btn)
        hb_lay.addWidget(self.delete_draft_btn)
        hb_lay.addWidget(make_vdivider())
        hb_lay.addWidget(self._batch_status_badge)
        root.addWidget(header_bar)

        # B. Main Two-Pane Resizable Workspace (40% Config / 60% Queue & Inspector)
        ws_wrap = QWidget()
        ws_lay = QHBoxLayout(ws_wrap)
        ws_lay.setContentsMargins(16, 12, 16, 10)
        ws_lay.setSpacing(0)

        self._splitter = QSplitter(Qt.Orientation.Horizontal)
        self._splitter.setObjectName("QuickUploadSplitter")
        self._splitter.setChildrenCollapsible(False)
        self._splitter.setHandleWidth(6)

        # Left Panel — Configuration Stack
        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.Shape.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left_scroll.setMinimumWidth(360)
        self._left_scroll = left_scroll

        left_host = QWidget()
        left_host.setObjectName("QuickScrollHost")
        left_host.setMinimumWidth(0)
        left_lay = QVBoxLayout(left_host)
        left_lay.setContentsMargins(0, 0, 8, 12)
        left_lay.setSpacing(12)

        self._build_section_01_folder(left_lay)
        self._build_section_02_channel(left_lay)
        self._build_section_03_description(left_lay)
        self._build_section_04_playlist(left_lay)
        self._build_section_05_audience(left_lay)
        self._build_section_06_advanced(left_lay)
        self._build_section_07_visibility(left_lay)
        self._build_section_08_advanced_settings(left_lay)
        left_lay.addStretch(1)
        left_scroll.setWidget(left_host)

        # Right Panel — Video Queue Centerpiece, Contextual Inspector, Schedule Preview, Live Progress
        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setFrameShape(QFrame.Shape.NoFrame)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        right_scroll.setMinimumWidth(480)
        self._right_scroll = right_scroll

        right_host = QWidget()
        right_host.setObjectName("QuickScrollHost")
        right_host.setMinimumWidth(0)
        right_lay = QVBoxLayout(right_host)
        right_lay.setContentsMargins(8, 0, 2, 12)
        right_lay.setSpacing(12)

        self._build_right_batch_preview(right_lay)
        self._build_right_inspector(right_lay)
        self._build_right_schedule_preview(right_lay)
        self._build_right_live_progress(right_lay)
        right_lay.addStretch(1)
        right_scroll.setWidget(right_host)

        self._splitter.addWidget(left_scroll)
        self._splitter.addWidget(right_scroll)
        self._splitter.setStretchFactor(0, 40)
        self._splitter.setStretchFactor(1, 60)
        ws_lay.addWidget(self._splitter)
        root.addWidget(ws_wrap, 1)

        # C. Fixed Bottom Control Bar
        self._build_section_09_sticky_bar(root)
        self._update_draft_buttons_state()
        QTimer.singleShot(0, self._apply_initial_splitter_sizes)

    def _apply_initial_splitter_sizes(self) -> None:
        if self._initial_split_applied:
            return
        self._initial_split_applied = True
        if self._splitter.orientation() == Qt.Orientation.Horizontal:
            total = max(860, self._splitter.width())
            left_w = max(360, int(total * 0.38))
            right_w = max(500, total - left_w)
            self._splitter.setSizes([left_w, right_w])

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        target_orient = (
            Qt.Orientation.Vertical if self.width() < 1020 else Qt.Orientation.Horizontal
        )
        if self._splitter.orientation() != target_orient:
            if target_orient == Qt.Orientation.Vertical:
                self._left_scroll.setMinimumWidth(0)
                self._right_scroll.setMinimumWidth(0)
                self._left_scroll.setMinimumHeight(210)
                self._right_scroll.setMinimumHeight(280)
            else:
                self._left_scroll.setMinimumHeight(0)
                self._right_scroll.setMinimumHeight(0)
                self._left_scroll.setMinimumWidth(350)
                self._right_scroll.setMinimumWidth(480)
            self._splitter.setOrientation(target_orient)

    # --- Section 01: Video Folder ---
    def _build_section_01_folder(self, parent_lay: QVBoxLayout) -> None:
        card, lay, hdr = self._make_section_card("01", "Video Folder")
        self._scan_summary_badge = QLabel("No folder")
        self._scan_summary_badge.setObjectName("ChipBadge")
        hdr.addWidget(self._scan_summary_badge)

        row1 = QHBoxLayout()
        row1.setSpacing(6)
        self.folder_path_edit = QLineEdit()
        self.folder_path_edit.setPlaceholderText("Select or paste a folder path (subfolders scanned)…")
        self.folder_path_edit.textChanged.connect(lambda _t: self._update_folder_action_hierarchy())
        self.choose_folder_btn = QPushButton("Choose Folder")
        self.choose_folder_btn.setObjectName("SecondaryButton")
        self.choose_folder_btn.setIcon(make_icon("folder", "#CBD5E1", 14))
        self.choose_folder_btn.clicked.connect(self._browse_folder)
        row1.addWidget(self.folder_path_edit, 1)
        row1.addWidget(self.choose_folder_btn)
        lay.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self.scan_btn = QPushButton("Scan Folder")
        self.scan_btn.setObjectName("PrimaryButton")
        self.scan_btn.setIcon(make_icon("scan", "#FFFFFF", 14))
        self.scan_btn.clicked.connect(lambda: self.scan_folder_async())

        self.rescan_btn = QPushButton("Rescan")
        self.rescan_btn.setObjectName("SecondaryButton")
        self.rescan_btn.setIcon(make_icon("refresh", "#CBD5E1", 14))
        self.rescan_btn.clicked.connect(lambda: self.scan_folder_async())

        self.clear_folder_btn = QPushButton("Clear Folder")
        self.clear_folder_btn.setObjectName("GhostButton")
        self.clear_folder_btn.clicked.connect(self._clear_folder)

        row2.addWidget(self.scan_btn)
        row2.addWidget(self.rescan_btn)
        row2.addStretch(1)
        row2.addWidget(self.clear_folder_btn)
        lay.addLayout(row2)

        self._scan_progress = QProgressBar()
        self._scan_progress.setRange(0, 1)
        self._scan_progress.setValue(0)
        self._scan_progress.setVisible(False)
        lay.addWidget(self._scan_progress)

        # Compact empty hint (shown before a folder is scanned)
        self._folder_empty_hint = QFrame()
        self._folder_empty_hint.setObjectName("SubtleGroup")
        eh_lay = QHBoxLayout(self._folder_empty_hint)
        eh_lay.setContentsMargins(10, 8, 10, 8)
        eh_lay.setSpacing(8)
        eh_icon = QLabel()
        eh_icon.setPixmap(make_icon("folder", "#8B95A5", 15).pixmap(15, 15))
        eh_txt = QLabel(
            "Choose a folder containing your videos. Matching thumbnails, .txt descriptions, and .srt subtitles will be detected automatically."
        )
        eh_txt.setWordWrap(True)
        eh_txt.setStyleSheet("font-size: 11px; color: #8B95A5;")
        eh_lay.addWidget(eh_icon, 0, Qt.AlignmentFlag.AlignTop)
        eh_lay.addWidget(eh_txt, 1)
        lay.addWidget(self._folder_empty_hint)

        # Post-scan 3x2 StatPills grid
        self._folder_stats_grid_host = QWidget()
        sg_lay = QGridLayout(self._folder_stats_grid_host)
        sg_lay.setContentsMargins(0, 0, 0, 0)
        sg_lay.setSpacing(6)
        self._stat_videos = StatPill("Videos", 0)
        self._stat_thumbs = StatPill("Thumbnails", 0)
        self._stat_txt = StatPill("TXT", 0)
        self._stat_srt = StatPill("SRT", 0)
        self._stat_dups = StatPill("Duplicates", 0)
        self._stat_warns = StatPill("Warnings", 0)
        pills = (
            self._stat_videos,
            self._stat_thumbs,
            self._stat_txt,
            self._stat_srt,
            self._stat_dups,
            self._stat_warns,
        )
        for idx, pill in enumerate(pills):
            sg_lay.addWidget(pill, idx // 3, idx % 3)
        self._folder_stats_grid_host.setVisible(False)
        lay.addWidget(self._folder_stats_grid_host)

        self._scan_chips_label = QLabel(
            "Videos: 0 · Thumbnails: 0 · TXT: 0 · SRT: 0 · Duplicates: 0 · Warnings: 0"
        )
        self._scan_chips_label.setObjectName("MetaText")
        self._scan_chips_label.setWordWrap(True)
        self._scan_chips_label.setVisible(False)
        lay.addWidget(self._scan_chips_label)

        self._update_folder_action_hierarchy()
        parent_lay.addWidget(card)

    def _update_folder_action_hierarchy(self) -> None:
        has_path = bool(self.folder_path_edit.text().strip())
        scanned = self._scan_summary is not None
        # Scan Folder is primary when a folder is selected/entered but not yet scanned
        want_primary = has_path and not scanned
        target_name = "PrimaryButton" if want_primary else "SecondaryButton"
        if self.scan_btn.objectName() != target_name:
            self.scan_btn.setObjectName(target_name)
            self.scan_btn.setIcon(
                make_icon("scan", "#FFFFFF" if want_primary else "#CBD5E1", 14)
            )
            self.scan_btn.style().unpolish(self.scan_btn)
            self.scan_btn.style().polish(self.scan_btn)
        self.rescan_btn.setEnabled(has_path)
        self.clear_folder_btn.setEnabled(has_path or scanned or bool(self._items))

    # --- Section 02: Channel ---
    def _build_section_02_channel(self, parent_lay: QVBoxLayout) -> None:
        card, lay, hdr = self._make_section_card("02", "Channel")
        self._channel_auth_badge = StatusBadge("No Channel", "pending")
        hdr.addWidget(self._channel_auth_badge)

        self._channel_search_edit = QLineEdit()
        self._channel_search_edit.setPlaceholderText("Filter channels…")
        self._channel_search_edit.textChanged.connect(self._filter_channels_combo)
        self._channel_search_edit.setVisible(False)
        lay.addWidget(self._channel_search_edit)

        row = QHBoxLayout()
        row.setSpacing(6)
        self.channel_combo = QComboBox()
        self.channel_combo.currentIndexChanged.connect(self._on_channel_changed)
        self._refresh_channels_btn = QPushButton("Reload")
        self._refresh_channels_btn.setObjectName("SecondaryButton")
        self._refresh_channels_btn.setIcon(make_icon("refresh", "#CBD5E1", 14))
        self._refresh_channels_btn.setToolTip("Reload channel list and authentication state")
        self._refresh_channels_btn.clicked.connect(self.refresh_channels_non_destructive)
        row.addWidget(self.channel_combo, 1)
        row.addWidget(self._refresh_channels_btn)
        lay.addLayout(row)

        self._channel_meta_label = QLabel(
            "Select a configured YouTube channel to load playlists, templates, and defaults."
        )
        self._channel_meta_label.setWordWrap(True)
        self._channel_meta_label.setObjectName("MetaText")
        lay.addWidget(self._channel_meta_label)

        # Conditional Auth Warning Banner
        self._auth_warning_banner = QFrame()
        self._auth_warning_banner.setObjectName("AuthWarningBanner")
        aw_lay = QVBoxLayout(self._auth_warning_banner)
        aw_lay.setContentsMargins(10, 8, 10, 8)
        aw_lay.setSpacing(6)
        self._auth_warning_text = QLabel(
            "Channel browser profile is not verified yet. Sign in and verify identity before uploading to live YouTube Studio."
        )
        self._auth_warning_text.setWordWrap(True)
        self._auth_warning_text.setStyleSheet("color: #F5C77E; font-size: 11px;")
        aw_btns = QHBoxLayout()
        aw_btns.setSpacing(6)
        self.open_login_btn = QPushButton("Open Browser Login")
        self.open_login_btn.setObjectName("SecondaryButton")
        self.open_login_btn.clicked.connect(self._open_channel_login)
        self.verify_identity_btn = QPushButton("Verify Identity")
        self.verify_identity_btn.setObjectName("SecondaryButton")
        self.verify_identity_btn.clicked.connect(self._verify_channel_identity)
        aw_btns.addWidget(self.open_login_btn)
        aw_btns.addWidget(self.verify_identity_btn)
        aw_btns.addStretch(1)
        aw_lay.addWidget(self._auth_warning_text)
        aw_lay.addLayout(aw_btns)
        self._auth_warning_banner.setVisible(False)
        lay.addWidget(self._auth_warning_banner)

        parent_lay.addWidget(card)

    def _filter_channels_combo(self, query: str) -> None:
        if self._updating_ui:
            return
        q = query.strip().lower()
        cur_cid = self.channel_combo.currentData()
        self._updating_ui = True
        try:
            self.channel_combo.clear()
            for ch in self._channels:
                name = str(ch.get("name") or "")
                if q and q not in name.lower():
                    continue
                enabled = bool(ch.get("is_enabled", True))
                label = name if enabled else f"{name} (Disabled)"
                self.channel_combo.addItem(label, ch["id"])
            if cur_cid:
                idx = self.channel_combo.findData(cur_cid)
                if idx >= 0:
                    self.channel_combo.setCurrentIndex(idx)
        finally:
            self._updating_ui = False

    # --- Section 03: Description ---
    def _build_section_03_description(self, parent_lay: QVBoxLayout) -> None:
        card, lay, hdr = self._make_section_card("03", "Description")
        self._desc_status_chip = QLabel("None")
        self._desc_status_chip.setObjectName("ChipBadge")
        hdr.addWidget(self._desc_status_chip)

        mode_row = QHBoxLayout()
        mode_row.setContentsMargins(0, 0, 0, 0)
        mode_row.setSpacing(6)
        self.desc_mode_none = QRadioButton("None")
        self.desc_mode_template = QRadioButton("Description Template")
        self.desc_mode_txt = QRadioButton("Individual TXT")
        self.desc_mode_none.setChecked(True)
        self._desc_mode_group = QButtonGroup(self)
        for rb in (self.desc_mode_none, self.desc_mode_template, self.desc_mode_txt):
            self._style_segmented_radio(rb)
            rb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            self._desc_mode_group.addButton(rb)
            rb.toggled.connect(self._on_description_config_changed)
            mode_row.addWidget(rb, 1)
        lay.addLayout(mode_row)

        # Missing TXT Warning Strip (stacked cleanly so buttons never clip)
        self._txt_warning_bar = QFrame()
        self._txt_warning_bar.setObjectName("SimBanner")
        tw_lay = QVBoxLayout(self._txt_warning_bar)
        tw_lay.setContentsMargins(10, 8, 10, 8)
        tw_lay.setSpacing(6)
        self._txt_warning_label = QLabel("")
        self._txt_warning_label.setObjectName("SimBannerText")
        self._txt_warning_label.setWordWrap(True)
        tw_btns = QHBoxLayout()
        tw_btns.setSpacing(6)
        self._use_tpl_missing_btn = QPushButton("Fill Missing with Template")
        self._use_tpl_missing_btn.setObjectName("SecondaryButton")
        self._use_tpl_missing_btn.clicked.connect(self._fill_missing_txt_with_template)
        self._exclude_missing_txt_btn = QPushButton("Exclude Missing TXT")
        self._exclude_missing_txt_btn.setObjectName("GhostButton")
        self._exclude_missing_txt_btn.clicked.connect(self._exclude_missing_txt_items)
        tw_btns.addWidget(self._use_tpl_missing_btn)
        tw_btns.addWidget(self._exclude_missing_txt_btn)
        tw_btns.addStretch(1)
        tw_lay.addWidget(self._txt_warning_label)
        tw_lay.addLayout(tw_btns)
        self._txt_warning_bar.setVisible(False)
        lay.addWidget(self._txt_warning_bar)

        # Contextual Individual TXT Preview Panel
        self._txt_panel = QFrame()
        self._txt_panel.setObjectName("SubtleGroup")
        txt_lay = QVBoxLayout(self._txt_panel)
        txt_lay.setContentsMargins(10, 10, 10, 10)
        txt_lay.setSpacing(6)
        txt_lbl = QLabel("Matched TXT Description Preview")
        txt_lbl.setObjectName("FieldLabel")
        txt_lay.addWidget(txt_lbl)
        self.txt_preview = QPlainTextEdit()
        self.txt_preview.setReadOnly(True)
        self.txt_preview.setMinimumHeight(132)
        self.txt_preview.setMaximumHeight(210)
        self.txt_preview.setPlaceholderText("Matched .txt description preview for the selected video…")
        txt_lay.addWidget(self.txt_preview)
        lay.addWidget(self._txt_panel)
        self._txt_panel.setVisible(False)

        # Contextual Template Panel
        self._tpl_panel = QFrame()
        self._tpl_panel.setObjectName("SubtleGroup")
        tpl_lay = QVBoxLayout(self._tpl_panel)
        tpl_lay.setContentsMargins(10, 10, 10, 10)
        tpl_lay.setSpacing(8)

        self.template_combo = QComboBox()
        self.template_combo.currentIndexChanged.connect(self._on_description_config_changed)
        tpl_lay.addWidget(make_field_group("Active Template", self.template_combo))

        tpl_btns = QHBoxLayout()
        tpl_btns.setSpacing(6)
        self.apply_tpl_all_btn = QPushButton("Apply to All")
        self.apply_tpl_all_btn.setObjectName("SecondaryButton")
        self.apply_tpl_all_btn.clicked.connect(self._apply_template_to_all)
        self.reset_desc_overrides_btn = QPushButton("Reset Overrides")
        self.reset_desc_overrides_btn.setObjectName("GhostButton")
        self.reset_desc_overrides_btn.clicked.connect(self._reset_description_overrides)
        self.edit_tpl_btn = QPushButton("Edit Template")
        self.edit_tpl_btn.setObjectName("GhostButton")
        self.edit_tpl_btn.clicked.connect(self._open_template_editor)
        tpl_btns.addWidget(self.apply_tpl_all_btn)
        tpl_btns.addWidget(self.reset_desc_overrides_btn)
        tpl_btns.addStretch(1)
        tpl_btns.addWidget(self.edit_tpl_btn)
        tpl_lay.addLayout(tpl_btns)

        self.template_preview = QPlainTextEdit()
        self.template_preview.setReadOnly(True)
        self.template_preview.setMinimumHeight(132)
        self.template_preview.setMaximumHeight(210)
        self.template_preview.setPlaceholderText("Rendered description preview for the selected video…")
        tpl_lay.addWidget(self.template_preview)
        self._tpl_panel.setVisible(False)
        lay.addWidget(self._tpl_panel)

        parent_lay.addWidget(card)

    # --- Section 04: Playlist ---
    def _build_section_04_playlist(self, parent_lay: QVBoxLayout) -> None:
        card, lay, hdr = self._make_section_card("04", "Playlist")
        self._playlist_preview_chip = QLabel("None")
        self._playlist_preview_chip.setObjectName("ChipBadge")
        hdr.addWidget(self._playlist_preview_chip)

        self.playlist_combo = QComboBox()
        self.playlist_combo.currentIndexChanged.connect(self._on_playlist_changed)
        lay.addWidget(self.playlist_combo)

        pl_btns = QHBoxLayout()
        pl_btns.setSpacing(6)
        self.refresh_playlists_btn = QPushButton("Refresh Playlists")
        self.refresh_playlists_btn.setObjectName("SecondaryButton")
        self.refresh_playlists_btn.setIcon(make_icon("refresh", "#CBD5E1", 14))
        self.refresh_playlists_btn.clicked.connect(self._refresh_playlists)

        self.toggle_new_playlist_btn = QPushButton("+ New Playlist")
        self.toggle_new_playlist_btn.setObjectName("SecondaryButton")
        self.toggle_new_playlist_btn.clicked.connect(self._toggle_new_playlist_form)

        self.apply_playlist_all_btn = QPushButton("Apply to All")
        self.apply_playlist_all_btn.setObjectName("GhostButton")
        self.apply_playlist_all_btn.clicked.connect(self._on_playlist_changed)

        pl_btns.addWidget(self.refresh_playlists_btn)
        pl_btns.addWidget(self.toggle_new_playlist_btn)
        pl_btns.addStretch(1)
        pl_btns.addWidget(self.apply_playlist_all_btn)
        lay.addLayout(pl_btns)

        # Inline 2-row New Playlist Sub-form (no horizontal clipping)
        self._new_playlist_frame = QFrame()
        self._new_playlist_frame.setObjectName("SubtleGroup")
        np_lay = QVBoxLayout(self._new_playlist_frame)
        np_lay.setContentsMargins(10, 8, 10, 8)
        np_lay.setSpacing(6)
        np_row1 = QHBoxLayout()
        np_row1.setSpacing(6)
        self.new_playlist_title_edit = QLineEdit()
        self.new_playlist_title_edit.setPlaceholderText("New YouTube playlist title…")
        self.new_playlist_vis_combo = QComboBox()
        self.new_playlist_vis_combo.addItem("Public", "public")
        self.new_playlist_vis_combo.addItem("Unlisted", "unlisted")
        self.new_playlist_vis_combo.addItem("Private", "private")
        np_row1.addWidget(self.new_playlist_title_edit, 1)
        np_row1.addWidget(self.new_playlist_vis_combo)
        np_lay.addLayout(np_row1)

        np_row2 = QHBoxLayout()
        np_row2.setSpacing(6)
        cancel_np_btn = QPushButton("Cancel")
        cancel_np_btn.setObjectName("GhostButton")
        cancel_np_btn.clicked.connect(lambda: self._new_playlist_frame.setVisible(False))
        self.create_playlist_btn = QPushButton("Create in Studio")
        self.create_playlist_btn.setObjectName("PrimaryButton")
        self.create_playlist_btn.clicked.connect(self._create_playlist_in_studio)
        np_row2.addStretch(1)
        np_row2.addWidget(cancel_np_btn)
        np_row2.addWidget(self.create_playlist_btn)
        np_lay.addLayout(np_row2)

        self._new_playlist_frame.setVisible(False)
        lay.addWidget(self._new_playlist_frame)

        self._playlist_status_label = QLabel("")
        self._playlist_status_label.setObjectName("MetaText")
        self._playlist_status_label.setWordWrap(True)
        lay.addWidget(self._playlist_status_label)

        parent_lay.addWidget(card)

    # --- Section 05: Audience ---
    def _build_section_05_audience(self, parent_lay: QVBoxLayout) -> None:
        card, lay, hdr = self._make_section_card("05", "Audience")
        self._audience_badge = QLabel("Default: Not Made for Kids")
        self._audience_badge.setObjectName("ChipBadge")
        hdr.addWidget(self._audience_badge)

        aud_grid = QGridLayout()
        aud_grid.setContentsMargins(0, 0, 0, 0)
        aud_grid.setSpacing(6)
        self.audience_not_kids = QRadioButton("No, it's not made for kids")
        self.audience_made_kids = QRadioButton("Yes, it's made for kids")
        self.audience_not_kids.setChecked(True)
        self._audience_group = QButtonGroup(self)
        for idx, rb in enumerate((self.audience_not_kids, self.audience_made_kids)):
            self._style_segmented_radio(rb)
            self._audience_group.addButton(rb)
            rb.toggled.connect(self._on_audience_changed)
            aud_grid.addWidget(rb, 0, idx)
        lay.addLayout(aud_grid)

        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(8)
        note = QLabel("COPPA default applies to all videos unless overridden in Inspector.")
        note.setObjectName("MetaText")
        note.setWordWrap(True)
        self.apply_audience_all_btn = QPushButton("Apply to All")
        self.apply_audience_all_btn.setObjectName("GhostButton")
        self.apply_audience_all_btn.clicked.connect(self._apply_audience_to_all)
        bottom_row.addWidget(note, 1)
        bottom_row.addWidget(self.apply_audience_all_btn)
        lay.addLayout(bottom_row)
        parent_lay.addWidget(card)

    # --- Section 06: Video Elements & Additional Settings ---
    def _build_section_06_advanced(self, parent_lay: QVBoxLayout) -> None:
        card, lay, hdr = self._make_section_card("06", "Video Elements")
        self._adv_summary_chip = QLabel("Tags: 0/500 · SRT: Off")
        self._adv_summary_chip.setObjectName("ChipBadge")
        hdr.addWidget(self._adv_summary_chip)

        # Tags Subsection
        tags_hdr = QHBoxLayout()
        tags_lbl = QLabel("Tags")
        tags_lbl.setObjectName("SubSectionTitle")
        self.tags_counter_label = QLabel("0 / 500 chars")
        self.tags_counter_label.setObjectName("MetaText")
        tags_hdr.addWidget(tags_lbl)
        tags_hdr.addStretch(1)
        tags_hdr.addWidget(self.tags_counter_label)
        lay.addLayout(tags_hdr)

        tag_add_row = QHBoxLayout()
        tag_add_row.setSpacing(6)
        self.tag_input_edit = QLineEdit()
        self.tag_input_edit.setPlaceholderText("Add tags (comma-separated or press Enter)…")
        self.tag_input_edit.returnPressed.connect(self._add_tags_from_input)
        self.add_tag_btn = QPushButton("Add Tag")
        self.add_tag_btn.setObjectName("SecondaryButton")
        self.add_tag_btn.clicked.connect(self._add_tags_from_input)
        tag_add_row.addWidget(self.tag_input_edit, 1)
        tag_add_row.addWidget(self.add_tag_btn)
        lay.addLayout(tag_add_row)

        self._tag_chips_host = QWidget()
        self._tag_chips_flow = FlowLayout(self._tag_chips_host, margin=0, h_spacing=6, v_spacing=6)
        self._tag_chips_host.setVisible(False)
        lay.addWidget(self._tag_chips_host)

        tag_act_row = QHBoxLayout()
        tag_act_row.setSpacing(6)
        self.apply_tags_all_btn = QPushButton("Apply Tags to All")
        self.apply_tags_all_btn.setObjectName("GhostButton")
        self.apply_tags_all_btn.clicked.connect(self._apply_tags_to_all)
        self.clear_tags_btn = QPushButton("Clear Tags")
        self.clear_tags_btn.setObjectName("GhostButton")
        self.clear_tags_btn.clicked.connect(self._clear_all_tags)
        tag_act_row.addWidget(self.apply_tags_all_btn)
        tag_act_row.addWidget(self.clear_tags_btn)
        tag_act_row.addStretch(1)
        lay.addLayout(tag_act_row)

        # Tag Templates (clean 2-row group)
        tt_frame = QFrame()
        tt_frame.setObjectName("SubtleGroup")
        tt_lay = QVBoxLayout(tt_frame)
        tt_lay.setContentsMargins(10, 8, 10, 8)
        tt_lay.setSpacing(6)
        self.tag_template_combo = QComboBox()
        tt_lay.addWidget(self.tag_template_combo)

        tt_btns = QHBoxLayout()
        tt_btns.setSpacing(6)
        self.apply_tag_tpl_btn = QPushButton("Apply Template")
        self.apply_tag_tpl_btn.setObjectName("SecondaryButton")
        self.apply_tag_tpl_btn.clicked.connect(self._apply_selected_tag_template)
        self.save_tag_tpl_btn = QPushButton("Save Tag Template")
        self.save_tag_tpl_btn.setObjectName("SecondaryButton")
        self.save_tag_tpl_btn.clicked.connect(self._save_current_tag_template)
        self.del_tag_tpl_btn = QPushButton("Delete")
        self.del_tag_tpl_btn.setObjectName("DangerGhostButton")
        self.del_tag_tpl_btn.clicked.connect(self._delete_selected_tag_template)
        tt_btns.addWidget(self.apply_tag_tpl_btn)
        tt_btns.addWidget(self.save_tag_tpl_btn)
        tt_btns.addStretch(1)
        tt_btns.addWidget(self.del_tag_tpl_btn)
        tt_lay.addLayout(tt_btns)

        self._tag_tpl_status_label = QLabel("")
        self._tag_tpl_status_label.setObjectName("MetaText")
        self._tag_tpl_status_label.setWordWrap(True)
        self._tag_tpl_status_label.setVisible(False)
        tt_lay.addWidget(self._tag_tpl_status_label)
        lay.addWidget(tt_frame)

        lay.addWidget(make_divider())

        # Subtitles Subsection
        sub_hdr = QLabel("Subtitles")
        sub_hdr.setObjectName("SubSectionTitle")
        lay.addWidget(sub_hdr)
        self.subtitles_enabled_cb = QCheckBox("Upload matched SRT subtitles (when available in folder)")
        self.subtitles_enabled_cb.setChecked(False)
        self.subtitles_enabled_cb.toggled.connect(self._recompute_and_refresh_tables)
        lay.addWidget(self.subtitles_enabled_cb)
        sub_note = QLabel(
            "Automatically pairs .srt files sharing a video filename. Per-video subtitle overrides remain available in Video Inspector."
        )
        sub_note.setObjectName("MetaText")
        sub_note.setWordWrap(True)
        lay.addWidget(sub_note)
        parent_lay.addWidget(card)

    # --- Section 07: Visibility ---
    def _build_section_07_visibility(self, parent_lay: QVBoxLayout) -> None:
        card, lay, hdr = self._make_section_card("07", "Visibility")
        self._confirm_policy_badge = StatusBadge("Manual Confirmation", "awaiting_confirmation")
        hdr.addWidget(self._confirm_policy_badge)

        vis_grid = QGridLayout()
        vis_grid.setContentsMargins(0, 0, 0, 0)
        vis_grid.setSpacing(6)
        self.vis_private = QRadioButton("Private")
        self.vis_unlisted = QRadioButton("Unlisted")
        self.vis_public = QRadioButton("Public")
        self.vis_schedule = QRadioButton("Schedule")
        self.vis_private.setChecked(True)
        self._vis_group = QButtonGroup(self)
        for idx, rb in enumerate((self.vis_private, self.vis_unlisted, self.vis_public, self.vis_schedule)):
            self._style_segmented_radio(rb)
            self._vis_group.addButton(rb)
            rb.toggled.connect(self._on_visibility_changed)
            vis_grid.addWidget(rb, 0, idx)
        lay.addLayout(vis_grid)
        self._build_schedule_subsection(lay)
        parent_lay.addWidget(card)

    # --- Section 08: Advanced Settings ---
    def _build_section_08_advanced_settings(self, parent_lay: QVBoxLayout) -> None:
        card, lay, _hdr = self._make_section_card("08", "Advanced Settings")

        cd_row = QHBoxLayout()
        cd_row.setSpacing(6)
        cd_lbl = QLabel("Inter-Video Cooldown:")
        cd_lbl.setObjectName("FieldLabel")
        cd_lbl.setToolTip(
            "Wait a randomized number of seconds after each video completes before starting the next "
            "to mimic human pacing and avoid YouTube Studio burst limits."
        )
        self.cooldown_min_spin = QSpinBox()
        self.cooldown_min_spin.setRange(0, 300)
        self.cooldown_min_spin.setValue(5)
        self.cooldown_min_spin.setSuffix(" s")
        self._protect_wheel(self.cooldown_min_spin)
        self.cooldown_min_spin.valueChanged.connect(self._on_cooldown_changed)
        to_lbl = QLabel("to")
        to_lbl.setObjectName("MetaText")
        self.cooldown_max_spin = QSpinBox()
        self.cooldown_max_spin.setRange(0, 600)
        self.cooldown_max_spin.setValue(10)
        self.cooldown_max_spin.setSuffix(" s")
        self._protect_wheel(self.cooldown_max_spin)
        self.cooldown_max_spin.valueChanged.connect(self._on_cooldown_changed)
        cd_row.addWidget(cd_lbl)
        cd_row.addStretch(1)
        cd_row.addWidget(self.cooldown_min_spin)
        cd_row.addWidget(to_lbl)
        cd_row.addWidget(self.cooldown_max_spin)
        lay.addLayout(cd_row)

        cd_note = QLabel(
            "Adds a randomized pause between batch uploads to mimic human pacing and reduce YouTube Studio burst limits."
        )
        cd_note.setObjectName("MetaText")
        cd_note.setWordWrap(True)
        lay.addWidget(cd_note)
        parent_lay.addWidget(card)

    # --- Embedded Schedule Subsection inside 07 Visibility (Visible ONLY when Visibility == Schedule) ---
    def _build_schedule_subsection(self, parent_lay: QVBoxLayout) -> None:
        self.schedule_card = QWidget()
        lay = QVBoxLayout(self.schedule_card)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(10)

        lay.addWidget(make_divider())

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        ttl = QLabel("Schedule")
        ttl.setObjectName("SubSectionTitle")
        self._sched_summary_chip = QLabel("Multi-Day Range")
        self._sched_summary_chip.setObjectName("ChipBadge")
        hdr.addWidget(ttl)
        hdr.addStretch(1)
        hdr.addWidget(self._sched_summary_chip)
        lay.addLayout(hdr)

        # 1. Schedule Mode Segmented Row
        sm_grid = QGridLayout()
        sm_grid.setContentsMargins(0, 0, 0, 0)
        sm_grid.setSpacing(6)
        self.sched_mode_same_day = QRadioButton("Same Day")
        self.sched_mode_multi_day = QRadioButton("Multi-Day Range")
        self.sched_mode_specific = QRadioButton("Specific Dates")
        self.sched_mode_multi_day.setChecked(True)
        self._sched_mode_group = QButtonGroup(self)
        for idx, rb in enumerate((self.sched_mode_same_day, self.sched_mode_multi_day, self.sched_mode_specific)):
            self._style_segmented_radio(rb)
            self._sched_mode_group.addButton(rb)
            rb.toggled.connect(self._on_schedule_config_changed)
            sm_grid.addWidget(rb, 0, idx)
        lay.addLayout(sm_grid)

        # 2–5. Clean 2-Column Label-Above-Control Fields (prevents horizontal clipping)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(8)
        tomorrow = QDate.currentDate().addDays(1)

        self.sched_start_date = _ScheduleDateEdit(tomorrow)
        self._configure_schedule_date_edit(self.sched_start_date, tomorrow)
        self.sched_start_date.dateChanged.connect(self._on_start_date_changed)
        self._start_date_group = make_field_group("Start Date", self.sched_start_date)
        grid.addWidget(self._start_date_group, 0, 0)

        self.sched_end_date = _ScheduleDateEdit(tomorrow.addDays(2))
        self._configure_schedule_date_edit(self.sched_end_date, tomorrow.addDays(2))
        self.sched_end_date.dateChanged.connect(self._on_end_date_changed)
        self._end_date_group = make_field_group("End Date", self.sched_end_date)
        self._end_date_lbl = self._end_date_group.findChild(QLabel)
        grid.addWidget(self._end_date_group, 0, 1)

        self.sched_first_time = QTimeEdit(QTime(10, 0))
        self.sched_first_time.setDisplayFormat("HH:mm")
        self._protect_wheel(self.sched_first_time)
        self.sched_first_time.timeChanged.connect(self._on_first_time_changed)
        grid.addWidget(make_field_group("Start Time", self.sched_first_time), 1, 0)

        iv_wrap = QWidget()
        iv_box = QHBoxLayout(iv_wrap)
        iv_box.setContentsMargins(0, 0, 0, 0)
        iv_box.setSpacing(6)
        self.sched_interval_hours = QSpinBox()
        self.sched_interval_hours.setRange(0, 48)
        self.sched_interval_hours.setValue(2)
        self.sched_interval_hours.setSuffix("h")
        self._protect_wheel(self.sched_interval_hours)
        self.sched_interval_hours.valueChanged.connect(self._on_schedule_config_changed)
        self.sched_interval_mins = QSpinBox()
        self.sched_interval_mins.setRange(0, 59)
        self.sched_interval_mins.setValue(0)
        self.sched_interval_mins.setSuffix("m")
        self._protect_wheel(self.sched_interval_mins)
        self.sched_interval_mins.valueChanged.connect(self._on_schedule_config_changed)
        iv_box.addWidget(self.sched_interval_hours, 1)
        iv_box.addWidget(self.sched_interval_mins, 1)
        grid.addWidget(make_field_group("Upload Interval", iv_wrap), 1, 1)

        self.sched_max_per_day = QSpinBox()
        self.sched_max_per_day.setRange(1, 100)
        self.sched_max_per_day.setValue(4)
        self._protect_wheel(self.sched_max_per_day)
        self.sched_max_per_day.valueChanged.connect(self._on_schedule_config_changed)
        grid.addWidget(make_field_group("Daily Upload Cap", self.sched_max_per_day), 2, 0)

        self.sched_timezone_combo = _TimezoneComboBox()
        self.sched_timezone_combo.populate_timezones(include_system_default=True)
        self.sched_timezone_combo.set_timezone_value(SYSTEM_TIMEZONE_SENTINEL)
        self._protect_wheel(self.sched_timezone_combo)
        self.sched_timezone_combo.currentTextChanged.connect(self._on_schedule_timezone_changed)
        grid.addWidget(make_field_group("Timezone", self.sched_timezone_combo), 2, 1)

        self.sched_window_start = QTimeEdit(QTime(8, 0))
        self.sched_window_start.setDisplayFormat("HH:mm")
        self._protect_wheel(self.sched_window_start)
        self.sched_window_start.timeChanged.connect(self._on_window_start_changed)
        grid.addWidget(make_field_group("Window Start", self.sched_window_start), 3, 0)

        self.sched_window_end = QTimeEdit(QTime(22, 0))
        self.sched_window_end.setDisplayFormat("HH:mm")
        self._protect_wheel(self.sched_window_end)
        self.sched_window_end.timeChanged.connect(self._on_schedule_config_changed)
        grid.addWidget(make_field_group("Window End", self.sched_window_end), 3, 1)
        lay.addLayout(grid)

        # Timezone Notice & Local Conversion Helper Strip
        self._tz_notice_frame = QFrame()
        self._tz_notice_frame.setObjectName("SubtleGroup")
        tz_row = QHBoxLayout(self._tz_notice_frame)
        tz_row.setContentsMargins(10, 7, 10, 7)
        tz_row.setSpacing(8)
        self._tz_notice_label = QLabel("")
        self._tz_notice_label.setStyleSheet("font-size: 11px; color: #94A3B8;")
        self._tz_notice_label.setWordWrap(True)
        self.use_local_tz_btn = QPushButton("Use System TZ")
        self.use_local_tz_btn.setObjectName("SecondaryButton")
        self.use_local_tz_btn.setToolTip(
            f"Follow your operating system's current timezone ({self._system_timezone})."
        )
        self.use_local_tz_btn.clicked.connect(self._use_local_timezone)
        self.use_local_tz_btn.setVisible(False)
        tz_row.addWidget(self._tz_notice_label, 1)
        tz_row.addWidget(self.use_local_tz_btn)
        lay.addWidget(self._tz_notice_frame)
        self._update_timezone_notice()

        # Specific Dates Picker Panel (visible ONLY when mode == specific_dates)
        self._specific_dates_panel = QFrame()
        self._specific_dates_panel.setObjectName("SubtleGroup")
        sd_lay = QVBoxLayout(self._specific_dates_panel)
        sd_lay.setContentsMargins(10, 8, 10, 8)
        sd_lay.setSpacing(6)
        sd_top = QHBoxLayout()
        sd_top.setSpacing(6)
        self.specific_date_picker = _ScheduleDateEdit(tomorrow)
        self._configure_schedule_date_edit(self.specific_date_picker, tomorrow)
        self.add_specific_date_btn = QPushButton("+ Add Date")
        self.add_specific_date_btn.setObjectName("SecondaryButton")
        self.add_specific_date_btn.clicked.connect(self._add_specific_date)
        self.remove_specific_date_btn = QPushButton("Remove")
        self.remove_specific_date_btn.setObjectName("GhostButton")
        self.remove_specific_date_btn.clicked.connect(self._remove_specific_date)
        sd_top.addWidget(self.specific_date_picker, 1)
        sd_top.addWidget(self.add_specific_date_btn)
        sd_top.addWidget(self.remove_specific_date_btn)
        sd_lay.addLayout(sd_top)

        self.specific_dates_list = QListWidget()
        self.specific_dates_list.setMaximumHeight(80)
        sd_lay.addWidget(self.specific_dates_list)
        self._specific_dates_panel.setVisible(False)
        lay.addWidget(self._specific_dates_panel)

        # Capacity Breakdown & Auto-Fit Strip
        cap_box = QFrame()
        cap_box.setObjectName("SubtleGroup")
        fit_row = QHBoxLayout(cap_box)
        fit_row.setContentsMargins(10, 8, 10, 8)
        fit_row.setSpacing(8)
        self._sched_capacity_label = QLabel("")
        self._sched_capacity_label.setStyleSheet("font-size: 11px; color: #A3B0C2;")
        self._sched_capacity_label.setWordWrap(True)
        self.sched_auto_fit_btn = QPushButton("Auto-Fit Dates")
        self.sched_auto_fit_btn.setObjectName("SecondaryButton")
        self.sched_auto_fit_btn.setToolTip(
            "Automatically extend End Date (or add Specific Dates) to fit all selected videos."
        )
        self.sched_auto_fit_btn.clicked.connect(lambda: self._auto_fit_schedule_dates(switch_same_day=True))
        fit_row.addWidget(self._sched_capacity_label, 1)
        fit_row.addWidget(self.sched_auto_fit_btn)
        lay.addWidget(cap_box)

        # Set as Premiere option (YouTube Studio Schedule -> Set as Premiere)
        premiere_box = QFrame()
        premiere_box.setObjectName("SubtleGroup")
        prem_row = QHBoxLayout(premiere_box)
        prem_row.setContentsMargins(10, 7, 10, 7)
        prem_row.setSpacing(8)
        self.set_as_premiere_cb = QCheckBox("Set as Premiere")
        self.set_as_premiere_cb.setChecked(False)
        self.set_as_premiere_cb.setToolTip(
            "Check 'Set as Premiere' in YouTube Studio after scheduling date and time."
        )
        self.set_as_premiere_cb.toggled.connect(self._on_schedule_config_changed)
        prem_hint = QLabel("Automatically checks 'Set as Premiere' in YouTube Studio after scheduling.")
        prem_hint.setStyleSheet("font-size: 11px; color: #8B95A5;")
        prem_hint.setWordWrap(True)
        prem_row.addWidget(self.set_as_premiere_cb)
        prem_row.addWidget(prem_hint, 1)
        lay.addWidget(premiere_box)

        self.schedule_card.setVisible(False)
        parent_lay.addWidget(self.schedule_card)

    # --- Right Column: Video Queue Centerpiece ---
    def _build_right_batch_preview(self, parent_lay: QVBoxLayout) -> None:
        card = QFrame()
        card.setObjectName("QueueCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        ttl = QLabel("Video Queue")
        ttl.setObjectName("SectionTitle")
        self._table_count_label = QLabel("0 / 0 selected")
        self._table_count_label.setObjectName("ChipBadge")
        self._queue_ready_pill = OverrideBadge("0 Ready", "ready")
        self._queue_warn_pill = OverrideBadge("0 Attention", "warning")
        self._queue_warn_pill.setVisible(False)
        hdr.addWidget(ttl)
        hdr.addStretch(1)
        hdr.addWidget(self._table_count_label)
        hdr.addWidget(self._queue_ready_pill)
        hdr.addWidget(self._queue_warn_pill)
        lay.addLayout(hdr)

        # Grouped Toolbar
        tbar = QHBoxLayout()
        tbar.setSpacing(6)
        self.select_all_btn = QPushButton("Select All")
        self.select_all_btn.setObjectName("GhostButton")
        self.select_all_btn.setIcon(make_icon("check_all", "#CBD5E1", 14))
        self.select_all_btn.clicked.connect(lambda: self._set_all_selected(True))

        self.deselect_all_btn = QPushButton("Deselect")
        self.deselect_all_btn.setObjectName("GhostButton")
        self.deselect_all_btn.setIcon(make_icon("uncheck_all", "#A3B0C2", 14))
        self.deselect_all_btn.clicked.connect(lambda: self._set_all_selected(False))

        self.move_up_btn = QPushButton()
        self.move_up_btn.setObjectName("IconToolBtn")
        self.move_up_btn.setIcon(make_icon("arrow_up", "#CBD5E1", 14))
        self.move_up_btn.setToolTip("Move focused video up")
        self.move_up_btn.setAccessibleName("Move Up")
        self.move_up_btn.clicked.connect(lambda: self._move_focused_item(-1))

        self.move_down_btn = QPushButton()
        self.move_down_btn.setObjectName("IconToolBtn")
        self.move_down_btn.setIcon(make_icon("arrow_down", "#CBD5E1", 14))
        self.move_down_btn.setToolTip("Move focused video down")
        self.move_down_btn.setAccessibleName("Move Down")
        self.move_down_btn.clicked.connect(lambda: self._move_focused_item(1))

        self.batch_rename_btn = QPushButton("Batch Rename…")
        self.batch_rename_btn.setObjectName("SecondaryButton")
        self.batch_rename_btn.setIcon(make_icon("rename", "#CBD5E1", 14))
        self.batch_rename_btn.clicked.connect(self._open_batch_rename_dialog)

        self.remove_item_btn = QPushButton("Remove")
        self.remove_item_btn.setObjectName("DangerGhostButton")
        self.remove_item_btn.setIcon(make_icon("trash", "#F16D75", 14))
        self.remove_item_btn.setToolTip("Remove focused video from this upload batch")
        self.remove_item_btn.clicked.connect(self._remove_focused_item)

        tbar.addWidget(self.select_all_btn)
        tbar.addWidget(self.deselect_all_btn)
        tbar.addWidget(make_vdivider())
        tbar.addWidget(self.move_up_btn)
        tbar.addWidget(self.move_down_btn)
        tbar.addWidget(self.batch_rename_btn)
        tbar.addStretch(1)
        tbar.addWidget(self.remove_item_btn)
        lay.addLayout(tbar)

        # Stack: Empty State vs Populated Video Table
        self._queue_stack = QStackedWidget()
        self._queue_empty_state = EmptyStateWidget(
            "video",
            "Your video queue is empty",
            "Select and scan a video folder in the left panel to load videos, thumbnails, descriptions, and subtitles.",
            action_text="Choose Video Folder",
            on_action=self._browse_folder,
            compact=False,
        )
        self._queue_stack.addWidget(self._queue_empty_state)

        self.preview_table = QTableWidget(0, 8)
        self.preview_table.setObjectName("VideoQueueTable")
        self.preview_table.setShowGrid(False)
        self.preview_table.setAlternatingRowColors(True)
        self.preview_table.verticalHeader().setVisible(False)
        self.preview_table.verticalHeader().setDefaultSectionSize(44)
        self.preview_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.preview_table.setHorizontalHeaderLabels(
            ["", "Video File", "Size", "Thumbnail", "Description", "Subtitles", "YouTube Title", "Status"]
        )
        hh = self.preview_table.horizontalHeader()
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        hh.setStretchLastSection(False)
        hh.setMinimumSectionSize(32)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(7, QHeaderView.ResizeMode.Fixed)
        self.preview_table.setColumnWidth(0, 40)
        self.preview_table.setColumnWidth(2, 58)
        self.preview_table.setColumnWidth(3, 104)
        self.preview_table.setColumnWidth(4, 92)
        self.preview_table.setColumnWidth(5, 86)
        self.preview_table.setColumnWidth(7, 82)
        self.preview_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.preview_table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self.preview_table.setMinimumHeight(290)
        self.preview_table.currentCellChanged.connect(self._on_table_row_focused)
        self._queue_stack.addWidget(self.preview_table)

        lay.addWidget(self._queue_stack)
        parent_lay.addWidget(card, 1)
        self._update_queue_toolbar_state()

    def _update_queue_toolbar_state(self) -> None:
        has_items = len(self._items) > 0
        idx = next(
            (i for i, it in enumerate(self._items) if it["item_key"] == self._focused_item_key),
            -1,
        )
        sel_cnt = sum(1 for it in self._items if it.get("selected", True))
        self.select_all_btn.setEnabled(has_items and sel_cnt < len(self._items))
        self.deselect_all_btn.setEnabled(has_items and sel_cnt > 0)
        self.move_up_btn.setEnabled(idx > 0)
        self.move_down_btn.setEnabled(0 <= idx < len(self._items) - 1)
        self.remove_item_btn.setEnabled(idx >= 0)
        self.batch_rename_btn.setEnabled(has_items)

    # --- Right Column: Contextual Video Inspector ---
    def _build_right_inspector(self, parent_lay: QVBoxLayout) -> None:
        self._inspector_card = QFrame()
        self._inspector_card.setObjectName("InspectorCard")
        lay = QVBoxLayout(self._inspector_card)
        lay.setContentsMargins(14, 11, 14, 12)
        lay.setSpacing(8)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        self._inspector_toggle_btn = QPushButton()
        self._inspector_toggle_btn.setObjectName("GhostButton")
        self._inspector_toggle_btn.setIcon(make_icon("chevron_down", "#A3B0C2", 14))
        self._inspector_toggle_btn.setFixedSize(26, 26)
        self._inspector_toggle_btn.setToolTip("Collapse or expand Video Inspector")
        self._inspector_toggle_btn.clicked.connect(self._toggle_inspector_collapse)

        ttl = QLabel("Video Inspector")
        ttl.setObjectName("SectionTitle")
        self._inspector_filename = QLabel("No video selected")
        self._inspector_filename.setObjectName("MetaText")
        self._inspector_override_badge = OverrideBadge("Inherited", "inherited")
        self._inspector_override_badge.setVisible(False)

        hdr.addWidget(self._inspector_toggle_btn)
        hdr.addWidget(ttl)
        hdr.addWidget(self._inspector_filename, 1)
        hdr.addWidget(self._inspector_override_badge)
        lay.addLayout(hdr)

        self._inspector_stack = QStackedWidget()

        # Page 0: Compact Empty State (when no video is selected)
        self._inspector_empty = EmptyStateWidget(
            "video",
            "Select a video to inspect",
            "Choose any video from the queue above to customize its thumbnail, title, description, audience, tags, or subtitles.",
            compact=True,
        )
        self._inspector_stack.addWidget(self._inspector_empty)

        # Page 1: Full Per-Video Controls
        insp_body = QWidget()
        body_lay = QVBoxLayout(insp_body)
        body_lay.setContentsMargins(0, 2, 0, 0)
        body_lay.setSpacing(10)

        # 1. Video Identity Strip (16:9 Thumbnail left | Title + Audience + Tags right)
        id_row = QHBoxLayout()
        id_row.setSpacing(12)

        thumb_col = QVBoxLayout()
        thumb_col.setSpacing(6)
        self._insp_thumb_img = QLabel("No Thumbnail")
        self._insp_thumb_img.setFixedSize(192, 108)
        self._insp_thumb_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._insp_thumb_img.setStyleSheet(
            "background-color: #13171F; border: 1px solid #303A4A; border-radius: 6px; color: #758398; font-size: 11px;"
        )
        self.insp_replace_thumb_btn = QPushButton("Replace Thumbnail")
        self.insp_replace_thumb_btn.setObjectName("SecondaryButton")
        self.insp_replace_thumb_btn.setMinimumWidth(192)
        self.insp_replace_thumb_btn.setIcon(make_icon("image", "#CBD5E1", 13))
        self.insp_replace_thumb_btn.clicked.connect(self._replace_item_thumbnail)
        self.insp_thumb_cand_combo = QComboBox()
        self.insp_thumb_cand_combo.setMinimumWidth(192)
        self.insp_thumb_cand_combo.setVisible(False)
        self.insp_thumb_cand_combo.currentIndexChanged.connect(self._on_thumb_candidate_picked)
        thumb_col.addWidget(self._insp_thumb_img)
        thumb_col.addWidget(self.insp_replace_thumb_btn)
        thumb_col.addWidget(self.insp_thumb_cand_combo)
        thumb_col.addStretch(1)
        id_row.addLayout(thumb_col)

        id_right = QVBoxLayout()
        id_right.setSpacing(7)
        title_hdr = QHBoxLayout()
        title_hdr.setSpacing(6)
        self.insp_title_edit = QLineEdit()
        self.insp_title_edit.setPlaceholderText("YouTube video title…")
        self.insp_title_edit.textEdited.connect(self._on_inspector_edited)
        self.insp_allow_dup_cb = QCheckBox("Re-upload")
        self.insp_allow_dup_cb.toggled.connect(self._on_inspector_edited)
        title_hdr.addWidget(self.insp_title_edit, 1)
        title_hdr.addWidget(self.insp_allow_dup_cb)
        id_right.addWidget(make_field_group("YouTube Title", self._wrap_hbox(title_hdr)))

        self._insp_file_meta = QLabel("")
        self._insp_file_meta.setObjectName("MetaText")
        self._insp_file_meta.setWordWrap(True)
        id_right.addWidget(self._insp_file_meta)

        ovr_grid = QGridLayout()
        ovr_grid.setContentsMargins(0, 2, 0, 0)
        ovr_grid.setSpacing(8)
        self._insp_aud_state_badge = OverrideBadge("Inherited", "inherited")
        self.insp_audience_combo = QComboBox()
        self.insp_audience_combo.addItem("Inherit Batch", "")
        self.insp_audience_combo.addItem("Not Made for Kids", "not_made_for_kids")
        self.insp_audience_combo.addItem("Made for Kids", "made_for_kids")
        self.insp_audience_combo.currentIndexChanged.connect(self._on_inspector_edited)
        ovr_grid.addWidget(
            make_field_group("Audience", self.insp_audience_combo, self._insp_aud_state_badge),
            0,
            0,
        )

        self._insp_tags_state_badge = OverrideBadge("Inherited", "inherited")
        self.insp_tags_edit = QLineEdit()
        self.insp_tags_edit.setPlaceholderText("Leave empty to inherit batch tags…")
        self.insp_tags_edit.textEdited.connect(self._on_inspector_edited)
        ovr_grid.addWidget(
            make_field_group("Tags", self.insp_tags_edit, self._insp_tags_state_badge),
            0,
            1,
        )
        id_right.addLayout(ovr_grid)
        id_right.addStretch(1)
        id_row.addLayout(id_right, 1)
        body_lay.addLayout(id_row)

        # 2. Metadata Overrides Group (Description Override)
        meta_grp = QFrame()
        meta_grp.setObjectName("SubtleGroup")
        meta_lay = QVBoxLayout(meta_grp)
        meta_lay.setContentsMargins(10, 9, 10, 9)
        meta_lay.setSpacing(8)

        d_hdr = QHBoxLayout()
        d_hdr.setSpacing(6)
        d_lbl = QLabel("Description Override")
        d_lbl.setObjectName("FieldLabel")
        self._insp_desc_state_badge = OverrideBadge("Inherited", "inherited")
        self.insp_txt_cand_combo = QComboBox()
        self.insp_txt_cand_combo.setVisible(False)
        self.insp_txt_cand_combo.currentIndexChanged.connect(self._on_txt_candidate_picked)
        self.insp_reset_desc_btn = QPushButton("Reset")
        self.insp_reset_desc_btn.setObjectName("GhostButton")
        self.insp_reset_desc_btn.setIcon(make_icon("reset", "#A3B0C2", 13))
        self.insp_reset_desc_btn.clicked.connect(self._reset_focused_desc_override)
        d_hdr.addWidget(d_lbl)
        d_hdr.addWidget(self._insp_desc_state_badge)
        d_hdr.addWidget(self.insp_txt_cand_combo)
        d_hdr.addStretch(1)
        d_hdr.addWidget(self.insp_reset_desc_btn)
        meta_lay.addLayout(d_hdr)

        self.insp_desc_edit = QPlainTextEdit()
        self.insp_desc_edit.setMinimumHeight(136)
        self.insp_desc_edit.setMaximumHeight(220)
        self.insp_desc_edit.textChanged.connect(self._on_inspector_desc_edited)
        meta_lay.addWidget(self.insp_desc_edit)
        body_lay.addWidget(meta_grp)

        # 3. Subtitles Group
        srt_grp = QFrame()
        srt_grp.setObjectName("SubtleGroup")
        srt_lay = QVBoxLayout(srt_grp)
        srt_lay.setContentsMargins(10, 9, 10, 9)
        srt_lay.setSpacing(7)

        srt_row1 = QHBoxLayout()
        srt_row1.setSpacing(6)
        self._insp_srt_label = QLabel("SRT: None")
        self._insp_srt_label.setObjectName("FieldLabel")
        self._insp_srt_state_badge = OverrideBadge("Inherited", "inherited")
        self.insp_srt_cand_combo = QComboBox()
        self.insp_srt_cand_combo.setVisible(False)
        self.insp_srt_cand_combo.currentIndexChanged.connect(self._on_srt_candidate_picked)
        self.insp_assign_srt_btn = QPushButton("Assign SRT")
        self.insp_assign_srt_btn.setObjectName("SecondaryButton")
        self.insp_assign_srt_btn.setIcon(make_icon("subtitles", "#CBD5E1", 13))
        self.insp_assign_srt_btn.clicked.connect(self._assign_item_srt)
        srt_row1.addWidget(self._insp_srt_label, 1)
        srt_row1.addWidget(self._insp_srt_state_badge)
        srt_row1.addWidget(self.insp_srt_cand_combo)
        srt_row1.addWidget(self.insp_assign_srt_btn)
        srt_lay.addLayout(srt_row1)

        srt_grid = QGridLayout()
        srt_grid.setContentsMargins(0, 0, 0, 0)
        srt_grid.setSpacing(8)
        self.insp_srt_enable_combo = QComboBox()
        self.insp_srt_enable_combo.addItem("Inherit Batch", "inherit")
        self.insp_srt_enable_combo.addItem("Upload SRT", "on")
        self.insp_srt_enable_combo.addItem("Skip SRT", "off")
        self.insp_srt_enable_combo.currentIndexChanged.connect(self._on_inspector_edited)
        srt_grid.addWidget(make_field_group("Subtitle Mode", self.insp_srt_enable_combo), 0, 0)

        self.insp_srt_lang_combo = QComboBox()
        for label, code in _SUBTITLE_LANGUAGES:
            self.insp_srt_lang_combo.addItem(label, code)
        self.insp_srt_lang_combo.currentIndexChanged.connect(self._on_inspector_edited)
        srt_grid.addWidget(make_field_group("Language", self.insp_srt_lang_combo), 0, 1)
        srt_lay.addLayout(srt_grid)

        self._insp_srt_preview = QPlainTextEdit()
        self._insp_srt_preview.setObjectName("SrtPreviewEdit")
        self._insp_srt_preview.setReadOnly(True)
        self._insp_srt_preview.setMinimumHeight(118)
        self._insp_srt_preview.setMaximumHeight(200)
        self._insp_srt_preview.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        srt_lay.addWidget(self._insp_srt_preview)
        body_lay.addWidget(srt_grp)

        self._inspector_stack.addWidget(insp_body)
        lay.addWidget(self._inspector_stack)
        parent_lay.addWidget(self._inspector_card)

    @staticmethod
    def _wrap_hbox(hbox: QHBoxLayout) -> QWidget:
        w = QWidget()
        hbox.setContentsMargins(0, 0, 0, 0)
        w.setLayout(hbox)
        return w

    def _toggle_inspector_collapse(self) -> None:
        self._inspector_collapsed = not self._inspector_collapsed
        self._inspector_stack.setVisible(not self._inspector_collapsed)
        self._inspector_toggle_btn.setIcon(
            make_icon(
                "chevron_right" if self._inspector_collapsed else "chevron_down",
                "#A3B0C2",
                14,
            )
        )

    # --- Right Column: Schedule Preview Table ---
    def _build_right_schedule_preview(self, parent_lay: QVBoxLayout) -> None:
        self.schedule_preview_card = QFrame()
        self.schedule_preview_card.setObjectName("SchedulePreviewCard")
        lay = QVBoxLayout(self.schedule_preview_card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        hdr = QHBoxLayout()
        ttl = QLabel("Schedule Preview")
        ttl.setObjectName("SectionTitle")
        self._sched_stats_label = QLabel("Valid: 0 · Conflicts: 0 · Days: 0")
        self._sched_stats_label.setObjectName("ChipBadge")
        hdr.addWidget(ttl)
        hdr.addStretch(1)
        hdr.addWidget(self._sched_stats_label)
        lay.addLayout(hdr)

        self.schedule_table = QTableWidget(0, 7)
        self.schedule_table.setObjectName("SchedulePreviewTable")
        self.schedule_table.setShowGrid(False)
        self.schedule_table.setAlternatingRowColors(True)
        self.schedule_table.verticalHeader().setVisible(False)
        self.schedule_table.verticalHeader().setDefaultSectionSize(36)
        self.schedule_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.schedule_table.setHorizontalHeaderLabels(
            ["Video", "Channel", "Date", "Time", "Timezone", "Visibility", "Status"]
        )
        sh = self.schedule_table.horizontalHeader()
        sh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        sh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.schedule_table.setColumnWidth(1, 112)
        self.schedule_table.setColumnWidth(2, 94)
        self.schedule_table.setColumnWidth(3, 58)
        self.schedule_table.setColumnWidth(4, 108)
        self.schedule_table.setColumnWidth(5, 86)
        self.schedule_table.setColumnWidth(6, 102)
        self.schedule_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.schedule_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.schedule_table.setMinimumHeight(165)
        self.schedule_table.currentCellChanged.connect(self._on_schedule_row_selected)
        lay.addWidget(self.schedule_table)

        # Manual Per-Row Schedule Override Controls
        man_box = QFrame()
        man_box.setObjectName("SubtleGroup")
        man_outer = QVBoxLayout(man_box)
        man_outer.setContentsMargins(10, 8, 10, 8)
        man_outer.setSpacing(6)
        man_lbl = QLabel("Manual Override (Selected Schedule Row)")
        man_lbl.setObjectName("FieldLabel")
        man_outer.addWidget(man_lbl)

        man_row = QHBoxLayout()
        man_row.setSpacing(6)
        tomorrow_man = QDate.currentDate().addDays(1)
        self.manual_sched_date = _ScheduleDateEdit(tomorrow_man)
        self.manual_sched_date.setMinimumWidth(148)
        self._configure_schedule_date_edit(self.manual_sched_date, tomorrow_man)
        self.manual_sched_time = QTimeEdit(QTime(12, 0))
        self.manual_sched_time.setDisplayFormat("HH:mm")
        self._protect_wheel(self.manual_sched_time)
        self.apply_manual_sched_btn = QPushButton("Set Date/Time")
        self.apply_manual_sched_btn.setObjectName("SecondaryButton")
        self.apply_manual_sched_btn.clicked.connect(self._apply_manual_schedule_override)
        self.clear_manual_sched_btn = QPushButton("Clear Override")
        self.clear_manual_sched_btn.setObjectName("GhostButton")
        self.clear_manual_sched_btn.clicked.connect(self._clear_manual_schedule_override)
        man_row.addWidget(self.manual_sched_date)
        man_row.addWidget(self.manual_sched_time)
        man_row.addWidget(self.apply_manual_sched_btn)
        man_row.addWidget(self.clear_manual_sched_btn)
        man_row.addStretch(1)
        man_outer.addLayout(man_row)
        lay.addWidget(man_box)

        self._sched_warning_label = QLabel("")
        self._sched_warning_label.setStyleSheet("color: #F16D75; font-size: 11px;")
        self._sched_warning_label.setWordWrap(True)
        lay.addWidget(self._sched_warning_label)

        self.schedule_preview_card.setVisible(False)
        parent_lay.addWidget(self.schedule_preview_card)

    # --- Right Column: Live Batch Progress Panel ---
    def _build_right_live_progress(self, parent_lay: QVBoxLayout) -> None:
        self.progress_panel = QFrame()
        self.progress_panel.setObjectName("ProgressCard")
        lay = QVBoxLayout(self.progress_panel)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        hdr = QHBoxLayout()
        ttl = QLabel("Live Batch Progress")
        ttl.setObjectName("SectionTitle")
        hdr.addWidget(ttl)
        hdr.addStretch(1)
        self.pause_batch_btn = QPushButton("Pause")
        self.pause_batch_btn.setObjectName("SecondaryButton")
        self.pause_batch_btn.clicked.connect(self._toggle_pause_batch)
        self.cancel_batch_btn = QPushButton("Stop Upload")
        self.cancel_batch_btn.setObjectName("DangerButton")
        self.cancel_batch_btn.setIcon(make_icon("stop", "#F16D75", 13))
        self.cancel_batch_btn.clicked.connect(self._cancel_active_batch)
        self.open_queue_btn = QPushButton("Open Upload Queue")
        self.open_queue_btn.setObjectName("GhostButton")
        self.open_queue_btn.clicked.connect(lambda: self._open_page("upload_queue") if self._open_page else None)
        hdr.addWidget(self.pause_batch_btn)
        hdr.addWidget(self.cancel_batch_btn)
        hdr.addWidget(self.open_queue_btn)
        lay.addLayout(hdr)

        self.live_progress_bar = QProgressBar()
        self.live_progress_bar.setObjectName("BatchUploadProgressBar")
        self.live_progress_bar.setRange(0, 100)
        self.live_progress_bar.setValue(0)
        self.live_progress_bar.setFormat("%p%")
        lay.addWidget(self.live_progress_bar)

        self._progress_counters_label = QLabel(
            "Total: 0 · Waiting: 0 · Uploading: 0 · Processing: 0 · Scheduled: 0 · Published: 0 · Failed: 0 · Attention: 0"
        )
        self._progress_counters_label.setObjectName("ChipBadge")
        self._progress_counters_label.setWordWrap(True)
        lay.addWidget(self._progress_counters_label)

        self.progress_table = QTableWidget(0, 5)
        self.progress_table.setObjectName("LiveProgressTable")
        self.progress_table.setShowGrid(False)
        self.progress_table.setAlternatingRowColors(True)
        self.progress_table.verticalHeader().setVisible(False)
        self.progress_table.verticalHeader().setDefaultSectionSize(36)
        self.progress_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.progress_table.setHorizontalHeaderLabels(
            ["Video", "Stage", "Progress", "Video URL", "Status Message"]
        )
        ph = self.progress_table.horizontalHeader()
        ph.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        ph.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        ph.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        ph.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.progress_table.setColumnWidth(1, 108)
        self.progress_table.setColumnWidth(2, 74)
        self.progress_table.setMinimumHeight(145)
        lay.addWidget(self.progress_table)

        self.progress_panel.setVisible(False)
        parent_lay.addWidget(self.progress_panel)

    # --- Section 09: Fixed Bottom Control Bar ---
    def _build_section_09_sticky_bar(self, parent_lay: QVBoxLayout) -> None:
        bar = QFrame()
        bar.setObjectName("StickyReviewBar")
        outer = QVBoxLayout(bar)
        outer.setContentsMargins(20, 10, 20, 10)
        outer.setSpacing(8)

        # Real-time Batch Upload Progress Strip (visible during active/finished batch run)
        self.bottom_progress_container = QWidget()
        bp_lay = QVBoxLayout(self.bottom_progress_container)
        bp_lay.setContentsMargins(0, 0, 0, 2)
        bp_lay.setSpacing(4)

        bp_hdr = QHBoxLayout()
        bp_hdr.setSpacing(8)
        self.bottom_progress_label = QLabel("Batch upload ready")
        self.bottom_progress_label.setStyleSheet("font-size: 12px; font-weight: 600; color: #F1F5F9;")
        self.bottom_progress_stats_label = QLabel("0 / 0 (0%)")
        self.bottom_progress_stats_label.setStyleSheet("font-size: 11px; color: #A3B0C2;")
        bp_hdr.addWidget(self.bottom_progress_label, 1)
        bp_hdr.addWidget(self.bottom_progress_stats_label)
        bp_lay.addLayout(bp_hdr)

        self.bottom_progress_bar = QProgressBar()
        self.bottom_progress_bar.setObjectName("BatchUploadProgressBar")
        self.bottom_progress_bar.setRange(0, 100)
        self.bottom_progress_bar.setValue(0)
        self.bottom_progress_bar.setTextVisible(True)
        self.bottom_progress_bar.setFormat("%p%")
        bp_lay.addWidget(self.bottom_progress_bar)

        self.bottom_progress_container.setVisible(False)
        outer.addWidget(self.bottom_progress_container)

        # Row 1 — Upload Summary + Readiness Status Pill
        row1 = QHBoxLayout()
        row1.setSpacing(10)
        self.review_summary_label = QLabel("0 videos selected · Select a folder and channel to begin")
        self.review_summary_label.setStyleSheet("font-size: 12px; font-weight: 600; color: #F1F5F9;")
        self._readiness_badge = StatusBadge("Incomplete", "incomplete")
        row1.addWidget(self.review_summary_label, 1)
        row1.addWidget(self._readiness_badge)
        outer.addLayout(row1)

        # Row 2 — Actionable Validation Message + Action Buttons
        row2 = QHBoxLayout()
        row2.setSpacing(8)
        self.review_validation_label = QLabel("")
        self.review_validation_label.setStyleSheet("font-size: 11px; color: #8B95A5;")
        self.review_validation_label.setWordWrap(True)
        row2.addWidget(self.review_validation_label, 1)

        self.save_draft_btn = QPushButton("Save as Draft")
        self.save_draft_btn.setObjectName("SecondaryButton")
        self.save_draft_btn.setIcon(make_icon("save", "#CBD5E1", 14))
        self.save_draft_btn.clicked.connect(self._save_draft)

        self.send_to_queue_btn = QPushButton("Send to Upload Queue")
        self.send_to_queue_btn.setObjectName("SecondaryButton")
        self.send_to_queue_btn.setIcon(make_icon("queue", "#CBD5E1", 14))
        self.send_to_queue_btn.clicked.connect(self._send_to_upload_queue)
        self.send_to_queue_btn.setEnabled(False)

        self.start_batch_btn = QPushButton("Start Batch Upload")
        self.start_batch_btn.setObjectName("PrimaryButton")
        self.start_batch_btn.setIcon(make_icon("play", "#FFFFFF", 14))
        self.start_batch_btn.setMinimumHeight(38)
        self.start_batch_btn.setMinimumWidth(164)
        self.start_batch_btn.clicked.connect(self._start_batch_upload)
        self.start_batch_btn.setEnabled(False)

        self.stop_batch_btn = QPushButton("Stop Upload")
        self.stop_batch_btn.setObjectName("DangerButton")
        self.stop_batch_btn.setIcon(make_icon("stop", "#F16D75", 14))
        self.stop_batch_btn.setMinimumHeight(38)
        self.stop_batch_btn.setToolTip("Stop the currently running Quick Upload batch safely.")
        self.stop_batch_btn.clicked.connect(self._cancel_active_batch)
        self.stop_batch_btn.setEnabled(False)
        self.stop_batch_btn.setVisible(False)

        row2.addWidget(self.save_draft_btn)
        row2.addWidget(self.send_to_queue_btn)
        row2.addWidget(self.start_batch_btn)
        row2.addWidget(self.stop_batch_btn)
        outer.addLayout(row2)
        parent_lay.addWidget(bar)

    # --- Data Loading (Non-Destructive) ---
    def refresh(self) -> None:
        self.refresh_channels_non_destructive()
        self._reload_drafts_combo()

    def _read_saved_ui_settings(self) -> dict[str, Any]:
        try:
            res = self._core.call("GET_SETTINGS", {})
            if isinstance(res, dict):
                inner = res.get("settings")
                if isinstance(inner, dict):
                    return inner
                return res
        except Exception:
            pass
        return {}

    def _save_ui_setting(self, key: str, value: Any) -> None:
        try:
            self._core.call("SET_SETTING", {"key": key, "value": value})
        except Exception:
            pass

    def refresh_channels_non_destructive(self) -> None:
        try:
            res = self._core.call("LIST_CHANNELS", {})
            self._channels = list(res.get("channels") or [])
        except Exception as exc:
            self._notify(f"Failed loading channels: {exc}", True)
            return

        self._channel_search_edit.setVisible(len(self._channels) > 4)

        current_cid = self.channel_combo.currentData()
        saved_cid = ""
        if not current_cid:
            saved_settings = self._read_saved_ui_settings()
            saved_cid = str(saved_settings.get("quick_upload.last_channel_id") or "").strip()

        self._updating_ui = True
        try:
            self.channel_combo.clear()
            for ch in self._channels:
                enabled = bool(ch.get("is_enabled", True))
                label = ch["name"] if enabled else f"{ch['name']} (Disabled)"
                self.channel_combo.addItem(label, ch["id"])
            if current_cid:
                idx = self.channel_combo.findData(current_cid)
                if idx >= 0:
                    self.channel_combo.setCurrentIndex(idx)
            elif self.channel_combo.count() > 0:
                saved_idx = (
                    next(
                        (
                            i
                            for i, c in enumerate(self._channels)
                            if str(c.get("id") or "") == saved_cid and bool(c.get("is_enabled", True))
                        ),
                        -1,
                    )
                    if saved_cid
                    else -1
                )
                if saved_idx >= 0:
                    self.channel_combo.setCurrentIndex(saved_idx)
                else:
                    first_enabled = next(
                        (i for i, c in enumerate(self._channels) if bool(c.get("is_enabled", True))),
                        0,
                    )
                    self.channel_combo.setCurrentIndex(first_enabled)
        finally:
            self._updating_ui = False

        if self.channel_combo.count() > 0:
            new_cid = str(self.channel_combo.currentData() or "")
            same_channel = bool(current_cid and new_cid == str(current_cid))
            self._load_channel_context(new_cid, apply_defaults=not same_channel)

    def _reload_drafts_combo(self) -> None:
        try:
            res = self._core.call("LIST_QUICK_UPLOAD_DRAFTS", {})
            self._drafts = list(res.get("drafts") or [])
        except Exception:
            self._drafts = []

        self._drafts_combo.clear()
        self._drafts_combo.addItem("Saved Drafts…", "")
        for d in self._drafts:
            ts = str(d.get("updated_at") or "")[:16].replace("T", " ")
            self._drafts_combo.addItem(f"{d['name']} ({ts})", d["id"])
        self._update_draft_buttons_state()

    def _update_draft_buttons_state(self) -> None:
        has_sel = bool(self._drafts_combo.currentData())
        self.load_draft_btn.setEnabled(has_sel)
        self.delete_draft_btn.setEnabled(has_sel)

    def _current_channel_record(self) -> dict[str, Any] | None:
        cid = self.channel_combo.currentData()
        if not cid:
            return None
        return next((c for c in self._channels if c["id"] == cid), None)

    def _on_channel_changed(self) -> None:
        if self._updating_ui:
            return
        cid = self.channel_combo.currentData()
        if cid:
            self._save_ui_setting("quick_upload.last_channel_id", str(cid))
            self._load_channel_context(str(cid))

    def _load_channel_context(self, channel_id: str, *, apply_defaults: bool = True) -> None:
        try:
            ctx = self._core.call("GET_CHANNEL_QUICK_CONTEXT", {"channel_id": channel_id})
        except Exception as exc:
            self._notify(f"Could not load channel context: {exc}", True)
            return

        self._channel_ctx = ctx
        ch = ctx.get("channel") or {}
        bp = ctx.get("browser_profile") or {}
        up_set = ctx.get("upload_settings") or {}
        sched_prof = ctx.get("schedule_profile") or {}

        self._description_templates = list(ctx.get("description_templates") or [])
        self._tag_templates = list(ctx.get("tag_templates") or [])
        self._playlists = list(ctx.get("playlists") or [])
        saved_settings = self._read_saved_ui_settings() if apply_defaults else {}

        self._approved_by_video.clear()
        try:
            dv_res = self._core.call(
                "LIST_VIDEO_DESCRIPTIONS",
                {"channel_id": channel_id, "status": "approved", "limit": 500},
            )
            for row in dv_res.get("descriptions") or []:
                self._approved_by_video[str(row["video_id"])] = row
        except Exception:
            pass

        self._updating_ui = True
        try:
            auth_status = str(bp.get("auth_status") or "login_unknown").lower()
            verified_id = (
                bp.get("verified_channel_id")
                or up_set.get("expected_youtube_channel_id")
                or "Not linked"
            )
            handle = (
                bp.get("verified_channel_handle")
                or up_set.get("expected_youtube_channel_handle")
                or ""
            )
            profile_dir = str(bp.get("profile_dir") or ch.get("profile_dir") or "Not configured")
            saved_tz = str(saved_settings.get(f"quick_upload.last_timezone.{channel_id}") or "").strip()
            profile_saved = bool(str(sched_prof.get("id") or "").strip())
            prof_tz = str(sched_prof.get("timezone") or "").strip()
            if saved_tz == SYSTEM_TIMEZONE_SENTINEL or (saved_tz and validate_timezone_name(saved_tz)):
                tz_choice = saved_tz
            elif profile_saved and prof_tz and validate_timezone_name(prof_tz):
                tz_choice = prof_tz
            else:
                tz_choice = SYSTEM_TIMEZONE_SENTINEL
            tz_name = resolve_timezone_value(tz_choice)

            badge_text = {
                "authenticated": "Connected",
                "login_unknown": "Unverified",
                "session_expired": "Session Expired",
                "profile_missing": "Profile Missing",
            }.get(auth_status, auth_status.replace("_", " ").title())
            self._channel_auth_badge.set_status(badge_text, auth_status)

            meta_parts = []
            if handle:
                meta_parts.append(handle)
            meta_parts.append(f"ID: {verified_id}")
            meta_parts.append(f"TZ: {tz_name}")
            self._channel_meta_label.setText(" · ".join(meta_parts))
            self._channel_meta_label.setToolTip(
                f"Channel ID: {verified_id}\nTimezone: {tz_name}\nBrowser Profile: {profile_dir}"
            )
            self._auth_warning_banner.setVisible(auth_status != "authenticated")

            conf_mode = str(up_set.get("confirmation_mode") or "manual_confirmation")
            self._confirm_policy_badge.set_status(
                "Automated Opt-In" if conf_mode == "automated_after_explicit_opt_in" else "Manual Confirmation",
                "approved" if conf_mode == "automated_after_explicit_opt_in" else "awaiting_confirmation",
            )

            if apply_defaults:
                def_aud = str(up_set.get("default_audience") or "not_made_for_kids")
                if def_aud == "made_for_kids":
                    self.audience_made_kids.setChecked(True)
                else:
                    self.audience_not_kids.setChecked(True)

            prev_tpl_id = self.template_combo.currentData()
            self.template_combo.clear()
            for tpl in self._description_templates:
                scope = "Channel" if tpl.get("channel_id") else "Global"
                self.template_combo.addItem(f"{tpl['name']} ({scope})", tpl["id"])
            if prev_tpl_id:
                idx = self.template_combo.findData(prev_tpl_id)
                if idx >= 0:
                    self.template_combo.setCurrentIndex(idx)

            self.tag_template_combo.clear()
            self.tag_template_combo.addItem("Select Tag Template…", "")
            for tt in self._tag_templates:
                self.tag_template_combo.addItem(tt["name"], tt["id"])

            if apply_defaults:
                target_pl = str(
                    saved_settings.get(f"quick_upload.last_playlist.{channel_id}") or ""
                ).strip()
            else:
                target_pl = str(self.playlist_combo.currentData() or "").strip()
            self._populate_playlists_combo(target_pl)
            resolved_pl = str(self.playlist_combo.currentData() or "").strip()
            self._playlist_preview_chip.setText(resolved_pl if resolved_pl else tr("None"))
            if apply_defaults:
                if self._playlists:
                    self._playlist_status_label.setText(
                        tr(f"Loaded {len(self._playlists)} saved playlist(s) from local cache.")
                    )
                else:
                    self._playlist_status_label.setText("")

            if apply_defaults:
                self.sched_timezone_combo.set_timezone_value(tz_choice)
                if sched_prof.get("max_per_day"):
                    self.sched_max_per_day.setValue(max(1, int(sched_prof["max_per_day"])))
        finally:
            self._updating_ui = False

        self._update_timezone_notice()
        self._update_template_preview()
        if self._items:
            self._refresh_channel_duplicates_for_current_items(channel_id)
        self._recompute_and_refresh_tables()

    def _refresh_channel_duplicates_for_current_items(self, channel_id: str | None) -> None:
        """Re-evaluate per-channel upload/queue duplicate status for already-scanned items."""
        if not self._items:
            return
        payload = {
            "channel_id": (channel_id or "").strip() or None,
            "items": [
                {
                    "item_key": str(it["item_key"]),
                    "video_path": str(it["video_path"]),
                    "file_size": int(it.get("file_size") or 0),
                    "sha256": str(it.get("sha256") or ""),
                }
                for it in self._items
            ],
        }
        try:
            res = self._core.call(
                "CHECK_QUICK_UPLOAD_CHANNEL_DUPLICATES", payload, timeout=60.0
            )
        except Exception:
            return
        by_key = {
            str(r["item_key"]): r for r in ((res or {}).get("items") or [])
        }
        for it in self._items:
            upd = by_key.get(str(it["item_key"]))
            if not upd:
                continue
            if upd.get("sha256"):
                it["sha256"] = str(upd["sha256"])
            it["duplicate_in_library"] = bool(upd.get("duplicate_in_library", False))
            it["existing_video_id"] = upd.get("existing_video_id")
            was_channel_dup = bool(
                it.get("uploaded_on_channel") or it.get("queued_on_channel")
            )
            now_uploaded = bool(upd.get("uploaded_on_channel", False))
            now_queued = bool(upd.get("queued_on_channel", False))
            it["uploaded_on_channel"] = now_uploaded
            it["queued_on_channel"] = now_queued
            it["channel_upload_status"] = str(upd.get("channel_upload_status") or "none")
            it["uploaded_channel_names"] = list(upd.get("uploaded_channel_names") or [])
            # Refresh channel-level scan warnings without touching non-duplicate warnings
            base_warns = [
                w
                for w in (it.get("scan_warnings") or [])
                if w
                not in (
                    "Already uploaded to the selected channel.",
                    "Already queued or scheduled for the selected channel.",
                )
            ]
            if upd.get("warning_message"):
                base_warns.append(str(upd["warning_message"]))
            it["scan_warnings"] = base_warns
            now_channel_dup = now_uploaded or now_queued
            if now_channel_dup and not was_channel_dup and not it.get("allow_reupload", False):
                it["selected"] = False
            elif not now_channel_dup and was_channel_dup and not it.get("scan_errors"):
                # Video was only excluded because of the previous channel's upload status -> restore selection
                it["selected"] = True

    def _populate_playlists_combo(self, selected_title: str | None = None) -> None:
        self.playlist_combo.clear()
        self.playlist_combo.addItem("(None)", "")
        for pl in self._playlists:
            vis = str(pl.get("visibility") or "public")
            self.playlist_combo.addItem(f"{pl['title']} ({vis})", pl["title"])
        if selected_title:
            idx = self.playlist_combo.findData(selected_title)
            if idx >= 0:
                self.playlist_combo.setCurrentIndex(idx)

    # --- Folder Scanning (Section 01) ---
    def _resolve_last_folder_dir(self) -> str:
        cur = self.folder_path_edit.text().strip()
        if cur:
            p_cur = Path(cur)
            if p_cur.is_dir():
                return str(p_cur)
            if p_cur.parent.is_dir():
                return str(p_cur.parent)
        saved = str(self._read_saved_ui_settings().get("quick_upload.last_folder_dir") or "").strip()
        if saved:
            p_saved = Path(saved)
            if p_saved.is_dir():
                return str(p_saved)
            if p_saved.parent.is_dir():
                return str(p_saved.parent)
        return str(Path.home())

    def _remember_last_folder_dir(self, folder_path: str) -> None:
        raw = str(folder_path or "").strip()
        if not raw:
            return
        try:
            resolved = str(Path(raw).resolve())
        except Exception:
            resolved = raw
        self._save_ui_setting("quick_upload.last_folder_dir", resolved)

    def _browse_folder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self,
            "Select Video Batch Folder",
            self._resolve_last_folder_dir(),
        )
        if chosen:
            self._remember_last_folder_dir(chosen)
            self.folder_path_edit.setText(chosen)
            self.scan_folder_async(chosen)

    def _clear_folder(self) -> None:
        self.folder_path_edit.clear()
        self._scan_summary = None
        self._items.clear()
        self._resolved_items.clear()
        self._focused_item_key = None
        self._scan_summary_badge.setText(tr("No folder"))
        self._scan_chips_label.setText(
            tr("Videos: 0 · Thumbnails: 0 · TXT: 0 · SRT: 0 · Duplicates: 0 · Warnings: 0")
        )
        self._scan_chips_label.setVisible(False)
        self._folder_stats_grid_host.setVisible(False)
        self._folder_empty_hint.setVisible(True)
        for stat in (
            self._stat_videos,
            self._stat_thumbs,
            self._stat_txt,
            self._stat_srt,
            self._stat_dups,
            self._stat_warns,
        ):
            stat.set_value(0, "muted")
        if not self._active_batch_run_id:
            self.bottom_progress_container.setVisible(False)
        self._update_folder_action_hierarchy()
        self._refresh_batch_table()
        self._populate_inspector(None)
        self._refresh_schedule_preview()
        self._update_sticky_review()

    def scan_folder_async(self, folder_path: str | None = None, *, stability_ms: int = 120) -> None:
        """Scan folder on a background thread so large video folders never freeze the UI."""
        path_str = (folder_path if folder_path is not None else self.folder_path_edit.text()).strip()
        if not path_str:
            self._notify("Select or enter a video folder path first.", True)
            return
        if self._scanning_folder:
            return
        self._scanning_folder = True
        self._scan_progress.setVisible(True)
        self._scan_progress.setRange(0, 0)
        self._scan_summary_badge.setText(tr("Scanning…"))
        for btn in (self.choose_folder_btn, self.scan_btn, self.rescan_btn, self.clear_folder_btn):
            btn.setEnabled(False)
        if not self._active_batch_run_id:
            self.bottom_progress_container.setVisible(False)

        def _finish_ui() -> None:
            self._scanning_folder = False
            self._scan_progress.setRange(0, 1)
            self._scan_progress.setValue(1)
            self._scan_progress.setVisible(False)
            for btn in (self.choose_folder_btn, self.scan_btn, self.rescan_btn, self.clear_folder_btn):
                btn.setEnabled(True)

        def _on_ok(summary: dict[str, Any]) -> None:
            try:
                _ = self.isVisible()
            except RuntimeError:
                return
            _finish_ui()
            self._remember_last_folder_dir(path_str)
            self._apply_scan_summary(summary)
            self._notify(
                f"Scanned {summary.get('videos_found', 0)} video(s) in {Path(path_str).name}"
            )

        def _on_err(exc: Exception) -> None:
            try:
                _ = self.isVisible()
            except RuntimeError:
                return
            _finish_ui()
            self._scan_summary_badge.setText(
                tr(f"{len(self._items)} video(s)") if self._items else tr("No folder")
            )
            self._notify(f"Folder scan failed: {exc}", True)

        cur_ch_id = str(self.channel_combo.currentData() or "").strip() or None
        self._core.call_async(
            "SCAN_QUICK_UPLOAD_FOLDER",
            {
                "folder_path": path_str,
                "recursive": True,
                "stability_ms": stability_ms,
                "channel_id": cur_ch_id,
            },
            timeout=300.0,
            on_success=_on_ok,
            on_error=_on_err,
        )

    def scan_folder(self, folder_path: str | None = None, *, stability_ms: int = 200) -> dict[str, Any] | None:
        path_str = (folder_path if folder_path is not None else self.folder_path_edit.text()).strip()
        if not path_str:
            self._notify("Select or enter a video folder path first.", True)
            return None
        self._scan_progress.setVisible(True)
        self._scan_progress.setRange(0, 0)
        if not self._active_batch_run_id:
            self.bottom_progress_container.setVisible(False)
        cur_ch_id = str(self.channel_combo.currentData() or "").strip() or None
        try:
            summary = self._core.call(
                "SCAN_QUICK_UPLOAD_FOLDER",
                {
                    "folder_path": path_str,
                    "recursive": True,
                    "stability_ms": stability_ms,
                    "channel_id": cur_ch_id,
                },
                timeout=300.0,
            )
        except Exception as exc:
            self._notify(f"Folder scan failed: {exc}", True)
            return None
        finally:
            self._scan_progress.setRange(0, 1)
            self._scan_progress.setValue(1)
            self._scan_progress.setVisible(False)

        self._remember_last_folder_dir(path_str)
        self._apply_scan_summary(summary)
        self._notify(
            f"Scanned {summary.get('videos_found', 0)} video(s) in {Path(path_str).name}"
        )
        return summary

    def _apply_scan_summary(self, summary: dict[str, Any]) -> None:
        self._scan_summary = summary
        self.folder_path_edit.setText(str(summary.get("folder_path") or ""))
        vids = int(summary.get("videos_found") or 0)
        thumbs = int(summary.get("thumbnails_matched") or 0)
        txts = int(summary.get("txt_matched") or 0)
        srts = int(summary.get("srt_matched") or 0)
        dups = int(summary.get("duplicates_count") or 0)
        warns = int(summary.get("warnings_count") or 0) + int(summary.get("invalid_count") or 0)
        amb = int(summary.get("ambiguous_count") or 0)
        unsupported = len(summary.get("unsupported_files") or [])

        self._scan_summary_badge.setText(tr(f"{vids} video(s)"))
        self._folder_empty_hint.setVisible(False)
        self._folder_stats_grid_host.setVisible(True)
        self._stat_videos.set_value(vids, "success" if vids > 0 else "muted")
        self._stat_thumbs.set_value(thumbs, "primary" if thumbs > 0 else "muted")
        self._stat_txt.set_value(txts, "primary" if txts > 0 else "muted")
        self._stat_srt.set_value(srts, "primary" if srts > 0 else "muted")
        self._stat_dups.set_value(dups, "warning" if dups > 0 else "muted")
        self._stat_warns.set_value(warns + amb, "warning" if (warns + amb) > 0 else "muted")

        self._scan_chips_label.setText(
            tr(f"Ambiguous: {amb} · Unsupported files ignored: {unsupported}")
        )
        self._scan_chips_label.setVisible(amb > 0 or unsupported > 0)
        self._update_folder_action_hierarchy()

        prev_by_key = {it["item_key"]: it for it in self._items}
        prev_by_path = {it["video_path"]: it for it in self._items}
        new_items: list[dict[str, Any]] = []
        for raw in summary.get("items") or []:
            key = str(raw["item_key"])
            prev = prev_by_key.get(key) or prev_by_path.get(str(raw["video_path"]))
            uploaded_on_ch = bool(raw.get("uploaded_on_channel", False))
            queued_on_ch = bool(raw.get("queued_on_channel", False))
            dup_in_folder = bool(raw.get("duplicate_in_folder", False))
            is_dup = uploaded_on_ch or queued_on_ch or dup_in_folder
            item: dict[str, Any] = {
                "item_key": key,
                "video_path": raw["video_path"],
                "filename": raw["filename"],
                "normalized_stem": raw["normalized_stem"],
                "extension": raw["extension"],
                "file_size": int(raw["file_size"]),
                "sha256": raw["sha256"],
                "duration_seconds": raw.get("duration_seconds"),
                "width": raw.get("width"),
                "height": raw.get("height"),
                "is_short": bool(raw.get("is_short", False)),
                "is_stable": bool(raw.get("is_stable", True)),
                "duplicate_in_library": bool(raw.get("duplicate_in_library", False)),
                "existing_video_id": raw.get("existing_video_id"),
                "duplicate_in_folder": dup_in_folder,
                "uploaded_on_channel": uploaded_on_ch,
                "queued_on_channel": queued_on_ch,
                "channel_upload_status": str(raw.get("channel_upload_status") or "none"),
                "uploaded_channel_names": list(raw.get("uploaded_channel_names") or []),
                "scan_warnings": list(raw.get("warnings") or []),
                "scan_errors": list(raw.get("errors") or []),
                "matched_thumbnail": raw.get("matched_thumbnail"),
                "thumbnail_candidates": list(raw.get("thumbnail_candidates") or []),
                "thumbnail_ambiguous": bool(raw.get("thumbnail_ambiguous", False)),
                "matched_txt": raw.get("matched_txt"),
                "txt_candidates": list(raw.get("txt_candidates") or []),
                "txt_ambiguous": bool(raw.get("txt_ambiguous", False)),
                "txt_content_preview": str(raw.get("txt_content_preview") or ""),
                "txt_full_content": str(raw.get("txt_full_content") or ""),
                "matched_srt": raw.get("matched_srt"),
                "srt_candidates": list(raw.get("srt_candidates") or []),
                "srt_ambiguous": bool(raw.get("srt_ambiguous", False)),
                "srt_valid": bool(raw.get("srt_valid", False)),
                "srt_cue_count": int(raw.get("srt_cue_count") or 0),
                "srt_preview": str(raw.get("srt_preview") or ""),
                "srt_language_hint": raw.get("srt_language_hint"),
                "srt_error": raw.get("srt_error"),
                "selected": prev["selected"] if prev else (not bool(raw.get("errors")) and not is_dup),
                "title": prev["title"] if prev else Path(raw["filename"]).stem,
                "fixed_prefix": prev.get("fixed_prefix", "") if prev else "",
                "fixed_prefix_01": prev.get("fixed_prefix_01", "") if prev else "",
                "fixed_prefix_02": prev.get("fixed_prefix_02", "") if prev else "",
                "fixed_suffix": prev.get("fixed_suffix", "") if prev else "",
                "thumbnail_override": prev.get("thumbnail_override") if prev else None,
                "description_override": prev.get("description_override") if prev else None,
                "audience_override": prev.get("audience_override") if prev else None,
                "tags_override": prev.get("tags_override") if prev else None,
                "srt_override": prev.get("srt_override") if prev else None,
                "subtitle_enabled_override": prev.get("subtitle_enabled_override") if prev else None,
                "subtitle_language_override": prev.get("subtitle_language_override") if prev else None,
                "manual_date": prev.get("manual_date") if prev else None,
                "manual_time": prev.get("manual_time") if prev else None,
                "allow_reupload": prev.get("allow_reupload", False) if prev else False,
            }
            new_items.append(item)

        self._items = new_items
        if new_items and (self._focused_item_key not in {i["item_key"] for i in new_items}):
            self._focused_item_key = new_items[0]["item_key"]
        elif not new_items:
            self._focused_item_key = None
        self._recompute_and_refresh_tables()

    # --- Batch Config Snapshot ---
    def current_config(self) -> QuickBatchConfig:
        if self.desc_mode_template.isChecked():
            dmode = "template"
        elif self.desc_mode_none.isChecked():
            dmode = "none"
        else:
            dmode = "txt"

        tpl_id = self.template_combo.currentData() or None
        tpl = next((t for t in self._description_templates if t["id"] == tpl_id), None)

        vis = "private"
        if self.vis_unlisted.isChecked():
            vis = "unlisted"
        elif self.vis_public.isChecked():
            vis = "public"
        elif self.vis_schedule.isChecked():
            vis = "scheduled"

        smode = "multi_day"
        if self.sched_mode_same_day.isChecked():
            smode = "same_day"
        elif self.sched_mode_specific.isChecked():
            smode = "specific_dates"

        ch = self._current_channel_record()
        iv_mins = int(self.sched_interval_hours.value()) * 60 + int(self.sched_interval_mins.value())
        return QuickBatchConfig(
            folder_path=self.folder_path_edit.text().strip(),
            channel_id=str(ch["id"]) if ch else "",
            channel_name=str(ch["name"]) if ch else "",
            description_mode=dmode,
            template_id=str(tpl_id) if tpl_id else None,
            template_content=str(tpl["content"]) if tpl else "",
            template_name=str(tpl["name"]) if tpl else "",
            playlist_name=str(self.playlist_combo.currentData() or ""),
            audience="made_for_kids" if self.audience_made_kids.isChecked() else "not_made_for_kids",
            tags=list(self._tags),
            subtitle_enabled=self.subtitles_enabled_cb.isChecked(),
            subtitle_required=self._draft_subtitle_required,
            default_subtitle_language=self._draft_default_subtitle_language,
            visibility=vis,
            schedule_mode=smode,
            start_date=self.sched_start_date.date().toString("yyyy-MM-dd"),
            end_date=self.sched_end_date.date().toString("yyyy-MM-dd"),
            specific_dates=list(self._specific_dates),
            first_time=self.sched_first_time.time().toString("HH:mm"),
            interval_minutes=max(1, iv_mins),
            max_per_day=int(self.sched_max_per_day.value()),
            window_start=self.sched_window_start.time().toString("HH:mm"),
            window_end=self.sched_window_end.time().toString("HH:mm"),
            timezone=self.sched_timezone_combo.resolved_iana_timezone(),
            set_as_premiere=bool(self.set_as_premiere_cb.isChecked()),
            cooldown_min_sec=int(self.cooldown_min_spin.value()),
            cooldown_max_sec=int(self.cooldown_max_spin.value()),
        )

    # --- Section 02 Actions ---
    def _open_channel_login(self) -> None:
        ch = self._current_channel_record()
        if not ch:
            return
        kwargs: dict[str, Any] = {}
        if self._studio_url_override:
            kwargs["studio_url"] = self._studio_url_override
        self._notify(f"Opening native browser profile for '{ch['name']}'…")
        self._workers.open_channel_browser_for_login_async(
            ch,
            on_success=lambda _r: self._load_channel_context(ch["id"]),
            on_error=lambda e: self._notify(f"Browser login launch failed: {e}", True),
            **kwargs,
        )

    def _verify_channel_identity(self) -> None:
        ch = self._current_channel_record()
        if not ch:
            return
        self._notify(f"Verifying YouTube Studio identity for '{ch['name']}'…")
        self._workers.verify_channel_identity_async(
            ch,
            studio_url=self._studio_url_override or "https://studio.youtube.com",
            headless=bool(self._headless_override) if self._headless_override is not None else False,
            on_success=lambda res: (
                self._notify(res.message, is_error=not res.verified),
                self._load_channel_context(ch["id"]),
            ),
            on_error=lambda e: self._notify(f"Identity verification failed: {e}", True),
        )

    # --- Section 03 Actions ---
    def _on_description_config_changed(self) -> None:
        if self._updating_ui:
            return
        is_tpl = self.desc_mode_template.isChecked()
        is_none = self.desc_mode_none.isChecked()
        is_txt = not (is_tpl or is_none)
        self._txt_panel.setVisible(is_txt)
        self._tpl_panel.setVisible(is_tpl)
        if is_tpl:
            self._desc_status_chip.setText(tr("Template"))
        elif is_none:
            self._desc_status_chip.setText(tr("None"))
        else:
            self._desc_status_chip.setText(tr("Individual TXT"))
        self._update_txt_preview()
        self._update_template_preview()
        self._recompute_and_refresh_tables()

    def _update_txt_preview(self) -> None:
        item = next((i for i in self._items if i["item_key"] == self._focused_item_key), None)
        if item is None:
            self.txt_preview.setPlainText("")
            return
        ovr = item.get("description_override")
        if ovr is not None and str(ovr).strip():
            self.txt_preview.setPlainText(str(ovr))
            return
        txt_full = str(item.get("txt_full_content") or "")
        if txt_full:
            self.txt_preview.setPlainText(txt_full)
            return
        matched_txt = str(item.get("matched_txt") or "").strip()
        if matched_txt and Path(matched_txt).is_file():
            try:
                self.txt_preview.setPlainText(
                    Path(matched_txt).read_text(encoding="utf-8-sig", errors="replace")
                )
                return
            except Exception:
                pass
        self.txt_preview.setPlainText("")

    def _update_template_preview(self) -> None:
        tpl_id = self.template_combo.currentData()
        tpl = next((t for t in self._description_templates if t["id"] == tpl_id), None)
        if not tpl:
            self.template_preview.setPlainText("")
            return
        item = next((i for i in self._items if i["item_key"] == self._focused_item_key), None)
        ch = self._current_channel_record()
        srt_text = ""
        if item:
            srt_path = (item.get("srt_override") or "").strip() or item.get("matched_srt")
            if srt_path and Path(srt_path).is_file():
                try:
                    from ytbs_workers.description.template_engine import extract_srt_plain_text

                    srt_text = extract_srt_plain_text(
                        Path(srt_path).read_text(encoding="utf-8", errors="replace")
                    )
                except Exception:
                    srt_text = ""
        rendered, err = render_quick_template(
            self._workers.template_engine,
            str(tpl.get("content") or ""),
            title=item["title"] if item else "Sample Video Title",
            filename=item["filename"] if item else "Sample_Video.mp4",
            channel_name=str(ch["name"]) if ch else "Channel",
            caption=str(item.get("txt_full_content") or "") if item else "",
            srt=srt_text,
            fixed_prefix_01=str(item.get("fixed_prefix_01") or "") if item else "",
            fixed_prefix_02=str(item.get("fixed_prefix_02") or "") if item else "",
            fixed_prefix=str(item.get("fixed_prefix") or "") if item else "",
            fixed_suffix=str(item.get("fixed_suffix") or "") if item else "",
        )
        self.template_preview.setPlainText(err if err else rendered)

    def _apply_template_to_all(self) -> None:
        for it in self._items:
            it["description_override"] = None
        self._recompute_and_refresh_tables()
        self._notify("Cleared per-video overrides; selected template applies to all selected videos.")

    def _reset_description_overrides(self) -> None:
        for it in self._items:
            it["description_override"] = None
        self._recompute_and_refresh_tables()

    def _fill_missing_txt_with_template(self) -> None:
        tpl_id = self.template_combo.currentData()
        if not tpl_id and self._description_templates:
            tpl_id = self._description_templates[0]["id"]
        tpl = next((t for t in self._description_templates if t["id"] == tpl_id), None)
        if not tpl:
            self._notify("Create or select a Description Template first.", True)
            return
        ch = self._current_channel_record()
        filled = 0
        for it in self._items:
            if not it.get("matched_txt") and not (it.get("description_override") or "").strip():
                srt_text = ""
                srt_path = (it.get("srt_override") or "").strip() or it.get("matched_srt")
                if srt_path and Path(srt_path).is_file():
                    try:
                        from ytbs_workers.description.template_engine import extract_srt_plain_text

                        srt_text = extract_srt_plain_text(
                            Path(srt_path).read_text(encoding="utf-8", errors="replace")
                        )
                    except Exception:
                        srt_text = ""
                rendered, err = render_quick_template(
                    self._workers.template_engine,
                    str(tpl["content"]),
                    title=it["title"],
                    filename=it["filename"],
                    channel_name=str(ch["name"]) if ch else "",
                    caption="",
                    srt=srt_text,
                    fixed_prefix_01=str(it.get("fixed_prefix_01") or ""),
                    fixed_prefix_02=str(it.get("fixed_prefix_02") or ""),
                    fixed_prefix=str(it.get("fixed_prefix") or ""),
                    fixed_suffix=str(it.get("fixed_suffix") or ""),
                )
                if not err and rendered.strip():
                    it["description_override"] = rendered
                    it["_filled_tpl_id"] = str(tpl["id"])
                    filled += 1
        self._recompute_and_refresh_tables()
        self._notify(f"Applied template '{tpl['name']}' to {filled} video(s) missing TXT.")

    def _exclude_missing_txt_items(self) -> None:
        excluded = 0
        for it in self._items:
            if not it.get("matched_txt") and not (it.get("description_override") or "").strip():
                it["selected"] = False
                excluded += 1
        self._recompute_and_refresh_tables()
        self._notify(f"Excluded {excluded} video(s) missing TXT description.")

    def _open_template_editor(self) -> None:
        if self._open_page is not None:
            self._open_page("descriptions", "template_manager")

    # --- Section 04 Playlist Actions ---
    def _on_playlist_changed(self) -> None:
        if self._updating_ui:
            return
        name = str(self.playlist_combo.currentData() or "").strip()
        self._playlist_preview_chip.setText(name if name else tr("None"))
        cid = str(self.channel_combo.currentData() or "").strip()
        if cid:
            self._save_ui_setting(f"quick_upload.last_playlist.{cid}", name)
        self._recompute_and_refresh_tables()

    def _toggle_new_playlist_form(self) -> None:
        self._new_playlist_frame.setVisible(not self._new_playlist_frame.isVisible())

    def _refresh_playlists(self) -> None:
        ch = self._current_channel_record()
        if not ch:
            self._notify("Select a channel before refreshing playlists.", True)
            return
        self.refresh_playlists_btn.setEnabled(False)
        self._playlist_status_label.setText(tr("Connecting to YouTube Studio to sync channel playlists…"))

        def _ok(res) -> None:
            try:
                _ = self.isVisible()
            except RuntimeError:
                return
            self.refresh_playlists_btn.setEnabled(True)
            self._playlists = list(res.playlists or [])
            cur = str(self.playlist_combo.currentData() or "").strip()
            if not cur:
                saved_settings = self._read_saved_ui_settings()
                cur = str(
                    saved_settings.get(f"quick_upload.last_playlist.{ch['id']}") or ""
                ).strip()
            self._updating_ui = True
            try:
                self._populate_playlists_combo(cur)
                resolved_pl = str(self.playlist_combo.currentData() or "").strip()
                self._playlist_preview_chip.setText(resolved_pl if resolved_pl else tr("None"))
            finally:
                self._updating_ui = False
            self._playlist_status_label.setText(tr(res.message))
            self._recompute_and_refresh_tables()
            self._notify(res.message)

        def _err(exc: Exception) -> None:
            try:
                _ = self.isVisible()
            except RuntimeError:
                return
            self.refresh_playlists_btn.setEnabled(True)
            self._playlist_status_label.setText(tr(f"Playlist sync failed: {exc}"))
            self._notify(f"Playlist sync failed: {exc}", True)

        self._workers.refresh_channel_playlists_async(
            ch,
            studio_url=self._studio_url_override or "https://studio.youtube.com",
            headless=bool(self._headless_override) if self._headless_override is not None else False,
            on_success=_ok,
            on_error=_err,
        )

    def _create_playlist_in_studio(self) -> None:
        ch = self._current_channel_record()
        title = self.new_playlist_title_edit.text().strip()
        vis = str(self.new_playlist_vis_combo.currentData() or "public")
        if not ch:
            self._notify("Select a channel first.", True)
            return
        if not title:
            self._notify("Playlist title cannot be empty.", True)
            return
        self.create_playlist_btn.setEnabled(False)
        self._playlist_status_label.setText(tr(f"Creating playlist '{title}' in YouTube Studio…"))

        def _ok(res) -> None:
            try:
                _ = self.isVisible()
            except RuntimeError:
                return
            self.create_playlist_btn.setEnabled(True)
            self._playlists = list(res.playlists or [])
            self._updating_ui = True
            try:
                self._populate_playlists_combo(title)
            finally:
                self._updating_ui = False
            self._new_playlist_frame.setVisible(False)
            self.new_playlist_title_edit.clear()
            self._playlist_status_label.setText(tr(res.message))
            self._on_playlist_changed()
            self._notify(res.message)

        def _err(exc: Exception) -> None:
            try:
                _ = self.isVisible()
            except RuntimeError:
                return
            self.create_playlist_btn.setEnabled(True)
            self._playlist_status_label.setText(tr(f"Could not create playlist in Studio: {exc}"))
            self._notify(f"Playlist creation failed: {exc}", True)

        self._workers.create_channel_playlist_async(
            ch,
            title,
            vis,
            studio_url=self._studio_url_override or "https://studio.youtube.com",
            headless=bool(self._headless_override) if self._headless_override is not None else False,
            on_success=_ok,
            on_error=_err,
        )

    # --- Section 05 Audience Actions ---
    def _on_audience_changed(self) -> None:
        if self._updating_ui:
            return
        is_kids = self.audience_made_kids.isChecked()
        self._audience_badge.setText(tr("Made for Kids" if is_kids else "Not Made for Kids"))
        self._recompute_and_refresh_tables()

    def _apply_audience_to_all(self) -> None:
        for it in self._items:
            it["audience_override"] = None
        self._recompute_and_refresh_tables()
        self._notify("Cleared per-video audience overrides; batch setting applies to all.")

    # --- Section 06 Tags & Video Elements ---
    def _add_tags_from_input(self) -> None:
        added = parse_tags_text(self.tag_input_edit.text())
        if not added:
            return
        existing_low = {t.lower() for t in self._tags}
        for t in added:
            if t.lower() not in existing_low:
                self._tags.append(t)
                existing_low.add(t.lower())
        self.tag_input_edit.clear()
        self._rebuild_tag_chips()
        self._recompute_and_refresh_tables()

    def _remove_tag(self, tag_to_remove: str) -> None:
        self._tags = [t for t in self._tags if t != tag_to_remove]
        self._rebuild_tag_chips()
        self._recompute_and_refresh_tables()

    def _clear_all_tags(self) -> None:
        self._tags.clear()
        self._rebuild_tag_chips()
        self._recompute_and_refresh_tables()

    def _apply_tags_to_all(self) -> None:
        for it in self._items:
            it["tags_override"] = None
        self._recompute_and_refresh_tables()
        self._notify("Cleared per-video tag overrides; batch tags apply to all.")

    def _rebuild_tag_chips(self) -> None:
        while self._tag_chips_flow.count():
            child = self._tag_chips_flow.takeAt(0)
            w = child.widget() if child is not None else None
            if w is not None:
                w.deleteLater()

        for tag in self._tags:
            chip = QFrame()
            chip.setObjectName("TagChip")
            ch_lay = QHBoxLayout(chip)
            ch_lay.setContentsMargins(9, 3, 5, 3)
            ch_lay.setSpacing(4)
            lbl = QLabel(tag)
            lbl.setStyleSheet("font-size: 11px; color: #E6ECF5;")
            rm = QPushButton()
            rm.setObjectName("ChipRemoveBtn")
            rm.setIcon(make_icon("close", "#A3B0C2", 10))
            rm.setIconSize(QSize(10, 10))
            rm.setFixedSize(18, 18)
            rm.setCursor(Qt.CursorShape.PointingHandCursor)
            rm.setAccessibleName(f"Remove tag {tag}")
            rm.setToolTip(f"Remove tag '{tag}'")
            rm.clicked.connect(lambda _checked=False, t=tag: self._remove_tag(t))
            ch_lay.addWidget(lbl)
            ch_lay.addWidget(rm)
            self._tag_chips_flow.addWidget(chip)

        self._tag_chips_host.setVisible(len(self._tags) > 0)

        chars = compute_tags_char_count(self._tags)
        self.tags_counter_label.setText(tr(f"{chars} / {MAX_YOUTUBE_TAGS_CHARS} chars"))
        if chars > MAX_YOUTUBE_TAGS_CHARS:
            self.tags_counter_label.setStyleSheet("font-size: 11px; font-weight: 700; color: #F16D75;")
        elif chars > 450:
            self.tags_counter_label.setStyleSheet("font-size: 11px; font-weight: 600; color: #F0AD55;")
        else:
            self.tags_counter_label.setStyleSheet("font-size: 11px; color: #8B95A5;")

    def _apply_selected_tag_template(self) -> None:
        tid = self.tag_template_combo.currentData()
        tt = next((t for t in self._tag_templates if t["id"] == tid), None)
        if not tt:
            return
        try:
            tags = [str(x).strip() for x in json.loads(str(tt["tags_json"] or "[]")) if str(x).strip()]
        except Exception:
            tags = []
        self._tags = tags
        self._rebuild_tag_chips()
        self._recompute_and_refresh_tables()
        self._notify(f"Applied tag template '{tt['name']}'.")

    def _save_current_tag_template(self) -> None:
        if self.tag_input_edit.text().strip():
            self._add_tags_from_input()
        if not self._tags:
            self._tag_tpl_status_label.setVisible(True)
            self._tag_tpl_status_label.setStyleSheet("color: #F16D75; font-size: 11px;")
            self._tag_tpl_status_label.setText(tr("Add at least one tag above before saving a template."))
            self._notify("Add at least one tag before saving a template.", True)
            QMessageBox.information(
                self,
                "Save Tag Template",
                "Enter at least one tag in the Tags field before saving a Tag Template.",
            )
            return

        default_name = ""
        cur_tid = self.tag_template_combo.currentData()
        cur_tt = next((t for t in self._tag_templates if t["id"] == cur_tid), None)
        if cur_tt:
            default_name = str(cur_tt.get("name") or "")

        name, ok = QInputDialog.getText(
            self, "Save Tag Template", "Template name:", text=default_name
        )
        if not ok or not name.strip():
            return
        clean_name = name.strip()
        ch = self._current_channel_record()
        existing = next(
            (t for t in self._tag_templates if str(t.get("name") or "").strip().lower() == clean_name.lower()),
            None,
        )
        try:
            if existing is not None:
                ans = QMessageBox.question(
                    self,
                    "Overwrite Tag Template",
                    f"Tag template '{existing['name']}' already exists. Overwrite it with current tags?",
                )
                if ans != QMessageBox.StandardButton.Yes:
                    return
                rec = self._core.call(
                    "UPDATE_TAG_TEMPLATE",
                    {
                        "id": existing["id"],
                        "name": clean_name,
                        "channel_id": ch["id"] if ch else existing.get("channel_id"),
                        "tags": list(self._tags),
                    },
                )
                self._tag_templates = [rec if t["id"] == rec["id"] else t for t in self._tag_templates]
            else:
                rec = self._core.call(
                    "CREATE_TAG_TEMPLATE",
                    {
                        "name": clean_name,
                        "channel_id": ch["id"] if ch else None,
                        "tags": list(self._tags),
                    },
                )
                self._tag_templates.append(rec)
                self.tag_template_combo.addItem(rec["name"], rec["id"])

            idx = self.tag_template_combo.findData(rec["id"])
            if idx >= 0:
                self.tag_template_combo.setCurrentIndex(idx)
            self._tag_tpl_status_label.setVisible(True)
            self._tag_tpl_status_label.setStyleSheet("color: #38C998; font-size: 11px;")
            self._tag_tpl_status_label.setText(
                tr(f"Saved tag template '{rec['name']}' ({len(self._tags)} tags).")
            )
            self._notify(f"Saved tag template '{rec['name']}'.")
        except Exception as exc:
            self._tag_tpl_status_label.setVisible(True)
            self._tag_tpl_status_label.setStyleSheet("color: #F16D75; font-size: 11px;")
            self._tag_tpl_status_label.setText(tr(f"Failed saving tag template: {exc}"))
            self._notify(f"Failed saving tag template: {exc}", True)

    def _delete_selected_tag_template(self) -> None:
        tid = self.tag_template_combo.currentData()
        if not tid:
            return
        try:
            self._core.call("DELETE_TAG_TEMPLATE", {"id": tid})
            self._tag_templates = [t for t in self._tag_templates if t["id"] != tid]
            idx = self.tag_template_combo.findData(tid)
            if idx >= 0:
                self.tag_template_combo.removeItem(idx)
            self._notify("Deleted tag template.")
        except Exception as exc:
            self._notify(f"Delete failed: {exc}", True)

    # --- Section 07 & 08 Visibility & Scheduling ---
    def _on_visibility_changed(self) -> None:
        if self._updating_ui:
            return
        is_sched = self.vis_schedule.isChecked()
        self.schedule_card.setVisible(is_sched)
        self.schedule_preview_card.setVisible(is_sched)
        if is_sched:
            if not self._user_edited_schedule_dates:
                today = QDate.currentDate()
                tomorrow = today.addDays(1)
                self._updating_ui = True
                try:
                    self.sched_start_date.setMinimumDate(today)
                    self.sched_end_date.setMinimumDate(today)
                    if self.sched_start_date.date() != tomorrow:
                        self.sched_start_date.setDate(tomorrow)
                    if self.sched_end_date.date() < tomorrow:
                        self.sched_end_date.setDate(tomorrow.addDays(2))
                finally:
                    self._updating_ui = False
            if self.sched_mode_multi_day.isChecked():
                self._auto_fit_schedule_dates(only_expand_if_needed=True, refresh_after=False)
            self._on_schedule_config_changed()
        else:
            self._schedule_preview = None
            self._update_sticky_review()

    def _compute_slots_per_day(self, cfg: QuickBatchConfig) -> int:
        def _to_mins(hhmm: str) -> int:
            try:
                hh, mm = str(hhmm or "00:00").split(":", 1)
                return int(hh) * 60 + int(mm)
            except Exception:
                return 0

        first_m = _to_mins(cfg.first_time)
        win_start_m = _to_mins(cfg.window_start)
        win_end_m = _to_mins(cfg.window_end)
        eff_start_m = max(first_m, win_start_m)
        if win_end_m < eff_start_m or cfg.interval_minutes < 1 or cfg.max_per_day < 1:
            return 0
        window_slots = 1 + (win_end_m - eff_start_m) // cfg.interval_minutes
        return min(int(cfg.max_per_day), int(window_slots))

    def _auto_fit_schedule_dates(
        self,
        *,
        switch_same_day: bool = False,
        only_expand_if_needed: bool = False,
        refresh_after: bool = True,
    ) -> None:
        selected_cnt = sum(1 for r in self._resolved_items if r["selected"])
        if selected_cnt <= 0:
            selected_cnt = sum(1 for it in self._items if it.get("selected", True))
        if selected_cnt <= 0:
            return

        cfg = self.current_config()
        slots_per_day = self._compute_slots_per_day(cfg)
        if slots_per_day <= 0:
            if refresh_after:
                self._notify(
                    "Window End must be on or after First Time / Window Start to compute schedule dates.",
                    True,
                )
            return

        days_needed = max(1, math.ceil(selected_cnt / slots_per_day))
        self._updating_ui = True
        try:
            if self.sched_mode_same_day.isChecked():
                if switch_same_day and days_needed > 1:
                    self.sched_mode_multi_day.setChecked(True)
                    start_q = self.sched_start_date.date()
                    self.sched_end_date.setDate(start_q.addDays(days_needed - 1))
            elif self.sched_mode_specific.isChecked():
                if not only_expand_if_needed:
                    base_q = (
                        QDate.fromString(self._specific_dates[-1], "yyyy-MM-dd").addDays(1)
                        if self._specific_dates
                        else self.sched_start_date.date()
                    )
                    cur_q = base_q if base_q.isValid() else QDate.currentDate().addDays(1)
                    while len(self._specific_dates) < days_needed:
                        ymd = cur_q.toString("yyyy-MM-dd")
                        if ymd not in self._specific_dates:
                            self._specific_dates.append(ymd)
                        cur_q = cur_q.addDays(1)
                    self._specific_dates.sort()
                    self._rebuild_specific_dates_list()
            else:
                start_q = self.sched_start_date.date()
                target_end = start_q.addDays(days_needed - 1)
                if not only_expand_if_needed or self.sched_end_date.date() < target_end:
                    self.sched_end_date.setDate(target_end)
        finally:
            self._updating_ui = False

        if refresh_after:
            self._on_schedule_config_changed()

    def _update_schedule_capacity_hint(self, selected_cnt: int, cfg: QuickBatchConfig) -> None:
        slots_per_day = self._compute_slots_per_day(cfg)
        if slots_per_day <= 0:
            self._sched_capacity_label.setStyleSheet("font-size: 11px; color: #F16D75;")
            self._sched_capacity_label.setText(
                "0 slots/day fit inside Window (check Start Time / Window Start vs Window End)."
            )
            return
        days_needed = max(1, math.ceil(max(1, selected_cnt) / slots_per_day))
        if self.sched_mode_same_day.isChecked():
            cur_days = 1
        elif self.sched_mode_specific.isChecked():
            cur_days = len(self._specific_dates)
        else:
            cur_days = max(0, self.sched_start_date.date().daysTo(self.sched_end_date.date()) + 1)
        total_cap = slots_per_day * cur_days
        if selected_cnt > total_cap:
            self._sched_capacity_label.setStyleSheet("font-size: 11px; color: #F0AD55;")
            self._sched_capacity_label.setText(
                tr(
                    f"{slots_per_day} slot(s)/day × {cur_days} day(s) = {total_cap} slots < {selected_cnt} video(s) "
                    f"(need {days_needed} day(s))."
                )
            )
        else:
            self._sched_capacity_label.setStyleSheet("font-size: 11px; color: #38C998;")
            self._sched_capacity_label.setText(
                tr(
                    f"Capacity: {slots_per_day} slot(s)/day × {cur_days} day(s) = {total_cap} slots "
                    f"(fits {selected_cnt} video(s))."
                )
            )

    def _protect_wheel(self, widget: QWidget) -> None:
        guard = getattr(self, "_wheel_guard", None)
        if guard is None:
            guard = _IgnoreUnfocusedWheelFilter(self)
            self._wheel_guard = guard
        widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        widget.installEventFilter(guard)

    def _configure_schedule_date_edit(self, editor: QDateEdit, initial_date: QDate) -> None:
        today = QDate.currentDate()
        editor.setCalendarPopup(True)
        editor.setDisplayFormat("yyyy-MM-dd")

        cal = QCalendarWidget()
        cal.setGridVisible(True)
        cal.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        cal.setNavigationBarVisible(True)

        pal = cal.palette()
        pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor("#475569"))
        pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, QColor("#475569"))
        pal.setColor(QPalette.ColorGroup.Active, QPalette.ColorRole.Highlight, QColor("#7C83FF"))
        pal.setColor(QPalette.ColorGroup.Active, QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
        cal.setPalette(pal)

        wk_fmt = QTextCharFormat()
        wk_fmt.setForeground(QColor("#CBD5E1"))
        cal.setWeekdayTextFormat(Qt.DayOfWeek.Saturday, wk_fmt)
        cal.setWeekdayTextFormat(Qt.DayOfWeek.Sunday, wk_fmt)

        editor.setCalendarWidget(cal)
        editor.setMinimumDate(today)
        editor.setMaximumDate(QDate(9999, 12, 31))
        target = initial_date if initial_date >= today else today
        editor.setDate(target)
        editor.setCurrentSection(QDateEdit.Section.DaySection)
        cal.setSelectedDate(target)
        cal.setCurrentPage(target.year(), target.month())

        helper = _CalendarPopupCommitFilter(editor, cal)
        setattr(editor, "_cal_commit_helper", helper)
        cal.installEventFilter(helper)
        cal.clicked.connect(helper.commit_date)
        cal.activated.connect(helper.commit_date)
        view = cal.findChild(QWidget, "qt_calendar_calendarview")
        if view is not None and hasattr(view, "viewport") and view.viewport() is not None:
            view.viewport().installEventFilter(helper)

        self._protect_wheel(editor)

    def _sync_first_time_and_window(self, *, lower_window: bool) -> None:
        if not self._updating_ui and self.sched_first_time.time() < self.sched_window_start.time():
            self._updating_ui = True
            try:
                if lower_window:
                    self.sched_window_start.setTime(self.sched_first_time.time())
                else:
                    self.sched_first_time.setTime(self.sched_window_start.time())
            finally:
                self._updating_ui = False
        self._on_schedule_config_changed()

    def _on_first_time_changed(self) -> None:
        self._sync_first_time_and_window(lower_window=True)

    def _on_window_start_changed(self) -> None:
        self._sync_first_time_and_window(lower_window=False)

    def _on_start_date_changed(self) -> None:
        if not self._updating_ui:
            self._user_edited_schedule_dates = True
        if not self._updating_ui and self.sched_mode_multi_day.isChecked():
            if self.sched_end_date.date() < self.sched_start_date.date():
                self._updating_ui = True
                try:
                    self.sched_end_date.setDate(self.sched_start_date.date())
                finally:
                    self._updating_ui = False
        self._on_schedule_config_changed()

    def _on_end_date_changed(self) -> None:
        if not self._updating_ui:
            self._user_edited_schedule_dates = True
        if not self._updating_ui and self.sched_mode_multi_day.isChecked():
            if self.sched_start_date.date() > self.sched_end_date.date():
                self._updating_ui = True
                try:
                    self.sched_start_date.setDate(self.sched_end_date.date())
                finally:
                    self._updating_ui = False
        self._on_schedule_config_changed()

    def _use_local_timezone(self) -> None:
        self.sched_timezone_combo.set_timezone_value(SYSTEM_TIMEZONE_SENTINEL)

    def _on_schedule_timezone_changed(self, _text: str = "") -> None:
        if not self._updating_ui:
            raw_choice = self.sched_timezone_combo.selected_timezone_value()
            cid = str(self.channel_combo.currentData() or "").strip()
            if cid and (
                raw_choice == SYSTEM_TIMEZONE_SENTINEL or validate_timezone_name(raw_choice)
            ):
                self._save_ui_setting(f"quick_upload.last_timezone.{cid}", raw_choice)
        self._update_timezone_notice()
        self._on_schedule_config_changed()

    def _update_timezone_notice(self) -> None:
        if not hasattr(self, "_tz_notice_label"):
            return
        self._system_timezone = detect_system_iana_timezone()
        local_tz = self._system_timezone
        raw_choice = self.sched_timezone_combo.selected_timezone_value()
        sel_tz = resolve_timezone_value(raw_choice)
        d_q = self.sched_start_date.date()
        t_q = self.sched_first_time.time()
        at_utc: datetime | None = None
        local_hhmm = ""
        sel_hhmm = t_q.toString("HH:mm")
        if validate_timezone_name(sel_tz):
            try:
                naive = datetime(d_q.year(), d_q.month(), d_q.day(), t_q.hour(), t_q.minute())
                sel_dt = naive.replace(tzinfo=ZoneInfo(sel_tz))
                at_utc = sel_dt.astimezone(timezone.utc)
                local_hhmm = at_utc.astimezone(ZoneInfo(local_tz)).strftime("%H:%M")
            except Exception:
                at_utc = None
        else:
            self._tz_notice_label.setStyleSheet("font-size: 11px; color: #F16D75;")
            self._tz_notice_label.setText(
                tr(f"Invalid IANA timezone '{sel_tz}'. Select a valid timezone or use system timezone ({local_tz}).")
            )
            self.use_local_tz_btn.setVisible(True)
            return

        sel_off = format_utc_offset(sel_tz, at_dt=at_utc)
        local_off = format_utc_offset(local_tz, at_dt=at_utc)
        if raw_choice == SYSTEM_TIMEZONE_SENTINEL:
            self._tz_notice_label.setStyleSheet("font-size: 11px; color: #94A3B8;")
            self._tz_notice_label.setText(tr(f"Following system timezone: {sel_tz} ({sel_off})"))
            self.use_local_tz_btn.setVisible(False)
        elif timezones_have_same_offset(sel_tz, local_tz, at_dt=at_utc):
            self._tz_notice_label.setStyleSheet("font-size: 11px; color: #94A3B8;")
            self._tz_notice_label.setText(tr(f"Matches local timezone: {sel_tz} ({sel_off})"))
            self.use_local_tz_btn.setVisible(False)
        else:
            conv = (
                f" {sel_hhmm} {sel_tz} = {local_hhmm} local time in YouTube Studio."
                if local_hhmm
                else ""
            )
            self._tz_notice_label.setStyleSheet("font-size: 11px; color: #F0AD55;")
            self._tz_notice_label.setText(
                tr(
                    f"⚠ Timezone '{sel_tz}' ({sel_off}) differs from your local timezone "
                    f"'{local_tz}' ({local_off}).{conv}"
                )
            )
            self.use_local_tz_btn.setVisible(True)

    def _on_schedule_config_changed(self) -> None:
        is_same = self.sched_mode_same_day.isChecked()
        is_multi = self.sched_mode_multi_day.isChecked()
        is_spec = self.sched_mode_specific.isChecked()

        self._start_date_group.setVisible(not is_spec)
        self._end_date_group.setVisible(is_multi)
        self._specific_dates_panel.setVisible(is_spec)
        if is_same:
            self._sched_summary_chip.setText(tr("Same Day"))
        elif is_spec:
            self._sched_summary_chip.setText(tr(f"{len(self._specific_dates)} Specific Date(s)"))
        else:
            self._sched_summary_chip.setText(tr("Multi-Day Range"))

        if self._updating_ui:
            return
        self._update_timezone_notice()
        if is_multi and self.sched_end_date.date() < self.sched_start_date.date():
            self._updating_ui = True
            try:
                self.sched_end_date.setDate(self.sched_start_date.date())
            finally:
                self._updating_ui = False
        self._refresh_schedule_preview()
        self._update_sticky_review()

    def _add_specific_date(self) -> None:
        ymd = self.specific_date_picker.date().toString("yyyy-MM-dd")
        if ymd not in self._specific_dates:
            self._specific_dates.append(ymd)
            self._specific_dates.sort()
            self._rebuild_specific_dates_list()
            self._on_schedule_config_changed()

    def _remove_specific_date(self) -> None:
        cur = self.specific_dates_list.currentItem()
        if cur is None:
            return
        ymd = cur.text().strip()
        self._specific_dates = [d for d in self._specific_dates if d != ymd]
        self._rebuild_specific_dates_list()
        self._on_schedule_config_changed()

    def _rebuild_specific_dates_list(self) -> None:
        self.specific_dates_list.clear()
        for d in self._specific_dates:
            self.specific_dates_list.addItem(QListWidgetItem(d))

    def _refresh_schedule_preview(self) -> None:
        if not self.vis_schedule.isChecked():
            self._schedule_preview = None
            self.schedule_table.setRowCount(0)
            return

        ch = self._current_channel_record()
        selected_items = [
            it
            for it, r in zip(self._items, self._resolved_items)
            if r["selected"]
        ]
        if not ch or not selected_items:
            self._schedule_preview = None
            self.schedule_table.setRowCount(0)
            self._sched_stats_label.setText(tr("Valid: 0 · Conflicts: 0 · Days: 0"))
            self._sched_warning_label.setText("")
            return

        cfg = self.current_config()
        self._update_schedule_capacity_hint(len(selected_items), cfg)
        payload: dict[str, Any] = {
            "channel_id": cfg.channel_id,
            "timezone": cfg.timezone,
            "first_time": cfg.first_time,
            "interval_minutes": cfg.interval_minutes,
            "max_per_day": cfg.max_per_day,
            "window_start": cfg.window_start,
            "window_end": cfg.window_end,
            "items": [
                {
                    "item_key": it["item_key"],
                    "title": it["title"] or it["filename"],
                    "video_id": it.get("existing_video_id"),
                    "manual_date": it.get("manual_date"),
                    "manual_time": it.get("manual_time"),
                }
                for it in selected_items
            ],
        }
        if cfg.schedule_mode == "same_day":
            payload["start_date"] = cfg.start_date
            payload["end_date"] = cfg.start_date
        elif cfg.schedule_mode == "multi_day":
            payload["start_date"] = cfg.start_date
            payload["end_date"] = cfg.end_date
        else:
            payload["publishing_dates"] = list(cfg.specific_dates)

        try:
            prev = self._core.call("PREVIEW_QUICK_BATCH_SCHEDULE", payload)
            self._schedule_preview = prev
            self._render_schedule_preview_table(prev)
        except Exception as exc:
            self._schedule_preview = {
                "valid_count": 0,
                "conflict_count": len(selected_items),
                "unscheduled_count": len(selected_items),
                "days_used": 0,
                "timezone": cfg.timezone,
                "rows": [],
                "unscheduled_items": [],
                "errors": [str(exc)],
                "warnings": [],
            }
            self.schedule_table.setRowCount(0)
            self._sched_warning_label.setText(tr(f"Schedule configuration error: {exc}"))

    def _render_schedule_preview_table(self, prev: dict[str, Any]) -> None:
        vbar = self.schedule_table.verticalScrollBar()
        hbar = self.schedule_table.horizontalScrollBar()
        prev_v = vbar.value()
        prev_h = hbar.value()
        rows = list(prev.get("rows") or [])
        self.schedule_table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            t_item = QTableWidgetItem(str(row.get("title") or ""))
            t_item.setData(Qt.ItemDataRole.UserRole, row.get("item_key"))
            t_item.setToolTip(str(row.get("title") or ""))
            self.schedule_table.setItem(i, 0, t_item)
            self.schedule_table.setItem(i, 1, QTableWidgetItem(str(row.get("channel_name") or "")))
            self.schedule_table.setItem(i, 2, QTableWidgetItem(str(row.get("publication_date") or "-")))
            self.schedule_table.setItem(i, 3, QTableWidgetItem(str(row.get("publication_time") or "-")))
            self.schedule_table.setItem(i, 4, QTableWidgetItem(str(row.get("timezone") or "")))
            vis_label = "Manual" if row.get("is_manual_override") else "Scheduled"
            self.schedule_table.setItem(i, 5, QTableWidgetItem(vis_label))

            st = str(row.get("schedule_status") or "READY")
            st_item = QTableWidgetItem(st)
            if st in ("CONFLICT", "PAST_TIME", "UNSCHEDULED"):
                st_item.setForeground(QColor("#F16D75"))
            elif st == "WARNING":
                st_item.setForeground(QColor("#F0AD55"))
            else:
                st_item.setForeground(QColor("#38C998"))
            st_item.setToolTip("\n".join(row.get("warnings") or []))
            self.schedule_table.setItem(i, 6, st_item)

        vbar.setValue(min(prev_v, vbar.maximum()))
        hbar.setValue(min(prev_h, hbar.maximum()))

        self._sched_stats_label.setText(
            tr(
                f"Valid: {prev.get('valid_count', 0)} · Conflicts: {prev.get('conflict_count', 0)} · "
                f"Unscheduled: {prev.get('unscheduled_count', 0)} · Days: {prev.get('days_used', 0)}"
            )
        )
        notes = list(prev.get("errors") or []) + list(prev.get("warnings") or [])
        self._sched_warning_label.setText(" | ".join(notes[:3]))

    def _on_schedule_row_selected(self, row_idx: int, _col: int, _pr: int, _pc: int) -> None:
        if row_idx < 0 or row_idx >= self.schedule_table.rowCount():
            return
        it0 = self.schedule_table.item(row_idx, 0)
        if it0 is None:
            return
        d_txt = self.schedule_table.item(row_idx, 2).text() if self.schedule_table.item(row_idx, 2) else ""
        t_txt = self.schedule_table.item(row_idx, 3).text() if self.schedule_table.item(row_idx, 3) else ""
        qd = QDate.fromString(d_txt, "yyyy-MM-dd")
        qt = QTime.fromString(t_txt, "HH:mm")
        if qd.isValid():
            self.manual_sched_date.setDate(qd)
        if qt.isValid():
            self.manual_sched_time.setTime(qt)

    def _selected_schedule_item(self) -> dict[str, Any] | None:
        row_idx = self.schedule_table.currentRow()
        if row_idx < 0 and self.schedule_table.selectionModel().hasSelection():
            row_idx = self.schedule_table.selectionModel().selectedRows()[0].row()
        if row_idx < 0 or row_idx >= self.schedule_table.rowCount():
            return None
        it = self.schedule_table.item(row_idx, 0)
        if it is None:
            return None
        key = str(it.data(Qt.ItemDataRole.UserRole) or "")
        return next((i for i in self._items if i["item_key"] == key), None)

    def _apply_manual_schedule_override(self) -> None:
        item = self._selected_schedule_item()
        if item is None:
            self._notify("Select a row in the Schedule Preview table first.", True)
            return
        item["manual_date"] = self.manual_sched_date.date().toString("yyyy-MM-dd")
        item["manual_time"] = self.manual_sched_time.time().toString("HH:mm")
        self._refresh_schedule_preview()
        self._update_sticky_review()

    def _clear_manual_schedule_override(self) -> None:
        item = self._selected_schedule_item()
        if item is None:
            return
        item["manual_date"] = None
        item["manual_time"] = None
        self._refresh_schedule_preview()
        self._update_sticky_review()

    # --- Batch Preview Table & Contextual Video Inspector ---
    def _recompute_and_refresh_tables(self) -> None:
        cfg = self.current_config()
        dup_sel_keys = compute_selected_duplicate_keys(self._items)
        self._resolved_items = [
            resolve_item_effective(
                it,
                cfg,
                self._approved_by_video,
                self._workers.template_engine,
                duplicate_in_selection_keys=dup_sel_keys,
            )
            for it in self._items
        ]
        dups_live = sum(1 for r in self._resolved_items if r["is_duplicate"])
        self._stat_dups.set_value(dups_live, "warning" if dups_live > 0 else "muted")
        self._refresh_batch_table()
        self._update_txt_warning_bar()
        self._update_adv_summary_chip()
        self._update_txt_preview()
        focused = next((i for i in self._items if i["item_key"] == self._focused_item_key), None)
        self._populate_inspector(focused)
        self._update_queue_toolbar_state()
        self._refresh_schedule_preview()
        self._update_sticky_review()

    def _update_txt_warning_bar(self) -> None:
        if not self.desc_mode_txt.isChecked():
            self._txt_warning_bar.setVisible(False)
            return
        missing = [
            r
            for r in self._resolved_items
            if r["selected"] and r["desc_label"] in ("Missing", "Empty TXT", "Ambiguous")
        ]
        if missing:
            self._txt_warning_label.setText(
                tr(f"{len(missing)} selected video(s) missing or ambiguous TXT description (original files are never edited).")
            )
            self._txt_warning_bar.setVisible(True)
        else:
            self._txt_warning_bar.setVisible(False)

    def _update_adv_summary_chip(self) -> None:
        chars = compute_tags_char_count(self._tags)
        srt_txt = "Matched" if self.subtitles_enabled_cb.isChecked() else "Off"
        self._adv_summary_chip.setText(tr(f"Tags: {chars}/500 · SRT: {srt_txt}"))

    @staticmethod
    def _make_cell_badge(text: str, status_key: str, tooltip: str = "") -> QWidget:
        wrap = QWidget()
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge = StatusBadge(text, status_key)
        if tooltip:
            badge.setToolTip(tooltip)
        lay.addWidget(badge)
        return wrap

    _THUMB_PIXMAP_CACHE: dict[str, QPixmap] = {}
    _INSP_THUMB_CACHE: dict[tuple[str, int], QPixmap] = {}

    @classmethod
    def _load_inspector_thumb_pixmap(cls, thumb_path: str) -> QPixmap:
        try:
            st = Path(thumb_path).stat()
            cache_key = (thumb_path, st.st_mtime_ns)
        except OSError:
            return QPixmap()
        cached = cls._INSP_THUMB_CACHE.get(cache_key)
        if cached is not None:
            return cached
        reader = QImageReader(thumb_path)
        reader.setAutoTransform(True)
        sz = reader.size()
        if sz.isValid() and sz.width() > 0 and sz.height() > 0:
            scaled_sz = sz.scaled(QSize(384, 216), Qt.AspectRatioMode.KeepAspectRatio)
            reader.setScaledSize(scaled_sz)
        img = reader.read()
        pm = (
            QPixmap.fromImage(img).scaled(
                192,
                108,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            if not img.isNull()
            else QPixmap()
        )
        if len(cls._INSP_THUMB_CACHE) > 64:
            cls._INSP_THUMB_CACHE.clear()
        cls._INSP_THUMB_CACHE[cache_key] = pm
        return pm

    def _make_thumb_cell(
        self,
        thumb_path: str | None,
        thumb_status: str,
        pending_paths: list[str] | None = None,
    ) -> QWidget:
        wrap = QWidget()
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setSpacing(6)

        if thumb_path:
            img = QLabel()
            img.setObjectName("ThumbPreviewLabel")
            img.setFixedSize(32, 18)
            img.setStyleSheet("border: 1px solid #343E4D; border-radius: 3px;")
            cached = self._THUMB_PIXMAP_CACHE.get(thumb_path)
            if cached is not None:
                if not cached.isNull():
                    img.setPixmap(cached)
                    lay.addWidget(img)
            else:
                lay.addWidget(img)
                self._thumb_labels_by_path.setdefault(thumb_path, []).append(img)
                if pending_paths is not None:
                    pending_paths.append(thumb_path)

        lbl = QLabel(thumb_status)
        if thumb_status == "Ambiguous":
            lbl.setStyleSheet("font-size: 11px; font-weight: 600; color: #F16D75;")
        elif thumb_status == "Override":
            lbl.setStyleSheet("font-size: 11px; font-weight: 600; color: #A5AAFF;")
        elif thumb_status == "Matched":
            lbl.setStyleSheet("font-size: 11px; color: #A3B0C2;")
        else:
            lbl.setStyleSheet("font-size: 11px; color: #758398;")
        lay.addWidget(lbl, 1)
        return wrap

    def _schedule_async_thumb_decode(self, paths: list[str]) -> None:
        unique_paths = list(dict.fromkeys(p for p in paths if p and p not in self._THUMB_PIXMAP_CACHE))
        if not unique_paths:
            return
        self._thumb_decode_gen += 1
        gen = self._thumb_decode_gen
        runnable = _ThumbBatchDecodeRunnable(
            gen,
            unique_paths,
            lambda g: g == self._thumb_decode_gen,
        )
        self._active_thumb_runnables.add(runnable)

        def _on_batch(batch_gen: int, decoded_list: list[tuple[str, QImage]]) -> None:
            try:
                _ = self.isVisible()
            except RuntimeError:
                return
            if batch_gen != self._thumb_decode_gen:
                return
            for tp, img in decoded_list:
                pm = QPixmap.fromImage(img) if not img.isNull() else QPixmap()
                if len(self._THUMB_PIXMAP_CACHE) > 512:
                    self._THUMB_PIXMAP_CACHE.clear()
                self._THUMB_PIXMAP_CACHE[tp] = pm
                labels = self._thumb_labels_by_path.pop(tp, [])
                for lbl in labels:
                    try:
                        if not pm.isNull():
                            lbl.setPixmap(pm)
                        else:
                            lbl.setVisible(False)
                    except RuntimeError:
                        pass

        def _on_done(_done_gen: int) -> None:
            self._active_thumb_runnables.discard(runnable)

        runnable.signals.batch_ready.connect(_on_batch)
        runnable.signals.finished.connect(_on_done)
        QThreadPool.globalInstance().start(runnable)

    def _refresh_batch_table(self) -> None:
        vbar = self.preview_table.verticalScrollBar()
        hbar = self.preview_table.horizontalScrollBar()
        prev_v = vbar.value()
        prev_h = hbar.value()
        prev_auto_scroll = self.preview_table.hasAutoScroll()

        self._updating_ui = True
        self.preview_table.setAutoScroll(False)
        self.preview_table.setUpdatesEnabled(False)
        try:
            self._queue_stack.setCurrentIndex(1 if self._items else 0)
            existing_keys = [
                self.preview_table.item(r, 1).data(Qt.ItemDataRole.UserRole)
                if self.preview_table.item(r, 1) is not None
                else None
                for r in range(self.preview_table.rowCount())
            ]
            new_keys = [raw["item_key"] for raw in self._items]
            can_update_in_place = bool(new_keys) and existing_keys == new_keys

            if not can_update_in_place:
                # Clear existing rows & cell widgets first when row count or ordering changes
                self._thumb_decode_gen += 1
                self._thumb_labels_by_path.clear()
                self.preview_table.setRowCount(0)
                self.preview_table.setRowCount(len(self._items))

            pending_thumb_paths: list[str] = []
            selected_row = -1
            for i, (raw, eff) in enumerate(zip(self._items, self._resolved_items)):
                if raw["item_key"] == self._focused_item_key:
                    selected_row = i

                if can_update_in_place:
                    cb_wrap = self.preview_table.cellWidget(i, 0)
                    cb = (
                        cb_wrap.findChild(QCheckBox, "TableRowCheckBox")
                        if cb_wrap is not None
                        else None
                    )
                    if cb is not None:
                        cb.blockSignals(True)
                        cb.setChecked(bool(eff["selected"]))
                        cb.blockSignals(False)
                    else:
                        cb = QCheckBox()
                        cb.setObjectName("TableRowCheckBox")
                        cb.setChecked(bool(eff["selected"]))
                        cb.stateChanged.connect(
                            lambda state, k=raw["item_key"]: self._toggle_item_selection(k, state != 0)
                        )
                        cb_wrap = QWidget()
                        cb_lay = QHBoxLayout(cb_wrap)
                        cb_lay.setContentsMargins(0, 0, 0, 0)
                        cb_lay.setSpacing(0)
                        cb_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
                        cb_lay.addWidget(cb)
                        self.preview_table.setCellWidget(i, 0, cb_wrap)
                else:
                    cb = QCheckBox()
                    cb.setObjectName("TableRowCheckBox")
                    cb.setChecked(bool(eff["selected"]))
                    cb.stateChanged.connect(
                        lambda state, k=raw["item_key"]: self._toggle_item_selection(k, state != 0)
                    )
                    cb_wrap = QWidget()
                    cb_lay = QHBoxLayout(cb_wrap)
                    cb_lay.setContentsMargins(0, 0, 0, 0)
                    cb_lay.setSpacing(0)
                    cb_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    cb_lay.addWidget(cb)
                    self.preview_table.setCellWidget(i, 0, cb_wrap)

                is_short = bool(raw.get("is_short", False))
                fn_display = f"[Short] {raw['filename']}" if is_short else str(raw["filename"])
                fn_tip = str(raw["video_path"])
                if is_short:
                    w_val, h_val, d_val = raw.get("width"), raw.get("height"), raw.get("duration_seconds")
                    meta_bits = ["YouTube Short"]
                    if w_val and h_val:
                        meta_bits.append(f"{w_val}×{h_val}")
                    if d_val:
                        meta_bits.append(f"{int(round(float(d_val)))}s")
                    fn_tip = f"{' · '.join(meta_bits)}\n{fn_tip}"
                fn_item = self.preview_table.item(i, 1) if can_update_in_place else None
                if fn_item is None:
                    fn_item = QTableWidgetItem(fn_display)
                    fn_item.setData(Qt.ItemDataRole.UserRole, raw["item_key"])
                    fn_item.setToolTip(fn_tip)
                    self.preview_table.setItem(i, 1, fn_item)
                else:
                    if fn_item.text() != fn_display:
                        fn_item.setText(fn_display)
                    fn_item.setToolTip(fn_tip)

                sz_text = format_file_size(int(raw["file_size"]))
                sz_item = self.preview_table.item(i, 2) if can_update_in_place else None
                if sz_item is None:
                    sz_item = QTableWidgetItem(sz_text)
                    sz_item.setForeground(QColor(QU_TOKENS["text_secondary"]))
                    self.preview_table.setItem(i, 2, sz_item)
                elif sz_item.text() != sz_text:
                    sz_item.setText(sz_text)

                eff_thumb_status = "Short (Auto)" if is_short else eff["thumb_status"]
                eff_thumb_path = None if is_short else eff.get("thumbnail_path")
                thumb_sig = (eff_thumb_path, eff_thumb_status)
                existing_thumb = self.preview_table.cellWidget(i, 3) if can_update_in_place else None
                if existing_thumb is None or existing_thumb.property("ytbs_thumb_sig") != thumb_sig:
                    thumb_w = self._make_thumb_cell(
                        eff_thumb_path, eff_thumb_status, pending_paths=pending_thumb_paths
                    )
                    if is_short:
                        thumb_w.setToolTip("YouTube Shorts skip custom thumbnail upload on desktop Studio.")
                    thumb_w.setProperty("ytbs_thumb_sig", thumb_sig)
                    self.preview_table.setCellWidget(i, 3, thumb_w)

                desc_disp = tr(eff["desc_label"])
                desc_item = self.preview_table.item(i, 4) if can_update_in_place else None
                if desc_item is None:
                    desc_item = QTableWidgetItem(desc_disp)
                    self.preview_table.setItem(i, 4, desc_item)
                elif desc_item.text() != desc_disp:
                    desc_item.setText(desc_disp)
                if eff["desc_label"] in ("Missing", "Empty TXT", "Ambiguous", "Template Error", "Empty Template", "Unapproved"):
                    desc_item.setForeground(QColor("#F16D75"))
                elif eff["desc_label"] == "Custom Override":
                    desc_item.setForeground(QColor("#A5AAFF"))
                else:
                    desc_item.setForeground(QColor(QU_TOKENS["text_secondary"]))

                srt_disp = tr(eff["srt_label"])
                srt_item = self.preview_table.item(i, 5) if can_update_in_place else None
                if srt_item is None:
                    srt_item = QTableWidgetItem(srt_disp)
                    self.preview_table.setItem(i, 5, srt_item)
                elif srt_item.text() != srt_disp:
                    srt_item.setText(srt_disp)
                if eff["srt_label"] in ("Ambiguous", "Invalid SRT"):
                    srt_item.setForeground(QColor("#F16D75"))
                elif eff["srt_label"].startswith("Matched") or eff["srt_label"].startswith("Override"):
                    srt_item.setForeground(QColor("#38C998"))
                else:
                    srt_item.setForeground(QColor(QU_TOKENS["text_muted"]))

                title_item = self.preview_table.item(i, 6) if can_update_in_place else None
                if title_item is None:
                    title_item = QTableWidgetItem(eff["title"])
                    self.preview_table.setItem(i, 6, title_item)
                elif title_item.text() != eff["title"]:
                    title_item.setText(eff["title"])
                title_item.setToolTip(eff["title"])

                st = eff["computed_status"]
                tip = "\n".join(eff["errors"] + eff["warnings"])
                if st == "DUPLICATE":
                    if eff.get("uploaded_on_channel"):
                        st_label = "Uploaded"
                    elif eff.get("queued_on_channel"):
                        st_label = "In Queue"
                    else:
                        st_label = "Duplicate"
                else:
                    st_label = st.title() if st != "READY" else "Ready"
                badge_sig = (get_language(), st_label, st.lower(), tip)
                existing_badge = self.preview_table.cellWidget(i, 7) if can_update_in_place else None
                if existing_badge is None or existing_badge.property("ytbs_badge_sig") != badge_sig:
                    badge_w = self._make_cell_badge(st_label, st.lower(), tip)
                    badge_w.setProperty("ytbs_badge_sig", badge_sig)
                    self.preview_table.setCellWidget(i, 7, badge_w)

            if selected_row >= 0:
                sel_model = self.preview_table.selectionModel()
                row_idx = self.preview_table.model().index(selected_row, 0)
                if sel_model is not None and (not can_update_in_place or not sel_model.isRowSelected(selected_row)):
                    sel_model.select(
                        row_idx,
                        QItemSelectionModel.SelectionFlag.ClearAndSelect
                        | QItemSelectionModel.SelectionFlag.Rows,
                    )

            sel_cnt = sum(1 for r in self._resolved_items if r["selected"])
            ready_cnt = sum(
                1 for r in self._resolved_items if r["selected"] and r["computed_status"] == "READY"
            )
            warn_cnt = sum(
                1
                for r in self._resolved_items
                if r["selected"] and r["computed_status"] in ("WARNING", "DUPLICATE", "INVALID")
            )
            self._table_count_label.setText(tr(f"{sel_cnt} / {len(self._items)} selected"))
            self._queue_ready_pill.set_state(f"{ready_cnt} Ready", "ready" if ready_cnt > 0 else "inherited")
            self._queue_warn_pill.setVisible(warn_cnt > 0)
            if warn_cnt > 0:
                self._queue_warn_pill.set_state(f"{warn_cnt} Attention", "warning")
        finally:
            self.preview_table.setAutoScroll(prev_auto_scroll)
            vbar.setValue(min(prev_v, vbar.maximum()))
            hbar.setValue(min(prev_h, hbar.maximum()))
            self.preview_table.setUpdatesEnabled(True)
            self._updating_ui = False
        if pending_thumb_paths:
            self._schedule_async_thumb_decode(pending_thumb_paths)

    def _toggle_item_selection(self, item_key: str, checked: bool) -> None:
        item = next((i for i in self._items if i["item_key"] == item_key), None)
        if item is not None:
            item["selected"] = checked
            self._recompute_and_refresh_tables()

    def _set_all_selected(self, selected: bool) -> None:
        for it in self._items:
            it["selected"] = selected
        self._recompute_and_refresh_tables()

    def _move_focused_item(self, delta: int) -> None:
        if not self._focused_item_key:
            return
        idx = next((i for i, it in enumerate(self._items) if it["item_key"] == self._focused_item_key), -1)
        new_idx = idx + delta
        if idx < 0 or new_idx < 0 or new_idx >= len(self._items):
            return
        self._items[idx], self._items[new_idx] = self._items[new_idx], self._items[idx]
        self._recompute_and_refresh_tables()

    def _remove_focused_item(self) -> None:
        selected_rows = (
            {idx.row() for idx in self.preview_table.selectionModel().selectedRows()}
            if self.preview_table.selectionModel() is not None
            else set()
        )
        if selected_rows:
            remove_keys = {
                self._items[r]["item_key"]
                for r in selected_rows
                if 0 <= r < len(self._items)
            }
        elif self._focused_item_key:
            remove_keys = {self._focused_item_key}
        else:
            return
        if not remove_keys:
            return
        self._items = [it for it in self._items if it["item_key"] not in remove_keys]
        self._focused_item_key = self._items[0]["item_key"] if self._items else None
        self._recompute_and_refresh_tables()

    def apply_batch_rename(
        self,
        *,
        fixed_prefix_01: str = "",
        fixed_prefix_02: str = "",
        prefix: str = "",
        suffix: str = "",
        remove_text: str = "",
        replace_with: str = "",
        strip_leading_numbers: bool = False,
        use_regex: bool = False,
        selected_only: bool = True,
    ) -> int:
        """Apply batch title rename rules to matching items without renaming local files on disk."""
        eff_p1_in = fixed_prefix_01 if (fixed_prefix_01 or fixed_prefix_02) else prefix
        eff_p2_in = fixed_prefix_02
        updated = 0
        updated_keys: set[str] = set()
        first_updated_key: str | None = None
        ch = self._current_channel_record()
        ch_name = str(ch["name"]) if ch else ""

        for it in self._items:
            if selected_only and not it.get("selected", True):
                continue
            new_title = apply_batch_rename_rule(
                str(it.get("title") or ""),
                fixed_prefix_01=eff_p1_in,
                fixed_prefix_02=eff_p2_in,
                suffix=suffix,
                remove_text=remove_text,
                replace_with=replace_with,
                strip_leading_numbers=strip_leading_numbers,
                use_regex=use_regex,
            )
            if new_title.strip():
                it["title"] = new_title.strip()
                # Preserve existing fixed_prefix_01 / fixed_prefix_02 / fixed_suffix when a subsequent
                # rename pass leaves those fields blank (e.g. setting prefix_02 or remove_text later).
                new_p1 = eff_p1_in if eff_p1_in else str(it.get("fixed_prefix_01") or "")
                new_p2 = eff_p2_in if eff_p2_in else str(it.get("fixed_prefix_02") or "")
                new_suf = suffix if suffix else str(it.get("fixed_suffix") or "")
                it["fixed_prefix_01"] = new_p1
                it["fixed_prefix_02"] = new_p2
                it["fixed_prefix"] = f"{new_p1}{new_p2}"
                it["fixed_suffix"] = new_suf

                # If description_override was auto-filled via "Fill Missing with Template", re-render it
                filled_tpl_id = it.get("_filled_tpl_id")
                if filled_tpl_id:
                    tpl = next((t for t in self._description_templates if t["id"] == filled_tpl_id), None)
                    if tpl:
                        srt_text = ""
                        srt_path = (it.get("srt_override") or "").strip() or it.get("matched_srt")
                        if srt_path and Path(srt_path).is_file():
                            try:
                                from ytbs_workers.description.template_engine import extract_srt_plain_text

                                srt_text = extract_srt_plain_text(
                                    Path(srt_path).read_text(encoding="utf-8", errors="replace")
                                )
                            except Exception:
                                srt_text = ""
                        rendered, err = render_quick_template(
                            self._workers.template_engine,
                            str(tpl.get("content") or ""),
                            title=it["title"],
                            filename=str(it.get("filename") or ""),
                            channel_name=ch_name,
                            caption="",
                            srt=srt_text,
                            fixed_prefix_01=new_p1,
                            fixed_prefix_02=new_p2,
                            fixed_prefix=it["fixed_prefix"],
                            fixed_suffix=new_suf,
                        )
                        if not err and rendered.strip():
                            it["description_override"] = rendered

                updated += 1
                k = str(it["item_key"])
                updated_keys.add(k)
                if first_updated_key is None:
                    first_updated_key = k

        if first_updated_key is not None and self._focused_item_key not in updated_keys:
            self._focused_item_key = first_updated_key
        self._recompute_and_refresh_tables()
        self._update_template_preview()
        return updated

    def reset_batch_titles(self, *, selected_only: bool = True) -> int:
        """Restore video titles back to their original filename stems."""
        updated = 0
        for it in self._items:
            if selected_only and not it.get("selected", True):
                continue
            it["title"] = Path(str(it.get("filename") or it.get("video_path") or "")).stem
            it["fixed_prefix_01"] = ""
            it["fixed_prefix_02"] = ""
            it["fixed_prefix"] = ""
            it["fixed_suffix"] = ""
            updated += 1
        self._recompute_and_refresh_tables()
        self._update_template_preview()
        return updated

    def _open_batch_rename_dialog(self) -> None:
        if not self._items:
            self._notify("Scan a folder with videos first.", True)
            return
        dlg = BatchRenameDialog(self._items, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            if dlg.reset_requested:
                cnt = self.reset_batch_titles(selected_only=dlg.selected_only())
                self._notify(f"Reset titles for {cnt} video(s) to original filenames.")
            else:
                try:
                    cnt = self.apply_batch_rename(
                        fixed_prefix_01=dlg.prefix_01_edit.text(),
                        fixed_prefix_02=dlg.prefix_02_edit.text(),
                        suffix=dlg.suffix_edit.text(),
                        remove_text=dlg.remove_edit.text(),
                        replace_with=dlg.replace_edit.text(),
                        strip_leading_numbers=dlg.strip_numbers_cb.isChecked(),
                        use_regex=dlg.regex_cb.isChecked(),
                        selected_only=dlg.selected_only(),
                    )
                    self._notify(f"Batch renamed {cnt} video title(s).")
                except Exception as exc:
                    self._notify(f"Batch rename error: {exc}", True)

    def _on_table_row_focused(self, row: int, _col: int, _pr: int, _pc: int) -> None:
        if self._updating_ui or row < 0 or row >= len(self._items):
            return
        self._focused_item_key = self._items[row]["item_key"]
        self._populate_inspector(self._items[row])
        self._update_queue_toolbar_state()
        self._update_txt_preview()
        self._update_template_preview()

    @staticmethod
    def _format_srt_single_line_preview(srt_path: str, fallback: str = "") -> str:
        """Read full SRT file and format every cue onto a single aligned line (index, timecode, text)."""
        p = Path(srt_path)
        if not p.is_file():
            return fallback
        try:
            raw = p.read_text(encoding="utf-8-sig", errors="replace")
        except Exception:
            return fallback

        normalized = raw.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not normalized:
            return fallback

        lines_out: list[str] = []
        blocks = [b.strip() for b in normalized.split("\n\n") if b.strip()]
        auto_idx = 0
        for block in blocks:
            parts = [ln.strip() for ln in block.split("\n") if ln.strip()]
            if not parts:
                continue
            tc_idx = next((idx for idx, ln in enumerate(parts) if "-->" in ln), -1)
            if tc_idx < 0:
                continue
            auto_idx += 1
            cue_num = parts[0] if tc_idx > 0 and parts[0].isdigit() else str(auto_idx)
            timecode = parts[tc_idx]
            text = " ".join(" ".join(parts[tc_idx + 1 :]).split())
            lines_out.append(f"{cue_num:<4} {timecode}   {text}".rstrip())

        return "\n".join(lines_out) if lines_out else (fallback or raw)

    def _populate_inspector(self, item: dict[str, Any] | None) -> None:
        self._updating_ui = True
        try:
            enabled = item is not None
            for w in (
                self.insp_title_edit,
                self.insp_desc_edit,
                self.insp_audience_combo,
                self.insp_tags_edit,
                self.insp_replace_thumb_btn,
                self.insp_assign_srt_btn,
                self.insp_srt_enable_combo,
                self.insp_srt_lang_combo,
                self.insp_reset_desc_btn,
                self.insp_allow_dup_cb,
            ):
                w.setEnabled(enabled)

            if item is None:
                self._inspector_stack.setCurrentIndex(0)
                self._inspector_filename.setText(tr("No video selected"))
                self._inspector_override_badge.setVisible(False)
                self._insp_thumb_img.setPixmap(QPixmap())
                self._insp_thumb_img.setText(tr("No Thumbnail"))
                self.insp_title_edit.clear()
                self.insp_desc_edit.clear()
                self.insp_tags_edit.clear()
                self._insp_srt_label.setText(tr("SRT: None"))
                self._insp_srt_preview.setPlainText("")
                self.insp_thumb_cand_combo.setVisible(False)
                self.insp_txt_cand_combo.setVisible(False)
                self.insp_srt_cand_combo.setVisible(False)
                return

            self._inspector_stack.setCurrentIndex(1)
            eff = next(
                (r for r in self._resolved_items if r["item_key"] == item["item_key"]),
                None,
            )
            self._inspector_filename.setText(tr(f"Inspecting: {item['filename']}"))
            short_meta = ""
            if item.get("is_short"):
                dims = (
                    f" ({item['width']}×{item['height']})"
                    if item.get("width") and item.get("height")
                    else ""
                )
                short_meta = f" · YouTube Short{dims}"
            ch_meta = ""
            ch_names = list(item.get("uploaded_channel_names") or [])
            if item.get("uploaded_on_channel"):
                ch_meta = " · Already uploaded to this channel"
            elif item.get("queued_on_channel"):
                ch_meta = " · Already queued/scheduled on this channel"
            elif ch_names:
                ch_meta = f" · Uploaded on: {', '.join(ch_names)}"
            elif item.get("channel_upload_status") == "failed_previously":
                ch_meta = " · Previous upload failed (ready to retry)"
            self._insp_file_meta.setText(
                tr(f"File: {item['filename']} · Size: {format_file_size(int(item.get('file_size') or 0))}{short_meta}{ch_meta}")
            )
            if not self.insp_title_edit.hasFocus() and self.insp_title_edit.text() != item["title"]:
                self.insp_title_edit.setText(item["title"])
            self.insp_allow_dup_cb.setChecked(bool(item.get("allow_reupload", False)))
            self.insp_allow_dup_cb.setVisible(
                bool(
                    item.get("uploaded_on_channel")
                    or item.get("queued_on_channel")
                    or item.get("duplicate_in_folder")
                    or (eff and eff.get("is_duplicate"))
                )
            )

            # Thumbnail preview (scaled via QImageReader so 4K/8K thumbnails never freeze low-end PCs)
            tp = (item.get("thumbnail_override") or item.get("matched_thumbnail") or "").strip()
            if tp and Path(tp).is_file():
                pm = self._load_inspector_thumb_pixmap(tp)
                if not pm.isNull():
                    self._insp_thumb_img.setPixmap(pm)
                else:
                    self._insp_thumb_img.setPixmap(QPixmap())
                    self._insp_thumb_img.setText(Path(tp).name)
            else:
                self._insp_thumb_img.setPixmap(QPixmap())
                self._insp_thumb_img.setText(tr("No Thumbnail"))

            tcands = list(item.get("thumbnail_candidates") or [])
            if len(tcands) > 1:
                self.insp_thumb_cand_combo.clear()
                self.insp_thumb_cand_combo.addItem(tr("Choose thumbnail match…"), "")
                for c in tcands:
                    self.insp_thumb_cand_combo.addItem(Path(c).name, c)
                cur_t = item.get("thumbnail_override") or ""
                idx = self.insp_thumb_cand_combo.findData(cur_t)
                if idx >= 0:
                    self.insp_thumb_cand_combo.setCurrentIndex(idx)
                self.insp_thumb_cand_combo.setVisible(True)
            else:
                self.insp_thumb_cand_combo.setVisible(False)

            # Description editor (preserves cursor during active typing)
            has_desc_ovr = item.get("description_override") is not None
            shown_desc = (
                item["description_override"]
                if has_desc_ovr
                else (eff["description"] if eff else item.get("txt_full_content") or "")
            )
            if not self.insp_desc_edit.hasFocus() and self.insp_desc_edit.toPlainText() != shown_desc:
                self.insp_desc_edit.setPlainText(shown_desc)

            self._insp_desc_state_badge.set_state(
                "Custom" if has_desc_ovr else "Inherited",
                "custom" if has_desc_ovr else "inherited",
            )
            self.insp_reset_desc_btn.setVisible(has_desc_ovr)

            txt_cands = list(item.get("txt_candidates") or [])
            if len(txt_cands) > 1:
                self.insp_txt_cand_combo.clear()
                self.insp_txt_cand_combo.addItem(tr("Choose TXT match…"), "")
                for c in txt_cands:
                    self.insp_txt_cand_combo.addItem(Path(c).name, c)
                idx_tx = self.insp_txt_cand_combo.findData(item.get("matched_txt") or "")
                if idx_tx >= 0:
                    self.insp_txt_cand_combo.setCurrentIndex(idx_tx)
                self.insp_txt_cand_combo.setVisible(True)
            else:
                self.insp_txt_cand_combo.setVisible(False)

            # Audience & Tags overrides
            aud_ovr = item.get("audience_override") or ""
            idx_a = self.insp_audience_combo.findData(aud_ovr)
            self.insp_audience_combo.setCurrentIndex(idx_a if idx_a >= 0 else 0)
            self._insp_aud_state_badge.set_state(
                "Custom" if aud_ovr else "Inherited",
                "custom" if aud_ovr else "inherited",
            )

            has_tags_ovr = item.get("tags_override") is not None
            tags_str = ", ".join(item["tags_override"]) if has_tags_ovr else ""
            if not self.insp_tags_edit.hasFocus() and self.insp_tags_edit.text() != tags_str:
                self.insp_tags_edit.setText(tags_str)
            self._insp_tags_state_badge.set_state(
                "Custom" if has_tags_ovr else "Inherited",
                "custom" if has_tags_ovr else "inherited",
            )

            # Subtitles
            sp = (item.get("srt_override") or item.get("matched_srt") or "").strip()
            if sp:
                cues = item.get("srt_cue_count") or 0
                self._insp_srt_label.setText(tr(f"Subtitle: {Path(sp).name} ({cues} cues)"))
                if item.get("srt_error"):
                    self._insp_srt_preview.setPlainText(str(item["srt_error"]))
                else:
                    self._insp_srt_preview.setPlainText(
                        self._format_srt_single_line_preview(sp, str(item.get("srt_preview") or ""))
                    )
            else:
                self._insp_srt_label.setText(tr("Subtitle: None"))
                self._insp_srt_preview.setPlainText(tr("Optional — click Assign SRT to attach a subtitle file."))

            scands = list(item.get("srt_candidates") or [])
            if len(scands) > 1:
                self.insp_srt_cand_combo.clear()
                self.insp_srt_cand_combo.addItem(tr("Choose SRT match…"), "")
                for c in scands:
                    self.insp_srt_cand_combo.addItem(Path(c).name, c)
                idx_s = self.insp_srt_cand_combo.findData(
                    item.get("srt_override") or item.get("matched_srt") or ""
                )
                if idx_s >= 0:
                    self.insp_srt_cand_combo.setCurrentIndex(idx_s)
                self.insp_srt_cand_combo.setVisible(True)
            else:
                self.insp_srt_cand_combo.setVisible(False)

            sub_ovr = item.get("subtitle_enabled_override")
            sub_mode_val = "inherit" if sub_ovr is None else ("on" if sub_ovr else "off")
            idx_se = self.insp_srt_enable_combo.findData(sub_mode_val)
            self.insp_srt_enable_combo.setCurrentIndex(idx_se if idx_se >= 0 else 0)

            lang_ovr = item.get("subtitle_language_override") or ""
            idx_l = self.insp_srt_lang_combo.findData(lang_ovr)
            self.insp_srt_lang_combo.setCurrentIndex(idx_l if idx_l >= 0 else 0)

            has_srt_ovr = bool(
                item.get("srt_override")
                or sub_ovr is not None
                or lang_ovr
            )
            self._insp_srt_state_badge.set_state(
                "Custom" if has_srt_ovr else "Inherited",
                "custom" if has_srt_ovr else "inherited",
            )

            any_ovr = bool(
                item.get("thumbnail_override")
                or has_desc_ovr
                or aud_ovr
                or has_tags_ovr
                or has_srt_ovr
            )
            self._inspector_override_badge.setVisible(True)
            self._inspector_override_badge.set_state(
                "Custom Overrides" if any_ovr else "Batch Inherited",
                "custom" if any_ovr else "inherited",
            )
        finally:
            self._updating_ui = False

    def _on_inspector_edited(self) -> None:
        if self._updating_ui or not self._focused_item_key:
            return
        item = next((i for i in self._items if i["item_key"] == self._focused_item_key), None)
        if item is None:
            return
        item["title"] = self.insp_title_edit.text()
        item["allow_reupload"] = self.insp_allow_dup_cb.isChecked()
        item["audience_override"] = self.insp_audience_combo.currentData() or None
        raw_tags = self.insp_tags_edit.text().strip()
        item["tags_override"] = parse_tags_text(raw_tags) if raw_tags else None
        se_val = str(self.insp_srt_enable_combo.currentData() or "inherit")
        item["subtitle_enabled_override"] = (
            None if se_val == "inherit" else (se_val == "on")
        )
        item["subtitle_language_override"] = self.insp_srt_lang_combo.currentData() or None
        self._recompute_and_refresh_tables()

    def _on_inspector_desc_edited(self) -> None:
        if self._updating_ui or not self._focused_item_key:
            return
        item = next((i for i in self._items if i["item_key"] == self._focused_item_key), None)
        if item is None:
            return
        item["description_override"] = self.insp_desc_edit.toPlainText()
        item.pop("_filled_tpl_id", None)
        self._recompute_and_refresh_tables()

    def _reset_focused_desc_override(self) -> None:
        if not self._focused_item_key:
            return
        item = next((i for i in self._items if i["item_key"] == self._focused_item_key), None)
        if item is None:
            return
        item["description_override"] = None
        item.pop("_filled_tpl_id", None)
        self._recompute_and_refresh_tables()

    def _replace_item_thumbnail(self) -> None:
        if not self._focused_item_key:
            return
        item = next((i for i in self._items if i["item_key"] == self._focused_item_key), None)
        if item is None:
            return
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Select Thumbnail Image",
            str(Path(item["video_path"]).parent),
            "Images (*.jpg *.jpeg *.png *.webp)",
        )
        if chosen:
            item["thumbnail_override"] = chosen
            self._recompute_and_refresh_tables()

    def _on_thumb_candidate_picked(self) -> None:
        if self._updating_ui or not self._focused_item_key:
            return
        chosen = self.insp_thumb_cand_combo.currentData()
        if not chosen:
            return
        item = next((i for i in self._items if i["item_key"] == self._focused_item_key), None)
        if item:
            item["thumbnail_override"] = str(chosen)
            self._recompute_and_refresh_tables()

    def _on_txt_candidate_picked(self) -> None:
        if self._updating_ui or not self._focused_item_key:
            return
        chosen = self.insp_txt_cand_combo.currentData()
        if not chosen:
            return
        item = next((i for i in self._items if i["item_key"] == self._focused_item_key), None)
        if item and Path(str(chosen)).is_file():
            raw = Path(str(chosen)).read_text(encoding="utf-8-sig", errors="replace")
            item["matched_txt"] = str(chosen)
            item["txt_ambiguous"] = False
            item["txt_full_content"] = raw
            self._recompute_and_refresh_tables()

    def _assign_item_srt(self) -> None:
        if not self._focused_item_key:
            return
        item = next((i for i in self._items if i["item_key"] == self._focused_item_key), None)
        if item is None:
            return
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Select Subtitle (.srt) File",
            str(Path(item["video_path"]).parent),
            "Subtitles (*.srt)",
        )
        if chosen:
            self._apply_srt_file_to_item(item, chosen)

    def _on_srt_candidate_picked(self) -> None:
        if self._updating_ui or not self._focused_item_key:
            return
        chosen = self.insp_srt_cand_combo.currentData()
        if not chosen:
            return
        item = next((i for i in self._items if i["item_key"] == self._focused_item_key), None)
        if item:
            self._apply_srt_file_to_item(item, str(chosen))

    def _apply_srt_file_to_item(self, item: dict[str, Any], srt_path: str) -> None:
        res = validate_subtitle_file(srt_path)
        item["srt_override"] = srt_path
        item["srt_ambiguous"] = False
        item["srt_valid"] = res.is_valid
        item["srt_cue_count"] = res.cue_count
        item["srt_preview"] = res.preview_text
        item["srt_language_hint"] = res.language_hint
        item["srt_error"] = None if res.is_valid else res.error_message
        self._recompute_and_refresh_tables()

    # --- Sticky Validation & Final Review (Section 09) ---
    def _on_cooldown_changed(self) -> None:
        if self._updating_ui:
            return
        self._update_sticky_review()

    def _update_sticky_review(self) -> None:
        cfg = self.current_config()
        ch = self._current_channel_record()
        selected_cnt = sum(1 for r in self._resolved_items if r["selected"])
        aud_label = "Made for Kids" if cfg.audience == "made_for_kids" else "Not Made for Kids"
        pl_label = cfg.playlist_name or "None"
        vis_label = (
            "Scheduled (Premiere)"
            if cfg.visibility == "scheduled" and cfg.set_as_premiere
            else cfg.visibility.capitalize()
        )
        dmode_label = {
            "txt": "Individual TXT",
            "template": "Template",
            "approved": "Approved",
            "none": "None",
        }.get(cfg.description_mode, cfg.description_mode.upper())

        summary_txt = (
            f"{selected_cnt} video(s) · {cfg.channel_name or 'No channel'} · "
            f"{dmode_label} · Playlist: {pl_label} · {aud_label} · {vis_label}"
        )
        disp_summary = tr(summary_txt)
        self.review_summary_label.setText(disp_summary)
        self.review_summary_label.setToolTip(disp_summary)

        ok, blocking, warnings = validate_quick_batch(
            self._resolved_items, cfg, ch, self._schedule_preview
        )
        is_running = bool(self._active_batch_run_id)

        if blocking:
            self.review_validation_label.setStyleSheet("font-size: 11px; color: #F16D75;")
            preview = " · ".join(blocking[:2])
            if len(blocking) > 2:
                preview += f" (+{len(blocking) - 2} more)"
            self.review_validation_label.setText(tr(f"Blocked: {preview}"))
            self.review_validation_label.setToolTip("\n".join(blocking))
            if not is_running:
                self._readiness_badge.set_status("Incomplete", "incomplete")
        elif warnings:
            self.review_validation_label.setStyleSheet("font-size: 11px; color: #F0AD55;")
            self.review_validation_label.setText(tr(f"Ready with warnings: {' · '.join(warnings[:2])}"))
            self.review_validation_label.setToolTip("\n".join(warnings))
            if not is_running:
                self._readiness_badge.set_status("Ready · Warnings", "warning")
        else:
            self.review_validation_label.setStyleSheet("font-size: 11px; color: #38C998;")
            self.review_validation_label.setText(tr("All batch validations passed — ready to upload."))
            self.review_validation_label.setToolTip("")
            if not is_running:
                self._readiness_badge.set_status("Ready", "ready")

        self.send_to_queue_btn.setEnabled(ok and not self._submitting and not is_running)
        self.start_batch_btn.setEnabled(ok and not self._submitting and not is_running)
        self.stop_batch_btn.setEnabled(is_running)
        self.stop_batch_btn.setVisible(is_running)
        self.cancel_batch_btn.setEnabled(is_running)

    # --- Draft Persistence ---
    def _save_draft(self) -> None:
        cfg = self.current_config()
        default_name = f"Quick Batch — {Path(cfg.folder_path).name if cfg.folder_path else 'Draft'}"
        name, ok = QInputDialog.getText(
            self, "Save Quick Upload Draft", "Draft name:", text=default_name
        )
        if not ok:
            return

        config_json = {
            "folder_path": cfg.folder_path,
            "channel_id": cfg.channel_id,
            "description_mode": cfg.description_mode,
            "template_id": cfg.template_id,
            "playlist_name": cfg.playlist_name,
            "audience": cfg.audience,
            "tags": cfg.tags,
            "subtitle_enabled": cfg.subtitle_enabled,
            "subtitle_required": cfg.subtitle_required,
            "default_subtitle_language": cfg.default_subtitle_language,
            "visibility": cfg.visibility,
            "schedule_mode": cfg.schedule_mode,
            "start_date": cfg.start_date,
            "end_date": cfg.end_date,
            "specific_dates": cfg.specific_dates,
            "first_time": cfg.first_time,
            "interval_minutes": cfg.interval_minutes,
            "max_per_day": cfg.max_per_day,
            "window_start": cfg.window_start,
            "window_end": cfg.window_end,
            "timezone": cfg.timezone,
            "set_as_premiere": bool(cfg.set_as_premiere),
            "cooldown_min_sec": cfg.cooldown_min_sec,
            "cooldown_max_sec": cfg.cooldown_max_sec,
        }
        items_json = [
            {
                "item_key": it["item_key"],
                "video_path": it["video_path"],
                "selected": bool(it.get("selected", True)),
                "title": it.get("title"),
                "fixed_prefix": it.get("fixed_prefix", ""),
                "fixed_prefix_01": it.get("fixed_prefix_01", ""),
                "fixed_prefix_02": it.get("fixed_prefix_02", ""),
                "fixed_suffix": it.get("fixed_suffix", ""),
                "thumbnail_override": it.get("thumbnail_override"),
                "description_override": it.get("description_override"),
                "audience_override": it.get("audience_override"),
                "tags_override": it.get("tags_override"),
                "srt_override": it.get("srt_override"),
                "subtitle_enabled_override": it.get("subtitle_enabled_override"),
                "subtitle_language_override": it.get("subtitle_language_override"),
                "manual_date": it.get("manual_date"),
                "manual_time": it.get("manual_time"),
                "allow_reupload": bool(it.get("allow_reupload", False)),
            }
            for it in self._items
        ]
        try:
            rec = self._core.call(
                "SAVE_QUICK_UPLOAD_DRAFT",
                {
                    "id": self._active_draft_id,
                    "name": name.strip() or default_name,
                    "folder_path": cfg.folder_path,
                    "channel_id": cfg.channel_id or None,
                    "config_json": config_json,
                    "items_json": items_json,
                    "status": "draft",
                },
            )
            self._active_draft_id = str(rec["id"])
            self._reload_drafts_combo()
            idx = self._drafts_combo.findData(self._active_draft_id)
            if idx >= 0:
                self._drafts_combo.setCurrentIndex(idx)
            self._notify(f"Saved Quick Upload draft '{rec['name']}'.")
        except Exception as exc:
            self._notify(f"Failed saving draft: {exc}", True)

    def _load_selected_draft(self) -> None:
        draft_id = str(self._drafts_combo.currentData() or "")
        if not draft_id:
            return
        self.load_draft_by_id(draft_id)

    def load_draft_by_id(self, draft_id: str) -> None:
        try:
            rec = self._core.call("GET_QUICK_UPLOAD_DRAFT", {"id": draft_id})
        except Exception as exc:
            self._notify(f"Could not load draft: {exc}", True)
            return

        cfg_data = json.loads(str(rec.get("config_json") or "{}"))
        items_saved = json.loads(str(rec.get("items_json") or "[]"))
        self._active_draft_id = str(rec["id"])

        folder = str(cfg_data.get("folder_path") or rec.get("folder_path") or "")
        if folder and Path(folder).is_dir():
            self.folder_path_edit.setText(folder)
            self.scan_folder(folder)

        self._updating_ui = True
        try:
            cid = str(cfg_data.get("channel_id") or rec.get("channel_id") or "")
            if cid:
                idx = self.channel_combo.findData(cid)
                if idx >= 0:
                    self.channel_combo.setCurrentIndex(idx)
        finally:
            self._updating_ui = False

        if self.channel_combo.currentData():
            self._load_channel_context(str(self.channel_combo.currentData()), apply_defaults=False)

        self._updating_ui = True
        try:
            dmode = str(cfg_data.get("description_mode") or "txt")
            if dmode == "template":
                self.desc_mode_template.setChecked(True)
            elif dmode == "none":
                self.desc_mode_none.setChecked(True)
            else:
                self.desc_mode_txt.setChecked(True)
            self._txt_panel.setVisible(dmode not in ("template", "none"))
            self._tpl_panel.setVisible(dmode == "template")

            tpl_id = cfg_data.get("template_id")
            if tpl_id:
                idx = self.template_combo.findData(tpl_id)
                if idx >= 0:
                    self.template_combo.setCurrentIndex(idx)

            pl_name = str(cfg_data.get("playlist_name") or "")
            self._populate_playlists_combo(pl_name)
            self._playlist_preview_chip.setText(pl_name or tr("None"))

            aud = str(cfg_data.get("audience") or "not_made_for_kids")
            if aud == "made_for_kids":
                self.audience_made_kids.setChecked(True)
            else:
                self.audience_not_kids.setChecked(True)

            self._tags = [str(x) for x in (cfg_data.get("tags") or [])]
            self._rebuild_tag_chips()
            self.subtitles_enabled_cb.setChecked(bool(cfg_data.get("subtitle_enabled", False)))
            self._draft_subtitle_required = bool(cfg_data.get("subtitle_required", False))
            self._draft_default_subtitle_language = str(cfg_data.get("default_subtitle_language") or "")

            vis = str(cfg_data.get("visibility") or "private")
            if vis == "unlisted":
                self.vis_unlisted.setChecked(True)
            elif vis == "public":
                self.vis_public.setChecked(True)
            elif vis == "scheduled":
                self.vis_schedule.setChecked(True)
            else:
                self.vis_private.setChecked(True)
            is_sched = vis == "scheduled"
            self.schedule_card.setVisible(is_sched)
            self.schedule_preview_card.setVisible(is_sched)

            smode = str(cfg_data.get("schedule_mode") or "multi_day")
            if smode == "same_day":
                self.sched_mode_same_day.setChecked(True)
            elif smode == "specific_dates":
                self.sched_mode_specific.setChecked(True)
            else:
                self.sched_mode_multi_day.setChecked(True)

            today = QDate.currentDate()
            sd = QDate.fromString(str(cfg_data.get("start_date") or ""), "yyyy-MM-dd")
            if sd.isValid():
                if sd < today:
                    sd = today
                self.sched_start_date.setMinimumDate(today)
                self.sched_start_date.setDate(sd)
                self._user_edited_schedule_dates = True
            ed = QDate.fromString(str(cfg_data.get("end_date") or ""), "yyyy-MM-dd")
            if ed.isValid():
                floor_ed = self.sched_start_date.date() if self.sched_start_date.date().isValid() else today
                if ed < floor_ed:
                    ed = floor_ed
                self.sched_end_date.setMinimumDate(today)
                self.sched_end_date.setDate(ed)
            self._specific_dates = list(cfg_data.get("specific_dates") or [])
            self._rebuild_specific_dates_list()

            ft = QTime.fromString(str(cfg_data.get("first_time") or ""), "HH:mm")
            if ft.isValid():
                self.sched_first_time.setTime(ft)
            iv = int(cfg_data.get("interval_minutes") or 120)
            self.sched_interval_hours.setValue(iv // 60)
            self.sched_interval_mins.setValue(iv % 60)
            self.sched_max_per_day.setValue(max(1, int(cfg_data.get("max_per_day") or 4)))
            ws = QTime.fromString(str(cfg_data.get("window_start") or ""), "HH:mm")
            if ws.isValid():
                self.sched_window_start.setTime(ws)
            we = QTime.fromString(str(cfg_data.get("window_end") or ""), "HH:mm")
            if we.isValid():
                self.sched_window_end.setTime(we)
            tz = str(cfg_data.get("timezone") or "")
            if tz:
                self.sched_timezone_combo.set_timezone_value(tz)
            self.set_as_premiere_cb.setChecked(bool(cfg_data.get("set_as_premiere", False)))
            if "cooldown_min_sec" in cfg_data:
                self.cooldown_min_spin.setValue(max(0, int(cfg_data.get("cooldown_min_sec") or 0)))
            else:
                self.cooldown_min_spin.setValue(5)
            if "cooldown_max_sec" in cfg_data:
                self.cooldown_max_spin.setValue(max(0, int(cfg_data.get("cooldown_max_sec") or 0)))
            else:
                self.cooldown_max_spin.setValue(10)

            saved_by_key = {str(x.get("item_key")): x for x in items_saved}
            order_keys = [str(x.get("item_key")) for x in items_saved]
            self._items.sort(
                key=lambda it: order_keys.index(it["item_key"])
                if it["item_key"] in order_keys
                else 999999
            )
            for it in self._items:
                sv = saved_by_key.get(it["item_key"])
                if not sv:
                    continue
                for field in (
                    "selected",
                    "title",
                    "fixed_prefix",
                    "fixed_prefix_01",
                    "fixed_prefix_02",
                    "fixed_suffix",
                    "thumbnail_override",
                    "description_override",
                    "audience_override",
                    "tags_override",
                    "srt_override",
                    "subtitle_enabled_override",
                    "subtitle_language_override",
                    "manual_date",
                    "manual_time",
                    "allow_reupload",
                ):
                    if field in sv:
                        it[field] = sv[field]
        finally:
            self._updating_ui = False

        self._on_schedule_config_changed()
        self._update_txt_preview()
        self._update_template_preview()
        self._recompute_and_refresh_tables()
        self._notify(f"Restored draft '{rec['name']}'.")

    def _delete_selected_draft(self) -> None:
        draft_id = str(self._drafts_combo.currentData() or "")
        if not draft_id:
            return
        try:
            self._core.call("DELETE_QUICK_UPLOAD_DRAFT", {"id": draft_id})
            if self._active_draft_id == draft_id:
                self._active_draft_id = None
            self._reload_drafts_combo()
            self._notify("Deleted saved draft.")
        except Exception as exc:
            self._notify(f"Delete draft failed: {exc}", True)

    # --- Batch Submission & Live Worker Execution ---
    def _build_submit_batch_request(self) -> tuple[QuickBatchConfig, dict[str, Any]] | None:
        cfg = self.current_config()
        if cfg.visibility == "scheduled" and (
            not self._schedule_preview
            or self._schedule_preview.get("timezone") != cfg.timezone
        ):
            self._refresh_schedule_preview()
        ch = self._current_channel_record()
        ok, blocking, _ = validate_quick_batch(
            self._resolved_items, cfg, ch, self._schedule_preview
        )
        if not ok:
            self._notify(f"Cannot submit batch: {blocking[0]}", True)
            return None

        sched_by_key = {
            str(r["item_key"]): r
            for r in ((self._schedule_preview or {}).get("rows") or [])
        }
        submit_items: list[dict[str, Any]] = []
        for eff in self._resolved_items:
            if not eff["selected"]:
                continue
            srow = sched_by_key.get(eff["item_key"])
            submit_items.append(
                {
                    "item_key": eff["item_key"],
                    "video_path": eff["video_path"],
                    "title": eff["title"],
                    "description": eff["description"],
                    "description_source": eff["description_source"],
                    "template_id": eff["template_id"],
                    "description_version_id": eff["description_version_id"],
                    "thumbnail_path": eff["thumbnail_path"],
                    "audience_setting": eff["audience_setting"],
                    "tags": eff["tags"],
                    "playlist_name": cfg.playlist_name or None,
                    "subtitle_enabled": eff["subtitle_enabled"],
                    "subtitle_path": eff["subtitle_path"],
                    "subtitle_language": eff["subtitle_language"],
                    "visibility": cfg.visibility,
                    "scheduled_publish_utc": srow["utc_rfc3339"] if srow else None,
                    "scheduled_timezone": str(srow.get("timezone") or cfg.timezone) if srow else cfg.timezone,
                    "scheduled_local_datetime": srow["local_datetime"] if srow else None,
                    "set_as_premiere": bool(cfg.visibility == "scheduled" and cfg.set_as_premiere),
                    "is_simulated": False,
                    "allow_reupload": eff["allow_reupload"],
                }
            )

        batch_id = uuid.uuid4().hex
        self._active_batch_id = batch_id
        payload = {
            "quick_batch_id": batch_id,
            "channel_id": cfg.channel_id,
            "draft_id": self._active_draft_id,
            "items": submit_items,
        }
        return (cfg, payload)

    def _submit_batch_to_core(self) -> tuple[QuickBatchConfig, list[dict[str, Any]]] | None:
        built = self._build_submit_batch_request()
        if built is None:
            return None
        cfg, payload = built
        res = self._core.call("SUBMIT_QUICK_UPLOAD_BATCH", payload, timeout=300.0)
        tasks = list(res.get("tasks") or [])
        errs = list(res.get("errors") or [])
        if not tasks:
            msg = errs[0]["error"] if errs else "No upload tasks created."
            self._notify(f"Batch submission failed: {msg}", True)
            return None
        return (cfg, tasks)

    def _submit_batch_to_core_async(
        self,
        *,
        on_submitted,
        on_finished,
    ) -> None:
        """Submit batch to Rust Core off the Qt UI thread so large batches never trigger 'Not Responding'."""
        built = self._build_submit_batch_request()
        if built is None:
            on_finished()
            return
        cfg, payload = built
        item_cnt = len(payload.get("items") or [])
        self._batch_status_badge.set_status("Preparing…", "uploading")
        self.bottom_progress_container.setVisible(True)
        self.bottom_progress_bar.setRange(0, 0)
        self.bottom_progress_label.setText(tr(f"Preparing {item_cnt} video(s) for upload…"))

        def _on_ok(res: dict[str, Any]) -> None:
            try:
                _ = self.isVisible()
            except RuntimeError:
                return
            self.bottom_progress_bar.setRange(0, 100)
            tasks = list((res or {}).get("tasks") or [])
            errs = list((res or {}).get("errors") or [])
            if not tasks:
                msg = errs[0]["error"] if errs else "No upload tasks created."
                self._batch_status_badge.set_status("Error", "failed")
                self._notify(f"Batch submission failed: {msg}", True)
                on_finished()
                return
            try:
                on_submitted(cfg, tasks)
            finally:
                on_finished()

        def _on_err(exc: Exception) -> None:
            try:
                _ = self.isVisible()
            except RuntimeError:
                return
            self.bottom_progress_bar.setRange(0, 100)
            self._batch_status_badge.set_status("Error", "failed")
            self._notify(f"Batch submission error: {exc}", True)
            on_finished()

        self._core.call_async(
            "SUBMIT_QUICK_UPLOAD_BATCH",
            payload,
            timeout=300.0,
            on_success=_on_ok,
            on_error=_on_err,
        )

    def _send_to_upload_queue(self) -> None:
        if self._submitting:
            return
        self._submitting = True
        self.send_to_queue_btn.setEnabled(False)
        self.start_batch_btn.setEnabled(False)

        def _on_submitted(_cfg: QuickBatchConfig, tasks: list[dict[str, Any]]) -> None:
            self.bottom_progress_container.setVisible(False)
            self._batch_status_badge.set_status(f"Queued ({len(tasks)})", "queued")
            self._refresh_channel_duplicates_for_current_items(_cfg.channel_id)
            self._recompute_and_refresh_tables()
            self._notify(f"Sent {len(tasks)} video(s) to Upload Queue.")
            if self._open_page is not None:
                self._open_page("upload_queue")

        def _on_done() -> None:
            self._submitting = False
            self._update_sticky_review()

        self._submit_batch_to_core_async(on_submitted=_on_submitted, on_finished=_on_done)

    def _start_batch_upload(self) -> None:
        if self._submitting:
            return
        cfg = self.current_config()
        ch = self._current_channel_record()
        ok, blocking, _ = validate_quick_batch(
            self._resolved_items, cfg, ch, self._schedule_preview
        )
        if not ok:
            self._notify(f"Cannot start batch: {blocking[0]}", True)
            return

        selected_items = [r for r in self._resolved_items if r["selected"]]
        threshold_warnings, _ = analyze_batch_safety_warnings(
            selected_items, cfg, self._schedule_preview
        )
        if threshold_warnings:
            bullet_text = "\n".join(f"• {w}" for w in threshold_warnings)
            reply = QMessageBox.question(
                self,
                "Batch Upload Safety Recommendation",
                f"Account safety notice (recommended max {SAFE_BATCH_SOFT_LIMIT} videos per batch/day):\n\n"
                f"{bullet_text}\n\n"
                "Do you still want to proceed with starting this batch upload?",
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        bp = (self._channel_ctx or {}).get("browser_profile") or {}
        if not self._studio_url_override and str(bp.get("auth_status") or "") != "authenticated":
            reply = QMessageBox.question(
                self,
                "Channel Not Verified Yet",
                f"Channel '{cfg.channel_name}' has not been verified yet.\n"
                "Do you still want to launch and verify channel identity in YouTube Studio first?",
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        self._submitting = True
        self._batch_stopped_by_user = False
        self._active_batch_run_id = "submitting"
        self.send_to_queue_btn.setEnabled(False)
        self.start_batch_btn.setEnabled(False)

        def _on_submitted(sub_cfg: QuickBatchConfig, tasks: list[dict[str, Any]]) -> None:
            self._active_task_ids = [str(t["id"]) for t in tasks]
            self._task_rows = {str(t["id"]): t for t in tasks}
            self.progress_panel.setVisible(True)
            self.bottom_progress_container.setVisible(True)
            self._batch_status_badge.set_status(f"Uploading ({len(tasks)})", "uploading")
            self._readiness_badge.set_status("Uploading", "uploading")
            self._refresh_progress_panel()

            run_id = self._workers.run_quick_upload_batch_async(
                self._active_task_ids,
                studio_url=self._studio_url_override or "https://studio.youtube.com",
                headless=bool(self._headless_override) if self._headless_override is not None else False,
                min_delay_sec=float(sub_cfg.cooldown_min_sec),
                max_delay_sec=float(sub_cfg.cooldown_max_sec),
                on_task_progress=self._on_worker_batch_progress,
                on_success=self._on_worker_batch_finished,
                on_error=self._on_worker_batch_error,
            )
            self._active_batch_run_id = run_id
            self._batch_paused = False
            self.pause_batch_btn.setEnabled(True)
            self.pause_batch_btn.setText(tr("Pause"))
            self.stop_batch_btn.setVisible(True)
            self.stop_batch_btn.setEnabled(True)
            self.cancel_batch_btn.setEnabled(True)
            self._notify(f"Submitted {len(tasks)} video(s) to YouTube Studio batch runner.")

        def _on_done() -> None:
            if self._active_batch_run_id == "submitting":
                self._active_batch_run_id = None
            self._submitting = False
            self._update_sticky_review()

        self._submit_batch_to_core_async(on_submitted=_on_submitted, on_finished=_on_done)

    def _on_worker_batch_progress(self, ev: dict[str, Any]) -> None:
        try:
            _ = self.isVisible()
        except RuntimeError:
            return
        tid = str(ev.get("task_id") or "")
        if tid in self._task_rows:
            row = self._task_rows[tid]
            row["upload_stage"] = ev.get("stage", row.get("upload_stage"))
            if ev.get("progress_percent") is not None:
                row["progress_percent"] = ev["progress_percent"]
            if ev.get("youtube_video_id"):
                row["youtube_video_id"] = ev["youtube_video_id"]
            if ev.get("youtube_video_url"):
                row["youtube_video_url"] = ev["youtube_video_url"]
            row["error_message"] = ev.get("message") if ev.get("stage") in ("failed", "requires_attention") else None
            row["_live_msg"] = ev.get("message") or ""
            if ev.get("completed_item"):
                self._sync_single_task_from_core(tid)
            self._refresh_progress_panel()

    def _on_worker_batch_finished(self, summary: dict[str, Any]) -> None:
        try:
            _ = self.isVisible()
        except RuntimeError:
            return
        self._active_batch_run_id = None
        self._batch_paused = False
        self.pause_batch_btn.setText(tr("Pause"))
        self.pause_batch_btn.setEnabled(False)
        self._update_sticky_review()
        cancelled = bool(summary.get("cancelled"))
        self._batch_stopped_by_user = cancelled
        for tid in self._active_task_ids:
            self._sync_single_task_from_core(tid)
        self._refresh_progress_panel()
        if cancelled:
            self.bottom_progress_label.setText(tr("Batch Upload Stopped by User"))
        self._batch_status_badge.set_status(
            "Stopped" if cancelled else "Batch Complete",
            "stopped" if cancelled else "completed",
        )
        self._readiness_badge.set_status(
            "Stopped" if cancelled else "Completed",
            "stopped" if cancelled else "completed",
        )
        self._notify("Quick Upload batch finished." if not cancelled else "Quick Upload batch stopped.")

    def _on_worker_batch_error(self, exc: Exception) -> None:
        try:
            _ = self.isVisible()
        except RuntimeError:
            return
        self._active_batch_run_id = None
        self._update_sticky_review()
        self._batch_status_badge.set_status("Error", "failed")
        self._readiness_badge.set_status("Failed", "failed")
        self._notify(f"Quick Upload batch runner error: {exc}", True)

    def _sync_single_task_from_core(self, task_id: str) -> None:
        if task_id in self._inflight_status_syncs:
            return
        self._inflight_status_syncs.add(task_id)

        def _on_ok(st: dict[str, Any]) -> None:
            self._inflight_status_syncs.discard(task_id)
            try:
                _ = self.isVisible()
            except RuntimeError:
                return
            if st and st.get("task"):
                self._task_rows[task_id] = st["task"]
                self._refresh_progress_panel()
                if self._batch_stopped_by_user and self._active_batch_run_id is None:
                    self.bottom_progress_label.setText("Batch Upload Stopped by User")

        def _on_err(_exc: Exception) -> None:
            self._inflight_status_syncs.discard(task_id)

        self._core.call_async(
            "GET_UPLOAD_STATUS",
            {"task_id": task_id},
            on_success=_on_ok,
            on_error=_on_err,
        )

    def on_upload_event(self, _name: str, payload: dict[str, Any]) -> None:
        """Called non-destructively from MainWindow EventListener when upload telemetry arrives."""
        tid = str(payload.get("task_id") or "")
        if tid and tid in self._task_rows:
            self._sync_single_task_from_core(tid)
            self._refresh_progress_panel()

    @staticmethod
    def _compute_task_progress_weight(stage: str, raw_pct: int) -> float:
        st = stage.lower()
        if st in ("completed", "scheduled", "verified", "failed", "cancelled", "requires_attention"):
            return 100.0
        if st in ("awaiting_confirmation", "verifying"):
            return 95.0
        if st == "visibility_configuring":
            return 90.0
        if st == "thumbnail_saving":
            return 84.0
        if st in ("processing", "details_saving"):
            return 78.0
        if st == "uploading":
            clamped = max(0, min(100, int(raw_pct or 0)))
            return 10.0 + 0.65 * clamped
        if st == "authenticating":
            return 6.0
        if st in ("preparing", "browser_starting"):
            return 3.0
        return 0.0

    def _refresh_progress_panel(self) -> None:
        tasks = [self._task_rows[tid] for tid in self._active_task_ids if tid in self._task_rows]
        counts = {
            "total": len(tasks),
            "waiting": 0,
            "uploading": 0,
            "processing": 0,
            "scheduled": 0,
            "published": 0,
            "failed": 0,
            "attention": 0,
        }
        awaiting_ids: list[str] = []
        weights: list[float] = []
        active_idx: int | None = None
        active_task: dict[str, Any] | None = None

        self.progress_table.setRowCount(0)
        self.progress_table.setRowCount(len(tasks))
        for i, t in enumerate(tasks):
            stage = str(t.get("upload_stage") or "queued").lower()
            vis = str(t.get("visibility") or "").lower()
            pct = int(t.get("progress_percent") or 0)
            weights.append(self._compute_task_progress_weight(stage, pct))

            if active_task is None and stage not in (
                "queued",
                "completed",
                "scheduled",
                "verified",
                "failed",
                "cancelled",
                "requires_attention",
            ):
                active_idx = i + 1
                active_task = t

            if stage in ("queued", "preparing", "browser_starting", "authenticating", "cooldown"):
                counts["waiting"] += 1
            elif stage == "uploading":
                counts["uploading"] += 1
            elif stage in ("processing", "details_saving", "thumbnail_saving", "visibility_configuring", "verifying"):
                counts["processing"] += 1
            elif stage == "scheduled" or (stage == "completed" and vis == "scheduled"):
                counts["scheduled"] += 1
            elif stage == "completed":
                counts["published"] += 1
            elif stage in ("failed", "cancelled"):
                counts["failed"] += 1
            elif stage in ("requires_attention", "awaiting_confirmation"):
                counts["attention"] += 1
                if stage == "awaiting_confirmation":
                    awaiting_ids.append(str(t["id"]))

            self.progress_table.setItem(i, 0, QTableWidgetItem(str(t.get("title") or t.get("video_filename") or "")))
            self.progress_table.setCellWidget(
                i, 1, self._make_cell_badge(stage.replace("_", " ").title(), stage)
            )
            self.progress_table.setItem(i, 2, QTableWidgetItem(f"{pct}%"))
            vid_str = str(t.get("youtube_video_url") or t.get("youtube_video_id") or "-")
            self.progress_table.setItem(i, 3, QTableWidgetItem(vid_str))
            msg = str(t.get("error_message") or t.get("_live_msg") or "")
            self.progress_table.setItem(i, 4, QTableWidgetItem(msg))

        self._progress_counters_label.setText(
            tr(
                f"Total: {counts['total']} · Waiting: {counts['waiting']} · Uploading: {counts['uploading']} · "
                f"Processing: {counts['processing']} · Scheduled: {counts['scheduled']} · "
                f"Published: {counts['published']} · Failed: {counts['failed']} · Attention: {counts['attention']}"
            )
        )

        total = counts["total"]
        succeeded = counts["scheduled"] + counts["published"]
        finished = succeeded + counts["failed"] + counts["attention"]
        batch_pct = int(round(sum(weights) / total)) if total > 0 else 0
        batch_pct = max(0, min(100, batch_pct))

        self.live_progress_bar.setValue(batch_pct)
        self.bottom_progress_bar.setValue(batch_pct)
        self.bottom_progress_stats_label.setText(
            tr(f"Succeeded: {succeeded}/{total} · Failed: {counts['failed']} · Attention: {counts['attention']} · {batch_pct}%")
        )

        if total == 0:
            self.bottom_progress_label.setText(tr("Idle"))
        elif active_task is not None and active_idx is not None:
            cur_title = str(active_task.get("title") or active_task.get("video_filename") or f"Video {active_idx}")
            cur_stage = str(active_task.get("upload_stage") or "").replace("_", " ").title()
            live_msg = str(active_task.get("_live_msg") or "").strip()
            detail = live_msg if live_msg else cur_stage
            self.bottom_progress_label.setText(
                tr(f"Batch Uploading [{active_idx}/{total}] · {cur_title} — {detail}")
            )
        elif finished >= total and not self._active_batch_run_id:
            self.bottom_progress_label.setText(
                tr(
                    f"Batch Finished · {succeeded}/{total} succeeded"
                    + (f" · {counts['failed']} failed" if counts["failed"] else "")
                    + (f" · {counts['attention']} need attention" if counts["attention"] else "")
                )
            )
        else:
            next_num = min(total, finished + 1)
            self.bottom_progress_label.setText(
                tr(f"Batch Uploading [{next_num}/{total}] · Preparing next video…")
            )

    def _toggle_pause_batch(self) -> None:
        if not self._active_batch_run_id:
            return
        if not getattr(self, "_batch_paused", False):
            if self._workers.pause_quick_batch(self._active_batch_run_id):
                self._batch_paused = True
                self.pause_batch_btn.setText(tr("Resume"))
                self._batch_status_badge.set_status("Paused", "paused")
        else:
            if self._workers.resume_quick_batch(self._active_batch_run_id):
                self._batch_paused = False
                self.pause_batch_btn.setText(tr("Pause"))
                self._batch_status_badge.set_status("Uploading", "uploading")

    def refresh_language(self) -> None:
        """Refresh localized dynamic banners, chips, and badges on Quick Upload page."""
        try:
            if self.desc_mode_template.isChecked():
                self._desc_status_chip.setText(tr("Template"))
            elif self.desc_mode_none.isChecked():
                self._desc_status_chip.setText(tr("None"))
            else:
                self._desc_status_chip.setText(tr("Individual TXT"))

            self._audience_badge.setText(
                tr("Made for Kids" if self.audience_made_kids.isChecked() else "Not Made for Kids")
            )
            pl_name = str(self.playlist_combo.currentData() or "").strip()
            self._playlist_preview_chip.setText(pl_name if pl_name else tr("None"))

            if not self._items:
                self._scan_summary_badge.setText(tr("No folder"))
                self._scan_chips_label.setText(
                    tr("Videos: 0 · Thumbnails: 0 · TXT: 0 · SRT: 0 · Duplicates: 0 · Warnings: 0")
                )
            else:
                self._scan_summary_badge.setText(tr(f"{len(self._items)} video(s)"))

            if self.sched_mode_same_day.isChecked():
                self._sched_summary_chip.setText(tr("Same Day"))
            elif self.sched_mode_specific.isChecked():
                self._sched_summary_chip.setText(tr(f"{len(self._specific_dates)} Specific Date(s)"))
            else:
                self._sched_summary_chip.setText(tr("Multi-Day Range"))

            self._update_timezone_notice()
            self._update_adv_summary_chip()
            self._rebuild_tag_chips()
            self._recompute_and_refresh_tables()
            self._refresh_progress_panel()
        except Exception:
            pass

    def _cancel_active_batch(self) -> None:
        if self._active_batch_run_id:
            if self._workers.cancel_quick_batch(self._active_batch_run_id):
                self.pause_batch_btn.setEnabled(False)
                self.stop_batch_btn.setEnabled(False)
                self.cancel_batch_btn.setEnabled(False)
                self.bottom_progress_label.setText(tr("Stopping batch upload…"))
                self._batch_status_badge.set_status("Stopping…", "stopped")
                self._notify("Stopping batch upload…")
