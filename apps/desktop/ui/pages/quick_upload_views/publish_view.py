"""Step 3 (Publish) builder: Studio Bento 2x2 layout + harmonized bottom Upload Summary bar."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from ui.components import (
    ActivityTimelineWidget,
    CircularProgressWidget,
    StatusBadge,
    make_icon,
)
from ui.styles.theme_manager import is_light_theme

if TYPE_CHECKING:
    from ui.pages.quick_upload import QuickUploadPage


class _UploadQueueTable(QTableWidget):
    """QTableWidget keeping the Video column readable while expanding cleanly on wide screens."""

    _MIN_VIDEO_COL = 240

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.columnCount() < 7:
            return
        fixed = sum(self.columnWidth(c) for c in (0, 2, 3, 4, 5, 6))
        avail = max(self._MIN_VIDEO_COL, self.viewport().width() - fixed - 2)
        if self.columnWidth(1) != avail:
            self.setColumnWidth(1, avail)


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
    lbl = QLabel(label_text)
    lbl.setObjectName("MetaText")
    txt_col.addWidget(val)
    txt_col.addWidget(lbl)

    lay.addWidget(ic_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
    lay.addLayout(txt_col)
    parent_row.addWidget(box, 1)
    return (val, ic_lbl)


def build_publish_step(page: QuickUploadPage) -> QWidget:
    """Assemble Step 3 (Publish): Batch Progress + Current Upload, Upload Queue + Live Activity, Summary Bar."""
    light = is_light_theme()
    step_w = QWidget()
    outer = QVBoxLayout(step_w)
    outer.setContentsMargins(16, 8, 16, 8)
    outer.setSpacing(12)

    # --- Top Row: Batch Upload Progress (left 68%) | Current Upload Focus (right 32%) ---
    top_row = QHBoxLayout()
    top_row.setSpacing(12)

    # 1. Batch Upload Progress Card
    page.progress_panel = QFrame()
    page.progress_panel.setObjectName("ProgressCard")
    pp_lay = QVBoxLayout(page.progress_panel)
    pp_lay.setContentsMargins(18, 14, 18, 14)
    pp_lay.setSpacing(12)

    pp_hdr = QHBoxLayout()
    pp_hdr.setSpacing(8)
    pp_ic = QLabel()
    pp_ic._ytbs_self_themed = True
    pp_ic.setPixmap(make_icon("rocket", "#7C83FF", 18).pixmap(18, 18))
    page._pub_progress_ic = pp_ic
    pp_ttl = QLabel("Batch Upload Progress")
    pp_ttl.setObjectName("SectionTitle")

    elapsed_ic = QLabel()
    elapsed_ic._ytbs_self_themed = True
    elapsed_ic.setPixmap(make_icon("clock", "#64748B" if light else "#8E9BB5", 14).pixmap(14, 14))
    page._pub_elapsed_ic = elapsed_ic
    page._publish_elapsed_lbl = QLabel("Elapsed: 00:00:00")
    page._publish_elapsed_lbl.setObjectName("PublishElapsedLabel")

    pp_hdr.addWidget(pp_ic)
    pp_hdr.addWidget(pp_ttl)
    pp_hdr.addStretch(1)
    pp_hdr.addWidget(elapsed_ic, 0, Qt.AlignmentFlag.AlignVCenter)
    pp_hdr.addWidget(page._publish_elapsed_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
    pp_lay.addLayout(pp_hdr)

    pp_body = QHBoxLayout()
    pp_body.setSpacing(24)
    page.publish_donut = CircularProgressWidget(118)
    pp_body.addWidget(page.publish_donut, 0, Qt.AlignmentFlag.AlignVCenter)

    pp_right = QVBoxLayout()
    pp_right.setSpacing(12)
    pp_right.addStretch(1)
    page._publish_headline_lbl = QLabel("Ready to start batch upload")
    page._publish_headline_lbl.setObjectName("PublishHeadline")
    pp_right.addWidget(page._publish_headline_lbl)

    page.live_progress_bar = QProgressBar()
    page.live_progress_bar.setObjectName("BatchUploadProgressBar")
    page.live_progress_bar.setRange(0, 100)
    page.live_progress_bar.setValue(0)
    page.live_progress_bar.setTextVisible(False)
    page.live_progress_bar.setFixedHeight(10)
    pp_right.addWidget(page.live_progress_bar)

    # 5-Column Icon KPI Strip with hairline vertical dividers
    kpi_row = QHBoxLayout()
    kpi_row.setContentsMargins(0, 4, 0, 0)
    kpi_row.setSpacing(14)
    page._kpi_total_lbl, kpi_tot_ic = _make_icon_kpi_item(
        "play_total", "#64748B" if light else "#94A3B8", "Total", "0", kpi_row
    )
    kpi_row.addWidget(_make_kpi_divider(), 0, Qt.AlignmentFlag.AlignVCenter)
    page._kpi_done_lbl, kpi_done_ic = _make_icon_kpi_item(
        "check_circle_filled", "#10B981" if light else "#22C55E", "Completed", "0", kpi_row
    )
    kpi_row.addWidget(_make_kpi_divider(), 0, Qt.AlignmentFlag.AlignVCenter)
    page._kpi_active_lbl, kpi_act_ic = _make_icon_kpi_item(
        "upload", "#4F46E5" if light else "#6366F1", "Uploading", "0", kpi_row
    )
    kpi_row.addWidget(_make_kpi_divider(), 0, Qt.AlignmentFlag.AlignVCenter)
    page._kpi_pending_lbl, kpi_pend_ic = _make_icon_kpi_item(
        "clock_filled", "#64748B" if light else "#7B88A8", "Pending", "0", kpi_row
    )
    kpi_row.addWidget(_make_kpi_divider(), 0, Qt.AlignmentFlag.AlignVCenter)
    page._kpi_failed_lbl, kpi_fail_ic = _make_icon_kpi_item(
        "alert_circle_filled", "#DC2626" if light else "#EF4444", "Failed", "0", kpi_row
    )
    page._publish_kpi_icons = [
        (kpi_tot_ic, "play_total", "#64748B", "#94A3B8"),
        (kpi_done_ic, "check_circle_filled", "#10B981", "#22C55E"),
        (kpi_act_ic, "upload", "#4F46E5", "#6366F1"),
        (kpi_pend_ic, "clock_filled", "#64748B", "#7B88A8"),
        (kpi_fail_ic, "alert_circle_filled", "#DC2626", "#EF4444"),
    ]
    pp_right.addLayout(kpi_row)
    pp_right.addStretch(1)

    # Hidden legacy summary label kept for internal diagnostics / test parity
    page._progress_counters_label = QLabel(
        "Total: 0 · Waiting: 0 · Uploading: 0 · Processing: 0 · Scheduled: 0 · Published: 0 · Failed: 0 · Attention: 0"
    )
    page._progress_counters_label.setVisible(False)
    pp_right.addWidget(page._progress_counters_label)

    pp_body.addLayout(pp_right, 1)
    pp_lay.addLayout(pp_body)
    top_row.addWidget(page.progress_panel, 70)

    # 2. Current Upload Focus Card
    cur_card = QFrame()
    cur_card.setObjectName("CurrentUploadCard")
    page._current_upload_card = cur_card
    cu_lay = QVBoxLayout(cur_card)
    cu_lay.setContentsMargins(18, 16, 18, 16)
    cu_lay.setSpacing(12)

    cu_hdr = QHBoxLayout()
    cu_hdr.setSpacing(8)
    cu_dot = QLabel()
    cu_dot._ytbs_self_themed = True
    cu_dot.setFixedSize(10, 10)
    cu_dot.setStyleSheet("background-color: #6B75FF; border-radius: 5px;")
    page._cur_upload_dot = cu_dot
    cu_ttl = QLabel("Current Upload")
    cu_ttl.setObjectName("SectionTitle")
    cu_hdr.addWidget(cu_dot)
    cu_hdr.addWidget(cu_ttl)
    cu_hdr.addStretch(1)
    cu_lay.addLayout(cu_hdr)

    cu_hero = QHBoxLayout()
    cu_hero.setSpacing(12)
    page._cur_upload_thumb = QLabel("Waiting")
    page._cur_upload_thumb._ytbs_self_themed = True
    page._cur_upload_thumb.setFixedSize(124, 70)
    page._cur_upload_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
    page._cur_upload_thumb.setStyleSheet(
        "background-color: #F1F5F9; border: 1px solid #CBD5E1; border-radius: 8px; color: #64748B; font-size: 11px;"
        if light
        else "background-color: #0B0E17; border: 1px solid #232A42; border-radius: 8px; color: #758398; font-size: 11px;"
    )
    cu_info = QVBoxLayout()
    cu_info.setSpacing(4)
    cu_info.addStretch(1)
    page._cur_upload_title = QLabel("No active upload")
    page._cur_upload_title.setObjectName("SubSectionTitle")
    page._cur_upload_title.setWordWrap(True)
    page._cur_upload_meta = QLabel("—")
    page._cur_upload_meta.setObjectName("MetaText")
    cu_info.addWidget(page._cur_upload_title)
    cu_info.addWidget(page._cur_upload_meta)
    cu_info.addStretch(1)
    cu_hero.addWidget(page._cur_upload_thumb)
    cu_hero.addLayout(cu_info, 1)
    cu_lay.addLayout(cu_hero)

    cu_bar_row = QHBoxLayout()
    cu_bar_row.setSpacing(10)
    page._cur_upload_bar = QProgressBar()
    page._cur_upload_bar.setObjectName("BatchUploadProgressBar")
    page._cur_upload_bar.setRange(0, 100)
    page._cur_upload_bar.setValue(0)
    page._cur_upload_bar.setTextVisible(False)
    page._cur_upload_bar.setFixedHeight(8)
    page._cur_upload_pct_lbl = QLabel("0%")
    page._cur_upload_pct_lbl.setObjectName("CurrentUploadPctLabel")
    page._cur_upload_pct_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    page._cur_upload_pct_lbl.setMinimumWidth(40)
    cu_bar_row.addWidget(page._cur_upload_bar, 1)
    cu_bar_row.addWidget(page._cur_upload_pct_lbl, 0)
    cu_lay.addLayout(cu_bar_row)

    cu_stage_row = QHBoxLayout()
    cu_stage_row.setSpacing(7)
    page._cur_upload_wave_ic = QLabel()
    page._cur_upload_wave_ic._ytbs_self_themed = True
    page._cur_upload_wave_ic.setPixmap(make_icon("waveform", "#7C83FF", 14).pixmap(14, 14))
    page._cur_upload_stage_lbl = QLabel("Waiting for batch launch…")
    page._cur_upload_stage_lbl.setObjectName("MetaText")
    page._cur_upload_stage_lbl.setWordWrap(True)
    cu_stage_row.addWidget(page._cur_upload_wave_ic, 0, Qt.AlignmentFlag.AlignTop)
    cu_stage_row.addWidget(page._cur_upload_stage_lbl, 1)
    cu_lay.addLayout(cu_stage_row)
    cu_lay.addStretch(1)

    top_row.addWidget(cur_card, 30)
    outer.addLayout(top_row)

    # --- Middle Row: Upload Queue Table (left 70%) | Live Activity Feed (right 30%) ---
    mid_row = QHBoxLayout()
    mid_row.setSpacing(12)

    # 3. Upload Queue Card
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
    page._pub_queue_ic = q_ic
    q_ttl = QLabel("Upload Queue")
    q_ttl.setObjectName("SectionTitle")

    page.publish_status_filter_combo = QComboBox()
    page.publish_status_filter_combo.setFixedHeight(30)
    page.publish_status_filter_combo.addItem("All Status", "all")
    page.publish_status_filter_combo.addItem("Uploading", "active")
    page.publish_status_filter_combo.addItem("Completed", "completed")
    page.publish_status_filter_combo.addItem("Pending", "pending")
    page.publish_status_filter_combo.addItem("Failed / Attention", "failed")
    page.publish_status_filter_combo.currentIndexChanged.connect(lambda _i: page._refresh_progress_panel())

    page.pause_batch_btn = QPushButton("Pause")
    page.pause_batch_btn.setObjectName("SecondaryButton")
    page.pause_batch_btn.setFixedHeight(30)
    page.pause_batch_btn.setIcon(make_icon("pause", "#CBD5E1", 12))
    page.pause_batch_btn.setEnabled(False)
    page.pause_batch_btn.clicked.connect(page._pause_active_batch)

    page.resume_batch_btn = QPushButton("Resume")
    page.resume_batch_btn.setObjectName("SecondaryButton")
    page.resume_batch_btn.setFixedHeight(30)
    page.resume_batch_btn.setIcon(make_icon("play", "#CBD5E1", 12))
    page.resume_batch_btn.setEnabled(False)
    page.resume_batch_btn.clicked.connect(page._resume_active_batch)

    page.cancel_batch_btn = QPushButton("Stop Upload")
    page.cancel_batch_btn.setObjectName("DangerButton")
    page.cancel_batch_btn.setFixedHeight(30)
    page.cancel_batch_btn.setIcon(make_icon("stop", "#F87171", 12))
    page.cancel_batch_btn.setEnabled(False)
    page.cancel_batch_btn.clicked.connect(page._cancel_active_batch)

    page.open_queue_btn = QPushButton("Open Queue")
    page.open_queue_btn.setObjectName("SecondaryButton")
    page.open_queue_btn.setFixedHeight(30)
    page.open_queue_btn.setIcon(make_icon("external", "#A3B0C2", 12))
    page.open_queue_btn.clicked.connect(lambda: page._open_page("upload_queue") if page._open_page else None)

    q_hdr.addWidget(q_ic)
    q_hdr.addWidget(q_ttl)
    q_hdr.addStretch(1)
    q_hdr.addWidget(page.publish_status_filter_combo)
    q_hdr.addWidget(page.pause_batch_btn)
    q_hdr.addWidget(page.resume_batch_btn)
    q_hdr.addWidget(page.cancel_batch_btn)
    q_hdr.addWidget(page.open_queue_btn)
    q_lay.addLayout(q_hdr)

    page.progress_table = _UploadQueueTable(0, 7)
    page.progress_table.setObjectName("LiveProgressTable")
    page.progress_table.setFrameShape(QFrame.Shape.NoFrame)
    page.progress_table.setShowGrid(False)
    page.progress_table.setAlternatingRowColors(False)
    page.progress_table.setWordWrap(False)
    page.progress_table.setTextElideMode(Qt.TextElideMode.ElideRight)
    page.progress_table.setHorizontalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)
    page.progress_table.verticalHeader().setVisible(False)
    page.progress_table.verticalHeader().setDefaultSectionSize(60)
    page.progress_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    page.progress_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    page.progress_table.setHorizontalHeaderLabels(
        ["#", "Video", "Channel", "Progress", "Status", "YouTube URL", "Message"]
    )
    ph = page.progress_table.horizontalHeader()
    ph.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    ph.setStretchLastSection(False)
    ph.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
    ph.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
    ph.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
    ph.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
    ph.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
    ph.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
    ph.setSectionResizeMode(6, QHeaderView.ResizeMode.Interactive)
    page.progress_table.setColumnWidth(0, 28)
    page.progress_table.setColumnWidth(1, 250)
    page.progress_table.setColumnWidth(2, 128)
    page.progress_table.setColumnWidth(3, 120)
    page.progress_table.setColumnWidth(4, 112)
    page.progress_table.setColumnWidth(5, 164)
    page.progress_table.setColumnWidth(6, 118)
    for centered_col in (0, 4):
        hdr_it = page.progress_table.horizontalHeaderItem(centered_col)
        if hdr_it is not None:
            hdr_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
    page.progress_table.setMinimumHeight(216)
    page.progress_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    page.progress_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
    page.progress_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    page.progress_table.customContextMenuRequested.connect(page._open_progress_context_menu)
    q_lay.addWidget(page.progress_table, 1)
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
    page._pub_activity_ic = act_ic
    act_ttl = QLabel("Live Activity")
    act_ttl.setObjectName("SectionTitle")
    page._view_history_btn = QPushButton("View All →")
    page._view_history_btn.setObjectName("AccentLinkButton")
    page._view_history_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    page._view_history_btn.clicked.connect(lambda: page._open_page("history") if page._open_page else None)
    act_hdr.addWidget(act_ic)
    act_hdr.addWidget(act_ttl)
    act_hdr.addStretch(1)
    act_hdr.addWidget(page._view_history_btn)
    act_lay.addLayout(act_hdr)

    page.live_activity_feed = ActivityTimelineWidget()
    act_lay.addWidget(page.live_activity_feed, 1)
    mid_row.addWidget(act_card, 30)
    outer.addLayout(mid_row, 1)

    # --- Bottom Upload Summary Bar (Kept & Harmonized with Studio Cards) ---
    sum_bar = QFrame()
    sum_bar.setObjectName("PublishSummaryBar")
    sb_lay = QHBoxLayout(sum_bar)
    sb_lay.setContentsMargins(18, 11, 18, 11)
    sb_lay.setSpacing(12)

    page._publish_summary_badge = StatusBadge("Idle", "idle")
    sum_txt_col = QVBoxLayout()
    sum_txt_col.setContentsMargins(0, 0, 0, 0)
    sum_txt_col.setSpacing(2)
    page._publish_summary_title = QLabel("Upload Summary")
    page._publish_summary_title.setObjectName("SubSectionTitle")
    page._publish_summary_note = QLabel(
        "Batch upload runs locally on this machine. Keep BatchPilot open until all uploads finish."
    )
    page._publish_summary_note.setObjectName("MetaText")
    page._publish_summary_note.setWordWrap(True)
    sum_txt_col.addWidget(page._publish_summary_title)
    sum_txt_col.addWidget(page._publish_summary_note)

    page._view_queue_footer_btn = QPushButton("View Upload Queue →")
    page._view_queue_footer_btn.setObjectName("PrimaryButton")
    page._view_queue_footer_btn.clicked.connect(lambda: page._open_page("upload_queue") if page._open_page else None)

    sb_lay.addWidget(page._publish_summary_badge)
    sb_lay.addLayout(sum_txt_col, 1)
    sb_lay.addWidget(page._view_queue_footer_btn)
    outer.addWidget(sum_bar)

    return step_w
