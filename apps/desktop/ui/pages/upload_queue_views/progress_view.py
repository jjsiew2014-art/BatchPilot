"""Upload Queue -> Upload Progress view aligned with Batch Upload Step 3 (Publish) + operational actions."""

from __future__ import annotations

import copy
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPoint, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui.components import (
    ActivityTimelineWidget,
    CircularProgressWidget,
    StatusBadge,
    make_icon,
)
from ui.components.channel_widgets import render_channel_avatar_pixmap
from ui.components.quick_upload_controls import (
    _ScheduleThumbBatchRunnable,
    compute_video_frame_cache_key,
    make_video_thumb_placeholder_pixmap,
)
from ui.components.quick_upload_widgets import (
    PublishProgressPillBar,
    PublishStatusBadge,
    make_rounded_pixmap,
)
from ui.components.template_widgets import TemplateElidedLabel
from ui.i18n import tr
from ui.styles.theme_manager import is_light_theme
from ytbs_workers.scheduling import detect_system_iana_timezone, format_utc_in_timezone

_ACTIVE_STAGES = frozenset(
    {
        "preparing",
        "browser_starting",
        "authenticating",
        "uploading",
        "processing",
        "details_saving",
        "thumbnail_saving",
        "visibility_configuring",
        "verifying",
        "cooldown",
    }
)
_TERMINAL_STAGES = frozenset(
    {
        "completed",
        "scheduled",
        "verified",
        "failed",
        "cancelled",
        "requires_attention",
    }
)
_RETRYABLE_STAGES = frozenset({"failed", "cancelled", "requires_attention"})


def _format_task_schedule_compact(t: dict[str, Any]) -> str:
    raw = str(t.get("scheduled_publish_utc") or t.get("scheduled_at") or "").strip()
    if not raw:
        return ""
    tz = str(t.get("scheduled_timezone") or "").strip() or detect_system_iana_timezone()
    try:
        return format_utc_in_timezone(raw, tz)
    except Exception:
        return raw


def _make_kpi_divider() -> QFrame:
    div = QFrame()
    div.setObjectName("PublishKpiDivider")
    div.setFrameShape(QFrame.Shape.VLine)
    div.setFixedWidth(1)
    div.setFixedHeight(32)
    return div


