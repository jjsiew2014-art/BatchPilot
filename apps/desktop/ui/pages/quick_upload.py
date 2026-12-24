"""Quick Upload V3 Workstation — Modern Desktop Media Batch Upload Experience."""

from __future__ import annotations

import json
import math
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from PySide6.QtCore import (
    QDate,
    QEvent,
    QItemSelectionModel,
    QObject,
    QPoint,
    QRect,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    QTime,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QDesktopServices,
    QIcon,
    QImage,
    QImageReader,
    QPainter,
    QPalette,
    QPen,
    QPixmap,
    QTextCharFormat,
)
from PySide6.QtWidgets import (
    QApplication,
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
    QMenu,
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
    MediaGridCard,
    OverrideBadge,
    PublishProgressPillBar,
    PublishStatusBadge,
    StatPill,
    StatusBadge,
    StepperBar,
    TutorialOverlay,
    _CalendarPopupCommitFilter,
    _IgnoreUnfocusedWheelFilter,
    _ScheduleDateEdit,
    _ScheduleThumbBatchRunnable,
    _ThumbBatchDecodeRunnable,
    _ThumbBatchDecodeSignals,
    _TimezoneComboBox,
    compute_video_frame_cache_key,
    format_duration,
    format_file_size,
    make_divider,
    make_field_group,
    make_icon,
    make_page_title_icon,
    make_rounded_pixmap,
    make_vdivider,
    make_video_thumb_placeholder_pixmap,
)
from ui.components.channel_widgets import (
    make_channel_avatar_icon,
    render_channel_avatar_pixmap,
)
from ui.pages.quick_upload_views import (
    build_prepare_step,
    build_publish_step,
    build_quick_upload_tutorial_steps,
    build_schedule_step,
)
from ui.dialogs import BatchRenameDialog, ReuseDetailsDialog, SavePresetDialog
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
    MAX_YOUTUBE_TITLE_CHARS,
    SAFE_BATCH_SOFT_LIMIT,
    QuickBatchConfig,
    analyze_batch_safety_warnings,
    apply_batch_rename_rule,
    compute_selected_duplicate_keys,
    compute_tags_char_count,
    convert_chinese_script,
    has_meaningful_rename_rule,
    parse_json_list_field,
    parse_tags_text,
    render_quick_template,
    resolve_item_effective,
    resolve_preset_auto_upload_local,
    resolve_relative_schedule_dates,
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