def _make_icon_kpi_item(
    icon_name: str,
    icon_color: str,
    label_text: str,
    value_text: str,
    parent_row: QHBoxLayout,
) -> tuple[QLabel, QLabel]:
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(10)

    ic_lbl = QLabel()
    ic_lbl._ytbs_self_themed = True
    ic_lbl.setFixedSize(22, 22)
    ic_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    ic_lbl.setPixmap(make_icon(icon_name, icon_color, 18).pixmap(18, 18))

    txt_col = QVBoxLayout()
    txt_col.setContentsMargins(0, 0, 0, 0)
    txt_col.setSpacing(1)
    val = QLabel(value_text)
    val.setObjectName("PublishKpiValue")
    lbl = QLabel(tr(label_text))
    lbl.setObjectName("MetaText")
    txt_col.addWidget(val)
    txt_col.addWidget(lbl)

    lay.addWidget(ic_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
    lay.addLayout(txt_col)
    parent_row.addWidget(box, 1)
    return (val, ic_lbl)


class _QueueProgressTable(QTableWidget):
    """QTableWidget keeping the Video column readable while expanding cleanly on wide screens."""

    _MIN_VIDEO_COL = 210

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.columnCount() < 7:
            return
        fixed = sum(self.columnWidth(c) for c in (0, 2, 3, 4, 5, 6))
        avail = max(self._MIN_VIDEO_COL, self.viewport().width() - fixed - 2)
        if self.columnWidth(1) != avail:
            self.setColumnWidth(1, avail)


class UploadQueueProgressView(QWidget):
    """Upload Queue live Upload Progress dashboard (2x2 Studio Bento + Queue-specific ops)."""

    back_to_queue_requested = Signal()
    inspect_task_requested = Signal(str)
    open_history_requested = Signal()
    confirm_task_requested = Signal(str)
    retry_tasks_requested = Signal(list)
    open_screenshots_requested = Signal(str)
    pause_requested = Signal()
    resume_requested = Signal()
    stop_requested = Signal()
    run_summary_changed = Signal(bool, str)

    _THUMB_CACHE: dict[str, QPixmap] = {}
    _VIDEO_FRAME_CACHE: dict[str, QPixmap] = {}

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("UQProgressView")

        self._run_id: str | None = None
        self._active_task_ids: list[str] = []
        self._task_rows: dict[str, dict[str, Any]] = {}
        self._channel_avatars: dict[str, str] = {}
        self._is_running: bool = False
        self._is_paused: bool = False
        self._pausable: bool = True
        self._stopped_by_user: bool = False
        self._started_at: float | None = None
        self._confirm_target_task_id: str | None = None
        self._thumb_gen: int = 0
        self._thumb_labels_by_key: dict[tuple[str, str], list[QLabel]] = {}
        self._active_thumb_runnables: set[_ScheduleThumbBatchRunnable] = set()

        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(1000)
        self._elapsed_timer.timeout.connect(self._update_elapsed_label)

        self._build_ui()
        self.refresh_panel()

    # ------------------------------------------------------------------
    # UI Construction (2x2 Studio Bento aligned with Batch Upload Publish)
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        light = is_light_theme()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 14)
        outer.setSpacing(12)

        # --- Top Row: Queue Upload Progress (70%) | Current Upload Focus (30%) ---
        top_row = QHBoxLayout()
        top_row.setSpacing(12)

        # 1. Total Progress Card
        self.progress_panel = QFrame()
        self.progress_panel.setObjectName("ProgressCard")
        pp_lay = QVBoxLayout(self.progress_panel)
        pp_lay.setContentsMargins(18, 14, 18, 14)
        pp_lay.setSpacing(12)

        pp_hdr = QHBoxLayout()
        pp_hdr.setSpacing(8)
        pp_ic = QLabel()
        pp_ic._ytbs_self_themed = True
        pp_ic.setPixmap(make_icon("rocket", "#7C83FF", 18).pixmap(18, 18))
        self._pub_progress_ic = pp_ic
        pp_ttl = QLabel(tr("Queue Upload Progress"))
        pp_ttl.setObjectName("SectionTitle")

        self._run_channel_chip = QWidget()
        self._run_channel_chip.setObjectName("TransparentHost")
        ch_lay = QHBoxLayout(self._run_channel_chip)
        ch_lay.setContentsMargins(4, 0, 0, 0)
        ch_lay.setSpacing(5)
        self._run_ch_avatar = QLabel()
        self._run_ch_avatar.setFixedSize(20, 20)
        self._run_ch_avatar.setStyleSheet("background: transparent; border: none;")
        self._run_ch_name = QLabel("")
        self._run_ch_name.setObjectName("MetaText")
        self._run_ch_name.setMaximumWidth(200)
        ch_lay.addWidget(self._run_ch_avatar)
        ch_lay.addWidget(self._run_ch_name)
        self._run_channel_chip.setVisible(False)

        elapsed_ic = QLabel()
        elapsed_ic._ytbs_self_themed = True
        elapsed_ic.setPixmap(make_icon("clock", "#64748B" if light else "#8E9BB5", 14).pixmap(14, 14))
        self._pub_elapsed_ic = elapsed_ic
        self._publish_elapsed_lbl = QLabel(tr("Elapsed: 00:00:00"))
        self._publish_elapsed_lbl.setObjectName("PublishElapsedLabel")

        pp_hdr.addWidget(pp_ic)
        pp_hdr.addWidget(pp_ttl)
        pp_hdr.addWidget(self._run_channel_chip)
        pp_hdr.addStretch(1)
        pp_hdr.addWidget(elapsed_ic, 0, Qt.AlignmentFlag.AlignVCenter)
        pp_hdr.addWidget(self._publish_elapsed_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        pp_lay.addLayout(pp_hdr)

        pp_body = QHBoxLayout()
        pp_body.setSpacing(24)
        self.publish_donut = CircularProgressWidget(118)
        pp_body.addWidget(self.publish_donut, 0, Qt.AlignmentFlag.AlignVCenter)

        pp_right = QVBoxLayout()
        pp_right.setSpacing(12)
        pp_right.addStretch(1)
        self._publish_headline_lbl = QLabel(tr("Ready to monitor selected uploads"))
        self._publish_headline_lbl.setObjectName("PublishHeadline")
        pp_right.addWidget(self._publish_headline_lbl)

        self.live_progress_bar = QProgressBar()
        self.live_progress_bar.setObjectName("BatchUploadProgressBar")
        self.live_progress_bar.setRange(0, 100)
        self.live_progress_bar.setValue(0)
        self.live_progress_bar.setTextVisible(False)
        self.live_progress_bar.setFixedHeight(10)
        pp_right.addWidget(self.live_progress_bar)

        kpi_row = QHBoxLayout()
        kpi_row.setContentsMargins(0, 4, 0, 0)
        kpi_row.setSpacing(14)
        self._kpi_total_lbl, kpi_tot_ic = _make_icon_kpi_item(
            "play_total", "#64748B" if light else "#94A3B8", "Total", "0", kpi_row
        )
        kpi_row.addWidget(_make_kpi_divider(), 0, Qt.AlignmentFlag.AlignVCenter)
        self._kpi_done_lbl, kpi_done_ic = _make_icon_kpi_item(
            "check_circle_filled", "#10B981" if light else "#22C55E", "Completed", "0", kpi_row
        )
        kpi_row.addWidget(_make_kpi_divider(), 0, Qt.AlignmentFlag.AlignVCenter)
        self._kpi_active_lbl, kpi_act_ic = _make_icon_kpi_item(
            "upload", "#4F46E5" if light else "#6366F1", "Uploading", "0", kpi_row
        )
        kpi_row.addWidget(_make_kpi_divider(), 0, Qt.AlignmentFlag.AlignVCenter)
        self._kpi_pending_lbl, kpi_pend_ic = _make_icon_kpi_item(
            "clock_filled", "#64748B" if light else "#7B88A8", "Pending", "0", kpi_row
        )
        kpi_row.addWidget(_make_kpi_divider(), 0, Qt.AlignmentFlag.AlignVCenter)
        self._kpi_failed_lbl, kpi_fail_ic = _make_icon_kpi_item(
            "alert_circle_filled", "#DC2626" if light else "#EF4444", "Failed", "0", kpi_row
        )
        self._publish_kpi_icons = [
            (kpi_tot_ic, "play_total", "#64748B", "#94A3B8"),
            (kpi_done_ic, "check_circle_filled", "#10B981", "#22C55E"),
            (kpi_act_ic, "upload", "#4F46E5", "#6366F1"),
            (kpi_pend_ic, "clock_filled", "#64748B", "#7B88A8"),
            (kpi_fail_ic, "alert_circle_filled", "#DC2626", "#EF4444"),
        ]
        pp_right.addLayout(kpi_row)
        pp_right.addStretch(1)

        pp_body.addLayout(pp_right, 1)
        pp_lay.addLayout(pp_body)
        top_row.addWidget(self.progress_panel, 70)

        # 2. Current Upload Focus Card (+ Inline Confirm Publish for awaiting_confirmation)
        cur_card = QFrame()
        cur_card.setObjectName("CurrentUploadCard")
        self._current_upload_card = cur_card
        cu_lay = QVBoxLayout(cur_card)
        cu_lay.setContentsMargins(18, 16, 18, 16)
        cu_lay.setSpacing(12)

        cu_hdr = QHBoxLayout()
        cu_hdr.setSpacing(8)
        cu_dot = QLabel()
        cu_dot._ytbs_self_themed = True
        cu_dot.setFixedSize(10, 10)
        cu_dot.setStyleSheet("background-color: #6B75FF; border-radius: 5px;")
        self._cur_upload_dot = cu_dot
        cu_ttl = QLabel(tr("Current Upload"))
        cu_ttl.setObjectName("SectionTitle")
        cu_hdr.addWidget(cu_dot)
        cu_hdr.addWidget(cu_ttl)
        cu_hdr.addStretch(1)
        cu_lay.addLayout(cu_hdr)

        cu_hero = QHBoxLayout()
        cu_hero.setSpacing(12)
        self._cur_upload_thumb = QLabel(tr("Waiting"))
        self._cur_upload_thumb._ytbs_self_themed = True
        self._cur_upload_thumb.setFixedSize(124, 70)
        self._cur_upload_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._cur_upload_thumb.setStyleSheet(self._cur_thumb_fallback_style())

        cu_info = QVBoxLayout()
        cu_info.setSpacing(4)
        cu_info.addStretch(1)
        self._cur_upload_title = QLabel(tr("No active upload"))
        self._cur_upload_title.setObjectName("SubSectionTitle")
        self._cur_upload_title.setWordWrap(True)
        self._cur_upload_meta = QLabel("—")
        self._cur_upload_meta.setObjectName("MetaText")
        self._cur_upload_meta.setWordWrap(True)
        cu_info.addWidget(self._cur_upload_title)
        cu_info.addWidget(self._cur_upload_meta)
        cu_info.addStretch(1)
        cu_hero.addWidget(self._cur_upload_thumb)
        cu_hero.addLayout(cu_info, 1)
        cu_lay.addLayout(cu_hero)

        cu_bar_row = QHBoxLayout()
        cu_bar_row.setSpacing(10)
        self._cur_upload_bar = QProgressBar()
        self._cur_upload_bar.setObjectName("BatchUploadProgressBar")
        self._cur_upload_bar.setRange(0, 100)
        self._cur_upload_bar.setValue(0)
        self._cur_upload_bar.setTextVisible(False)
        self._cur_upload_bar.setFixedHeight(8)
        self._cur_upload_pct_lbl = QLabel("0%")
        self._cur_upload_pct_lbl.setObjectName("CurrentUploadPctLabel")
        self._cur_upload_pct_lbl.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self._cur_upload_pct_lbl.setMinimumWidth(40)
        cu_bar_row.addWidget(self._cur_upload_bar, 1)
        cu_bar_row.addWidget(self._cur_upload_pct_lbl, 0)
        cu_lay.addLayout(cu_bar_row)

        cu_stage_row = QHBoxLayout()
        cu_stage_row.setSpacing(7)
        self._cur_upload_wave_ic = QLabel()
        self._cur_upload_wave_ic._ytbs_self_themed = True
        self._cur_upload_wave_ic.setPixmap(make_icon("waveform", "#7C83FF", 14).pixmap(14, 14))
        self._cur_upload_stage_lbl = QLabel(tr("No tasks in active run yet"))
        self._cur_upload_stage_lbl.setObjectName("MetaText")
        self._cur_upload_stage_lbl.setWordWrap(True)
        cu_stage_row.addWidget(self._cur_upload_wave_ic, 0, Qt.AlignmentFlag.AlignTop)
        cu_stage_row.addWidget(self._cur_upload_stage_lbl, 1)
        cu_lay.addLayout(cu_stage_row)

        # Upload Queue Specialty: Inline manual confirmation button
        self._cur_confirm_row = QWidget()
        self._cur_confirm_row.setObjectName("TransparentHost")
        cfr_lay = QHBoxLayout(self._cur_confirm_row)
        cfr_lay.setContentsMargins(0, 2, 0, 0)
        cfr_lay.setSpacing(8)
        self._inline_confirm_btn = QPushButton(tr("Confirm Publish"))
        self._inline_confirm_btn.setObjectName("AccentButton")
        self._inline_confirm_btn.setFixedHeight(30)
        self._inline_confirm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._inline_confirm_btn.clicked.connect(self._on_inline_confirm_clicked)
        cfr_lay.addWidget(self._inline_confirm_btn, 1)
        self._cur_confirm_row.setVisible(False)
        cu_lay.addWidget(self._cur_confirm_row)

        cu_lay.addStretch(1)
        top_row.addWidget(cur_card, 30)
        outer.addLayout(top_row)

        # --- Middle Row: Active Run Tasks Table (70%) | Live Activity Feed (30%) ---
        mid_row = QHBoxLayout()
        mid_row.setSpacing(12)

        # 3. Active Run Tasks Card
        q_card = QFrame()
        q_card.setObjectName("QueueCard")
        q_lay = QVBoxLayout(q_card)
        q_lay.setContentsMargins(18, 14, 18, 14)
        q_lay.setSpacing(10)

        q_hdr = QHBoxLayout()
        q_hdr.setSpacing(8)
        q_ic = QLabel()
        q_ic._ytbs_self_themed = True
        q_ic.setPixmap(make_icon("queue", "#7C83FF", 16).pixmap(16, 16))
        self._pub_queue_ic = q_ic
        q_ttl = QLabel(tr("Active Run Tasks"))
        q_ttl.setObjectName("SectionTitle")

        self.status_filter_combo = QComboBox()
        self.status_filter_combo.setFixedHeight(30)
        self.status_filter_combo.addItem(tr("All Status"), "all")
        self.status_filter_combo.addItem(tr("Uploading"), "active")
        self.status_filter_combo.addItem(tr("Completed"), "completed")
        self.status_filter_combo.addItem(tr("Pending"), "pending")
        self.status_filter_combo.addItem(tr("Failed / Attention"), "failed")
        self.status_filter_combo.currentIndexChanged.connect(lambda _i: self.refresh_panel())

        self.pause_btn = QPushButton(tr("Pause"))
        self.pause_btn.setObjectName("SecondaryButton")
        self.pause_btn.setFixedHeight(30)
        self.pause_btn.setEnabled(False)
        self.pause_btn.clicked.connect(self.pause_requested.emit)

        self.resume_btn = QPushButton(tr("Resume"))
        self.resume_btn.setObjectName("SecondaryButton")
        self.resume_btn.setFixedHeight(30)
        self.resume_btn.setEnabled(False)
        self.resume_btn.clicked.connect(self.resume_requested.emit)

        self.stop_btn = QPushButton(tr("Stop Upload"))
        self.stop_btn.setObjectName("DangerButton")
        self.stop_btn.setFixedHeight(30)
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop_requested.emit)

        q_hdr.addWidget(q_ic)
        q_hdr.addWidget(q_ttl)
        q_hdr.addStretch(1)
        q_hdr.addWidget(self.status_filter_combo)
        q_hdr.addWidget(self.pause_btn)
        q_hdr.addWidget(self.resume_btn)
        q_hdr.addWidget(self.stop_btn)
        q_lay.addLayout(q_hdr)

        self.progress_table = _QueueProgressTable(0, 7)
        self.progress_table.setObjectName("LiveProgressTable")
        self.progress_table.setFrameShape(QFrame.Shape.NoFrame)
        self.progress_table.setShowGrid(False)
        self.progress_table.setAlternatingRowColors(False)
        self.progress_table.setWordWrap(False)
        self.progress_table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.progress_table.setHorizontalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)
        self.progress_table.verticalHeader().setVisible(False)
        self.progress_table.verticalHeader().setDefaultSectionSize(60)
        self.progress_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.progress_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.progress_table.setHorizontalHeaderLabels(
            [
                "#",
                tr("Video"),
                tr("Channel"),
                tr("Progress"),
                tr("Status"),
                tr("YouTube URL"),
                tr("Message"),
            ]
        )
        ph = self.progress_table.horizontalHeader()
        ph.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        ph.setStretchLastSection(False)
        ph.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        ph.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        ph.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        ph.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        ph.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        ph.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        ph.setSectionResizeMode(6, QHeaderView.ResizeMode.Interactive)
        self.progress_table.setColumnWidth(0, 26)
        self.progress_table.setColumnWidth(1, 210)
        self.progress_table.setColumnWidth(2, 122)
        self.progress_table.setColumnWidth(3, 122)
        self.progress_table.setColumnWidth(4, 118)
        self.progress_table.setColumnWidth(5, 170)
        self.progress_table.setColumnWidth(6, 110)
        for centered_col in (0, 4):
            hdr_it = self.progress_table.horizontalHeaderItem(centered_col)
            if hdr_it is not None:
                hdr_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.progress_table.setMinimumHeight(216)
        self.progress_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.progress_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.progress_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.progress_table.customContextMenuRequested.connect(self._open_context_menu)
        self.progress_table.cellDoubleClicked.connect(self._on_row_double_clicked)
        q_lay.addWidget(self.progress_table, 1)
        mid_row.addWidget(q_card, 70)

        # 4. Live Activity Feed Card
        act_card = QFrame()
        act_card.setObjectName("LiveActivityCard")
        act_lay = QVBoxLayout(act_card)
        act_lay.setContentsMargins(18, 14, 18, 14)
        act_lay.setSpacing(10)

        act_hdr = QHBoxLayout()
        act_hdr.setSpacing(8)
        act_ic = QLabel()
        act_ic._ytbs_self_themed = True
        act_ic.setPixmap(make_icon("waveform", "#7C83FF", 16).pixmap(16, 16))
        self._pub_activity_ic = act_ic
        act_ttl = QLabel(tr("Live Activity"))
        act_ttl.setObjectName("SectionTitle")
        self.view_history_link_btn = QPushButton(tr("View All →"))
        self.view_history_link_btn.setObjectName("AccentLinkButton")
        self.view_history_link_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.view_history_link_btn.clicked.connect(self.open_history_requested.emit)
        act_hdr.addWidget(act_ic)
        act_hdr.addWidget(act_ttl)
        act_hdr.addStretch(1)
        act_hdr.addWidget(self.view_history_link_btn)
        act_lay.addLayout(act_hdr)

        self.live_activity_feed = ActivityTimelineWidget()
        act_lay.addWidget(self.live_activity_feed, 1)
        mid_row.addWidget(act_card, 30)
        outer.addLayout(mid_row, 1)

        # --- Bottom Summary Bar (Queue-specific Retry Failed + Back to Queue + View History) ---
        sum_bar = QFrame()
        sum_bar.setObjectName("PublishSummaryBar")
        sb_lay = QHBoxLayout(sum_bar)
        sb_lay.setContentsMargins(18, 11, 18, 11)
        sb_lay.setSpacing(12)

        self._summary_badge = StatusBadge("Idle", "idle")
        sum_txt_col = QVBoxLayout()
        sum_txt_col.setContentsMargins(0, 0, 0, 0)
        sum_txt_col.setSpacing(2)
        self._summary_title = QLabel(tr("Upload Summary"))
        self._summary_title.setObjectName("SubSectionTitle")
        self._summary_note = QLabel(
            tr(
                "Select tasks in Queue Tasks and click Upload Selected to track live upload progress here."
            )
        )
        self._summary_note.setObjectName("MetaText")
        self._summary_note.setWordWrap(True)
        sum_txt_col.addWidget(self._summary_title)
        sum_txt_col.addWidget(self._summary_note)

        self.retry_failed_btn = QPushButton(tr("Retry Failed"))
        self.retry_failed_btn.setObjectName("SecondaryButton")
        self.retry_failed_btn.setVisible(False)
        self.retry_failed_btn.clicked.connect(self._on_retry_failed_clicked)

        self.back_to_queue_btn = QPushButton(tr("← Back to Queue"))
        self.back_to_queue_btn.setObjectName("SecondaryButton")
        self.back_to_queue_btn.clicked.connect(self.back_to_queue_requested.emit)

        self.view_history_btn = QPushButton(tr("View Upload History →"))
        self.view_history_btn.setObjectName("PrimaryButton")
        self.view_history_btn.setVisible(False)
        self.view_history_btn.clicked.connect(self.open_history_requested.emit)

        sb_lay.addWidget(self._summary_badge)
        sb_lay.addLayout(sum_txt_col, 1)
        sb_lay.addWidget(self.retry_failed_btn)
        sb_lay.addWidget(self.back_to_queue_btn)
        sb_lay.addWidget(self.view_history_btn)
        outer.addWidget(sum_bar)

        self._sync_action_icons()

    # ------------------------------------------------------------------
    # Theme Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _cur_thumb_fallback_style() -> str:
        if is_light_theme():
            return (
                "background-color: #F1F5F9; border: 1px solid #CBD5E1; "
                "border-radius: 8px; color: #64748B; font-size: 11px;"
            )
        return (
            "background-color: #0B0E17; border: 1px solid #232A42; "
            "border-radius: 8px; color: #758398; font-size: 11px;"
        )

    def _sync_action_icons(self) -> None:
        light = is_light_theme()
        fg = "#475569" if light else "#CBD5E1"
        danger = "#DC2626" if light else "#F87171"
        self.pause_btn.setIcon(make_icon("pause", fg, 12))
        self.resume_btn.setIcon(make_icon("play", fg, 12))
        self.stop_btn.setIcon(make_icon("stop", danger, 12))
        self.retry_failed_btn.setIcon(make_icon("reset", fg, 12))
        self._inline_confirm_btn.setIcon(make_icon("check_all", "#FFFFFF", 13))
        self._pub_elapsed_ic.setPixmap(
            make_icon("clock", "#64748B" if light else "#8E9BB5", 14).pixmap(14, 14)
        )
        for ic_lbl, ic_name, l_col, d_col in self._publish_kpi_icons:
            ic_lbl.setPixmap(make_icon(ic_name, l_col if light else d_col, 18).pixmap(18, 18))

    def refresh_theme(self) -> None:
        self.publish_donut.refresh_theme()
        self.live_activity_feed.refresh_theme()
        self._sync_action_icons()
        self.refresh_panel()

    # ------------------------------------------------------------------
    # Public Run Lifecycle API
    # ------------------------------------------------------------------
    def is_running(self) -> bool:
        return self._is_running

    def has_task(self, task_id: str) -> bool:
        return bool(task_id and task_id in self._task_rows)

    def start_run(
        self,
        tasks: list[dict[str, Any]],
        *,
        run_id: str | None = None,
        channel_avatars: dict[str, str] | None = None,
        pausable: bool = True,
    ) -> None:
        self._run_id = run_id
        self._pausable = bool(pausable)
        self._is_running = True
        self._is_paused = False
        self._stopped_by_user = False
        self._started_at = time.monotonic()
        if channel_avatars is not None:
            self._channel_avatars = dict(channel_avatars)

        self._active_task_ids = [str(t["id"]) for t in tasks if t.get("id")]
        self._task_rows = {str(t["id"]): copy.deepcopy(t) for t in tasks if t.get("id")}

        self.pause_btn.setEnabled(self._pausable and bool(self._active_task_ids))
        self.pause_btn.setText(tr("Pause"))
        self.resume_btn.setEnabled(False)
        self.stop_btn.setEnabled(bool(self._active_task_ids))

        self.live_activity_feed.clear_events()
        self.live_activity_feed.add_event(
            datetime.now().strftime("%H:%M:%S"),
            tr(f"Started upload run ({len(self._active_task_ids)} task(s))"),
            "info",
        )
        self._update_elapsed_label()
        self._elapsed_timer.start()
        self.refresh_panel()

    def set_run_id(self, run_id: str | None) -> None:
        self._run_id = run_id

    def set_paused(self, paused: bool) -> None:
        if not self._is_running:
            return
        self._is_paused = bool(paused)
        self.pause_btn.setEnabled(self._pausable and not self._is_paused)
        self.resume_btn.setEnabled(self._pausable and self._is_paused)
        self.live_activity_feed.add_event(
            datetime.now().strftime("%H:%M:%S"),
            tr("Upload run paused by user." if self._is_paused else "Upload run resumed."),
            "warning" if self._is_paused else "info",
        )
        self.refresh_panel()

    def add_activity_event(self, message: str, tone: str = "info") -> None:
        self.live_activity_feed.add_event(datetime.now().strftime("%H:%M:%S"), message, tone)

    def on_worker_progress(self, ev: dict[str, Any]) -> None:
        tid = str(ev.get("task_id") or "")
        if tid in self._task_rows:
            row = self._task_rows[tid]
            prev_stage = str(row.get("upload_stage") or "").lower()
            new_stage = str(ev.get("stage", row.get("upload_stage")) or "").lower()
            row["upload_stage"] = new_stage
            if ev.get("progress_percent") is not None:
                row["progress_percent"] = ev["progress_percent"]
            if ev.get("youtube_video_id"):
                row["youtube_video_id"] = ev["youtube_video_id"]
            if ev.get("youtube_video_url"):
                row["youtube_video_url"] = ev["youtube_video_url"]
            if ev.get("message") is not None:
                row["_live_msg"] = str(ev.get("message") or "")
            if new_stage in ("failed", "requires_attention"):
                row["error_message"] = ev.get("message")
            elif new_stage in ("completed", "scheduled", "verified", "uploading", "processing"):
                row["error_message"] = None

            if new_stage != prev_stage:
                title = str(row.get("title") or row.get("video_filename") or "Video")
                tone = (
                    "success"
                    if new_stage in ("completed", "scheduled", "verified")
                    else (
                        "error"
                        if new_stage in ("failed", "cancelled")
                        else (
                            "warning"
                            if new_stage in ("requires_attention", "awaiting_confirmation")
                            else "info"
                        )
                    )
                )
                stage_disp = new_stage.replace("_", " ").title()
                self.live_activity_feed.add_event(
                    datetime.now().strftime("%H:%M:%S"),
                    f"{title} — {stage_disp}",
                    tone,
                )
        self.refresh_panel()

    def on_worker_finished(self, summary: dict[str, Any]) -> None:
        cancelled = bool(summary.get("cancelled"))
        self._is_running = False
        self._is_paused = False
        self._stopped_by_user = cancelled
        self._run_id = None
        self._elapsed_timer.stop()
        self.pause_btn.setEnabled(False)
        self.resume_btn.setEnabled(False)
        self.stop_btn.setEnabled(False)
        self.live_activity_feed.add_event(
            datetime.now().strftime("%H:%M:%S"),
            tr("Upload run stopped by user." if cancelled else "Upload run finished."),
            "warning" if cancelled else "success",
        )
        self.refresh_panel()

    def on_worker_error(self, exc: Exception) -> None:
        self._is_running = False
        self._is_paused = False
        self._run_id = None
        self._elapsed_timer.stop()
        self.pause_btn.setEnabled(False)
        self.resume_btn.setEnabled(False)
        self.stop_btn.setEnabled(False)
        self.live_activity_feed.add_event(
            datetime.now().strftime("%H:%M:%S"),
            tr(f"Upload runner error: {exc}"),
            "error",
        )
        self.refresh_panel()

    def on_task_snapshot_updated(self, task: dict[str, Any]) -> None:
        tid = str(task.get("id") or "")
        if not tid or tid not in self._task_rows:
            return
        prev = self._task_rows[tid]
        prev_stage = str(prev.get("upload_stage") or prev.get("state") or "").lower()
        updated = copy.deepcopy(task)
        if not updated.get("_live_msg") and prev.get("_live_msg"):
            updated["_live_msg"] = prev["_live_msg"]
        self._task_rows[tid] = updated

        new_stage = str(updated.get("upload_stage") or updated.get("state") or "").lower()
        if new_stage != prev_stage:
            title = str(updated.get("title") or updated.get("video_filename") or "Video")
            tone = (
                "success"
                if new_stage in ("completed", "scheduled", "verified")
                else (
                    "error"
                    if new_stage in ("failed", "cancelled")
                    else (
                        "warning"
                        if new_stage in ("requires_attention", "awaiting_confirmation")
                        else "info"
                    )
                )
            )
            self.live_activity_feed.add_event(
                datetime.now().strftime("%H:%M:%S"),
                f"{title} — {new_stage.replace('_', ' ').title()}",
                tone,
            )

        # If running without a batch run_id (single-task or simulated), auto-complete once all hit terminal stages
        if self._is_running and self._run_id is None and self._active_task_ids:
            all_done = all(
                str(self._task_rows.get(id_, {}).get("upload_stage") or "").lower() in _TERMINAL_STAGES
                for id_ in self._active_task_ids
            )
            if all_done:
                any_cancelled = any(
                    str(self._task_rows.get(id_, {}).get("upload_stage") or "").lower() == "cancelled"
                    for id_ in self._active_task_ids
                )
                self.on_worker_finished({"cancelled": any_cancelled})
                return

        self.refresh_panel()

    def hydrate_from_queue_tasks(
        self,
        tasks: list[dict[str, Any]],
        channel_avatars: dict[str, str] | None = None,
    ) -> None:
        if channel_avatars is not None:
            self._channel_avatars = dict(channel_avatars)
        if self._is_running or self._active_task_ids:
            self.refresh_panel()
            return
        active = [
            t
            for t in tasks
            if str(t.get("upload_stage") or "").lower() in (_ACTIVE_STAGES | {"awaiting_confirmation"})
        ]
        if not active:
            return
        self._active_task_ids = [str(t["id"]) for t in active if t.get("id")]
        self._task_rows = {str(t["id"]): copy.deepcopy(t) for t in active if t.get("id")}
        self._is_running = True
        self._pausable = False
        self.pause_btn.setEnabled(False)
        self.resume_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.live_activity_feed.clear_events()
        self.live_activity_feed.add_event(
            datetime.now().strftime("%H:%M:%S"),
            tr(f"Attached to {len(active)} active queue task(s)"),
            "info",
        )
        self._started_at = time.monotonic()
        self._elapsed_timer.start()
        self.refresh_panel()

    # ------------------------------------------------------------------
    # Rendering & Progress Aggregation
    # ------------------------------------------------------------------
    def _update_elapsed_label(self) -> None:
        if self._started_at is None:
            return
        elapsed = max(0, int(time.monotonic() - self._started_at))
        hrs, rem = divmod(elapsed, 3600)
        mins, secs = divmod(rem, 60)
        self._publish_elapsed_lbl.setText(tr(f"Elapsed: {hrs:02d}:{mins:02d}:{secs:02d}"))

    @staticmethod
    def _compute_task_progress_weight(stage: str, raw_pct: int) -> float:
        st = stage.lower()
        if st in _TERMINAL_STAGES:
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

    @staticmethod
    def _stage_presentation(stage: str) -> tuple[str, str, str]:
        st = (stage or "queued").strip().lower()
        if st == "completed":
            return ("Completed", "completed", "Published successfully")
        if st == "scheduled":
            return ("Scheduled", "scheduled", "Scheduled successfully")
        if st == "verified":
            return ("Verified", "verified", "Verified successfully")
        if st == "uploading":
            return ("Uploading", "uploading", "Uploading...")
        if st == "awaiting_confirmation":
            return ("Confirm", "awaiting_confirmation", "Awaiting confirmation")
        if st == "cooldown":
            return ("Cooldown", "pending", "Waiting cooldown...")
        if st in (
            "processing",
            "details_saving",
            "thumbnail_saving",
            "visibility_configuring",
            "verifying",
            "preparing",
            "browser_starting",
            "authenticating",
        ):
            return (st.replace("_", " ").title(), st, f"{st.replace('_', ' ').title()}...")
        if st == "failed":
            return ("Failed", "failed", "Upload failed")
        if st == "cancelled":
            return ("Cancelled", "cancelled", "Cancelled")
        if st == "requires_attention":
            return ("Attention", st, "Requires attention")
        return ("Pending", "pending", "Waiting in queue")

    def _schedule_async_thumbs(
        self,
        tasks: list[tuple[str, str, str, float | int | None]],
    ) -> None:
        dedup: list[tuple[str, str, str, float | int | None]] = []
        seen: set[tuple[str, str]] = set()
        for cache_key, mode, path, duration_s in tasks:
            sig = (mode, cache_key)
            if sig in seen:
                continue
            seen.add(sig)
            if mode == "image" and cache_key in self._THUMB_CACHE:
                continue
            if mode == "video" and cache_key in self._VIDEO_FRAME_CACHE:
                continue
            dedup.append((cache_key, mode, path, duration_s))
        if not dedup:
            return

        gen = self._thumb_gen
        runnable = _ScheduleThumbBatchRunnable(gen, dedup, lambda g: g == self._thumb_gen)
        self._active_thumb_runnables.add(runnable)

        def _on_batch(batch_gen: int, results: list[tuple[str, str, QImage]]) -> None:
            try:
                _ = self.isVisible()
            except RuntimeError:
                return
            if batch_gen != self._thumb_gen:
                return
            for cache_key, mode, img in results:
                pm = QPixmap.fromImage(img) if not img.isNull() else QPixmap()
                if mode == "image":
                    if len(self._THUMB_CACHE) > 256:
                        self._THUMB_CACHE.clear()
                    self._THUMB_CACHE[cache_key] = pm
                else:
                    if len(self._VIDEO_FRAME_CACHE) > 256:
                        self._VIDEO_FRAME_CACHE.clear()
                    self._VIDEO_FRAME_CACHE[cache_key] = pm
                labels = self._thumb_labels_by_key.pop((mode, cache_key), [])
                if not pm.isNull():
                    rounded = make_rounded_pixmap(pm, 80, 45, 5.5)
                    for lbl in labels:
                        try:
                            lbl.setPixmap(rounded)
                        except RuntimeError:
                            pass

        def _on_done(_done_gen: int) -> None:
            self._active_thumb_runnables.discard(runnable)

        runnable.signals.batch_ready.connect(_on_batch)
        runnable.signals.finished.connect(_on_done)
        QThreadPool.globalInstance().start(runnable)

    def _make_channel_cell(self, ch_name: str, ch_id: str) -> QWidget:
        wrap = QWidget()
        wrap.setStyleSheet("background: transparent;")
        wrap._ytbs_self_themed = True
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(4, 4, 6, 4)
        lay.setSpacing(6)

        av_lbl = QLabel()
        av_lbl._ytbs_self_themed = True
        av_lbl.setFixedSize(22, 22)
        av_lbl.setStyleSheet("background: transparent; border: none;")
        av_lbl.setPixmap(
            render_channel_avatar_pixmap(
                ch_name or "?",
                seed=ch_id,
                size=22,
                avatar_path=self._channel_avatars.get(ch_id),
            )
        )
        name_lbl = TemplateElidedLabel(ch_name or "—")
        name_lbl._ytbs_self_themed = True
        name_lbl.setObjectName("UQChannelNameLabel")
        name_lbl.setToolTip(ch_name or "")
        lay.addWidget(av_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(name_lbl, 1, Qt.AlignmentFlag.AlignVCenter)
        return wrap

    def refresh_panel(self) -> None:
        light = is_light_theme()
        title_fg = "#0F172A" if light else "#F1F5F9"
        muted_fg = "#64748B" if light else "#8B95A5"
        link_fg = "#2563EB" if light else "#7B88FF"

        tasks = [self._task_rows[tid] for tid in self._active_task_ids if tid in self._task_rows]
        counts = {
            "total": len(tasks),
            "waiting": 0,
            "active": 0,
            "completed": 0,
            "failed": 0,
            "attention": 0,
            "cancelled": 0,
        }
        weights: list[float] = []
        active_task: dict[str, Any] | None = None
        awaiting_task: dict[str, Any] | None = None
        retryable_tasks: list[dict[str, Any]] = []

        flt = str(self.status_filter_combo.currentData() or "all")
        filtered_rows: list[tuple[int, dict[str, Any], str, int]] = []

        for i, t in enumerate(tasks):
            stage = str(t.get("upload_stage") or t.get("state") or "queued").lower()
            pct = int(t.get("progress_percent") or 0)
            weights.append(self._compute_task_progress_weight(stage, pct))

            if awaiting_task is None and stage == "awaiting_confirmation":
                awaiting_task = t
            if active_task is None and stage in _ACTIVE_STAGES:
                active_task = t
            if stage in _RETRYABLE_STAGES:
                retryable_tasks.append(t)

            if stage in ("queued", "pending", "preparing", "browser_starting", "authenticating", "cooldown"):
                counts["waiting"] += 1
                bucket = "pending"
            elif stage in (
                "uploading",
                "processing",
                "details_saving",
                "thumbnail_saving",
                "visibility_configuring",
                "verifying",
            ):
                counts["active"] += 1
                bucket = "active"
            elif stage in ("completed", "scheduled", "verified"):
                counts["completed"] += 1
                bucket = "completed"
            elif stage == "cancelled":
                counts["cancelled"] += 1
                bucket = "failed"
            elif stage == "failed":
                counts["failed"] += 1
                bucket = "failed"
            elif stage in ("requires_attention", "awaiting_confirmation"):
                counts["attention"] += 1
                bucket = "failed"
            else:
                bucket = "pending"

            if flt == "all" or flt == bucket:
                filtered_rows.append((i + 1, t, stage, pct))

        # Target channel chip in ProgressCard header
        has_run = bool(tasks)
        if has_run:
            ch_id = str(tasks[0].get("channel_id") or "")
            ch_name = str(tasks[0].get("channel_name") or "").strip()
            if ch_name:
                self._run_ch_avatar.setPixmap(
                    render_channel_avatar_pixmap(
                        ch_name, seed=ch_id, size=20, avatar_path=self._channel_avatars.get(ch_id)
                    )
                )
                self._run_ch_name.setText(ch_name)
                self._run_channel_chip.setVisible(True)
            else:
                self._run_channel_chip.setVisible(False)
        else:
            self._run_channel_chip.setVisible(False)

        # Render Active Run Tasks table
        self._thumb_gen += 1
        self._thumb_labels_by_key.clear()
        pending_thumbs: list[tuple[str, str, str, float | int | None]] = []

        self.progress_table.setRowCount(0)
        self.progress_table.setRowCount(len(filtered_rows))
        for row_i, (seq_num, t, stage, pct) in enumerate(filtered_rows):
            tid = str(t.get("id") or "")
            num_item = QTableWidgetItem(str(seq_num))
            num_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            num_item.setForeground(QColor(muted_fg))
            self.progress_table.setItem(row_i, 0, num_item)

            # Col 1: Video thumbnail + title + filename/schedule subtitle
            tp = str(t.get("thumbnail_file_path") or t.get("thumbnail_path") or "").strip()
            vp = str(t.get("video_path") or t.get("video_file_path") or "").strip()
            dur = t.get("duration_sec") or t.get("duration_seconds")
            title_txt = str(t.get("title") or t.get("video_filename") or "")
            fn_txt = str(t.get("video_filename") or "")
            vis_txt = str(t.get("visibility") or "").capitalize()
            sched_txt = _format_task_schedule_compact(t)
            meta_parts = [p for p in (fn_txt if fn_txt != title_txt else "", vis_txt, sched_txt) if p]
            meta_txt = " · ".join(meta_parts) or fn_txt or "—"

            vid_item = QTableWidgetItem("")
            vid_item.setData(Qt.ItemDataRole.UserRole, tid)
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
            th_lbl._ytbs_self_themed = True
            th_lbl.setFixedSize(tw, th)
            th_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            th_lbl.setStyleSheet("background: transparent; border: none;")

            loaded_pm = QPixmap()
            if tp and Path(tp).is_file():
                cached = self._THUMB_CACHE.get(tp)
                if cached is not None:
                    if not cached.isNull():
                        loaded_pm = make_rounded_pixmap(cached, tw, th, 5.5)
                else:
                    self._thumb_labels_by_key.setdefault(("image", tp), []).append(th_lbl)
                    pending_thumbs.append((tp, "image", tp, None))
            elif vp:
                vkey = compute_video_frame_cache_key(vp, dur)
                cached_v = self._VIDEO_FRAME_CACHE.get(vkey)
                if cached_v is not None:
                    if not cached_v.isNull():
                        loaded_pm = make_rounded_pixmap(cached_v, tw, th, 5.5)
                else:
                    self._thumb_labels_by_key.setdefault(("video", vkey), []).append(th_lbl)
                    pending_thumbs.append((vkey, "video", vp, dur))

            th_lbl.setPixmap(
                loaded_pm if not loaded_pm.isNull() else make_video_thumb_placeholder_pixmap(tw, th)
            )
            vid_lay.addWidget(th_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

            tv_col = QVBoxLayout()
            tv_col.setContentsMargins(0, 0, 0, 0)
            tv_col.setSpacing(2)
            tv_col.setAlignment(Qt.AlignmentFlag.AlignVCenter)
            t_lbl = TemplateElidedLabel(title_txt)
            t_lbl._ytbs_self_themed = True
            t_lbl.setStyleSheet(
                f"background: transparent; color: {title_fg}; font-size: 12px; font-weight: 600;"
            )
            t_lbl.setToolTip(title_txt)
            m_lbl = TemplateElidedLabel(meta_txt)
            m_lbl._ytbs_self_themed = True
            m_lbl.setStyleSheet(f"background: transparent; color: {muted_fg}; font-size: 11px;")
            m_lbl.setToolTip(meta_txt)
            tv_col.addWidget(t_lbl)
            tv_col.addWidget(m_lbl)
            vid_lay.addLayout(tv_col, 1)
            self.progress_table.setCellWidget(row_i, 1, vid_wrap)

            # Col 2: Channel
            ch_id = str(t.get("channel_id") or "")
            ch_name = str(t.get("channel_name") or "—")
            ch_item = QTableWidgetItem("")
            ch_item.setData(Qt.ItemDataRole.UserRole, ch_name)
            self.progress_table.setItem(row_i, 2, ch_item)
            self.progress_table.setCellWidget(row_i, 2, self._make_channel_cell(ch_name, ch_id))

            # Col 3: Progress bar + %
            badge_lbl, tone_key, default_msg = self._stage_presentation(stage)
            disp_pct = (
                100
                if stage in ("completed", "scheduled", "verified")
                else (0 if stage in ("queued", "pending") else pct)
            )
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

            # Col 4: Status Badge
            self.progress_table.setItem(row_i, 4, QTableWidgetItem(""))
            st_wrap = QWidget()
            st_wrap.setStyleSheet("background: transparent;")
            st_wrap._ytbs_self_themed = True
            st_lay = QHBoxLayout(st_wrap)
            st_lay.setContentsMargins(2, 0, 2, 0)
            st_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
            st_lay.addWidget(PublishStatusBadge(badge_lbl, tone_key))
            self.progress_table.setCellWidget(row_i, 4, st_wrap)

            # Col 5: YouTube URL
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
                u_btn.setToolTip(
                    tr("Click to open in browser · Right-click for options") + f"\n{resolved_url}"
                )
                u_btn.clicked.connect(
                    lambda _c=False, target=resolved_url: QDesktopServices.openUrl(QUrl(target))
                )
                u_btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                u_btn.customContextMenuRequested.connect(
                    lambda p, r=row_i, b=u_btn: self._open_context_menu(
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
            if t.get("error_message"):
                msg_item.setForeground(QColor("#DC2626" if light else "#F87171"))
            self.progress_table.setItem(row_i, 6, msg_item)

        if pending_thumbs:
            self._schedule_async_thumbs(pending_thumbs)

        # Aggregate KPIs & Donut
        total = counts["total"]
        succeeded = counts["completed"]
        failed_total = counts["failed"] + counts["attention"] + counts["cancelled"]
        finished = succeeded + failed_total
        overall_pct = int(round(sum(weights) / total)) if total > 0 else 0
        overall_pct = max(0, min(100, overall_pct))

        donut_status = (
            "stopped"
            if self._stopped_by_user and not self._is_running
            else (
                "failed"
                if (counts["failed"] + counts["attention"]) > 0 and not self._is_running
                else (
                    "completed"
                    if total > 0 and finished >= total and not self._is_running
                    else ("uploading" if self._is_running else "idle")
                )
            )
        )
        self.publish_donut.set_progress(overall_pct, status=donut_status)
        self.live_progress_bar.setValue(overall_pct)
        self._kpi_total_lbl.setText(str(total))
        self._kpi_done_lbl.setText(str(succeeded))
        self._kpi_active_lbl.setText(str(counts["active"]))
        self._kpi_pending_lbl.setText(str(counts["waiting"]))
        self._kpi_failed_lbl.setText(str(failed_total))

        if total == 0:
            self._publish_headline_lbl.setText(tr("Ready to monitor selected uploads"))
        elif self._is_running or counts["active"] > 0:
            self._publish_headline_lbl.setText(tr(f"{succeeded} of {total} tasks completed"))
        else:
            self._publish_headline_lbl.setText(
                tr(f"Finished: {succeeded} of {total} tasks completed")
            )

        # Current Upload Focus Card (prioritize awaiting_confirmation so user can act immediately)
        focus_task = awaiting_task or active_task
        if focus_task is not None:
            f_tid = str(focus_task.get("id") or "")
            f_stage_raw = str(focus_task.get("upload_stage") or "").lower()
            f_pct = int(focus_task.get("progress_percent") or 0)
            f_title = str(focus_task.get("title") or focus_task.get("video_filename") or "")
            f_ch = str(focus_task.get("channel_name") or "").strip()
            f_vis = str(focus_task.get("visibility") or "").capitalize()
            f_sched = _format_task_schedule_compact(focus_task)
            f_meta = " · ".join([p for p in (f_ch, f_vis, f_sched) if p]) or str(
                focus_task.get("video_filename") or "—"
            )
            f_msg = str(
                focus_task.get("_live_msg")
                or f_stage_raw.replace("_", " ").title()
            )
            self._cur_upload_title.setText(f_title)
            self._cur_upload_meta.setText(f_meta)
            self._cur_upload_bar.setValue(max(0, min(100, f_pct)))
            self._cur_upload_pct_lbl.setText(f"{f_pct}%")
            self._cur_upload_stage_lbl.setText(tr(f_msg))

            tp = str(focus_task.get("thumbnail_file_path") or focus_task.get("thumbnail_path") or "").strip()
            vp = str(focus_task.get("video_path") or focus_task.get("video_file_path") or "").strip()
            dur = focus_task.get("duration_sec") or focus_task.get("duration_seconds")
            f_pm = QPixmap()
            if tp and Path(tp).is_file():
                f_pm = self._THUMB_CACHE.get(tp) or QPixmap(tp)
            elif vp:
                vkey = compute_video_frame_cache_key(vp, dur)
                cached_v = self._VIDEO_FRAME_CACHE.get(vkey)
                if cached_v is not None and not cached_v.isNull():
                    f_pm = cached_v
            self._cur_upload_thumb.setStyleSheet("background: transparent; border: none;")
            self._cur_upload_thumb.setPixmap(
                make_rounded_pixmap(f_pm, 124, 70, 8.0)
                if not f_pm.isNull()
                else make_video_thumb_placeholder_pixmap(124, 70)
            )
            is_confirm = f_stage_raw == "awaiting_confirmation"
            self._confirm_target_task_id = f_tid if is_confirm else None
            self._cur_confirm_row.setVisible(is_confirm)
        elif total > 0 and not self._is_running:
            self._confirm_target_task_id = None
            self._cur_confirm_row.setVisible(False)
            last_t = tasks[-1]
            tp = str(last_t.get("thumbnail_file_path") or last_t.get("thumbnail_path") or "").strip()
            pm_last = (self._THUMB_CACHE.get(tp) or QPixmap(tp)) if (tp and Path(tp).is_file()) else QPixmap()
            self._cur_upload_thumb.setStyleSheet("background: transparent; border: none;")
            self._cur_upload_thumb.setPixmap(
                make_rounded_pixmap(pm_last, 124, 70, 8.0)
                if not pm_last.isNull()
                else make_video_thumb_placeholder_pixmap(124, 70)
            )
            self._cur_upload_title.setText(
                tr("Run stopped" if self._stopped_by_user else "Run complete")
            )
            self._cur_upload_meta.setText(tr(f"{succeeded}/{total} succeeded"))
            self._cur_upload_bar.setValue(overall_pct)
            self._cur_upload_pct_lbl.setText(f"{overall_pct}%")
            self._cur_upload_stage_lbl.setText(
                tr(
                    "Upload stopped by user."
                    if self._stopped_by_user
                    else "All tasks in this run have finished."
                )
            )
        else:
            self._confirm_target_task_id = None
            self._cur_confirm_row.setVisible(False)
            self._cur_upload_thumb.setPixmap(QPixmap())
            self._cur_upload_thumb.setStyleSheet(self._cur_thumb_fallback_style())
            self._cur_upload_thumb.setText(tr("Waiting"))
            self._cur_upload_title.setText(tr("No active upload"))
            self._cur_upload_meta.setText("—")
            self._cur_upload_bar.setValue(0)
            self._cur_upload_pct_lbl.setText("0%")
            self._cur_upload_stage_lbl.setText(tr("No tasks in active run yet"))

        # Bottom Summary Bar
        if self._is_running:
            self._summary_badge.set_status(
                "Paused" if self._is_paused else "Uploading",
                "paused" if self._is_paused else "uploading",
            )
            self._summary_title.setText(
                tr("Upload paused" if self._is_paused else "Queue upload in progress")
            )
            self._summary_note.setText(
                tr(
                    "You can switch back to Queue Tasks anytime — uploads continue running in the background."
                )
            )
            self.retry_failed_btn.setVisible(False)
            self.view_history_btn.setVisible(False)
        elif total > 0:
            self._summary_badge.set_status(
                "Stopped" if self._stopped_by_user else "Completed",
                "stopped" if self._stopped_by_user else "completed",
            )
            self._summary_title.setText(
                tr("Upload stopped by user" if self._stopped_by_user else "Upload run finished")
            )
            self._summary_note.setText(
                tr(
                    f"{succeeded} succeeded · {counts['failed'] + counts['cancelled']} failed · {counts['attention']} need attention"
                )
            )
            n_retry = len(retryable_tasks)
            self.retry_failed_btn.setText(tr(f"Retry Failed ({n_retry})"))
            self.retry_failed_btn.setVisible(n_retry > 0)
            self.view_history_btn.setVisible(True)
        else:
            self._summary_badge.set_status("Idle", "idle")
            self._summary_title.setText(tr("Upload Summary"))
            self._summary_note.setText(
                tr(
                    "Select tasks in Queue Tasks and click Upload Selected to track live upload progress here."
                )
            )
            self.retry_failed_btn.setVisible(False)
            self.view_history_btn.setVisible(False)

        suffix = f"{succeeded}/{total}" if (self._is_running and total > 0) else ""
        self.run_summary_changed.emit(self._is_running, suffix)

    # ------------------------------------------------------------------
    # Operational Interactions
    # ------------------------------------------------------------------
    def _on_inline_confirm_clicked(self) -> None:
        if self._confirm_target_task_id:
            self.confirm_task_requested.emit(self._confirm_target_task_id)

    def _on_retry_failed_clicked(self) -> None:
        failed = [
            copy.deepcopy(self._task_rows[tid])
            for tid in self._active_task_ids
            if tid in self._task_rows
            and str(self._task_rows[tid].get("upload_stage") or "").lower() in _RETRYABLE_STAGES
        ]
        if failed:
            self.retry_tasks_requested.emit(failed)

    def _task_id_at_row(self, row: int) -> str:
        it = self.progress_table.item(row, 1)
        return str(it.data(Qt.ItemDataRole.UserRole) or "") if it is not None else ""

    def _on_row_double_clicked(self, row: int, _col: int) -> None:
        tid = self._task_id_at_row(row)
        if tid:
            self.inspect_task_requested.emit(tid)

    def _open_context_menu(self, pos: QPoint, *, row_override: int | None = None) -> None:
        row = row_override if row_override is not None else self.progress_table.rowAt(pos.y())
        if row < 0 or row >= self.progress_table.rowCount():
            return
        self.progress_table.selectRow(row)
        tid = self._task_id_at_row(row)
        task = self._task_rows.get(tid)
        stage = str((task or {}).get("upload_stage") or "").lower()

        url_item = self.progress_table.item(row, 5)
        url = str(url_item.data(Qt.ItemDataRole.UserRole) or "").strip() if url_item is not None else ""

        menu = QMenu(self)
        inspect_act = menu.addAction(tr("Inspect in Queue"))
        confirm_act = menu.addAction(tr("Confirm Publish"))
        retry_act = menu.addAction(tr("Retry Task"))
        shots_act = menu.addAction(tr("View Diagnostic Screenshots"))
        menu.addSeparator()
        copy_act = menu.addAction(tr("Copy YouTube URL"))
        open_act = menu.addAction(tr("Open in Default Browser"))

        inspect_act.setEnabled(bool(tid))
        confirm_act.setEnabled(bool(tid) and stage == "awaiting_confirmation")
        retry_act.setEnabled(bool(task) and stage in _RETRYABLE_STAGES and not self._is_running)
        shots_act.setEnabled(bool(tid))
        copy_act.setEnabled(bool(url))
        open_act.setEnabled(bool(url))

        chosen = menu.exec(self.progress_table.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen is inspect_act and tid:
            self.inspect_task_requested.emit(tid)
        elif chosen is confirm_act and tid:
            self.confirm_task_requested.emit(tid)
        elif chosen is retry_act and task is not None:
            self.retry_tasks_requested.emit([copy.deepcopy(task)])
        elif chosen is shots_act and tid:
            self.open_screenshots_requested.emit(tid)
        elif chosen is copy_act and url:
            QApplication.clipboard().setText(url)
        elif chosen is open_act and url:
            QDesktopServices.openUrl(QUrl(url))