class _ElidedLabel(QLabel):
    """Single-line label that cleanly elides overflowing text with an ellipsis."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._full_text = text
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)

    def fullText(self) -> str:  # noqa: N802
        return self._full_text

    def setText(self, text: str) -> None:  # noqa: N802
        self._full_text = text
        self._update_elided()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._update_elided()

    def _update_elided(self) -> None:
        avail = max(8, self.contentsRect().width())
        elided = self.fontMetrics().elidedText(
            self._full_text,
            Qt.TextElideMode.ElideRight,
            avail,
        )
        super().setText(elided)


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
        self._selected_playlists: list[str] = []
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
        self._active_preset_id: str | None = None
        self._active_preset_name: str = ""
        self._active_draft_name: str = ""
        self._last_batch_rename_rule: dict[str, Any] | None = None
        self._active_batch_id: str | None = None
        self._active_batch_run_id: str | None = None
        self._active_task_ids: list[str] = []
        self._task_rows: dict[str, dict[str, Any]] = {}
        self._inspector_collapsed = False
        self._batch_settings_collapsed = False
        self._suppress_insp_autoplay_once = False
        self._loaded_inspector_video_key = ""
        self._current_step = 0
        self._queue_view_mode = "list"
        self._active_insp_tab = 0
        self._grid_cards: dict[str, MediaGridCard] = {}
        self._first_blocking_target: tuple[str | None, int] | None = None
        self._tutorial_overlay: TutorialOverlay | None = None
        self._batch_started_at: float | None = None
        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(1000)
        self._elapsed_timer.timeout.connect(self._update_elapsed_timer_label)

        self._draft_subtitle_required = False
        self._draft_default_subtitle_language = ""
        self._zh_conv_mode = "original"  # "original" | "traditional" | "simplified"
        self._thumb_decode_gen = 0
        self._active_thumb_runnables: set[_ThumbBatchDecodeRunnable] = set()
        self._thumb_labels_by_path: dict[str, list[QLabel]] = {}
        self._sched_thumb_gen = 0
        self._active_sched_thumb_runnables: set[_ScheduleThumbBatchRunnable] = set()
        self._sched_thumb_labels_by_key: dict[tuple[str, str], list[QLabel]] = {}
        self._imm_thumb_gen = 0
        self._imm_thumb_labels_by_key: dict[tuple[str, str], list[QLabel]] = {}
        self._queue_thumb_gen = 0
        self._queue_thumb_labels_by_key: dict[tuple[str, str], list[QLabel]] = {}
        self._grid_thumb_gen = 0
        self._grid_thumb_labels_by_key: dict[tuple[str, str], list[QLabel]] = {}
        self._pub_thumb_gen = 0
        self._pub_thumb_labels_by_key: dict[tuple[str, str], list[QLabel]] = {}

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
        hb_lay.setContentsMargins(20, 10, 20, 10)
        hb_lay.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(10)
        title = QLabel("Batch Upload")
        title.setObjectName("PageTitle")
        self._batch_status_badge = StatusBadge("Idle", "idle")
        self._batch_status_badge.setToolTip("Current Batch Upload session state.")
        title_row.addWidget(make_page_title_icon("nav_upload"), 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addWidget(title)
        title_row.addWidget(self._batch_status_badge)
        title_row.addStretch(1)
        self._header_sub = QLabel("Prepare your videos and configure publishing settings")
        self._header_sub.setObjectName("PageSubtitle")
        title_col.addLayout(title_row)
        title_col.addWidget(self._header_sub)
        hb_lay.addLayout(title_col, 1)

        self._active_preset_badge = QLabel("")
        self._active_preset_badge.setObjectName("ActivePresetBadge")
        self._active_preset_badge.setVisible(False)
        self._style_active_preset_badge()

        self.reuse_details_btn = QPushButton("Batch Presets")
        self.reuse_details_btn.setObjectName("SecondaryButton")
        self.reuse_details_btn.setIcon(make_icon("copy", "#CBD5E1", 13))
        self.reuse_details_btn.setToolTip(
            "Apply a saved category preset, workspace draft, or recent upload's details to this batch."
        )
        self.reuse_details_btn.clicked.connect(self._open_reuse_details_dialog)

        self.header_save_draft_btn = QPushButton("Save Preset")
        self.header_save_draft_btn.setObjectName("SecondaryButton")
        self.header_save_draft_btn.setIcon(make_icon("save", "#CBD5E1", 13))
        self.header_save_draft_btn.setToolTip(
            "Save current settings as a reusable category preset or snapshot this workspace as a draft."
        )
        self.header_save_draft_btn.clicked.connect(self._open_save_preset_dialog)

        self.tutorial_btn = QPushButton("Tutorial")
        self.tutorial_btn.setObjectName("TutorialBtn")
        self.tutorial_btn.setIcon(make_icon("help", "#C7D2FE", 14))
        self.tutorial_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tutorial_btn.setToolTip("Replay the interactive Batch Upload walkthrough tutorial.")
        self.tutorial_btn.clicked.connect(lambda: self.start_tutorial(manual=True))

        hb_lay.addWidget(self._active_preset_badge)
        hb_lay.addWidget(self.reuse_details_btn)
        hb_lay.addWidget(self.header_save_draft_btn)
        hb_lay.addWidget(make_vdivider())
        hb_lay.addWidget(self.tutorial_btn)
        root.addWidget(header_bar)

        # B. 3-Step Horizontal Stepper Bar (Prepare -> Schedule -> Publish)
        self.stepper_bar = StepperBar()
        self.stepper_bar.step_clicked.connect(self.set_step)
        root.addWidget(self.stepper_bar)

        # C. 3-Step Stacked Workspace
        self._step_stack = QStackedWidget()
        self._prepare_step = build_prepare_step(self, _SUBTITLE_LANGUAGES)
        self._schedule_step = build_schedule_step(self)
        self._publish_step = build_publish_step(self)
        self._step_stack.addWidget(self._prepare_step)
        self._step_stack.addWidget(self._schedule_step)
        self._step_stack.addWidget(self._publish_step)
        root.addWidget(self._step_stack, 1)

        # D. Fixed Bottom Control Bar
        self._build_sticky_footer_bar(root)
        self._update_draft_buttons_state()
        self.set_step(0)
        QTimer.singleShot(0, self._apply_initial_splitter_sizes)

    def _apply_initial_splitter_sizes(self) -> None:
        if self._initial_split_applied:
            return
        self._initial_split_applied = True
        if self._splitter.orientation() == Qt.Orientation.Horizontal:
            total = max(860, self._splitter.width())
            right_w = max(355, int(total * 0.32))
            left_w = max(520, total - right_w)
            self._splitter.setSizes([left_w, right_w])

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        target_orient = (
            Qt.Orientation.Vertical if self.width() < 960 else Qt.Orientation.Horizontal
        )
        if self._splitter.orientation() != target_orient:
            if target_orient == Qt.Orientation.Vertical:
                self._left_scroll.setMinimumWidth(0)
                self._right_scroll.setMinimumWidth(0)
                self._left_scroll.setMinimumHeight(240)
                self._right_scroll.setMinimumHeight(240)
            else:
                self._left_scroll.setMinimumHeight(0)
                self._right_scroll.setMinimumHeight(0)
                self._left_scroll.setMinimumWidth(500)
                self._right_scroll.setMinimumWidth(330)
            self._splitter.setOrientation(target_orient)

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

    def _channel_avatar_path(self, channel_id: str) -> str | None:
        cid = str(channel_id or "")
        prof = getattr(self, "_channel_profiles_by_id", {}).get(cid) or {}
        path = str(prof.get("avatar_cache_path") or "").strip()
        return path or None

    def _apply_channel_avatar_to_label(self, name: str, channel_id: str, avatar_path: str | None = None) -> None:
        if not hasattr(self, "_channel_avatar_lbl"):
            return
        pm = render_channel_avatar_pixmap(
            name,
            seed=channel_id,
            size=34,
            avatar_path=avatar_path or self._channel_avatar_path(channel_id),
        )
        self._channel_avatar_lbl.setText("")
        self._channel_avatar_lbl.setStyleSheet("background: transparent; border: none;")
        self._channel_avatar_lbl.setPixmap(pm)

    def _filter_channels_combo(self, query: str) -> None:
        if self._updating_ui:
            return
        q = query.strip().lower()
        cur_cid = self.channel_combo.currentData()
        self._updating_ui = True
        try:
            self.channel_combo.clear()
            self.channel_combo.setIconSize(QSize(0, 0))
            self.channel_combo.view().setIconSize(QSize(20, 20))
            for ch in self._channels:
                name = str(ch.get("name") or "")
                if q and q not in name.lower():
                    continue
                cid = str(ch.get("id") or "")
                enabled = bool(ch.get("is_enabled", True))
                label = name if enabled else f"{name} (Disabled)"
                ic = make_channel_avatar_icon(name, seed=cid, size=20, avatar_path=self._channel_avatar_path(cid))
                self.channel_combo.addItem(ic, label, ch["id"])
            if cur_cid:
                idx = self.channel_combo.findData(cur_cid)
                if idx >= 0:
                    self.channel_combo.setCurrentIndex(idx)
        finally:
            self._updating_ui = False

    # --- 3-Step Navigation & Batch Drawer / Inspector Tab Helpers ---
    def set_step(self, index: int) -> None:
        """Switch between Prepare (0), Schedule (1), and Publish (2)."""
        idx = max(0, min(2, int(index)))
        self._current_step = idx
        self._step_stack.setCurrentIndex(idx)
        self.stepper_bar.set_current_step(idx)

        subtitles = [
            "Prepare your videos and configure publishing settings",
            "Choose visibility and schedule your videos",
            "Monitor your batch upload progress and results",
        ]
        self._header_sub.setText(tr(subtitles[idx]))

        is_running = bool(self._active_batch_run_id)
        is_finished = not is_running and bool(self._active_task_ids)
        self.continue_schedule_btn.setVisible(idx == 0)
        self.back_prepare_btn.setVisible(idx == 1)
        self.send_to_queue_btn.setVisible(idx == 1)
        self.start_batch_btn.setVisible(idx == 1)
        self.back_schedule_btn.setVisible(idx == 2 and not is_running)
        self.new_batch_btn.setVisible(idx == 2 and is_finished)
        self.stop_batch_btn.setVisible(is_running)

        if idx != 0 and hasattr(self, "insp_video_player"):
            self.insp_video_player.stop_playback()
        if idx == 1:
            self._refresh_immediate_summary_table()
            self._refresh_schedule_preview()
            self._refresh_auto_upload_status()
            if self.vis_schedule.isChecked():
                self._refresh_schedule_monthly_calendar()
        elif idx == 2:
            self._refresh_progress_panel()
        self._update_sticky_review()

    def hideEvent(self, event) -> None:  # noqa: N802
        if hasattr(self, "insp_video_player"):
            self.insp_video_player.stop_playback()
        super().hideEvent(event)

    def open_batch_setting(self, key: str | None) -> None:
        """Toggle or open a specific Batch Settings tile drawer (None collapses)."""
        if key is None or key == self._active_batch_setting_key:
            self._active_batch_setting_key = None
            self._batch_settings_drawer.setVisible(False)
            for tile in self._setting_tiles.values():
                tile.set_active(False)
            return

        if key not in self._batch_drawer_order:
            return
        idx = self._batch_drawer_order.index(key)
        titles = {
            "description": "Description Settings",
            "playlist": "Playlist Settings",
            "tags": "Tags & Tag Templates",
            "audience": "Audience (COPPA)",
            "subtitles": "Subtitles (SRT)",
            "more": "More Batch Settings",
        }
        self._active_batch_setting_key = key
        self._batch_drawer_title.setText(tr(titles.get(key, "Batch Settings")))
        self._batch_settings_stack.setCurrentIndex(idx)
        self._batch_settings_drawer.setVisible(True)
        for k, tile in self._setting_tiles.items():
            tile.set_active(k == key)
        if hasattr(self, "_batch_settings_stack"):
            self._batch_settings_stack.updateGeometry()
            if self._batch_settings_drawer.layout() is not None:
                self._batch_settings_drawer.layout().activate()
            self._batch_settings_drawer.updateGeometry()

    def _toggle_batch_settings_collapse(self) -> None:
        self._batch_settings_collapsed = not self._batch_settings_collapsed
        if self._batch_settings_collapsed:
            self._batch_settings_drawer.setVisible(False)
            for tile in self._setting_tiles.values():
                tile.setVisible(False)
            self._batch_settings_collapse_btn.setIcon(make_icon("chevron_right", "#A3B0C2", 14))
        else:
            for tile in self._setting_tiles.values():
                tile.setVisible(True)
            if self._active_batch_setting_key:
                self._batch_settings_drawer.setVisible(True)
            self._batch_settings_collapse_btn.setIcon(make_icon("chevron_down", "#A3B0C2", 14))

    def _set_inspector_tab(self, index: int) -> None:
        idx = max(0, min(len(self._insp_tab_btns) - 1, int(index)))
        self._active_insp_tab = idx
        self._insp_tabs_stack.setCurrentIndex(idx)
        icon_names = ["nav_template", "image", "subtitles", "sliders"]
        light = is_light_theme()
        for i, btn in enumerate(self._insp_tab_btns):
            active = i == idx
            btn.setProperty("active", active)
            col = "#FFFFFF" if active else ("#475569" if light else "#94A0B8")
            btn.setIcon(make_icon(icon_names[i], col, 12))
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _set_queue_view_mode(self, mode: str) -> None:
        self._queue_view_mode = "grid" if mode == "grid" else "list"
        self.queue_list_view_btn.setProperty("active", self._queue_view_mode == "list")
        self.queue_grid_view_btn.setProperty("active", self._queue_view_mode == "grid")
        for btn in (self.queue_list_view_btn, self.queue_grid_view_btn):
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._refresh_batch_table()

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

    def _reset_focused_all_overrides(self) -> None:
        if not self._focused_item_key:
            return
        item = next((i for i in self._items if i["item_key"] == self._focused_item_key), None)
        if item is None:
            return
        item["thumbnail_override"] = None
        item["description_override"] = None
        item["audience_override"] = None
        item["tags_override"] = None
        item["srt_override"] = None
        item["subtitle_enabled_override"] = None
        item["subtitle_language_override"] = None
        item["allow_reupload"] = False
        item.pop("_filled_tpl_id", None)
        self._recompute_and_refresh_tables()
        self._notify(f"Reset '{item['filename']}' back to Batch Settings defaults.")

    def _on_queue_sort_changed(self) -> None:
        mode = str(self.queue_sort_combo.currentData() or "default")
        if not self._items or mode == "default":
            self._recompute_and_refresh_tables()
            return
        status_map = {r["item_key"]: r["computed_status"] for r in self._resolved_items}
        if mode == "filename":
            self._items.sort(key=lambda it: str(it.get("filename") or "").lower())
        elif mode == "title":
            self._items.sort(key=lambda it: str(it.get("title") or "").lower())
        elif mode == "size_desc":
            self._items.sort(key=lambda it: -int(it.get("file_size") or 0))
        elif mode == "status":
            rank = {"INVALID": 0, "DUPLICATE": 1, "WARNING": 2, "READY": 3, "EXCLUDED": 4}
            self._items.sort(
                key=lambda it: rank.get(status_map.get(it["item_key"], "READY"), 9)
            )
        self._recompute_and_refresh_tables()

    def _get_visible_queue_indices(self) -> list[int]:
        q = self.queue_search_edit.text().strip().lower() if hasattr(self, "queue_search_edit") else ""
        flt = str(self.queue_filter_combo.currentData() or "all") if hasattr(self, "queue_filter_combo") else "all"
        out: list[int] = []
        for idx, (raw, eff) in enumerate(zip(self._items, self._resolved_items)):
            if q:
                hay = f"{raw.get('filename', '')} {eff.get('title', '')}".lower()
                if q not in hay:
                    continue
            st = eff.get("computed_status", "READY")
            if flt == "ready" and st != "READY":
                continue
            elif flt == "attention" and st not in ("INVALID", "WARNING", "DUPLICATE"):
                continue
            elif flt == "duplicate" and st != "DUPLICATE":
                continue
            elif flt == "selected" and not eff.get("selected", True):
                continue
            elif flt == "excluded" and eff.get("selected", True):
                continue
            out.append(idx)
        return out

    def _open_row_context_menu(self, item_key: str, global_pos) -> None:
        item = next((i for i in self._items if i["item_key"] == item_key), None)
        eff = next((r for r in self._resolved_items if r["item_key"] == item_key), None)
        if item is None:
            return
        self._focused_item_key = item_key
        self._populate_inspector(item)
        self._update_queue_toolbar_state()

        menu = QMenu(self)
        act_inspect = menu.addAction(tr("Inspect in Right Panel"))
        act_up = menu.addAction(tr("Move Up"))
        act_down = menu.addAction(tr("Move Down"))
        idx = self._items.index(item)
        act_up.setEnabled(idx > 0)
        act_down.setEnabled(idx < len(self._items) - 1)
        act_reup: QAction | None = None
        if eff and eff.get("is_duplicate"):
            act_reup = menu.addAction(tr("Allow Re-upload"))
            act_reup.setCheckable(True)
            act_reup.setChecked(bool(item.get("allow_reupload", False)))
        act_reset = menu.addAction(tr("Reset to Batch"))
        menu.addSeparator()
        act_remove = menu.addAction(tr("Remove from Batch"))

        chosen = menu.exec(global_pos)
        if chosen is None:
            return
        if chosen == act_inspect:
            self._set_inspector_tab(0)
        elif chosen == act_up:
            self._move_focused_item(-1)
        elif chosen == act_down:
            self._move_focused_item(1)
        elif act_reup is not None and chosen == act_reup:
            item["allow_reupload"] = not bool(item.get("allow_reupload", False))
            self._recompute_and_refresh_tables()
        elif chosen == act_reset:
            self._reset_focused_all_overrides()
        elif chosen == act_remove:
            self._remove_focused_item()

    def _update_batch_setting_tile_summaries(self) -> None:
        if not hasattr(self, "_setting_tiles"):
            return
        cfg = self.current_config()

        # 1. Description
        if cfg.description_mode == "template":
            d_sum = f"Template: {cfg.template_name or 'Selected'}"
        elif cfg.description_mode == "txt":
            d_sum = "Individual .txt"
        else:
            d_sum = "None"
        d_ovr = sum(1 for it in self._items if it.get("description_override") is not None)
        self._setting_tiles["description"].set_summary(d_sum, d_ovr)

        # 2. Playlist
        if not cfg.playlist_names:
            p_sum = "None"
        elif len(cfg.playlist_names) == 1:
            p_sum = cfg.playlist_names[0]
        else:
            p_sum = f"{len(cfg.playlist_names)} playlists"
        self._setting_tiles["playlist"].set_summary(p_sum, 0)

        # 3. Tags
        t_cnt = len(cfg.tags)
        t_sum = f"{t_cnt} Tag(s)" if t_cnt else "0 Tags"
        t_ovr = sum(1 for it in self._items if it.get("tags_override") is not None)
        self._setting_tiles["tags"].set_summary(t_sum, t_ovr)

        # 4. Audience
        a_sum = "Made for Kids" if cfg.audience == "made_for_kids" else "Not for Kids"
        a_ovr = sum(1 for it in self._items if bool(it.get("audience_override")))
        self._setting_tiles["audience"].set_summary(a_sum, a_ovr)

        # 5. Subtitles
        s_sum = "Auto-match .srt" if cfg.subtitle_enabled else "Off"
        s_ovr = sum(
            1
            for it in self._items
            if it.get("srt_override")
            or it.get("subtitle_enabled_override") is not None
            or it.get("subtitle_language_override")
        )
        self._setting_tiles["subtitles"].set_summary(s_sum, s_ovr)

        # 6. More Settings
        cmin = self.cooldown_min_spin.value() if hasattr(self, "cooldown_min_spin") else 5
        cmax = max(cmin, self.cooldown_max_spin.value()) if hasattr(self, "cooldown_max_spin") else 10
        cd_tag = f"{cmin}–{cmax}s" if cmax > 0 else "0s"
        script_tag = (
            "Traditional (繁)"
            if self._zh_conv_mode == "traditional"
            else ("Simplified (简)" if self._zh_conv_mode == "simplified" else "Script")
        )
        m_sum = f"{script_tag} · {cd_tag}"
        ac_mode = (
            str(self.altered_content_combo.currentData() or "unset")
            if hasattr(self, "altered_content_combo")
            else "unset"
        )
        m_ovr = 0
        if ac_mode == "yes":
            m_sum = f"{m_sum} · AI: Yes"
            m_ovr = 1
        elif ac_mode == "no":
            m_sum = f"{m_sum} · AI: No"
            m_ovr = 1
        self._setting_tiles["more"].set_summary(m_sum, m_ovr)

        badge_txt = "Template Applied" if cfg.description_mode == "template" else "Defaults Active"
        self._batch_settings_badge.set_state(badge_txt, "ready")

    def _jump_to_first_blocking_issue(self) -> None:
        target = self._first_blocking_target
        if target is None:
            return
        item_key, tab_idx = target
        if item_key:
            self._focused_item_key = item_key
            item = next((i for i in self._items if i["item_key"] == item_key), None)
            if item is not None:
                self.set_step(0)
                self._refresh_batch_table()
                self._populate_inspector(item)
                self._set_inspector_tab(tab_idx)
                return
        if self._current_step != 1 and self.vis_schedule.isChecked():
            self.set_step(1)

    def _update_elapsed_timer_label(self) -> None:
        if not hasattr(self, "_publish_elapsed_lbl") or self._batch_started_at is None:
            return
        elapsed = max(0, int(time.monotonic() - self._batch_started_at))
        hrs, rem = divmod(elapsed, 3600)
        mins, secs = divmod(rem, 60)
        self._publish_elapsed_lbl.setText(tr(f"Elapsed: {hrs:02d}:{mins:02d}:{secs:02d}"))

    def start_tutorial(self, *, manual: bool = False) -> None:
        """Launch the 8-step interactive Spotlight Tutorial overlay."""
        host = self.window() or self
        if self._tutorial_overlay is None or self._tutorial_overlay.parentWidget() is not host:
            self._tutorial_overlay = TutorialOverlay(host)
            self._tutorial_overlay.finished.connect(self._on_tutorial_finished)
        if not manual and self._tutorial_overlay.is_active():
            return
        steps = build_quick_upload_tutorial_steps(self)
        self._tutorial_overlay.start(steps, start_index=0)

    def _on_tutorial_finished(self, _completed: bool) -> None:
        self._save_ui_setting("ui.quick_upload_tutorial_v1_done", True)

    def _start_new_batch_from_publish(self) -> None:
        self._active_batch_run_id = None
        self._active_draft_id = None
        self._active_draft_name = ""
        self._active_task_ids.clear()
        self._task_rows.clear()
        self.bottom_progress_container.setVisible(False)
        self._batch_status_badge.set_status("Idle", "idle")
        self._update_active_preset_badge()
        self.set_step(0)
        self._update_sticky_review()

    # --- Fixed Bottom Control Bar ---
    def _build_sticky_footer_bar(self, parent_lay: QVBoxLayout) -> None:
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

        # Row 2 — Actionable Validation Message + Step-Aware Action Buttons
        row2 = QHBoxLayout()
        row2.setSpacing(8)
        self.review_validation_label = QLabel("")
        self.review_validation_label.setStyleSheet("font-size: 11px; color: #8B95A5;")
        self.review_validation_label.setWordWrap(True)
        self.review_validation_label.mouseReleaseEvent = (  # type: ignore[method-assign]
            lambda _ev: self._jump_to_first_blocking_issue()
        )
        row2.addWidget(self.review_validation_label, 1)

        self.back_prepare_btn = QPushButton("< Back to Prepare")
        self.back_prepare_btn.setObjectName("SecondaryButton")
        self.back_prepare_btn.clicked.connect(lambda: self.set_step(0))

        self.back_schedule_btn = QPushButton("< Back to Visibility")
        self.back_schedule_btn.setObjectName("SecondaryButton")
        self.back_schedule_btn.clicked.connect(lambda: self.set_step(1))

        self.continue_schedule_btn = QPushButton("Continue to Visibility >")
        self.continue_schedule_btn.setObjectName("PrimaryButton")
        self.continue_schedule_btn.setMinimumHeight(36)
        self.continue_schedule_btn.setMinimumWidth(176)
        self.continue_schedule_btn.clicked.connect(lambda: self.set_step(1))

        self.send_to_queue_btn = QPushButton("Send to Upload Queue")
        self.send_to_queue_btn.setObjectName("SecondaryButton")
        self.send_to_queue_btn.setIcon(make_icon("queue", "#CBD5E1", 14))
        self.send_to_queue_btn.clicked.connect(self._send_to_upload_queue)
        self.send_to_queue_btn.setEnabled(False)

        self.start_batch_btn = QPushButton("Start Batch Upload")
        self.start_batch_btn.setObjectName("PrimaryButton")
        self.start_batch_btn.setIcon(make_icon("play", "#FFFFFF", 14))
        self.start_batch_btn.setMinimumHeight(36)
        self.start_batch_btn.setMinimumWidth(164)
        self.start_batch_btn.clicked.connect(self._start_batch_upload)
        self.start_batch_btn.setEnabled(False)

        self.stop_batch_btn = QPushButton("Stop Upload")
        self.stop_batch_btn.setObjectName("DangerButton")
        self.stop_batch_btn.setIcon(make_icon("stop", "#F16D75", 14))
        self.stop_batch_btn.setMinimumHeight(36)
        self.stop_batch_btn.setToolTip("Stop the currently running Batch Upload safely.")
        self.stop_batch_btn.clicked.connect(self._cancel_active_batch)
        self.stop_batch_btn.setEnabled(False)
        self.stop_batch_btn.setVisible(False)

        self.new_batch_btn = QPushButton("Start New Batch")
        self.new_batch_btn.setObjectName("PrimaryButton")
        self.new_batch_btn.setMinimumHeight(36)
        self.new_batch_btn.clicked.connect(self._start_new_batch_from_publish)
        self.new_batch_btn.setVisible(False)

        row2.addWidget(self.back_prepare_btn)
        row2.addWidget(self.back_schedule_btn)
        row2.addWidget(self.send_to_queue_btn)
        row2.addWidget(self.continue_schedule_btn)
        row2.addWidget(self.start_batch_btn)
        row2.addWidget(self.stop_batch_btn)
        row2.addWidget(self.new_batch_btn)
        outer.addLayout(row2)
        parent_lay.addWidget(bar)

    # --- Data Loading (Non-Destructive) ---
    def refresh(self) -> None:
        self.refresh_channels_non_destructive()
        self._reload_drafts_combo()

    def refresh_on_show(self) -> None:
        """Non-blocking async refresh used when switching to Batch Upload via the sidebar."""
        state: dict[str, Any] = {"channels": None, "profiles": None}

        def _maybe_apply_channels() -> None:
            if state["channels"] is None or state["profiles"] is None:
                return
            try:
                _ = self.isVisible()
            except RuntimeError:
                return
            self._apply_channels_and_profiles(state["channels"], state["profiles"])

        self._core.call_async(
            "LIST_CHANNELS",
            {},
            on_success=lambda res: (
                state.__setitem__("channels", list((res or {}).get("channels") or [])),
                _maybe_apply_channels(),
            ),
            on_error=lambda exc: self._notify(f"Failed loading channels: {exc}", True),
        )
        self._core.call_async(
            "LIST_BROWSER_PROFILES",
            {},
            on_success=lambda res: (
                state.__setitem__("profiles", list((res or {}).get("profiles") or [])),
                _maybe_apply_channels(),
            ),
            on_error=lambda _e: (
                state.__setitem__("profiles", []),
                _maybe_apply_channels(),
            ),
        )
        self._core.call_async(
            "LIST_QUICK_UPLOAD_DRAFTS",
            {},
            on_success=lambda res: self._apply_drafts(list((res or {}).get("drafts") or [])),
            on_error=lambda _e: self._apply_drafts([]),
        )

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
            channels = list(res.get("channels") or [])
        except Exception as exc:
            self._notify(f"Failed loading channels: {exc}", True)
            return

        try:
            pres = self._core.call("LIST_BROWSER_PROFILES", {})
            profiles = list(pres.get("profiles") or [])
        except Exception:
            profiles = []

        self._apply_channels_and_profiles(channels, profiles)

    def _apply_channels_and_profiles(
        self,
        channels: list[dict[str, Any]],
        profiles: list[dict[str, Any]],
    ) -> None:
        self._channels = channels
        self._channel_profiles_by_id = {
            str(p["channel_id"]): p for p in profiles if p.get("channel_id")
        }

        self._channel_search_edit.setVisible(len(self._channels) > 4)

        current_cid = self.channel_combo.currentData()
        ch_fp = (
            bool(is_light_theme()),
            tuple(
                (
                    str(c.get("id") or ""),
                    str(c.get("name") or ""),
                    bool(c.get("is_enabled", True)),
                    str(self._channel_avatar_path(str(c.get("id") or "")) or ""),
                    str((self._channel_profiles_by_id.get(str(c.get("id") or "")) or {}).get("auth_status") or ""),
                )
                for c in self._channels
            ),
        )
        if (
            current_cid
            and ch_fp == getattr(self, "_last_channels_combo_fp", None)
            and self.channel_combo.count() == len(self._channels)
        ):
            return
        self._last_channels_combo_fp = ch_fp

        saved_cid = ""
        if not current_cid:
            saved_settings = self._read_saved_ui_settings()
            saved_cid = str(saved_settings.get("quick_upload.last_channel_id") or "").strip()

        self._updating_ui = True
        try:
            self.channel_combo.clear()
            self.channel_combo.setIconSize(QSize(0, 0))
            self.channel_combo.view().setIconSize(QSize(20, 20))
            for ch in self._channels:
                cid = str(ch.get("id") or "")
                name = str(ch.get("name") or "")
                enabled = bool(ch.get("is_enabled", True))
                label = name if enabled else f"{name} (Disabled)"
                ic = make_channel_avatar_icon(name, seed=cid, size=20, avatar_path=self._channel_avatar_path(cid))
                self.channel_combo.addItem(ic, label, ch["id"])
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
            drafts = list(res.get("drafts") or [])
        except Exception:
            drafts = []
        self._apply_drafts(drafts)

    def _style_active_preset_badge(self) -> None:
        if not hasattr(self, "_active_preset_badge"):
            return
        self._active_preset_badge.setProperty("_ytbs_self_themed", True)
        light = is_light_theme()
        bg = "#EEF2FF" if light else "#1E2240"
        fg = "#4338CA" if light else "#C7D2FE"
        bd = "#C7D2FE" if light else "#4338CA"
        self._active_preset_badge.setStyleSheet(
            f"font-size: 11px; font-weight: 600; color: {fg}; background: {bg}; "
            f"border: 1px solid {bd}; border-radius: 10px; padding: 3px 9px;"
        )

    def _update_active_preset_badge(self) -> None:
        if not hasattr(self, "_active_preset_badge"):
            return
        self._style_active_preset_badge()
        if self._active_preset_id and self._active_preset_name:
            self._active_preset_badge.setText(f"{tr('Preset')}: {self._active_preset_name}")
            self._active_preset_badge.setVisible(True)
        elif self._active_draft_id and self._active_draft_name:
            self._active_preset_badge.setText(f"{tr('Draft')}: {self._active_draft_name}")
            self._active_preset_badge.setVisible(True)
        else:
            self._active_preset_badge.setVisible(False)

    def _apply_drafts(self, drafts: list[dict[str, Any]]) -> None:
        self._drafts = drafts
        self._update_draft_buttons_state()

    def _update_draft_buttons_state(self) -> None:
        frozen = bool(self._active_batch_run_id) or self._submitting
        if hasattr(self, "reuse_details_btn"):
            self.reuse_details_btn.setEnabled(not frozen)
        if hasattr(self, "header_save_draft_btn"):
            self.header_save_draft_btn.setEnabled(not frozen)

    def _set_upload_freeze_state(self, frozen: bool) -> None:
        """Freeze Quick Upload Prepare & Schedule controls during batch upload except Publish & Stop."""
        self._splitter.setEnabled(not frozen)
        if hasattr(self, "_schedule_step"):
            self._schedule_step.setEnabled(not frozen)
        if hasattr(self, "reuse_details_btn"):
            self.reuse_details_btn.setEnabled(not frozen)
        if hasattr(self, "header_save_draft_btn"):
            self.header_save_draft_btn.setEnabled(not frozen)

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
            if self._current_step == 1 and self.vis_schedule.isChecked():
                self._refresh_schedule_monthly_calendar()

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
            if hasattr(self, "_channel_avatar_lbl"):
                self._apply_channel_avatar_to_label(
                    str(ch.get("name") or ""),
                    channel_id,
                    str(bp.get("avatar_cache_path") or "").strip() or None,
                )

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
                target_pls = self._read_saved_channel_playlists(saved_settings, channel_id)
            else:
                target_pls = list(self._selected_playlists)
            if hasattr(self, "_playlist_search_edit"):
                self._playlist_search_edit.clear()
            self._populate_playlists_combo(target_pls, filter_query="")
            self._update_playlist_preview_chip()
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

    @staticmethod
    def _normalize_playlist_names(raw: str | list[str] | None) -> list[str]:
        if raw is None:
            return []
        seq = [raw] if isinstance(raw, str) else list(raw)
        out: list[str] = []
        seen: set[str] = set()
        for item in seq:
            s = str(item or "").strip()
            if s and s.lower() not in seen:
                seen.add(s.lower())
                out.append(s)
        return out

    def _read_saved_channel_playlists(
        self, saved_settings: dict[str, Any], channel_id: str
    ) -> list[str]:
        raw_multi = saved_settings.get(f"quick_upload.last_playlists.{channel_id}")
        if isinstance(raw_multi, list):
            parsed = self._normalize_playlist_names(raw_multi)
            if parsed:
                return parsed
        elif isinstance(raw_multi, str) and raw_multi.strip():
            try:
                loaded = json.loads(raw_multi)
                if isinstance(loaded, list):
                    parsed = self._normalize_playlist_names(loaded)
                    if parsed:
                        return parsed
            except Exception:
                pass
        legacy = str(saved_settings.get(f"quick_upload.last_playlist.{channel_id}") or "").strip()
        return [legacy] if legacy else []

    def _apply_playlist_dropdown_theme(self) -> None:
        if not hasattr(self, "playlist_dropdown_btn") or not hasattr(self, "_playlist_popup"):
            return
        light = is_light_theme()
        if light:
            trg_bg, trg_border, trg_hover, trg_txt = "#FFFFFF", "#CBD5E1", "#94A3B8", "#0F172A"
            pop_bg, pop_border = "#FFFFFF", "#CBD5E1"
            srch_bg, srch_txt = "#F1F5F9", "#0F172A"
            row_hover = "#F1F5F9"
            arrow_col = "#475569"
        else:
            trg_bg, trg_border, trg_hover, trg_txt = "#131924", "#2D3748", "#475569", "#F1F5F9"
            pop_bg, pop_border = "#1D2432", "#334155"
            srch_bg, srch_txt = "#2A3241", "#F1F5F9"
            row_hover = "#263042"
            arrow_col = "#CBD5E1"

        self.playlist_dropdown_btn.setStyleSheet(
            f"QPushButton#PlaylistDropdownTrigger {{"
            f"  background-color: {trg_bg};"
            f"  border: 1px solid {trg_border};"
            f"  border-radius: 8px;"
            f"  text-align: left;"
            f"}}"
            f"QPushButton#PlaylistDropdownTrigger:hover {{"
            f"  border-color: {trg_hover};"
            f"}}"
        )
        self._playlist_trigger_arrow.setPixmap(
            make_icon("chevron_down", arrow_col, 14).pixmap(14, 14)
        )
        self._playlist_popup.setStyleSheet(
            f"QFrame#PlaylistDropdownPopup {{"
            f"  background-color: {pop_bg};"
            f"  border: 1px solid {pop_border};"
            f"  border-radius: 10px;"
            f"}}"
            f"QLineEdit#PlaylistPopupSearch {{"
            f"  background-color: {srch_bg};"
            f"  color: {srch_txt};"
            f"  border: 1px solid transparent;"
            f"  border-radius: 16px;"
            f"  padding: 6px 12px;"
            f"  font-size: 12px;"
            f"}}"
            f"QLineEdit#PlaylistPopupSearch:focus {{"
            f"  border-color: #7C83FF;"
            f"}}"
            f"QListWidget#QuickPlaylistList {{"
            f"  background: transparent;"
            f"  border: none;"
            f"  outline: none;"
            f"}}"
            f"QListWidget#QuickPlaylistList::item {{"
            f"  padding: 6px 6px;"
            f"  border-radius: 6px;"
            f"  color: {trg_txt};"
            f"}}"
            f"QListWidget#QuickPlaylistList::item:hover {{"
            f"  background-color: {row_hover};"
            f"}}"
        )

    def _toggle_playlist_dropdown_popup(self) -> None:
        if not hasattr(self, "_playlist_popup"):
            return
        if self._playlist_popup.isVisible():
            self._playlist_popup.close()
            return
        self._apply_playlist_dropdown_theme()
        btn = self.playlist_dropdown_btn
        pop_w = max(btn.width(), 320)
        self._playlist_popup.setFixedWidth(pop_w)
        self._playlist_popup.adjustSize()
        pos = btn.mapToGlobal(btn.rect().bottomLeft())
        pos.setY(pos.y() + 4)
        screen = btn.screen()
        if screen is not None:
            avail = screen.availableGeometry()
            pop_h = self._playlist_popup.sizeHint().height()
            if pos.y() + pop_h > avail.bottom():
                top_pos = btn.mapToGlobal(btn.rect().topLeft())
                pos.setY(max(avail.top() + 8, top_pos.y() - pop_h - 4))
            if pos.x() + pop_w > avail.right():
                pos.setX(max(avail.left() + 8, avail.right() - pop_w - 8))
        self._playlist_popup.move(pos)
        self._playlist_popup.show()
        self._playlist_search_edit.setFocus()

    def _open_new_playlist_from_popup(self) -> None:
        if hasattr(self, "_playlist_popup"):
            self._playlist_popup.close()
        self._new_playlist_frame.setVisible(True)
        self.new_playlist_title_edit.setFocus()

    def _update_playlist_preview_chip(self) -> None:
        names = list(self._selected_playlists)
        if not names:
            self._playlist_preview_chip.setText(tr("None"))
            self._playlist_preview_chip.setToolTip("")
        elif len(names) == 1:
            self._playlist_preview_chip.setText(names[0])
            self._playlist_preview_chip.setToolTip(names[0])
        else:
            self._playlist_preview_chip.setText(tr(f"{len(names)} selected"))
            self._playlist_preview_chip.setToolTip("\n".join(names))

        if hasattr(self, "_playlist_trigger_lbl"):
            if not names:
                self._playlist_trigger_lbl.setText(tr("Select"))
                self._playlist_trigger_lbl.setStyleSheet("font-size: 12px; color: #8B95A5; background: transparent;")
                self.playlist_dropdown_btn.setToolTip("")
            elif len(names) == 1:
                self._playlist_trigger_lbl.setText(names[0])
                col = "#0F172A" if is_light_theme() else "#F1F5F9"
                self._playlist_trigger_lbl.setStyleSheet(f"font-size: 12px; font-weight: 500; color: {col}; background: transparent;")
                self.playlist_dropdown_btn.setToolTip(names[0])
            else:
                self._playlist_trigger_lbl.setText(tr(f"{len(names)} playlists"))
                col = "#0F172A" if is_light_theme() else "#F1F5F9"
                self._playlist_trigger_lbl.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {col}; background: transparent;")
                self.playlist_dropdown_btn.setToolTip("\n".join(names))
        if hasattr(self, "_popup_clear_btn"):
            self._popup_clear_btn.setVisible(bool(names))

    def _rebuild_selected_playlist_chips(self) -> None:
        if not hasattr(self, "_selected_playlists_flow"):
            return
        while self._selected_playlists_flow.count():
            it = self._selected_playlists_flow.takeAt(0)
            w = it.widget() if it is not None else None
            if w is not None:
                w.deleteLater()
        names = list(self._selected_playlists)
        if not names:
            self._selected_playlists_host.setVisible(False)
            return
        for name in names:
            chip = QPushButton(f"{name}  ×")
            chip.setObjectName("VarChipBtn")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setToolTip(tr(f"Remove '{name}'"))
            chip.clicked.connect(lambda _c=False, n=name: self._remove_selected_playlist(n))
            self._selected_playlists_flow.addWidget(chip)
        if len(names) > 1:
            clr = QPushButton(tr("Clear"))
            clr.setObjectName("GhostButton")
            clr.setCursor(Qt.CursorShape.PointingHandCursor)
            clr.clicked.connect(self._clear_selected_playlists)
            self._selected_playlists_flow.addWidget(clr)
        self._selected_playlists_host.setVisible(True)

    def _sync_playlist_combo_from_selection(self, filter_query: str = "") -> None:
        q = str(filter_query or "").strip().lower()
        self.playlist_combo.blockSignals(True)
        try:
            self.playlist_combo.clear()
            if not q:
                self.playlist_combo.addItem("(None)", "")
                for pl in self._playlists:
                    vis = str(pl.get("visibility") or "public")
                    self.playlist_combo.addItem(f"{pl['title']} ({vis})", pl["title"])
            else:
                matched = [
                    pl for pl in self._playlists if q in str(pl.get("title") or "").lower()
                ]
                if matched:
                    for pl in matched:
                        vis = str(pl.get("visibility") or "public")
                        self.playlist_combo.addItem(f"{pl['title']} ({vis})", pl["title"])
                else:
                    self.playlist_combo.addItem(tr("(No matching playlists)"), "")
            first_sel = self._selected_playlists[0] if self._selected_playlists else ""
            if first_sel:
                idx = self.playlist_combo.findData(first_sel)
                if idx >= 0:
                    self.playlist_combo.setCurrentIndex(idx)
        finally:
            self.playlist_combo.blockSignals(False)

    def _populate_playlists_combo(
        self,
        selected_title: str | list[str] | None = None,
        filter_query: str | None = None,
    ) -> None:
        if filter_query is None and hasattr(self, "_playlist_search_edit"):
            filter_query = self._playlist_search_edit.text()
        q = str(filter_query or "").strip().lower()

        if selected_title is not None:
            requested = self._normalize_playlist_names(selected_title)
            avail_by_low = {
                str(pl.get("title") or "").strip().lower(): str(pl.get("title") or "").strip()
                for pl in self._playlists
                if str(pl.get("title") or "").strip()
            }
            if avail_by_low:
                self._selected_playlists = [
                    avail_by_low[n.lower()] for n in requested if n.lower() in avail_by_low
                ]
            else:
                self._selected_playlists = []

        selected_lows = {n.lower() for n in self._selected_playlists}

        if hasattr(self, "playlist_list"):
            self.playlist_list.blockSignals(True)
            try:
                self.playlist_list.clear()
                matched = [
                    pl
                    for pl in self._playlists
                    if not q or q in str(pl.get("title") or "").lower()
                ]
                if matched:
                    for pl in matched:
                        title = str(pl.get("title") or "").strip()
                        vis = str(pl.get("visibility") or "public")
                        item = QListWidgetItem(f"{title} ({vis})")
                        item.setData(Qt.ItemDataRole.UserRole, title)
                        item.setFlags(
                            Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable
                        )
                        item.setCheckState(
                            Qt.CheckState.Checked
                            if title.lower() in selected_lows
                            else Qt.CheckState.Unchecked
                        )
                        self.playlist_list.addItem(item)
                elif q:
                    empty_item = QListWidgetItem(tr("(No matching playlists)"))
                    empty_item.setData(Qt.ItemDataRole.UserRole, "")
                    empty_item.setFlags(Qt.ItemFlag.NoItemFlags)
                    self.playlist_list.addItem(empty_item)
            finally:
                self.playlist_list.blockSignals(False)

        self._sync_playlist_combo_from_selection(q)
        self._rebuild_selected_playlist_chips()
        self._update_playlist_preview_chip()

    def _filter_playlists_combo(self, query: str) -> None:
        if self._updating_ui:
            return
        self._updating_ui = True
        try:
            self._populate_playlists_combo(selected_title=None, filter_query=query)
        finally:
            self._updating_ui = False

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
        self._update_zh_conv_ui_state()

    def scan_folder_async(self, folder_path: str | None = None, *, stability_ms: int = 120) -> None:
        """Scan folder on a background thread so large video folders never freeze the UI."""
        path_str = (folder_path if folder_path is not None else self.folder_path_edit.text()).strip()
        if not path_str:
            self._notify("Select or enter a video folder path first.", True)
            return
        if self._scanning_folder:
            return
        self._suppress_insp_autoplay_once = True
        self._loaded_inspector_video_key = ""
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
            playlist_name=self._selected_playlists[0] if self._selected_playlists else "",
            playlist_names=list(self._selected_playlists),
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
            altered_content=str(
                self.altered_content_combo.currentData()
                if hasattr(self, "altered_content_combo")
                else "unset"
            )
            or "unset",
            auto_upload_enabled=bool(
                hasattr(self, "auto_upload_enable_cb") and self.auto_upload_enable_cb.isChecked()
            ),
            auto_upload_at_utc=self._compute_auto_upload_utc_iso(),
            auto_upload_timezone=self._system_timezone,
            cooldown_min_sec=int(self.cooldown_min_spin.value()),
            cooldown_max_sec=int(self.cooldown_max_spin.value()),
        )

    def _compute_auto_upload_utc_iso(self) -> str | None:
        if not hasattr(self, "auto_upload_enable_cb") or not self.auto_upload_enable_cb.isChecked():
            return None
        d = self.auto_upload_date.date()
        t = self.auto_upload_time.time()
        try:
            local_tz = datetime.now().astimezone().tzinfo or timezone.utc
            dt_local = datetime(d.year(), d.month(), d.day(), t.hour(), t.minute(), 0, tzinfo=local_tz)
            return dt_local.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        except Exception:
            return None

    def _on_auto_upload_toggled(self, checked: bool) -> None:
        if hasattr(self, "_auto_upload_body"):
            self._auto_upload_body.setVisible(bool(checked))
        self._refresh_auto_upload_status()
        self._update_sticky_review()

    def _on_auto_upload_changed(self, *_args) -> None:
        self._refresh_auto_upload_status()
        self._update_sticky_review()

    def _apply_auto_upload_preset(self, key: str) -> None:
        now_local = datetime.now().astimezone()
        if key == "plus_30m":
            target = (now_local + timedelta(minutes=30)).replace(second=0, microsecond=0)
        elif key == "plus_1h":
            target = (now_local + timedelta(hours=1)).replace(second=0, microsecond=0)
        elif key == "tonight_23":
            target = now_local.replace(hour=23, minute=0, second=0, microsecond=0)
            if target <= now_local + timedelta(minutes=2):
                target += timedelta(days=1)
        elif key == "tomorrow_02":
            target = (now_local + timedelta(days=1)).replace(hour=2, minute=0, second=0, microsecond=0)
        else:
            return
        self.auto_upload_date.blockSignals(True)
        self.auto_upload_time.blockSignals(True)
        self.auto_upload_date.setDate(QDate(target.year, target.month, target.day))
        self.auto_upload_time.setTime(QTime(target.hour, target.minute))
        self.auto_upload_date.blockSignals(False)
        self.auto_upload_time.blockSignals(False)
        self._refresh_auto_upload_status()
        self._update_sticky_review()

    def _refresh_auto_upload_status(self) -> None:
        if not hasattr(self, "_auto_upload_status_lbl"):
            return
        if not self.auto_upload_enable_cb.isChecked():
            self._auto_upload_status_lbl.setText("")
            return
        utc_iso = self._compute_auto_upload_utc_iso()
        if not utc_iso:
            self._auto_upload_status_lbl.setText(tr("Select a valid date and time."))
            self._auto_upload_status_lbl.setStyleSheet("font-size: 11px; color: #F16D75;")
            return
        try:
            target_utc = datetime.fromisoformat(utc_iso.replace("Z", "+00:00"))
            delta = target_utc - datetime.now(timezone.utc)
            mins = int(delta.total_seconds() // 60)
            if mins < 1:
                self._auto_upload_status_lbl.setText(
                    tr("Auto-Upload Start Time must be at least 1 minute in the future.")
                )
                self._auto_upload_status_lbl.setStyleSheet("font-size: 11px; color: #F16D75;")
                return
            hrs, rem = divmod(mins, 60)
            days, hrs = divmod(hrs, 24)
            if days > 0:
                cd_txt = f"{days}d {hrs}h {rem}m"
            elif hrs > 0:
                cd_txt = f"{hrs}h {rem}m"
            else:
                cd_txt = f"{rem}m"
            local_str = target_utc.astimezone().strftime("%Y-%m-%d %H:%M")
            self._auto_upload_status_lbl.setText(
                tr(f"Starts {local_str} (in {cd_txt}) · Silent background mode")
            )
            self._auto_upload_status_lbl.setStyleSheet(
                "font-size: 11px; color: #6366F1;" if is_light_theme() else "font-size: 11px; color: #A5AAFF;"
            )
        except Exception:
            self._auto_upload_status_lbl.setText("")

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
    def _on_playlist_item_changed(self, item: QListWidgetItem) -> None:
        if self._updating_ui:
            return
        title = str(item.data(Qt.ItemDataRole.UserRole) or "").strip()
        if not title:
            return
        checked = item.checkState() == Qt.CheckState.Checked
        low = title.lower()
        if checked:
            if low not in {n.lower() for n in self._selected_playlists}:
                self._selected_playlists.append(title)
        else:
            self._selected_playlists = [n for n in self._selected_playlists if n.lower() != low]
        self._on_playlist_changed()

    def _on_playlist_combo_compat_changed(self) -> None:
        if self._updating_ui:
            return
        name = str(self.playlist_combo.currentData() or "").strip()
        self._selected_playlists = [name] if name else []
        self._updating_ui = True
        try:
            self._populate_playlists_combo(selected_title=self._selected_playlists)
        finally:
            self._updating_ui = False
        self._on_playlist_changed()

    def _remove_selected_playlist(self, title: str) -> None:
        low = title.strip().lower()
        self._selected_playlists = [n for n in self._selected_playlists if n.lower() != low]
        self._updating_ui = True
        try:
            self._populate_playlists_combo(selected_title=None)
        finally:
            self._updating_ui = False
        self._on_playlist_changed()

    def _clear_selected_playlists(self) -> None:
        self._selected_playlists = []
        self._updating_ui = True
        try:
            self._populate_playlists_combo(selected_title=None)
        finally:
            self._updating_ui = False
        self._on_playlist_changed()

    def _on_playlist_changed(self) -> None:
        if self._updating_ui:
            return
        self._sync_playlist_combo_from_selection(
            self._playlist_search_edit.text() if hasattr(self, "_playlist_search_edit") else ""
        )
        self._rebuild_selected_playlist_chips()
        self._update_playlist_preview_chip()
        cid = str(self.channel_combo.currentData() or "").strip()
        if cid:
            self._save_ui_setting(
                f"quick_upload.last_playlists.{cid}",
                json.dumps(self._selected_playlists, ensure_ascii=False),
            )
            self._save_ui_setting(
                f"quick_upload.last_playlist.{cid}",
                self._selected_playlists[0] if self._selected_playlists else "",
            )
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
            cur_list = list(self._selected_playlists)
            if not cur_list:
                saved_settings = self._read_saved_ui_settings()
                cur_list = self._read_saved_channel_playlists(saved_settings, str(ch["id"]))
            self._updating_ui = True
            try:
                self._populate_playlists_combo(cur_list)
                self._update_playlist_preview_chip()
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
                if hasattr(self, "_playlist_search_edit"):
                    self._playlist_search_edit.clear()
                # Append newly created playlist to current selection (preserving existing multi-select)
                merged_sel = self._normalize_playlist_names([title, *self._selected_playlists])
                self._populate_playlists_combo(merged_sel, filter_query="")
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

    # --- Visibility & Scheduling (Step 2) ---
    def _on_visibility_changed(self) -> None:
        if self._updating_ui:
            return
        is_sched = self.vis_schedule.isChecked()
        self.schedule_card.setVisible(is_sched)
        self.schedule_preview_card.setVisible(is_sched)
        if hasattr(self, "schedule_monthly_calendar"):
            self.schedule_monthly_calendar.setVisible(is_sched)
        if hasattr(self, "_schedule_right_stack"):
            self._schedule_right_stack.setCurrentIndex(1 if is_sched else 0)
        if is_sched:
            self._refresh_schedule_monthly_calendar()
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
            self._refresh_immediate_summary_table()
            self._update_sticky_review()

    def _refresh_schedule_monthly_calendar(self) -> None:
        """Load scheduled/published items for the read-only Monthly Calendar under Visibility -> Schedule."""
        if not hasattr(self, "schedule_monthly_calendar"):
            return
        payload: dict[str, Any] = {"limit": 500, "offset": 0}
        if not self.schedule_monthly_calendar.use_all_channels():
            cid = self.channel_combo.currentData()
            if cid:
                payload["channel_id"] = str(cid)
        try:
            self._core.call_async(
                "GET_CALENDAR_EVENTS",
                payload,
                on_success=lambda res: (
                    self.schedule_monthly_calendar.set_publications(
                        list((res or {}).get("publications") or [])
                    )
                    if hasattr(self, "schedule_monthly_calendar")
                    else None
                ),
                on_error=lambda _err: None,
            )
        except Exception:
            pass

    def _refresh_immediate_summary_table(self) -> None:
        if not hasattr(self, "_imm_table"):
            return
        cfg = self.current_config()
        vis_text = cfg.visibility.capitalize()
        tone = "success" if cfg.visibility == "public" else ("warning" if cfg.visibility == "unlisted" else "pending")
        self._imm_vis_badge.set_status(vis_text, tone)
        selected = [
            (it, eff)
            for it, eff in zip(self._items, self._resolved_items)
            if eff.get("selected", True)
        ]

        self._imm_thumb_gen += 1
        self._imm_thumb_labels_by_key.clear()
        pending_thumb_tasks: list[tuple[str, str, str, float | int | None]] = []

        ch_name = cfg.channel_name or "—"
        ch_id = str(cfg.channel_id or "")

        self._imm_table.setRowCount(len(selected))
        for i, (it, eff) in enumerate(selected):
            num_it = QTableWidgetItem(str(i + 1))
            num_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            num_it.setForeground(QColor("#8B95A5"))
            self._imm_table.setItem(i, 0, num_it)

            item_key = str(it.get("item_key") or eff.get("item_key") or "")
            final_title = str(eff.get("title") or it.get("filename") or "")
            title_it = QTableWidgetItem("")
            title_it.setData(Qt.ItemDataRole.UserRole, item_key)
            title_it.setToolTip(final_title)
            self._imm_table.setItem(i, 1, title_it)
            self._imm_table.setCellWidget(
                i,
                1,
                self._make_schedule_video_cell(
                    final_title,
                    eff.get("thumbnail_path"),
                    eff.get("video_path") or it.get("video_path"),
                    it.get("duration_seconds"),
                    pending_thumb_tasks,
                    labels_map=self._imm_thumb_labels_by_key,
                ),
            )

            ch_it = QTableWidgetItem("")
            ch_it.setData(Qt.ItemDataRole.UserRole, ch_name)
            ch_it.setToolTip(ch_name)
            self._imm_table.setItem(i, 2, ch_it)
            self._imm_table.setCellWidget(
                i,
                2,
                self._make_schedule_channel_cell(ch_name, ch_id),
            )

            self._imm_table.setCellWidget(i, 3, self._make_cell_badge(vis_text, tone))

        if pending_thumb_tasks:
            self._schedule_async_sched_thumbs(
                pending_thumb_tasks,
                scope="imm",
            )

        self._imm_footer_meta.setText(
            tr(f"{len(selected)} video(s) queued for immediate upload as {vis_text}")
        )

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
        self._update_zh_conv_ui_state()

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
        resolved_by_key = {str(r["item_key"]): r for r in self._resolved_items}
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
                    "title": (resolved_by_key.get(str(it["item_key"])) or {}).get("title")
                    or it["title"]
                    or it["filename"],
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

    @staticmethod
    def _schedule_status_badge_spec(status_code: str) -> tuple[str, str]:
        st = (status_code or "READY").strip().upper()
        if st == "WARNING":
            return ("Warning", "warning")
        if st == "CONFLICT":
            return ("Conflict", "error")
        if st == "PAST_TIME":
            return ("Past Time", "error")
        if st == "UNSCHEDULED":
            return ("Unscheduled", "error")
        return ("Ready", "ready")

    def _make_schedule_video_cell(
        self,
        title: str,
        thumb_path: str | None,
        video_path: str | None,
        duration_seconds: float | int | None,
        pending_tasks: list[tuple[str, str, str, float | int | None]],
        *,
        labels_map: dict[tuple[str, str], list[QLabel]] | None = None,
    ) -> QWidget:
        wrap = QWidget()
        wrap.setStyleSheet("background: transparent;")
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(6, 4, 8, 4)
        lay.setSpacing(10)

        tw, th = 80, 45
        img_lbl = QLabel()
        img_lbl.setObjectName("ScheduleThumbLabel")
        img_lbl.setFixedSize(tw, th)
        img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        img_lbl.setStyleSheet("background: transparent; border: none;")

        target_map = labels_map if labels_map is not None else self._sched_thumb_labels_by_key

        loaded_pm = QPixmap()
        if thumb_path and Path(thumb_path).is_file():
            cached = self._THUMB_PIXMAP_CACHE.get(thumb_path)
            if cached is not None:
                if not cached.isNull():
                    loaded_pm = make_rounded_pixmap(cached, tw, th, 5.5)
            else:
                target_map.setdefault(("image", thumb_path), []).append(img_lbl)
                pending_tasks.append((thumb_path, "image", thumb_path, None))
        elif video_path:
            vkey = compute_video_frame_cache_key(video_path, duration_seconds)
            cached_v = self._VIDEO_FRAME_THUMB_CACHE.get(vkey)
            if cached_v is not None:
                if not cached_v.isNull():
                    loaded_pm = make_rounded_pixmap(cached_v, tw, th, 5.5)
            else:
                target_map.setdefault(("video", vkey), []).append(img_lbl)
                pending_tasks.append((vkey, "video", video_path, duration_seconds))

        if not loaded_pm.isNull():
            img_lbl.setPixmap(loaded_pm)
        else:
            img_lbl.setPixmap(make_video_thumb_placeholder_pixmap(tw, th))
        lay.addWidget(img_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

        ttl_lbl = _ElidedLabel(title)
        ttl_lbl.setObjectName("ScheduleVideoTitleLabel")
        ttl_lbl.setToolTip(title)
        ttl_lbl.setStyleSheet("background: transparent; font-size: 12px; font-weight: 500;")
        lay.addWidget(ttl_lbl, 1, Qt.AlignmentFlag.AlignVCenter)
        return wrap

    def _make_schedule_channel_cell(self, channel_name: str, channel_id: str) -> QWidget:
        wrap = QWidget()
        wrap.setStyleSheet("background: transparent;")
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(6, 4, 8, 4)
        lay.setSpacing(7)

        av_lbl = QLabel()
        av_lbl.setObjectName("ScheduleChannelAvatarLabel")
        av_lbl.setFixedSize(22, 22)
        av_lbl.setStyleSheet("background: transparent; border: none;")
        av_pm = render_channel_avatar_pixmap(
            channel_name,
            seed=channel_id,
            size=22,
            avatar_path=self._channel_avatar_path(channel_id),
        )
        av_lbl.setPixmap(av_pm)
        lay.addWidget(av_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

        name_lbl = _ElidedLabel(channel_name)
        name_lbl.setObjectName("ScheduleChannelNameLabel")
        name_lbl.setToolTip(channel_name)
        name_lbl.setStyleSheet("background: transparent; font-size: 12px;")
        lay.addWidget(name_lbl, 1, Qt.AlignmentFlag.AlignVCenter)
        return wrap

    def _schedule_async_sched_thumbs(
        self,
        tasks: list[tuple[str, str, str, float | int | None]],
        *,
        scope: str = "sched",
        thumb_size: tuple[int, int] = (80, 45),
        radius: float = 5.5,
    ) -> None:
        dedup: list[tuple[str, str, str, float | int | None]] = []
        seen: set[tuple[str, str]] = set()
        for cache_key, mode, path, duration_s in tasks:
            sig = (mode, cache_key)
            if sig in seen:
                continue
            seen.add(sig)
            if mode == "image" and cache_key in self._THUMB_PIXMAP_CACHE:
                continue
            if mode == "video" and cache_key in self._VIDEO_FRAME_THUMB_CACHE:
                continue
            dedup.append((cache_key, mode, path, duration_s))
        if not dedup:
            return

        if scope == "imm":
            gen_attr = "_imm_thumb_gen"
            labels_map = self._imm_thumb_labels_by_key
        elif scope == "queue":
            gen_attr = "_queue_thumb_gen"
            labels_map = self._queue_thumb_labels_by_key
        elif scope == "grid":
            gen_attr = "_grid_thumb_gen"
            labels_map = self._grid_thumb_labels_by_key
        elif scope == "pub":
            gen_attr = "_pub_thumb_gen"
            labels_map = self._pub_thumb_labels_by_key
        else:
            gen_attr = "_sched_thumb_gen"
            labels_map = self._sched_thumb_labels_by_key
        gen = getattr(self, gen_attr)
        runnable = _ScheduleThumbBatchRunnable(
            gen,
            dedup,
            lambda g: g == getattr(self, gen_attr),
        )
        self._active_sched_thumb_runnables.add(runnable)

        def _on_batch(batch_gen: int, results: list[tuple[str, str, QImage]]) -> None:
            try:
                _ = self.isVisible()
            except RuntimeError:
                return
            if batch_gen != getattr(self, gen_attr):
                return
            for cache_key, mode, img in results:
                pm = QPixmap.fromImage(img) if not img.isNull() else QPixmap()
                if mode == "image":
                    if len(self._THUMB_PIXMAP_CACHE) > 512:
                        self._THUMB_PIXMAP_CACHE.clear()
                    self._THUMB_PIXMAP_CACHE[cache_key] = pm
                else:
                    if len(self._VIDEO_FRAME_THUMB_CACHE) > 512:
                        self._VIDEO_FRAME_THUMB_CACHE.clear()
                    self._VIDEO_FRAME_THUMB_CACHE[cache_key] = pm
                labels = labels_map.pop((mode, cache_key), [])
                if not pm.isNull():
                    rounded = make_rounded_pixmap(pm, thumb_size[0], thumb_size[1], radius)
                    for lbl in labels:
                        try:
                            lbl.setPixmap(rounded)
                        except RuntimeError:
                            pass

        def _on_done(_done_gen: int) -> None:
            self._active_sched_thumb_runnables.discard(runnable)

        runnable.signals.batch_ready.connect(_on_batch)
        runnable.signals.finished.connect(_on_done)
        QThreadPool.globalInstance().start(runnable)

    def _render_schedule_preview_table(self, prev: dict[str, Any]) -> None:
        vbar = self.schedule_table.verticalScrollBar()
        hbar = self.schedule_table.horizontalScrollBar()
        prev_v = vbar.value()
        prev_h = hbar.value()
        rows = list(prev.get("rows") or [])

        self._sched_thumb_gen += 1
        self._sched_thumb_labels_by_key.clear()
        pending_thumb_tasks: list[tuple[str, str, str, float | int | None]] = []

        resolved_by_key = {str(r["item_key"]): r for r in self._resolved_items}
        raw_by_key = {str(it["item_key"]): it for it in self._items}
        default_ch_id = str(self.channel_combo.currentData() or "")

        self.schedule_table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            item_key = str(row.get("item_key") or "")
            eff = resolved_by_key.get(item_key) or {}
            raw = raw_by_key.get(item_key) or {}
            final_title = str(eff.get("title") or row.get("title") or raw.get("filename") or "")

            # Keep UserRole item_key on col 0 item for selection, manual override, and reorder
            t_item = QTableWidgetItem("")
            t_item.setData(Qt.ItemDataRole.UserRole, item_key)
            t_item.setToolTip(final_title)
            self.schedule_table.setItem(i, 0, t_item)
            self.schedule_table.setCellWidget(
                i,
                0,
                self._make_schedule_video_cell(
                    final_title,
                    eff.get("thumbnail_path"),
                    eff.get("video_path") or raw.get("video_path"),
                    raw.get("duration_seconds"),
                    pending_thumb_tasks,
                ),
            )

            ch_name = str(row.get("channel_name") or "")
            ch_id = str(row.get("channel_id") or default_ch_id)
            ch_item = QTableWidgetItem("")
            ch_item.setData(Qt.ItemDataRole.UserRole, ch_name)
            ch_item.setToolTip(ch_name)
            self.schedule_table.setItem(i, 1, ch_item)
            self.schedule_table.setCellWidget(
                i,
                1,
                self._make_schedule_channel_cell(ch_name, ch_id),
            )

            self.schedule_table.setItem(i, 2, QTableWidgetItem(str(row.get("publication_date") or "-")))
            self.schedule_table.setItem(i, 3, QTableWidgetItem(str(row.get("publication_time") or "-")))
            tz_val = str(row.get("timezone") or "")
            tz_item = QTableWidgetItem(tz_val)
            tz_item.setToolTip(tz_val)
            self.schedule_table.setItem(i, 4, tz_item)
            vis_label = tr("Manual") if row.get("is_manual_override") else tr("Scheduled")
            self.schedule_table.setItem(i, 5, QTableWidgetItem(vis_label))

            st = str(row.get("schedule_status") or "READY")
            badge_label, badge_key = self._schedule_status_badge_spec(st)
            st_tip = "\n".join(row.get("warnings") or [])
            st_item = QTableWidgetItem("")
            st_item.setData(Qt.ItemDataRole.UserRole, st)
            st_item.setToolTip(st_tip)
            self.schedule_table.setItem(i, 6, st_item)
            self.schedule_table.setCellWidget(
                i,
                6,
                self._make_cell_badge(badge_label, badge_key, tooltip=st_tip),
            )

        if pending_thumb_tasks:
            self._schedule_async_sched_thumbs(pending_thumb_tasks)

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
        self._update_zh_conv_ui_state()

    def _clear_manual_schedule_override(self) -> None:
        item = self._selected_schedule_item()
        if item is None:
            return
        item["manual_date"] = None
        item["manual_time"] = None
        self._refresh_schedule_preview()
        self._update_sticky_review()
        self._update_zh_conv_ui_state()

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
        self._update_batch_setting_tile_summaries()
        self._refresh_immediate_summary_table()
        self._refresh_schedule_preview()
        self._update_sticky_review()
        self._update_zh_conv_ui_state()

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
        wrap.setStyleSheet("background: transparent;")
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge = StatusBadge(text, status_key)
        if tooltip:
            badge.setToolTip(tooltip)
        lay.addWidget(badge)
        return wrap

    _THUMB_PIXMAP_CACHE: dict[str, QPixmap] = {}
    _VIDEO_FRAME_THUMB_CACHE: dict[str, QPixmap] = {}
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
        *,
        filename_text: str = "",
        tooltip: str = "",
        video_path: str | None = None,
        duration_seconds: float | int | None = None,
        pending_video_tasks: list[tuple[str, str, str, float | int | None]] | None = None,
    ) -> QWidget:
        wrap = QWidget()
        wrap.setStyleSheet("background: transparent;")
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(6, 4, 8, 4)
        lay.setSpacing(10)

        tw, th = 80, 45
        img = QLabel()
        img.setObjectName("ThumbPreviewLabel")
        img.setFixedSize(tw, th)
        img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        img.setStyleSheet("background: transparent; border: none;")

        loaded_pm = QPixmap()
        if thumb_path and Path(thumb_path).is_file():
            cached = self._THUMB_PIXMAP_CACHE.get(thumb_path)
            if cached is not None:
                if not cached.isNull():
                    loaded_pm = make_rounded_pixmap(cached, tw, th, 5.5)
            elif pending_video_tasks is not None:
                self._queue_thumb_labels_by_key.setdefault(("image", thumb_path), []).append(img)
                pending_video_tasks.append((thumb_path, "image", thumb_path, None))
            else:
                self._thumb_labels_by_path.setdefault(thumb_path, []).append(img)
                if pending_paths is not None:
                    pending_paths.append(thumb_path)
        elif video_path:
            vkey = compute_video_frame_cache_key(video_path, duration_seconds)
            cached_v = self._VIDEO_FRAME_THUMB_CACHE.get(vkey)
            if cached_v is not None:
                if not cached_v.isNull():
                    loaded_pm = make_rounded_pixmap(cached_v, tw, th, 5.5)
            elif pending_video_tasks is not None:
                self._queue_thumb_labels_by_key.setdefault(("video", vkey), []).append(img)
                pending_video_tasks.append((vkey, "video", video_path, duration_seconds))

        if not loaded_pm.isNull():
            img.setPixmap(loaded_pm)
        else:
            img.setPixmap(make_video_thumb_placeholder_pixmap(tw, th))
        lay.addWidget(img, 0, Qt.AlignmentFlag.AlignVCenter)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(2)
        text_col.setAlignment(Qt.AlignmentFlag.AlignVCenter)

        if filename_text:
            fn_lbl = _ElidedLabel(filename_text)
            fn_lbl.setObjectName("QueueVideoFileLabel")
            fn_lbl.setStyleSheet("background: transparent; font-size: 12px; font-weight: 500;")
            if tooltip:
                fn_lbl.setToolTip(tooltip)
            text_col.addWidget(fn_lbl)

        display_status = "Snapshot from Video" if thumb_status == "None" else thumb_status
        lbl = _ElidedLabel(tr(display_status))
        lbl.setObjectName("ThumbStatusLabel")
        lbl.setToolTip(tr(display_status))
        if thumb_status == "Ambiguous":
            lbl.setStyleSheet("background: transparent; font-size: 11px; font-weight: 600; color: #F16D75;")
        elif thumb_status == "Override":
            lbl.setStyleSheet("background: transparent; font-size: 11px; font-weight: 600; color: #A5AAFF;")
        elif thumb_status == "Matched":
            lbl.setStyleSheet("background: transparent; font-size: 11px; color: #A3B0C2;")
        else:
            lbl.setStyleSheet("background: transparent; font-size: 11px; color: #8B95A5;")
        text_col.addWidget(lbl)

        lay.addLayout(text_col, 1)
        if tooltip:
            wrap.setToolTip(tooltip)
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
        pending_thumb_paths: list[str] = []
        pending_queue_thumb_tasks: list[tuple[str, str, str, float | int | None]] = []
        try:
            if not self._items:
                self._queue_stack.setCurrentIndex(0)
            elif self._queue_view_mode == "grid":
                self._queue_stack.setCurrentIndex(2)
            else:
                self._queue_stack.setCurrentIndex(1)

            visible_indices = self._get_visible_queue_indices()
            visible_pairs = [(self._items[idx], self._resolved_items[idx]) for idx in visible_indices]

            existing_keys = [
                self.preview_table.item(r, 1).data(Qt.ItemDataRole.UserRole)
                if self.preview_table.item(r, 1) is not None
                else None
                for r in range(self.preview_table.rowCount())
            ]
            new_keys = [raw["item_key"] for raw, _eff in visible_pairs]
            can_update_in_place = bool(new_keys) and existing_keys == new_keys

            if not can_update_in_place:
                self._thumb_decode_gen += 1
                self._thumb_labels_by_path.clear()
                self._queue_thumb_gen += 1
                self._queue_thumb_labels_by_key.clear()
                self.preview_table.setRowCount(0)
                self.preview_table.setRowCount(len(visible_pairs))

            selected_row = -1
            for i, (raw, eff) in enumerate(visible_pairs):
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
                    fn_item = QTableWidgetItem("")
                    fn_item.setData(Qt.ItemDataRole.UserRole, raw["item_key"])
                    fn_item.setToolTip(fn_tip)
                    self.preview_table.setItem(i, 1, fn_item)
                else:
                    fn_item.setToolTip(fn_tip)

                eff_thumb_status = "Short (Auto)" if is_short else eff["thumb_status"]
                eff_thumb_path = None if is_short else eff.get("thumbnail_path")
                v_path = eff.get("video_path") or raw.get("video_path")
                thumb_sig = (fn_display, fn_tip, eff_thumb_path, eff_thumb_status, v_path, get_language())
                existing_vid_cell = self.preview_table.cellWidget(i, 1) if can_update_in_place else None
                if existing_vid_cell is None or existing_vid_cell.property("ytbs_thumb_sig") != thumb_sig:
                    cell_tip = (
                        f"{fn_tip}\nYouTube Shorts skip custom thumbnail upload on desktop Studio."
                        if is_short
                        else fn_tip
                    )
                    vid_w = self._make_thumb_cell(
                        eff_thumb_path,
                        eff_thumb_status,
                        pending_paths=pending_thumb_paths,
                        filename_text=fn_display,
                        tooltip=cell_tip,
                        video_path=v_path,
                        duration_seconds=raw.get("duration_seconds"),
                        pending_video_tasks=pending_queue_thumb_tasks,
                    )
                    vid_w.setProperty("ytbs_thumb_sig", thumb_sig)
                    self.preview_table.setCellWidget(i, 1, vid_w)

                dur_s = format_duration(raw.get("duration_seconds"))
                sz_base = format_file_size(int(raw["file_size"]))
                sz_item = self.preview_table.item(i, 2) if can_update_in_place else None
                if sz_item is None:
                    sz_item = QTableWidgetItem(sz_base)
                    sz_item.setForeground(QColor(QU_TOKENS["text_secondary"]))
                    self.preview_table.setItem(i, 2, sz_item)
                elif sz_item.text() != sz_base:
                    sz_item.setText(sz_base)

                dur_item = self.preview_table.item(i, 3) if can_update_in_place else None
                if dur_item is None:
                    dur_item = QTableWidgetItem(dur_s)
                    dur_item.setForeground(QColor(QU_TOKENS["text_secondary"]))
                    self.preview_table.setItem(i, 3, dur_item)
                elif dur_item.text() != dur_s:
                    dur_item.setText(dur_s)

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

                # Centered Row quick menu button (column 8)
                existing_menu = self.preview_table.cellWidget(i, 8) if can_update_in_place else None
                if existing_menu is None or existing_menu.property("ytbs_item_key") != raw["item_key"]:
                    menu_wrap = QWidget()
                    menu_wrap.setStyleSheet("background: transparent;")
                    menu_lay = QHBoxLayout(menu_wrap)
                    menu_lay.setContentsMargins(0, 0, 0, 0)
                    menu_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    menu_btn = QPushButton()
                    menu_btn.setObjectName("GhostButton")
                    menu_btn.setIcon(make_icon("more_vert", "#8B95A5", 13))
                    menu_btn.setFixedSize(26, 26)
                    menu_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                    menu_btn.setToolTip(tr("More actions"))
                    menu_btn.clicked.connect(
                        lambda _c=False, k=raw["item_key"], b=menu_btn: self._open_row_context_menu(
                            k, b.mapToGlobal(b.rect().bottomLeft())
                        )
                    )
                    menu_lay.addWidget(menu_btn)
                    menu_wrap.setProperty("ytbs_item_key", raw["item_key"])
                    self.preview_table.setCellWidget(i, 8, menu_wrap)

            if selected_row >= 0:
                sel_model = self.preview_table.selectionModel()
                row_idx = self.preview_table.model().index(selected_row, 0)
                if sel_model is not None and (not can_update_in_place or not sel_model.isRowSelected(selected_row)):
                    sel_model.select(
                        row_idx,
                        QItemSelectionModel.SelectionFlag.ClearAndSelect
                        | QItemSelectionModel.SelectionFlag.Rows,
                    )

            # Populate Grid View when active
            if self._queue_view_mode == "grid" and hasattr(self, "_queue_grid_flow"):
                self._rebuild_queue_grid(visible_pairs, pending_thumb_paths)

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
            self._fit_media_queue_columns()
        finally:
            self.preview_table.setAutoScroll(prev_auto_scroll)
            vbar.setValue(min(prev_v, vbar.maximum()))
            hbar.setValue(min(prev_h, hbar.maximum()))
            self.preview_table.setUpdatesEnabled(True)
            self._updating_ui = False
        if pending_thumb_paths:
            self._schedule_async_thumb_decode(pending_thumb_paths)
        if pending_queue_thumb_tasks:
            self._schedule_async_sched_thumbs(pending_queue_thumb_tasks, scope="queue")

    def _fit_media_queue_columns(self) -> None:
        """Size non-stretch Media Queue columns to fit localized headers, items, and cellWidgets without clipping."""
        tbl = self.preview_table
        fm = tbl.fontMetrics()
        h_fm = tbl.horizontalHeader().fontMetrics()
        mins = {2: 78, 3: 74, 4: 86, 5: 76, 7: 98}
        rows = tbl.rowCount()
        for col, base_min in mins.items():
            hdr_item = tbl.horizontalHeaderItem(col)
            hdr_txt = hdr_item.text() if hdr_item is not None else ""
            w = max(base_min, h_fm.horizontalAdvance(hdr_txt) + 20)
            for r in range(rows):
                cw = tbl.cellWidget(r, col)
                if cw is not None:
                    if cw.layout() is not None:
                        cw.layout().activate()
                    w = max(w, cw.sizeHint().width() + 12)
                it = tbl.item(r, col)
                if it is not None and it.text():
                    w = max(w, fm.horizontalAdvance(it.text()) + 20)
            if tbl.columnWidth(col) != w:
                tbl.setColumnWidth(col, w)

    def _rebuild_queue_grid(
        self,
        visible_pairs: list[tuple[dict[str, Any], dict[str, Any]]],
        pending_thumb_paths: list[str],
    ) -> None:
        while self._queue_grid_flow.count():
            it = self._queue_grid_flow.takeAt(0)
            w = it.widget()
            if w is not None:
                w.deleteLater()
        self._grid_cards.clear()

        self._grid_thumb_gen += 1
        self._grid_thumb_labels_by_key.clear()
        pending_grid_tasks: list[tuple[str, str, str, float | int | None]] = []
        gtw, gth = 184, 74

        for raw, eff in visible_pairs:
            k = raw["item_key"]
            card = MediaGridCard(k)
            card.check_cb.blockSignals(True)
            card.check_cb.setChecked(bool(eff["selected"]))
            card.check_cb.blockSignals(False)
            card.dur_pill.setText(format_duration(raw.get("duration_seconds")))
            card.title_lbl.setText(eff["title"] or raw["filename"])
            card.title_lbl.setToolTip(eff["title"] or raw["filename"])
            card.meta_lbl.setText(format_file_size(int(raw.get("file_size") or 0)))

            st = eff["computed_status"]
            st_lbl = "Ready" if st == "READY" else st.title()
            card.status_badge.set_state(st_lbl, st.lower())
            card.set_focused_state(k == self._focused_item_key)

            is_short = bool(raw.get("is_short", False))
            eff_thumb_status = "Short (Auto)" if is_short else eff["thumb_status"]
            tp = None if is_short else eff.get("thumbnail_path")
            v_path = eff.get("video_path") or raw.get("video_path")

            loaded_pm = QPixmap()
            if tp and Path(tp).is_file():
                cached = self._THUMB_PIXMAP_CACHE.get(tp)
                if cached is not None:
                    if not cached.isNull():
                        loaded_pm = make_rounded_pixmap(cached, gtw, gth, 5.5)
                else:
                    self._grid_thumb_labels_by_key.setdefault(("image", tp), []).append(card.thumb_lbl)
                    pending_grid_tasks.append((tp, "image", tp, None))
            elif v_path:
                vkey = compute_video_frame_cache_key(v_path, raw.get("duration_seconds"))
                cached_v = self._VIDEO_FRAME_THUMB_CACHE.get(vkey)
                if cached_v is not None:
                    if not cached_v.isNull():
                        loaded_pm = make_rounded_pixmap(cached_v, gtw, gth, 5.5)
                else:
                    self._grid_thumb_labels_by_key.setdefault(("video", vkey), []).append(card.thumb_lbl)
                    pending_grid_tasks.append((vkey, "video", v_path, raw.get("duration_seconds")))

            if not loaded_pm.isNull():
                card.thumb_lbl.setPixmap(loaded_pm)
            else:
                card.thumb_lbl.setPixmap(make_video_thumb_placeholder_pixmap(gtw, gth))

            display_status = "Snapshot from Video" if eff_thumb_status == "None" else eff_thumb_status
            card.thumb_source_lbl.setText(tr(display_status))
            card.thumb_source_lbl.setToolTip(tr(display_status))
            if eff_thumb_status == "Ambiguous":
                card.thumb_source_lbl.setStyleSheet(
                    "background: transparent; font-size: 11px; font-weight: 600; color: #F16D75;"
                )
            elif eff_thumb_status == "Override":
                card.thumb_source_lbl.setStyleSheet(
                    "background: transparent; font-size: 11px; font-weight: 600; color: #A5AAFF;"
                )
            elif eff_thumb_status == "Matched":
                card.thumb_source_lbl.setStyleSheet(
                    "background: transparent; font-size: 11px; color: #A3B0C2;"
                )
            else:
                card.thumb_source_lbl.setStyleSheet(
                    "background: transparent; font-size: 11px; color: #8B95A5;"
                )

            card.focused.connect(self._on_grid_card_focused)
            card.toggled.connect(self._toggle_item_selection)
            self._queue_grid_flow.addWidget(card)
            self._grid_cards[k] = card

        if pending_grid_tasks:
            self._schedule_async_sched_thumbs(
                pending_grid_tasks,
                scope="grid",
                thumb_size=(gtw, gth),
                radius=5.5,
            )

    def _on_grid_card_focused(self, item_key: str) -> None:
        item = next((i for i in self._items if i["item_key"] == item_key), None)
        if item is None:
            return
        self._focused_item_key = item_key
        for k, c in self._grid_cards.items():
            c.set_focused_state(k == item_key)
        self._populate_inspector(item)
        self._update_queue_toolbar_state()
        self._update_txt_preview()
        self._update_template_preview()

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
        candidate_rule = {
            "fixed_prefix_01": eff_p1_in,
            "fixed_prefix_02": eff_p2_in,
            "suffix": suffix,
            "remove_text": remove_text,
            "replace_with": replace_with,
            "strip_leading_numbers": bool(strip_leading_numbers),
            "use_regex": bool(use_regex),
        }
        if has_meaningful_rename_rule(candidate_rule):
            self._last_batch_rename_rule = candidate_rule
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
        self._last_batch_rename_rule = None
        self._recompute_and_refresh_tables()
        self._update_template_preview()
        return updated

    def _update_zh_conv_ui_state(self) -> None:
        has_items = bool(self._items)
        has_snapshot = any("_zh_conv_orig" in it for it in self._items)
        if not has_snapshot:
            self._zh_conv_mode = "original"
        self.zh_to_trad_btn.setEnabled(has_items)
        self.zh_to_simp_btn.setEnabled(has_items)
        self.zh_restore_btn.setEnabled(has_snapshot)
        mode_labels = {
            "original": "Original",
            "traditional": "Traditional",
            "simplified": "Simplified",
        }
        self._zh_conv_status_chip.setText(tr(mode_labels.get(self._zh_conv_mode, "Original")))

    def convert_batch_chinese_script(self, target: str) -> int:
        """Convert Video Title and Description for all batch items to 'traditional' or 'simplified'."""
        if not self._items:
            self._notify("Scan a folder with videos first.", True)
            return 0
        eff_by_key = {r["item_key"]: r for r in self._resolved_items}
        converted = 0
        for it in self._items:
            if "_zh_conv_orig" not in it:
                it["_zh_conv_orig"] = {
                    "title": it.get("title"),
                    "description_override": it.get("description_override"),
                }
            cur_title = str(it.get("title") or "")
            new_title = convert_chinese_script(cur_title, target)
            if new_title != cur_title:
                it["title"] = new_title

            eff = eff_by_key.get(it["item_key"])
            cur_desc = it.get("description_override")
            if cur_desc is None or not str(cur_desc).strip():
                cur_desc = (eff or {}).get("description") or ""
            cur_desc_str = str(cur_desc)
            if cur_desc_str:
                it["description_override"] = convert_chinese_script(cur_desc_str, target)
            converted += 1

        self._zh_conv_mode = target
        self._recompute_and_refresh_tables()
        label = "Traditional Chinese" if target == "traditional" else "Simplified Chinese"
        self._notify(f"Converted titles and descriptions for {converted} video(s) to {label}.")
        return converted

    def restore_batch_chinese_script(self) -> int:
        """Restore Video Title and Description for all converted items to their original pre-conversion state."""
        restored = 0
        for it in self._items:
            snap = it.pop("_zh_conv_orig", None)
            if not isinstance(snap, dict):
                continue
            it["title"] = snap.get("title")
            it["description_override"] = snap.get("description_override")
            restored += 1

        self._zh_conv_mode = "original"
        self._recompute_and_refresh_tables()
        if restored:
            self._notify(f"Restored original titles and descriptions for {restored} video(s).")
        return restored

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
        if self._updating_ui or row < 0 or row >= self.preview_table.rowCount():
            return
        fn_item = self.preview_table.item(row, 1)
        item_key = str(fn_item.data(Qt.ItemDataRole.UserRole) or "") if fn_item is not None else ""
        item = next((i for i in self._items if i["item_key"] == item_key), None)
        if item is None:
            return
        self._focused_item_key = item["item_key"]
        self._populate_inspector(item)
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
                self.insp_reset_all_btn,
            ):
                w.setEnabled(enabled)

            if item is None:
                self._inspector_stack.setCurrentIndex(0)
                self._inspector_filename.setText(tr("No video selected"))
                self._inspector_selected_pill.setText(tr("No selection"))
                self._inspector_override_badge.setVisible(False)
                self._loaded_inspector_video_key = ""
                if hasattr(self, "insp_video_player"):
                    self.insp_video_player.clear()
                if hasattr(self, "_insp_thumb_large_img"):
                    self._insp_thumb_large_img.setPixmap(QPixmap())
                    self._insp_thumb_large_img.setText(tr("No Thumbnail"))
                if hasattr(self, "_insp_path_lbl"):
                    self._insp_path_lbl.setText("—")
                self.insp_title_edit.setMaxLength(MAX_YOUTUBE_TITLE_CHARS)
                self.insp_title_edit.clear()
                self._update_insp_title_counter("")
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
            self._inspector_filename.setText(str(item["filename"]))
            sel_count = sum(1 for r in self._resolved_items if r.get("selected", True))
            self._inspector_selected_pill.setText(tr(f"{sel_count} selected"))
            short_meta = ""
            if item.get("is_short"):
                dims = (
                    f" ({item['width']}×{item['height']})"
                    if item.get("width") and item.get("height")
                    else ""
                )
                short_meta = f" · YouTube Short{dims}"
            dur_s = format_duration(item.get("duration_seconds"))
            dur_meta = f" · {dur_s}" if dur_s != "—" else ""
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
                tr(f"{format_file_size(int(item.get('file_size') or 0))}{dur_meta}{short_meta}{ch_meta}")
            )
            if hasattr(self, "_insp_path_lbl"):
                self._insp_path_lbl.setText(str(item.get("video_path") or "—"))
            raw_title = str(item.get("title") or "")
            target_max_len = max(MAX_YOUTUBE_TITLE_CHARS, len(raw_title))
            if self.insp_title_edit.maxLength() != target_max_len:
                self.insp_title_edit.setMaxLength(target_max_len)
            if not self.insp_title_edit.hasFocus() and self.insp_title_edit.text() != raw_title:
                self.insp_title_edit.setText(raw_title)
            self._update_insp_title_counter(self.insp_title_edit.text())
            self.insp_allow_dup_cb.setChecked(bool(item.get("allow_reupload", False)))
            self.insp_allow_dup_cb.setVisible(
                bool(
                    item.get("uploaded_on_channel")
                    or item.get("queued_on_channel")
                    or item.get("duplicate_in_folder")
                    or (eff and eff.get("is_duplicate"))
                )
            )

            # Sync embedded desktop video preview player (only reload when focused video changes; wait for Play click)
            if hasattr(self, "insp_video_player"):
                self._suppress_insp_autoplay_once = False
                item_key = str(item.get("item_key") or "")
                if self._loaded_inspector_video_key != item_key:
                    self._loaded_inspector_video_key = item_key
                    self.insp_video_player.load_video(
                        str(item.get("video_path") or ""),
                        is_missing=not bool(item.get("video_path")),
                        autoplay=False,
                        width=item.get("width"),
                        height=item.get("height"),
                    )

            # Thumbnail preview (scaled via QImageReader so 4K/8K thumbnails never freeze low-end PCs)
            tp = (item.get("thumbnail_override") or item.get("matched_thumbnail") or "").strip()
            if tp and Path(tp).is_file():
                pm = self._load_inspector_thumb_pixmap(tp)
                if not pm.isNull():
                    if hasattr(self, "_insp_thumb_large_img"):
                        self._insp_thumb_large_img.setPixmap(pm)
                else:
                    if hasattr(self, "_insp_thumb_large_img"):
                        self._insp_thumb_large_img.setPixmap(QPixmap())
                        self._insp_thumb_large_img.setText(Path(tp).name)
            else:
                if hasattr(self, "_insp_thumb_large_img"):
                    self._insp_thumb_large_img.setPixmap(QPixmap())
                    self._insp_thumb_large_img.setText(tr("No Thumbnail"))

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

    def _update_insp_title_counter(self, text: str) -> None:
        title_len = len(str(text or ""))
        self._insp_title_counter_label.setText(tr(f"{title_len} / {MAX_YOUTUBE_TITLE_CHARS} chars"))
        if title_len > MAX_YOUTUBE_TITLE_CHARS:
            self._insp_title_counter_label.setStyleSheet("font-size: 11px; font-weight: 700; color: #F16D75;")
        elif title_len >= 90:
            self._insp_title_counter_label.setStyleSheet("font-size: 11px; font-weight: 600; color: #F0AD55;")
        else:
            self._insp_title_counter_label.setStyleSheet("font-size: 11px; color: #8B95A5;")

    def _on_inspector_edited(self) -> None:
        if self._updating_ui or not self._focused_item_key:
            return
        item = next((i for i in self._items if i["item_key"] == self._focused_item_key), None)
        if item is None:
            return
        edited_title = self.insp_title_edit.text()
        if (
            len(edited_title) <= MAX_YOUTUBE_TITLE_CHARS
            and self.insp_title_edit.maxLength() != MAX_YOUTUBE_TITLE_CHARS
        ):
            self.insp_title_edit.setMaxLength(MAX_YOUTUBE_TITLE_CHARS)
        item["title"] = edited_title
        self._update_insp_title_counter(edited_title)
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
        self._update_batch_setting_tile_summaries()
        self._update_sticky_review()

    def _on_altered_content_changed(self) -> None:
        if self._updating_ui:
            return
        self._update_batch_setting_tile_summaries()
        self._update_sticky_review()

    def _update_sticky_review(self) -> None:
        cfg = self.current_config()
        ch = self._current_channel_record()
        selected_cnt = sum(1 for r in self._resolved_items if r["selected"])
        aud_label = "Made for Kids" if cfg.audience == "made_for_kids" else "Not Made for Kids"
        if not cfg.playlist_names:
            pl_label = "None"
        elif len(cfg.playlist_names) == 1:
            pl_label = cfg.playlist_names[0]
        else:
            pl_label = f"{cfg.playlist_names[0]} (+{len(cfg.playlist_names) - 1})"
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

        # Compute jump target for first blocking issue
        self._first_blocking_target = None
        for r in self._resolved_items:
            if not r.get("selected"):
                continue
            errs = r.get("errors") or []
            if errs:
                joined = " ".join(errs).lower()
                tab_idx = 1 if "thumbnail" in joined else (2 if "srt" in joined else 0)
                self._first_blocking_target = (str(r["item_key"]), tab_idx)
                break
            if r.get("is_duplicate") and not r.get("allow_reupload"):
                self._first_blocking_target = (str(r["item_key"]), 3)
                break
        if self._first_blocking_target is None and blocking and cfg.visibility == "scheduled":
            self._first_blocking_target = (None, 0)

        # Update 3-step Stepper status indicators
        prepare_has_items = selected_cnt > 0 and ch is not None
        prepare_item_blocked = self._first_blocking_target is not None and self._first_blocking_target[0] is not None
        if prepare_item_blocked:
            self.stepper_bar.set_step_state(0, "error")
        elif prepare_has_items:
            self.stepper_bar.set_step_state(0, "completed")
        else:
            self.stepper_bar.set_step_state(0, "active" if self._current_step == 0 else "pending")

        if cfg.visibility == "scheduled" and blocking and not prepare_item_blocked and prepare_has_items:
            self.stepper_bar.set_step_state(1, "error")
        elif ok:
            self.stepper_bar.set_step_state(1, "completed")
        else:
            self.stepper_bar.set_step_state(1, "active" if self._current_step == 1 else "pending")

        if is_running:
            self.stepper_bar.set_step_state(2, "active")
        elif self._active_task_ids and not self._batch_stopped_by_user:
            self.stepper_bar.set_step_state(2, "completed")
        else:
            self.stepper_bar.set_step_state(2, "active" if self._current_step == 2 else "pending")

        if blocking:
            self.review_validation_label.setStyleSheet("font-size: 11px; color: #F16D75;")
            self.review_validation_label.setCursor(
                Qt.CursorShape.PointingHandCursor
                if self._first_blocking_target is not None
                else Qt.CursorShape.ArrowCursor
            )
            preview = " · ".join(blocking[:2])
            if len(blocking) > 2:
                preview += f" (+{len(blocking) - 2} more)"
            self.review_validation_label.setText(tr(f"Blocked: {preview}"))
            self.review_validation_label.setToolTip("\n".join(blocking))
            if not is_running:
                self._readiness_badge.set_status("Incomplete", "incomplete")
        elif warnings:
            self.review_validation_label.setCursor(Qt.CursorShape.ArrowCursor)
            self.review_validation_label.setStyleSheet("font-size: 11px; color: #F0AD55;")
            self.review_validation_label.setText(tr(f"Ready with warnings: {' · '.join(warnings[:2])}"))
            self.review_validation_label.setToolTip("\n".join(warnings))
            if not is_running:
                self._readiness_badge.set_status("Ready · Warnings", "warning")
        else:
            self.review_validation_label.setCursor(Qt.CursorShape.ArrowCursor)
            self.review_validation_label.setStyleSheet("font-size: 11px; color: #38C998;")
            self.review_validation_label.setText(tr("All batch validations passed — ready to upload."))
            self.review_validation_label.setToolTip("")
            if not is_running:
                self._readiness_badge.set_status("Ready", "ready")

        if hasattr(self, "reuse_details_btn"):
            self.reuse_details_btn.setEnabled(not self._submitting and not is_running)
        if hasattr(self, "header_save_draft_btn"):
            self.header_save_draft_btn.setEnabled(not self._submitting and not is_running)
        self.continue_schedule_btn.setEnabled(not is_running)
        self.send_to_queue_btn.setEnabled(ok and not self._submitting and not is_running)
        self.start_batch_btn.setEnabled(ok and not self._submitting and not is_running)
        if cfg.auto_upload_enabled and getattr(self, "_current_step", 0) == 1:
            self.start_batch_btn.setText(tr("Schedule Auto-Upload"))
            self.start_batch_btn.setIcon(make_icon("clock", "#FFFFFF", 14))
        else:
            self.start_batch_btn.setText(tr("Start Batch Upload"))
            self.start_batch_btn.setIcon(make_icon("play", "#FFFFFF", 14))
        self.stop_batch_btn.setEnabled(is_running and self._active_batch_run_id != "submitting")
        self.stop_batch_btn.setVisible(is_running)
        self.cancel_batch_btn.setEnabled(is_running)

    # --- Batch Presets, Reuse Details & Draft Persistence ---
    def _count_item_overrides(self) -> int:
        cnt = 0
        for it in self._items:
            if any(
                it.get(k) not in (None, "", False)
                for k in (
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
                )
            ):
                cnt += 1
        return cnt

    def _build_draft_config_json(
        self,
        cfg: QuickBatchConfig,
        *,
        kind: str = "draft",
        schedule_date_strategy: str = "fixed_dates",
        auto_upload_strategy: str = "off",
        auto_upload_local_time: str = "",
    ) -> dict[str, Any]:
        span_days = 2
        sd_q = QDate.fromString(str(cfg.start_date or ""), "yyyy-MM-dd")
        ed_q = QDate.fromString(str(cfg.end_date or ""), "yyyy-MM-dd")
        if sd_q.isValid() and ed_q.isValid() and ed_q >= sd_q:
            span_days = max(0, sd_q.daysTo(ed_q))

        if kind == "preset":
            eff_sched_strategy = schedule_date_strategy or "relative_tomorrow"
            start_offset = 0 if eff_sched_strategy == "relative_today" else 1
            if auto_upload_strategy in ("daily_time", "next_day_time") and auto_upload_local_time:
                auto_preset: dict[str, Any] = {
                    "mode": auto_upload_strategy,
                    "local_time": auto_upload_local_time,
                }
            else:
                auto_preset = {"mode": "off", "local_time": ""}
        else:
            eff_sched_strategy = "fixed_dates"
            start_offset = 0
            auto_preset = {"mode": "off", "local_time": ""}

        return {
            "folder_path": "" if kind == "preset" else cfg.folder_path,
            "channel_id": cfg.channel_id,
            "description_mode": cfg.description_mode,
            "template_id": cfg.template_id,
            "playlist_name": cfg.playlist_name,
            "playlist_names": list(cfg.playlist_names),
            "audience": cfg.audience,
            "tags": list(cfg.tags),
            "subtitle_enabled": cfg.subtitle_enabled,
            "subtitle_required": cfg.subtitle_required,
            "default_subtitle_language": cfg.default_subtitle_language,
            "visibility": cfg.visibility,
            "schedule_mode": cfg.schedule_mode,
            "start_date": cfg.start_date,
            "end_date": cfg.end_date,
            "schedule_date_strategy": eff_sched_strategy,
            "schedule_start_offset_days": start_offset,
            "schedule_span_days": span_days,
            "specific_dates": list(cfg.specific_dates),
            "first_time": cfg.first_time,
            "interval_minutes": cfg.interval_minutes,
            "max_per_day": cfg.max_per_day,
            "window_start": cfg.window_start,
            "window_end": cfg.window_end,
            "timezone": cfg.timezone,
            "set_as_premiere": bool(cfg.set_as_premiere),
            "altered_content": cfg.altered_content,
            "auto_upload_enabled": bool(cfg.auto_upload_enabled) if kind != "preset" else (auto_upload_strategy != "off"),
            "auto_upload_at_utc": cfg.auto_upload_at_utc if (kind != "preset" and cfg.auto_upload_enabled) else None,
            "auto_upload_timezone": cfg.auto_upload_timezone if cfg.auto_upload_enabled else "",
            "auto_upload_preset": auto_preset,
            "batch_rename_rule": dict(self._last_batch_rename_rule) if has_meaningful_rename_rule(self._last_batch_rename_rule) else None,
            "chinese_script_mode": str(self._zh_conv_mode or "original"),
            "cooldown_min_sec": cfg.cooldown_min_sec,
            "cooldown_max_sec": cfg.cooldown_max_sec,
        }

    def _build_draft_items_json(self) -> list[dict[str, Any]]:
        return [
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

    def _save_preset_or_draft_payload(self, meta: dict[str, Any]) -> dict[str, Any] | None:
        cfg = self.current_config()
        kind = "preset" if meta.get("kind") == "preset" else "draft"
        config_json = self._build_draft_config_json(
            cfg,
            kind=kind,
            schedule_date_strategy=str(meta.get("schedule_date_strategy") or "relative_tomorrow"),
            auto_upload_strategy=str(meta.get("auto_upload_strategy") or "off"),
            auto_upload_local_time=str(meta.get("auto_upload_local_time") or ""),
        )
        items_json = [] if kind == "preset" else self._build_draft_items_json()
        payload = {
            "id": meta.get("id") or None,
            "kind": kind,
            "name": str(meta.get("name") or "").strip(),
            "category": str(meta.get("category") or "").strip(),
            "notes": str(meta.get("notes") or "").strip(),
            "is_pinned": bool(meta.get("is_pinned", False)),
            "folder_path": "" if kind == "preset" else cfg.folder_path,
            "channel_id": cfg.channel_id or None,
            "config_json": config_json,
            "items_json": items_json,
            "status": "draft",
        }
        try:
            rec = self._core.call("SAVE_QUICK_UPLOAD_DRAFT", payload)
            if kind == "preset":
                self._active_preset_id = str(rec["id"])
                self._active_preset_name = str(rec.get("name") or "")
                self._notify(tr(f"Saved Batch Preset '{rec['name']}'."))
            else:
                self._active_draft_id = str(rec["id"])
                self._active_draft_name = str(rec.get("name") or "")
                self._notify(tr(f"Saved Session Draft '{rec['name']}'."))
            self._update_active_preset_badge()
            self._reload_drafts_combo()
            return rec
        except Exception as exc:
            self._notify(f"Failed saving {kind}: {exc}", True)
            return None

    def _open_save_preset_dialog(self, default_kind: str = "preset") -> None:
        cfg = self.current_config()
        active_preset_rec = (
            next((d for d in self._drafts if str(d.get("id")) == str(self._active_preset_id)), None)
            if self._active_preset_id
            else None
        )
        active_draft_rec = (
            next((d for d in self._drafts if str(d.get("id")) == str(self._active_draft_id)), None)
            if self._active_draft_id
            else None
        )
        dlg = SavePresetDialog(
            cfg=cfg,
            channel_name=cfg.channel_name,
            template_name=cfg.template_name,
            rename_rule=self._last_batch_rename_rule,
            chinese_script_mode=self._zh_conv_mode,
            items_count=len(self._items),
            overrides_count=self._count_item_overrides(),
            active_preset=active_preset_rec,
            active_draft=active_draft_rec,
            default_kind=default_kind,
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._save_preset_or_draft_payload(dlg.result_payload())

    def _save_draft(self) -> None:
        """Backward-compatible entry point opening the Save Preset / Draft dialog."""
        self._open_save_preset_dialog(default_kind="preset")

    def _open_reuse_details_dialog(self) -> None:
        self._reload_drafts_combo()
        try:
            hist_res = self._core.call("GET_UPLOAD_HISTORY", {"limit": 50})
            history_tasks = list((hist_res or {}).get("tasks") or [])
        except Exception:
            history_tasks = []

        cur_cid = str(self.channel_combo.currentData() or "")
        cur_playlists = [str(p.get("title") or "") for p in self._playlists]

        def _do_delete(did: str) -> bool:
            try:
                self._core.call("DELETE_QUICK_UPLOAD_DRAFT", {"id": did})
                if self._active_draft_id == did:
                    self._active_draft_id = None
                    self._active_draft_name = ""
                if self._active_preset_id == did:
                    self._active_preset_id = None
                    self._active_preset_name = ""
                self._update_active_preset_badge()
                self._reload_drafts_combo()
                return True
            except Exception as exc:
                self._notify(f"Delete failed: {exc}", True)
                return False

        def _do_pin(did: str, pinned: bool) -> dict[str, Any] | None:
            try:
                rec = self._core.call(
                    "TOGGLE_QUICK_UPLOAD_DRAFT_PIN", {"id": did, "is_pinned": bool(pinned)}
                )
                self._reload_drafts_combo()
                return rec
            except Exception as exc:
                self._notify(f"Pin toggle failed: {exc}", True)
                return None

        dlg = ReuseDetailsDialog(
            drafts=self._drafts,
            history_tasks=history_tasks,
            channels=self._channels,
            description_templates=self._description_templates,
            current_channel_id=cur_cid,
            current_channel_playlists=cur_playlists,
            has_scanned_videos=bool(self._items),
            on_delete_draft=_do_delete,
            on_toggle_pin=_do_pin,
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        rec = dlg.selected_record()
        if not rec:
            return
        src_kind = dlg.selected_source_kind()
        cfg_data = dlg.selected_config()
        sections = dlg.selected_sections()
        try:
            items_saved = (
                json.loads(str(rec.get("items_json") or "[]"))
                if src_kind == "draft" and "folder_items" in sections
                else []
            )
        except Exception:
            items_saved = []

        self.apply_reuse_config(
            cfg_data,
            sections=sections,
            items_saved=items_saved,
            tag_merge_mode=dlg.tag_merge_mode(),
            source_kind=src_kind,
            source_record=rec,
            save_history_desc_as_template=dlg.save_history_desc_as_template(),
            history_desc_mode=dlg.history_description_mode(),
        )
        if src_kind in ("preset", "draft") and rec.get("id"):
            try:
                self._core.call("MARK_QUICK_UPLOAD_DRAFT_USED", {"id": str(rec["id"])})
                self._reload_drafts_combo()
            except Exception:
                pass

    def _load_selected_draft(self) -> None:
        self._open_reuse_details_dialog()

    def apply_reuse_config(
        self,
        cfg_data: dict[str, Any],
        *,
        sections: set[str],
        items_saved: list[dict[str, Any]] | None = None,
        tag_merge_mode: str = "replace",
        source_kind: str = "preset",
        source_record: dict[str, Any] | None = None,
        save_history_desc_as_template: bool = False,
        history_desc_mode: str = "auto",
    ) -> None:
        """Selectively apply a Preset, Session Draft, or Recent Upload config onto Batch Upload."""
        rec = source_record or {}
        items_list = list(items_saved or [])

        # 1. Folder & items (ONLY for Session Drafts with folder_items selected)
        if "folder_items" in sections and source_kind == "draft":
            folder = str(cfg_data.get("folder_path") or rec.get("folder_path") or "")
            if folder and Path(folder).is_dir():
                self.folder_path_edit.setText(folder)
                self.scan_folder(folder)

        # 2. Channel
        if "channel" in sections:
            cid = str(cfg_data.get("channel_id") or rec.get("channel_id") or "")
            if cid:
                self._updating_ui = True
                try:
                    idx = self.channel_combo.findData(cid)
                    if idx >= 0:
                        self.channel_combo.setCurrentIndex(idx)
                finally:
                    self._updating_ui = False
                if self.channel_combo.currentData():
                    self._load_channel_context(str(self.channel_combo.currentData()), apply_defaults=False)

        self._updating_ui = True
        try:
            # 3. Description
            if "description" in sections:
                if source_kind == "history":
                    h_tpl_id = str(cfg_data.get("template_id") or "").strip()
                    h_desc = str(cfg_data.get("history_description_text") or "").strip()
                    idx_tpl = self.template_combo.findData(h_tpl_id) if h_tpl_id else -1
                    use_tpl = (
                        bool(h_tpl_id)
                        and idx_tpl >= 0
                        and history_desc_mode in ("template", "auto")
                    )
                    if use_tpl:
                        self.desc_mode_template.setChecked(True)
                        self._txt_panel.setVisible(False)
                        self._tpl_panel.setVisible(True)
                        self.template_combo.setCurrentIndex(idx_tpl)
                    elif h_desc and save_history_desc_as_template:
                        base_name = str(rec.get("title") or "Reused")[:40].strip()
                        tpl_name = f"Reused — {base_name}"
                        try:
                            new_tpl = self._core.call(
                                "CREATE_DESCRIPTION_TEMPLATE",
                                {
                                    "name": tpl_name,
                                    "category": "Reused",
                                    "content": h_desc,
                                    "channel_id": str(self.channel_combo.currentData() or "") or None,
                                },
                            )
                            self._description_templates.append(new_tpl)
                            scope = "Channel" if new_tpl.get("channel_id") else "Global"
                            self.template_combo.addItem(f"{new_tpl['name']} ({scope})", new_tpl["id"])
                            idx_t = self.template_combo.findData(new_tpl["id"])
                            if idx_t >= 0:
                                self.template_combo.setCurrentIndex(idx_t)
                            self.desc_mode_template.setChecked(True)
                            self._txt_panel.setVisible(False)
                            self._tpl_panel.setVisible(True)
                        except Exception:
                            for it in self._items:
                                it["description_override"] = h_desc
                    elif h_desc:
                        for it in self._items:
                            it["description_override"] = h_desc
                    else:
                        self.desc_mode_none.setChecked(True)
                        self._txt_panel.setVisible(False)
                        self._tpl_panel.setVisible(False)
                else:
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

            # 4. Playlists
            if "playlists" in sections:
                pl_names = self._normalize_playlist_names(
                    cfg_data.get("playlist_names") or cfg_data.get("playlist_name") or []
                )
                self._populate_playlists_combo(pl_names, filter_query="")
                if pl_names and len(self._selected_playlists) < len(pl_names):
                    # Preserve reused playlists even if current channel cache hasn't synced them yet
                    self._selected_playlists = list(pl_names)
                self._update_playlist_preview_chip()

            # 5. Audience, Subtitles & AI Disclosure
            if "audience_subtitles_ai" in sections:
                aud = str(cfg_data.get("audience") or "not_made_for_kids")
                if aud == "made_for_kids":
                    self.audience_made_kids.setChecked(True)
                else:
                    self.audience_not_kids.setChecked(True)

                self.subtitles_enabled_cb.setChecked(bool(cfg_data.get("subtitle_enabled", False)))
                self._draft_subtitle_required = bool(cfg_data.get("subtitle_required", False))
                self._draft_default_subtitle_language = str(cfg_data.get("default_subtitle_language") or "")
                if hasattr(self, "altered_content_combo"):
                    ac_val = str(cfg_data.get("altered_content") or "unset").lower()
                    idx_ac = self.altered_content_combo.findData(
                        ac_val if ac_val in ("yes", "no") else "unset"
                    )
                    self.altered_content_combo.setCurrentIndex(max(0, idx_ac))

            # 6. Tags
            if "tags" in sections:
                incoming_tags = [str(x).strip() for x in (cfg_data.get("tags") or []) if str(x).strip()]
                if tag_merge_mode == "append":
                    seen = {t.lower() for t in self._tags}
                    for tg in incoming_tags:
                        if tg.lower() not in seen:
                            seen.add(tg.lower())
                            self._tags.append(tg)
                else:
                    self._tags = incoming_tags
                self._rebuild_tag_chips()

            # 7. Visibility & Schedule Strategy
            if "visibility_schedule" in sections:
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
                if hasattr(self, "schedule_monthly_calendar"):
                    self.schedule_monthly_calendar.setVisible(is_sched)
                if hasattr(self, "_schedule_right_stack"):
                    self._schedule_right_stack.setCurrentIndex(1 if is_sched else 0)

                if "schedule_mode" in cfg_data or source_kind != "history":
                    smode = str(cfg_data.get("schedule_mode") or "multi_day")
                    if smode == "same_day":
                        self.sched_mode_same_day.setChecked(True)
                    elif smode == "specific_dates":
                        self.sched_mode_specific.setChecked(True)
                    else:
                        self.sched_mode_multi_day.setChecked(True)

                today_py = date.today()
                today_q = QDate.currentDate()
                if (
                    cfg_data.get("schedule_date_strategy")
                    or cfg_data.get("start_date")
                    or cfg_data.get("end_date")
                ):
                    sd_py, ed_py = resolve_relative_schedule_dates(cfg_data, today_py)
                    sd_q = QDate(sd_py.year, sd_py.month, sd_py.day)
                    ed_q = QDate(ed_py.year, ed_py.month, ed_py.day)
                    self.sched_start_date.setMinimumDate(today_q)
                    self.sched_start_date.setDate(sd_q)
                    self._user_edited_schedule_dates = True
                    self.sched_end_date.setMinimumDate(today_q)
                    self.sched_end_date.setDate(ed_q)

                if "specific_dates" in cfg_data:
                    self._specific_dates = list(cfg_data.get("specific_dates") or [])
                    self._rebuild_specific_dates_list()

                if cfg_data.get("first_time"):
                    ft = QTime.fromString(str(cfg_data.get("first_time")), "HH:mm")
                    if ft.isValid():
                        self.sched_first_time.setTime(ft)
                if cfg_data.get("interval_minutes") is not None:
                    iv = max(1, int(cfg_data.get("interval_minutes") or 120))
                    self.sched_interval_hours.setValue(iv // 60)
                    self.sched_interval_mins.setValue(iv % 60)
                if cfg_data.get("max_per_day") is not None:
                    self.sched_max_per_day.setValue(max(1, int(cfg_data.get("max_per_day") or 4)))
                if cfg_data.get("window_start"):
                    ws = QTime.fromString(str(cfg_data.get("window_start")), "HH:mm")
                    if ws.isValid():
                        self.sched_window_start.setTime(ws)
                if cfg_data.get("window_end"):
                    we = QTime.fromString(str(cfg_data.get("window_end")), "HH:mm")
                    if we.isValid():
                        self.sched_window_end.setTime(we)
                tz = str(cfg_data.get("timezone") or "")
                if tz:
                    self.sched_timezone_combo.set_timezone_value(tz)
                self.set_as_premiere_cb.setChecked(bool(cfg_data.get("set_as_premiere", False)))

            # 8. Auto-Upload & Cooldown
            if "auto_upload_cooldown" in sections:
                if "cooldown_min_sec" in cfg_data:
                    self.cooldown_min_spin.setValue(max(0, int(cfg_data.get("cooldown_min_sec") or 0)))
                if "cooldown_max_sec" in cfg_data:
                    self.cooldown_max_spin.setValue(max(0, int(cfg_data.get("cooldown_max_sec") or 0)))
                if hasattr(self, "auto_upload_enable_cb") and source_kind != "history":
                    au_enabled, au_local_dt = resolve_preset_auto_upload_local(
                        cfg_data, datetime.now().astimezone()
                    )
                    self.auto_upload_enable_cb.setChecked(bool(au_enabled))
                    if hasattr(self, "_auto_upload_body"):
                        self._auto_upload_body.setVisible(bool(au_enabled))
                    if au_enabled and au_local_dt is not None:
                        self.auto_upload_date.setDate(
                            QDate(au_local_dt.year, au_local_dt.month, au_local_dt.day)
                        )
                        self.auto_upload_time.setTime(
                            QTime(au_local_dt.hour, au_local_dt.minute)
                        )

            # 9. Per-video overrides (Session Drafts only)
            if "folder_items" in sections and source_kind == "draft" and items_list:
                saved_by_key = {str(x.get("item_key")): x for x in items_list}
                order_keys = [str(x.get("item_key")) for x in items_list]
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

        # 10. Batch Title Rename & Chinese Script (runs outside _updating_ui so previews/state sync)
        if "title_rules" in sections and source_kind != "history":
            rule = cfg_data.get("batch_rename_rule")
            if has_meaningful_rename_rule(rule):
                self._last_batch_rename_rule = dict(rule)
                if self._items and "folder_items" not in sections:
                    self.apply_batch_rename(
                        fixed_prefix_01=str(rule.get("fixed_prefix_01") or ""),
                        fixed_prefix_02=str(rule.get("fixed_prefix_02") or ""),
                        prefix=str(rule.get("prefix") or ""),
                        suffix=str(rule.get("suffix") or ""),
                        remove_text=str(rule.get("remove_text") or ""),
                        replace_with=str(rule.get("replace_with") or ""),
                        strip_leading_numbers=bool(rule.get("strip_leading_numbers", False)),
                        use_regex=bool(rule.get("use_regex", False)),
                        selected_only=False,
                    )
            zh_mode = str(cfg_data.get("chinese_script_mode") or "original")
            if zh_mode in ("traditional", "simplified") and self._items and "folder_items" not in sections:
                self.convert_batch_chinese_script(zh_mode)

        # Active tracking badges (never set _active_draft_id from a preset!)
        if source_kind == "preset" and rec.get("id"):
            self._active_preset_id = str(rec["id"])
            self._active_preset_name = str(rec.get("name") or "")
            self._active_draft_id = None
            self._active_draft_name = ""
        elif source_kind == "draft" and rec.get("id"):
            self._active_draft_id = str(rec["id"])
            self._active_draft_name = str(rec.get("name") or "")
            self._active_preset_id = None
            self._active_preset_name = ""
        self._update_active_preset_badge()

        # Refresh all derived UI
        self._on_schedule_config_changed()
        if self.vis_schedule.isChecked() and hasattr(self, "schedule_monthly_calendar"):
            self._refresh_schedule_monthly_calendar()
        self._refresh_auto_upload_status()
        self._update_txt_preview()
        self._update_template_preview()
        self._update_zh_conv_ui_state()
        self._update_batch_setting_tile_summaries()
        self._recompute_and_refresh_tables()

        src_label = (
            tr("Batch Preset")
            if source_kind == "preset"
            else (tr("Session Draft") if source_kind == "draft" else tr("Recent Upload"))
        )
        src_name = str(rec.get("name") or rec.get("title") or "Selected")
        self._notify(tr(f"Applied {src_label} '{src_name}' ({len(sections)} section(s))."))

    def load_draft_by_id(self, draft_id: str) -> None:
        try:
            rec = self._core.call("GET_QUICK_UPLOAD_DRAFT", {"id": draft_id})
        except Exception as exc:
            self._notify(f"Could not load draft: {exc}", True)
            return

        cfg_data = json.loads(str(rec.get("config_json") or "{}"))
        items_saved = json.loads(str(rec.get("items_json") or "[]"))
        kind = "preset" if str(rec.get("kind") or "draft") == "preset" else "draft"
        sections = {
            "channel",
            "title_rules",
            "description",
            "playlists",
            "tags",
            "audience_subtitles_ai",
            "visibility_schedule",
            "auto_upload_cooldown",
        }
        if kind == "draft":
            sections.add("folder_items")
        self.apply_reuse_config(
            cfg_data,
            sections=sections,
            items_saved=items_saved,
            source_kind=kind,
            source_record=rec,
        )

    def _delete_selected_draft(self) -> None:
        self._open_reuse_details_dialog()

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
                    "playlist_names": list(cfg.playlist_names) if cfg.playlist_names else None,
                    "subtitle_enabled": eff["subtitle_enabled"],
                    "subtitle_path": eff["subtitle_path"],
                    "subtitle_language": eff["subtitle_language"],
                    "visibility": cfg.visibility,
                    "scheduled_publish_utc": srow["utc_rfc3339"] if srow else None,
                    "scheduled_timezone": str(srow.get("timezone") or cfg.timezone) if srow else cfg.timezone,
                    "scheduled_local_datetime": srow["local_datetime"] if srow else None,
                    "set_as_premiere": bool(cfg.visibility == "scheduled" and cfg.set_as_premiere),
                    "altered_content": cfg.altered_content,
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
            "auto_upload_enabled": bool(cfg.auto_upload_enabled),
            "auto_upload_at_utc": cfg.auto_upload_at_utc if cfg.auto_upload_enabled else None,
            "auto_upload_timezone": cfg.auto_upload_timezone if cfg.auto_upload_enabled else None,
            "cooldown_min_sec": float(cfg.cooldown_min_sec),
            "cooldown_max_sec": float(cfg.cooldown_max_sec),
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

        if cfg.auto_upload_enabled:
            self._submitting = True
            self.send_to_queue_btn.setEnabled(False)
            self.start_batch_btn.setEnabled(False)

            def _on_auto_submitted(sub_cfg: QuickBatchConfig, tasks: list[dict[str, Any]]) -> None:
                local_txt = sub_cfg.auto_upload_at_utc or ""
                try:
                    if local_txt:
                        local_txt = (
                            datetime.fromisoformat(local_txt.replace("Z", "+00:00"))
                            .astimezone()
                            .strftime("%Y-%m-%d %H:%M")
                        )
                except Exception:
                    pass
                self._batch_status_badge.set_status(f"Scheduled ({len(tasks)})", "queued")
                self._refresh_channel_duplicates_for_current_items(sub_cfg.channel_id)
                self._recompute_and_refresh_tables()
                self._notify(
                    tr(f"Scheduled {len(tasks)} video(s) for Auto-Upload at {local_txt}.")
                )
                if self._open_page is not None:
                    self._open_page("upload_queue")

            def _on_auto_done() -> None:
                self._submitting = False
                self._update_sticky_review()

            self._submit_batch_to_core_async(
                on_submitted=_on_auto_submitted, on_finished=_on_auto_done
            )
            return

        self._submitting = True
        self._batch_stopped_by_user = False
        self._active_batch_run_id = "submitting"
        self._batch_started_at = time.monotonic()
        self._elapsed_timer.start()
        if hasattr(self, "live_activity_feed"):
            self.live_activity_feed.clear_events()
            self.live_activity_feed.add_event(
                datetime.now().strftime("%H:%M:%S"),
                tr(f"Submitting batch ({len(selected_items)} video(s)) to Rust Core…"),
                "info",
            )
        self.set_step(2)
        self._set_upload_freeze_state(True)
        self._update_sticky_review()

        def _on_submitted(sub_cfg: QuickBatchConfig, tasks: list[dict[str, Any]]) -> None:
            self._active_task_ids = [str(t["id"]) for t in tasks]
            self._task_rows = {str(t["id"]): t for t in tasks}
            self.progress_panel.setVisible(True)
            self.bottom_progress_container.setVisible(True)
            self._batch_status_badge.set_status(f"Uploading ({len(tasks)})", "uploading")
            self._readiness_badge.set_status("Uploading", "uploading")
            if hasattr(self, "live_activity_feed"):
                self.live_activity_feed.add_event(
                    datetime.now().strftime("%H:%M:%S"),
                    tr(f"Started batch upload ({len(tasks)} task(s))"),
                    "info",
                )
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
            if hasattr(self, "resume_batch_btn"):
                self.resume_batch_btn.setEnabled(False)
            self.stop_batch_btn.setVisible(True)
            self.stop_batch_btn.setEnabled(True)
            self.cancel_batch_btn.setEnabled(True)
            self.set_step(2)
            self._notify(f"Submitted {len(tasks)} video(s) to YouTube Studio batch runner.")

        def _on_done() -> None:
            if self._active_batch_run_id == "submitting":
                self._active_batch_run_id = None
            self._submitting = False
            if not self._active_batch_run_id:
                self._set_upload_freeze_state(False)
                self._elapsed_timer.stop()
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
            prev_stage = str(row.get("upload_stage") or "").lower()
            new_stage = str(ev.get("stage", row.get("upload_stage")) or "").lower()
            row["upload_stage"] = ev.get("stage", row.get("upload_stage"))
            if ev.get("progress_percent") is not None:
                row["progress_percent"] = ev["progress_percent"]
            if ev.get("youtube_video_id"):
                row["youtube_video_id"] = ev["youtube_video_id"]
            if ev.get("youtube_video_url"):
                row["youtube_video_url"] = ev["youtube_video_url"]
            row["error_message"] = ev.get("message") if new_stage in ("failed", "requires_attention") else None
            row["_live_msg"] = ev.get("message") or ""
            if new_stage != prev_stage and hasattr(self, "live_activity_feed"):
                title = str(row.get("title") or row.get("video_filename") or "Video")
                tone = (
                    "success"
                    if new_stage in ("completed", "scheduled", "verified")
                    else (
                        "error"
                        if new_stage in ("failed", "cancelled")
                        else ("warning" if new_stage == "requires_attention" else "info")
                    )
                )
                stage_disp = new_stage.replace("_", " ").title()
                self.live_activity_feed.add_event(
                    datetime.now().strftime("%H:%M:%S"),
                    f"{title} — {stage_disp}",
                    tone,
                )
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
        self._elapsed_timer.stop()
        self.pause_batch_btn.setText(tr("Pause"))
        self.pause_batch_btn.setEnabled(False)
        if hasattr(self, "resume_batch_btn"):
            self.resume_batch_btn.setEnabled(False)
        self._set_upload_freeze_state(False)
        self._update_sticky_review()
        cancelled = bool(summary.get("cancelled"))
        self._batch_stopped_by_user = cancelled
        for tid in self._active_task_ids:
            self._sync_single_task_from_core(tid)
        self._refresh_progress_panel()
        if cancelled:
            self.bottom_progress_label.setText(tr("Batch Upload Stopped by User"))
        if hasattr(self, "live_activity_feed"):
            self.live_activity_feed.add_event(
                datetime.now().strftime("%H:%M:%S"),
                tr("Batch upload stopped by user." if cancelled else "Batch upload finished."),
                "warning" if cancelled else "success",
            )
        self._batch_status_badge.set_status(
            "Stopped" if cancelled else "Batch Complete",
            "stopped" if cancelled else "completed",
        )
        self._readiness_badge.set_status(
            "Stopped" if cancelled else "Completed",
            "stopped" if cancelled else "completed",
        )
        if self._current_step == 2:
            self.set_step(2)
        self._notify("Batch Upload finished." if not cancelled else "Batch Upload stopped.")

    def _on_worker_batch_error(self, exc: Exception) -> None:
        try:
            _ = self.isVisible()
        except RuntimeError:
            return
        self._active_batch_run_id = None
        self._elapsed_timer.stop()
        self.pause_batch_btn.setEnabled(False)
        if hasattr(self, "resume_batch_btn"):
            self.resume_batch_btn.setEnabled(False)
        self._set_upload_freeze_state(False)
        self._update_sticky_review()
        if hasattr(self, "live_activity_feed"):
            self.live_activity_feed.add_event(
                datetime.now().strftime("%H:%M:%S"),
                tr(f"Batch runner error: {exc}"),
                "error",
            )
        self._batch_status_badge.set_status("Error", "failed")
        self._readiness_badge.set_status("Failed", "failed")
        self._notify(f"Batch Upload runner error: {exc}", True)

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

    def _lookup_task_media_details(
        self, task: dict[str, Any]
    ) -> tuple[str, str, str, float | int | None]:
        """Resolve (thumbnail_path, 'size · duration' label, video_path, duration_seconds) for a Publish task."""
        vp = str(task.get("video_path") or task.get("video_file_path") or "")
        fn = str(task.get("video_filename") or "")
        match_it = next(
            (
                it
                for it in self._items
                if (vp and str(it.get("video_path") or "") == vp)
                or (fn and str(it.get("filename") or "") == fn)
            ),
            None,
        )
        tp = ""
        size_val = int(task.get("video_file_size") or 0)
        dur_val = float(task.get("duration_sec") or task.get("duration_seconds") or 0.0)
        resolved_vp = vp
        if match_it is not None:
            tp = str(match_it.get("thumbnail_override") or match_it.get("matched_thumbnail") or "")
            if not resolved_vp:
                resolved_vp = str(match_it.get("video_path") or "")
            if not size_val:
                size_val = int(match_it.get("file_size") or match_it.get("size_bytes") or 0)
            if not dur_val:
                dur_val = float(match_it.get("duration_seconds") or match_it.get("duration_sec") or 0.0)
        if not tp:
            tp = str(task.get("thumbnail_file_path") or "")

        parts: list[str] = []
        if size_val > 0:
            parts.append(format_file_size(size_val))
        dur_txt = format_duration(dur_val) if dur_val > 0 else "—"
        if dur_txt != "—":
            parts.append(dur_txt)
        meta_txt = " · ".join(parts) if parts else (fn or "—")
        return (tp, meta_txt, resolved_vp, dur_val if dur_val > 0 else None)

    def _lookup_task_media_meta(self, task: dict[str, Any]) -> tuple[str, str]:
        """Resolve (thumbnail_path, 'size · duration' label) for a Publish queue task."""
        tp, meta_txt, _vp, _dur = self._lookup_task_media_details(task)
        return (tp, meta_txt)

    @staticmethod
    def _publish_stage_presentation(stage: str) -> tuple[str, str, str]:
        """Return (badge_label, tone_key, default_message) for Upload Queue status & progress."""
        st = (stage or "queued").strip().lower()
        if st == "completed":
            return ("Completed", "completed", "Published successfully")
        if st == "scheduled":
            return ("Scheduled", "scheduled", "Scheduled successfully")
        if st == "uploading":
            return ("Uploading", "uploading", "Uploading...")
        if st in ("processing", "details_saving", "thumbnail_saving", "visibility_configuring", "verifying"):
            return (st.replace("_", " ").title(), st, f"{st.replace('_', ' ').title()}...")
        if st in ("failed",):
            return ("Failed", "failed", "Upload failed")
        if st in ("cancelled",):
            return ("Cancelled", "cancelled", "Cancelled")
        if st in ("requires_attention", "awaiting_confirmation"):
            return ("Attention", st, "Requires attention")
        return ("Pending", "pending", "Waiting in queue")

    def _refresh_progress_panel(self) -> None:
        light = is_light_theme()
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

        flt = (
            str(self.publish_status_filter_combo.currentData() or "all")
            if hasattr(self, "publish_status_filter_combo")
            else "all"
        )
        filtered_rows: list[tuple[int, dict[str, Any], str, int]] = []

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
                bucket = "pending"
            elif stage == "uploading":
                counts["uploading"] += 1
                bucket = "active"
            elif stage in ("processing", "details_saving", "thumbnail_saving", "visibility_configuring", "verifying"):
                counts["processing"] += 1
                bucket = "active"
            elif stage == "scheduled" or (stage == "completed" and vis == "scheduled"):
                counts["scheduled"] += 1
                bucket = "completed"
            elif stage == "completed":
                counts["published"] += 1
                bucket = "completed"
            elif stage in ("failed", "cancelled"):
                counts["failed"] += 1
                bucket = "failed"
            elif stage in ("requires_attention", "awaiting_confirmation"):
                counts["attention"] += 1
                bucket = "failed"
                if stage == "awaiting_confirmation":
                    awaiting_ids.append(str(t["id"]))
            else:
                bucket = "pending"

            if flt == "all" or flt == bucket:
                filtered_rows.append((i + 1, t, stage, pct))

        title_fg = "#0F172A" if light else "#F1F5F9"
        muted_fg = "#64748B" if light else "#8B95A5"
        link_fg = "#4F46E5" if light else "#7B88FF"

        self._pub_thumb_gen += 1
        self._pub_thumb_labels_by_key.clear()
        pending_pub_tasks: list[tuple[str, str, str, float | int | None]] = []

        cfg_ch_id = str(self.channel_combo.currentData() or "")
        cfg_ch_name = str(self.channel_combo.currentText() or "")

        self.progress_table.setRowCount(0)
        self.progress_table.setRowCount(len(filtered_rows))
        for row_i, (seq_num, t, stage, pct) in enumerate(filtered_rows):
            # Col 0: #
            num_item = QTableWidgetItem(str(seq_num))
            num_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            num_item.setForeground(QColor(muted_fg))
            self.progress_table.setItem(row_i, 0, num_item)

            # Col 1: Video (80x45 rounded thumbnail + final YouTube title + size · duration)
            tp, meta_txt, resolved_vp, dur_val = self._lookup_task_media_details(t)
            title_txt = str(t.get("title") or t.get("video_filename") or "")
            vid_item = QTableWidgetItem("")
            vid_item.setData(Qt.ItemDataRole.UserRole, str(t.get("id") or ""))
            vid_item.setToolTip(f"{title_txt}\n{meta_txt}" if meta_txt else title_txt)
            self.progress_table.setItem(row_i, 1, vid_item)

            vid_wrap = QWidget()
            vid_wrap.setStyleSheet("background: transparent;")
            vid_wrap._ytbs_self_themed = True
            vid_lay = QHBoxLayout(vid_wrap)
            vid_lay.setContentsMargins(6, 4, 8, 4)
            vid_lay.setSpacing(10)

            tw, th = 80, 45
            th_lbl = QLabel()
            th_lbl.setObjectName("PublishQueueThumbLabel")
            th_lbl._ytbs_self_themed = True
            th_lbl.setFixedSize(tw, th)
            th_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            th_lbl.setStyleSheet("background: transparent; border: none;")

            loaded_pm = QPixmap()
            if tp and Path(tp).is_file():
                cached = self._THUMB_PIXMAP_CACHE.get(tp)
                if cached is not None:
                    if not cached.isNull():
                        loaded_pm = make_rounded_pixmap(cached, tw, th, 5.5)
                else:
                    self._pub_thumb_labels_by_key.setdefault(("image", tp), []).append(th_lbl)
                    pending_pub_tasks.append((tp, "image", tp, None))
            elif resolved_vp:
                vkey = compute_video_frame_cache_key(resolved_vp, dur_val)
                cached_v = self._VIDEO_FRAME_THUMB_CACHE.get(vkey)
                if cached_v is not None:
                    if not cached_v.isNull():
                        loaded_pm = make_rounded_pixmap(cached_v, tw, th, 5.5)
                else:
                    self._pub_thumb_labels_by_key.setdefault(("video", vkey), []).append(th_lbl)
                    pending_pub_tasks.append((vkey, "video", resolved_vp, dur_val))

            if not loaded_pm.isNull():
                th_lbl.setPixmap(loaded_pm)
            else:
                th_lbl.setPixmap(make_video_thumb_placeholder_pixmap(tw, th))
            vid_lay.addWidget(th_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

            tv_col = QVBoxLayout()
            tv_col.setContentsMargins(0, 0, 0, 0)
            tv_col.setSpacing(2)
            tv_col.setAlignment(Qt.AlignmentFlag.AlignVCenter)
            t_lbl = _ElidedLabel(title_txt)
            t_lbl.setObjectName("PublishQueueTitleLabel")
            t_lbl._ytbs_self_themed = True
            t_lbl.setStyleSheet(f"background: transparent; color: {title_fg}; font-size: 12px; font-weight: 600;")
            t_lbl.setToolTip(title_txt)
            m_lbl = _ElidedLabel(meta_txt)
            m_lbl.setObjectName("PublishQueueMetaLabel")
            m_lbl._ytbs_self_themed = True
            m_lbl.setStyleSheet(f"background: transparent; color: {muted_fg}; font-size: 11px;")
            m_lbl.setToolTip(meta_txt)
            tv_col.addWidget(t_lbl)
            tv_col.addWidget(m_lbl)
            vid_lay.addLayout(tv_col, 1)
            self.progress_table.setCellWidget(row_i, 1, vid_wrap)

            # Col 2: Channel (22x22 circular avatar + name)
            ch_id = str(t.get("channel_id") or cfg_ch_id)
            ch_name = str(t.get("channel_name") or "").strip()
            if not ch_name and ch_id:
                ch_rec = next((c for c in self._channels if str(c.get("id")) == ch_id), None)
                ch_name = str((ch_rec or {}).get("name") or cfg_ch_name or "—")
            if not ch_name:
                ch_name = "—"
            ch_item = QTableWidgetItem("")
            ch_item.setData(Qt.ItemDataRole.UserRole, ch_name)
            ch_item.setToolTip(ch_name)
            self.progress_table.setItem(row_i, 2, ch_item)
            self.progress_table.setCellWidget(
                row_i,
                2,
                self._make_schedule_channel_cell(ch_name, ch_id),
            )

            # Col 3: Slim Gradient Progress Bar + %
            badge_lbl, tone_key, default_msg = self._publish_stage_presentation(stage)
            disp_pct = 100 if stage in ("completed", "scheduled", "verified") else (0 if stage in ("queued", "pending") else pct)
            disp_pct = max(0, min(100, int(disp_pct)))
            self.progress_table.setItem(row_i, 3, QTableWidgetItem(""))
            pr_wrap = QWidget()
            pr_wrap.setStyleSheet("background: transparent;")
            pr_wrap._ytbs_self_themed = True
            pr_lay = QHBoxLayout(pr_wrap)
            pr_lay.setContentsMargins(4, 0, 6, 0)
            pr_lay.setSpacing(8)
            pbar = PublishProgressPillBar(7)
            pbar.set_progress(disp_pct, tone_key)
            plbl = QLabel(f"{disp_pct}%")
            plbl._ytbs_self_themed = True
            plbl.setMinimumWidth(38)
            plbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            plbl.setStyleSheet(
                f"background: transparent; color: {title_fg}; font-size: 12px; font-weight: 600;"
            )
            pr_lay.addWidget(pbar, 1)
            pr_lay.addWidget(plbl, 0)
            self.progress_table.setCellWidget(row_i, 3, pr_wrap)

            # Col 4: Status Badge (Centered Icon + Tinted Pill)
            self.progress_table.setItem(row_i, 4, QTableWidgetItem(""))
            st_wrap = QWidget()
            st_wrap.setStyleSheet("background: transparent;")
            st_wrap._ytbs_self_themed = True
            st_lay = QHBoxLayout(st_wrap)
            st_lay.setContentsMargins(2, 0, 2, 0)
            st_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
            st_lay.addWidget(PublishStatusBadge(badge_lbl, tone_key))
            self.progress_table.setCellWidget(row_i, 4, st_wrap)

            # Col 5: YouTube URL (Direct Left-Click Open + Right-Click Copy/Open Menu)
            raw_url = str(t.get("youtube_video_url") or "").strip()
            raw_vid = str(t.get("youtube_video_id") or "").strip()
            resolved_url = raw_url or (f"https://youtu.be/{raw_vid}" if raw_vid else "")
            url_item = QTableWidgetItem("" if resolved_url else "—")
            url_item.setData(Qt.ItemDataRole.UserRole, resolved_url)
            if resolved_url:
                url_item.setToolTip(resolved_url)
            self.progress_table.setItem(row_i, 5, url_item)
            if resolved_url:
                u_wrap = QWidget()
                u_wrap.setStyleSheet("background: transparent;")
                u_wrap._ytbs_self_themed = True
                u_lay = QHBoxLayout(u_wrap)
                u_lay.setContentsMargins(4, 0, 4, 0)
                u_lay.setSpacing(5)
                u_ic = QLabel()
                u_ic._ytbs_self_themed = True
                u_ic.setPixmap(make_icon("link", link_fg, 13).pixmap(13, 13))
                u_btn = QPushButton(resolved_url)
                u_btn._ytbs_self_themed = True
                u_btn.setObjectName("QueueUrlLinkButton")
                u_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                u_btn.setToolTip(tr("Click to open in browser · Right-click for options") + f"\n{resolved_url}")
                u_btn.clicked.connect(lambda _c=False, target=resolved_url: QDesktopServices.openUrl(QUrl(target)))
                u_btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                u_btn.customContextMenuRequested.connect(
                    lambda p, r=row_i, b=u_btn: self._open_progress_context_menu(
                        self.progress_table.viewport().mapFromGlobal(b.mapToGlobal(p)),
                        row_override=r,
                    )
                )
                u_lay.addWidget(u_ic, 0, Qt.AlignmentFlag.AlignVCenter)
                u_lay.addWidget(u_btn, 1)
                self.progress_table.setCellWidget(row_i, 5, u_wrap)

            # Col 6: Message
            raw_msg = str(t.get("error_message") or t.get("_live_msg") or "").strip()
            msg = raw_msg if raw_msg else tr(default_msg)
            msg_item = QTableWidgetItem(msg)
            msg_item.setToolTip(msg)
            self.progress_table.setItem(row_i, 6, msg_item)

        if pending_pub_tasks:
            self._schedule_async_sched_thumbs(pending_pub_tasks, scope="pub")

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

        # Update Step 3 Donut Ring, KPI counters, Current Upload Card & Summary Bar
        if hasattr(self, "publish_donut"):
            donut_status = (
                "stopped"
                if self._batch_stopped_by_user and not self._active_batch_run_id
                else (
                    "failed"
                    if counts["failed"] > 0 and not self._active_batch_run_id
                    else (
                        "completed"
                        if total > 0 and finished >= total and not self._active_batch_run_id
                        else ("uploading" if self._active_batch_run_id else "idle")
                    )
                )
            )
            self.publish_donut.set_progress(batch_pct, status=donut_status)
            self._kpi_total_lbl.setText(str(total))
            self._kpi_done_lbl.setText(str(succeeded))
            self._kpi_active_lbl.setText(str(counts["uploading"] + counts["processing"]))
            self._kpi_pending_lbl.setText(str(counts["waiting"]))
            self._kpi_failed_lbl.setText(str(counts["failed"] + counts["attention"]))

            if total == 0:
                self._publish_headline_lbl.setText(tr("Ready to start batch upload"))
            elif self._active_batch_run_id or (counts["uploading"] + counts["processing"]) > 0:
                self._publish_headline_lbl.setText(tr(f"{succeeded} of {total} videos completed"))
            else:
                self._publish_headline_lbl.setText(tr(f"Finished: {succeeded} of {total} videos completed"))

            cur_thumb_fallback_style = (
                "background-color: #F1F5F9; border: 1px solid #CBD5E1; border-radius: 8px; color: #64748B; font-size: 11px;"
                if light
                else "background-color: #0B0E17; border: 1px solid #232A42; border-radius: 8px; color: #758398; font-size: 11px;"
            )
            if active_task is not None:
                cur_t = str(active_task.get("title") or active_task.get("video_filename") or "")
                cur_pct = int(active_task.get("progress_percent") or 0)
                cur_stage = str(active_task.get("upload_stage") or "").replace("_", " ").title()
                cur_msg = str(active_task.get("_live_msg") or cur_stage)
                tp, meta_txt, cur_vp, cur_dur = self._lookup_task_media_details(active_task)
                self._cur_upload_title.setText(cur_t)
                self._cur_upload_meta.setText(meta_txt)
                self._cur_upload_bar.setValue(max(0, min(100, cur_pct)))
                self._cur_upload_pct_lbl.setText(f"{cur_pct}%")
                self._cur_upload_stage_lbl.setText(tr(cur_msg))
                cur_pm = QPixmap()
                if tp and Path(tp).is_file():
                    cur_pm = self._load_inspector_thumb_pixmap(tp)
                elif cur_vp:
                    vkey = compute_video_frame_cache_key(cur_vp, cur_dur)
                    cached_v = self._VIDEO_FRAME_THUMB_CACHE.get(vkey)
                    if cached_v is not None and not cached_v.isNull():
                        cur_pm = cached_v
                if not cur_pm.isNull():
                    self._cur_upload_thumb.setStyleSheet("background: transparent; border: none;")
                    self._cur_upload_thumb.setPixmap(make_rounded_pixmap(cur_pm, 124, 70, 8.0))
                else:
                    self._cur_upload_thumb.setStyleSheet("background: transparent; border: none;")
                    self._cur_upload_thumb.setPixmap(make_video_thumb_placeholder_pixmap(124, 70))
            elif total > 0 and finished >= total and not self._active_batch_run_id:
                last_tp, _, last_vp, last_dur = self._lookup_task_media_details(tasks[-1])
                pm_last = QPixmap()
                if last_tp and Path(last_tp).is_file():
                    pm_last = self._load_inspector_thumb_pixmap(last_tp)
                elif last_vp:
                    vkey = compute_video_frame_cache_key(last_vp, last_dur)
                    cached_v = self._VIDEO_FRAME_THUMB_CACHE.get(vkey)
                    if cached_v is not None and not cached_v.isNull():
                        pm_last = cached_v
                if not pm_last.isNull():
                    self._cur_upload_thumb.setStyleSheet("background: transparent; border: none;")
                    self._cur_upload_thumb.setPixmap(make_rounded_pixmap(pm_last, 124, 70, 8.0))
                else:
                    self._cur_upload_thumb.setStyleSheet("background: transparent; border: none;")
                    self._cur_upload_thumb.setPixmap(make_video_thumb_placeholder_pixmap(124, 70))
                self._cur_upload_title.setText(tr("Batch complete"))
                self._cur_upload_meta.setText(tr(f"{succeeded}/{total} succeeded"))
                self._cur_upload_bar.setValue(100)
                self._cur_upload_pct_lbl.setText("100%")
                self._cur_upload_stage_lbl.setText(tr("All tasks in this batch have finished."))
            else:
                self._cur_upload_thumb.setPixmap(QPixmap())
                self._cur_upload_thumb.setStyleSheet(cur_thumb_fallback_style)
                self._cur_upload_thumb.setText(tr("Waiting"))
                self._cur_upload_title.setText(tr("No active upload"))
                self._cur_upload_meta.setText("—")
                self._cur_upload_bar.setValue(0)
                self._cur_upload_pct_lbl.setText("0%")
                self._cur_upload_stage_lbl.setText(tr("Waiting for batch launch…"))

            if self._active_batch_run_id:
                self._publish_summary_badge.set_status("Uploading", "uploading")
                self._publish_summary_title.setText(tr("Batch upload in progress"))
                self._publish_summary_note.setText(
                    tr("Batch upload runs locally on this machine. Keep BatchPilot open until all uploads finish.")
                )
            elif total > 0 and finished >= total:
                self._publish_summary_badge.set_status(
                    "Stopped" if self._batch_stopped_by_user else "Completed",
                    "stopped" if self._batch_stopped_by_user else "completed",
                )
                self._publish_summary_title.setText(
                    tr("Batch stopped by user" if self._batch_stopped_by_user else "Batch upload finished")
                )
                self._publish_summary_note.setText(
                    tr(f"{succeeded} succeeded · {counts['failed']} failed · {counts['attention']} need attention")
                )
            else:
                self._publish_summary_badge.set_status("Idle", "idle")
                self._publish_summary_title.setText(tr("Upload Summary"))
                self._publish_summary_note.setText(
                    tr("Batch upload runs locally on this machine. Keep BatchPilot open until all uploads finish.")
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

    def _open_progress_context_menu(self, pos: QPoint, *, row_override: int | None = None) -> None:
        row = row_override if row_override is not None else self.progress_table.rowAt(pos.y())
        if row < 0 or row >= self.progress_table.rowCount():
            return
        self.progress_table.selectRow(row)
        url_item = self.progress_table.item(row, 5)
        url = str(url_item.data(Qt.ItemDataRole.UserRole) or "").strip() if url_item is not None else ""
        if not url and url_item is not None:
            cand = url_item.text().strip()
            if cand.startswith(("http://", "https://")):
                url = cand

        menu = QMenu(self)
        copy_act = menu.addAction(tr("Copy YouTube URL"))
        open_act = menu.addAction(tr("Open in Default Browser"))
        has_url = bool(url)
        copy_act.setEnabled(has_url)
        open_act.setEnabled(has_url)

        chosen = menu.exec(self.progress_table.viewport().mapToGlobal(pos))
        if chosen is None or not has_url:
            return
        if chosen is copy_act:
            QApplication.clipboard().setText(url)
            self._notify(tr("Copied YouTube URL to clipboard."))
        elif chosen is open_act:
            QDesktopServices.openUrl(QUrl(url))

    def _pause_active_batch(self) -> None:
        if not self._active_batch_run_id or getattr(self, "_batch_paused", False):
            return
        if self._workers.pause_quick_batch(self._active_batch_run_id):
            self._batch_paused = True
            self.pause_batch_btn.setEnabled(False)
            if hasattr(self, "resume_batch_btn"):
                self.resume_batch_btn.setEnabled(True)
            self._batch_status_badge.set_status("Paused", "paused")
            if hasattr(self, "live_activity_feed"):
                self.live_activity_feed.add_event(
                    datetime.now().strftime("%H:%M:%S"),
                    tr("Batch upload paused by user."),
                    "warning",
                )

    def _resume_active_batch(self) -> None:
        if not self._active_batch_run_id or not getattr(self, "_batch_paused", False):
            return
        if self._workers.resume_quick_batch(self._active_batch_run_id):
            self._batch_paused = False
            self.pause_batch_btn.setEnabled(True)
            if hasattr(self, "resume_batch_btn"):
                self.resume_batch_btn.setEnabled(False)
            self._batch_status_badge.set_status("Uploading", "uploading")
            if hasattr(self, "live_activity_feed"):
                self.live_activity_feed.add_event(
                    datetime.now().strftime("%H:%M:%S"),
                    tr("Batch upload resumed."),
                    "info",
                )

    def _toggle_pause_batch(self) -> None:
        if not self._active_batch_run_id:
            return
        if not getattr(self, "_batch_paused", False):
            self._pause_active_batch()
        else:
            self._resume_active_batch()

    def refresh_theme(self) -> None:
        """Refresh custom-painted and inline-styled widgets on Quick Upload when Light/Dark switches."""
        try:
            light = is_light_theme()
            if hasattr(self, "stepper_bar"):
                self.stepper_bar.refresh_theme()
            if hasattr(self, "publish_donut"):
                self.publish_donut.refresh_theme()
            if hasattr(self, "schedule_monthly_calendar"):
                self.schedule_monthly_calendar.refresh_theme()
            if hasattr(self, "insp_video_player"):
                self.insp_video_player.refresh_theme()
            if hasattr(self, "live_activity_feed"):
                self.live_activity_feed.refresh_theme()
            if hasattr(self, "_publish_kpi_icons"):
                for ic_lbl, ic_name, l_col, d_col in self._publish_kpi_icons:
                    ic_lbl.setPixmap(make_icon(ic_name, l_col if light else d_col, 18).pixmap(18, 18))
            if hasattr(self, "_pub_elapsed_ic"):
                self._pub_elapsed_ic.setPixmap(
                    make_icon("clock", "#64748B" if light else "#8E9BB5", 14).pixmap(14, 14)
                )
            if hasattr(self, "_setting_tiles"):
                for tile in self._setting_tiles.values():
                    tile.refresh_theme()
            if hasattr(self, "_insp_tab_btns"):
                self._set_inspector_tab(self._active_insp_tab)
            self._apply_playlist_dropdown_theme()
            if self._active_task_ids or self._current_step == 2:
                self._refresh_progress_panel()
            if self._tutorial_overlay is not None and self._tutorial_overlay.is_active():
                self._tutorial_overlay.refresh_theme()
        except Exception:
            pass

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
            self._apply_playlist_dropdown_theme()
            self._update_playlist_preview_chip()
            self._rebuild_selected_playlist_chips()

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
            self._update_zh_conv_ui_state()
            self._rebuild_tag_chips()
            if hasattr(self, "stepper_bar"):
                self.stepper_bar.refresh_language()
            if hasattr(self, "_setting_tiles"):
                for tile in self._setting_tiles.values():
                    tile.refresh_language()
                self._update_batch_setting_tile_summaries()
            if hasattr(self, "publish_donut"):
                self.publish_donut.refresh_language()
            if hasattr(self, "schedule_monthly_calendar"):
                self.schedule_monthly_calendar.refresh_language()
            if self._tutorial_overlay is not None and self._tutorial_overlay.is_active():
                self._tutorial_overlay.refresh_language()
            self.set_step(self._current_step)
            self._recompute_and_refresh_tables()
            self._refresh_progress_panel()
        except Exception:
            pass

    def _cancel_active_batch(self) -> None:
        if self._active_batch_run_id:
            if self._workers.cancel_quick_batch(self._active_batch_run_id):
                self.pause_batch_btn.setEnabled(False)
                if hasattr(self, "resume_batch_btn"):
                    self.resume_batch_btn.setEnabled(False)
                self.stop_batch_btn.setEnabled(False)
                self.cancel_batch_btn.setEnabled(False)
                self.bottom_progress_label.setText(tr("Stopping batch upload…"))
                self._batch_status_badge.set_status("Stopping…", "stopped")
                if hasattr(self, "live_activity_feed"):
                    self.live_activity_feed.add_event(
                        datetime.now().strftime("%H:%M:%S"),
                        tr("Stopping batch upload…"),
                        "warning",
                    )
                self._notify("Stopping batch upload…")
