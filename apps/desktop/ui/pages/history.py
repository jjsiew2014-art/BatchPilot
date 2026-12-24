"""Upload History page — Premium Dark/Light Master-Detail audit & troubleshooting workspace."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt, QThreadPool, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services.core_client import CoreClient
from services.worker_manager import WorkerManager
from ui.components import StatusBadge
from ui.components.channel_widgets import (
    ChannelKpiCard,
    DangerConfirmDialog,
    make_channel_avatar_icon,
    render_channel_avatar_pixmap,
)
from ui.components.diagnostic_dialogs import ScreenshotViewerDialog
from ui.components.quick_upload_controls import (
    _ScheduleThumbBatchRunnable,
    compute_video_frame_cache_key,
    make_video_thumb_placeholder_pixmap,
)
from ui.components.quick_upload_widgets import (
    FlowLayout,
    OverrideBadge,
    make_icon,
    make_page_title_icon,
    make_rounded_pixmap,
    make_vdivider,
)
from ui.components.template_widgets import TemplateElidedLabel
from ui.i18n import get_language, tr
from ui.styles.theme_manager import is_light_theme
from ytbs_workers.scheduling import detect_system_iana_timezone, format_utc_in_timezone


def _format_task_schedule(t: dict[str, Any]) -> str:
    raw = str(t.get("scheduled_publish_utc") or t.get("scheduled_at") or "").strip()
    if not raw:
        return tr("Immediate")
    tz = str(t.get("scheduled_timezone") or "").strip() or detect_system_iana_timezone()
    try:
        return format_utc_in_timezone(raw, tz)
    except Exception:
        return raw


def _format_short_ts(raw: Any) -> str:
    s = str(raw or "").strip()
    if not s:
        return "—"
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.astimezone().strftime("%Y-%m-%d %H:%M")
    except Exception:
        return s[:16].replace("T", " ")


def _format_duration_human(secs: int | float | None) -> str:
    if secs is None:
        return "—"
    total = max(0, int(secs))
    if total < 60:
        return f"{total}s"
    mins, rem = divmod(total, 60)
    if mins < 60:
        return f"{mins}m {rem:02d}s"
    hrs, mins = divmod(mins, 60)
    return f"{hrs}h {mins:02d}m"


def _short_stage_label(stage: str) -> str:
    key = (stage or "queued").strip().lower()
    if key == "requires_attention":
        return "Attention"
    if key == "awaiting_confirmation":
        return "Confirm"
    if key == "visibility_configuring":
        return "Visibility"
    if key == "browser_starting":
        return "Starting"
    if key == "thumbnail_saving":
        return "Thumbnail"
    if key == "details_saving":
        return "Details"
    return key.replace("_", " ").title()


def _short_verification_label(ver: str) -> tuple[str, str]:
    key = (ver or "not_verified").strip().lower()
    if key == "verified":
        return ("Verified", "verified")
    if key == "partially_verified":
        return ("Partial", "partially_verified")
    if key == "verification_failed":
        return ("Verify Failed", "verification_failed")
    if key == "requires_manual_confirmation":
        return ("Manual", "requires_manual_confirmation")
    return ("Not Verified", "not_verified")


def _short_recovery_label(rec: str) -> str:
    key = (rec or "none").strip().lower()
    if key == "requires_user_attention":
        return "Needs User"
    if key == "none":
        return "None"
    return key.replace("_", " ").title()


class HistoryPage(QWidget):
    _THUMB_CACHE: dict[str, QPixmap] = {}
    _VIDEO_FRAME_CACHE: dict[str, QPixmap] = {}

    def __init__(
        self,
        core: CoreClient,
        notify_fn,
        workers: WorkerManager | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("UploadHistoryPage")
        self._core = core
        self._notify = notify_fn
        self._workers = workers
        self._tasks: list[dict[str, Any]] = []
        self._all_loaded_tasks: list[dict[str, Any]] = []
        self._channels_by_id: dict[str, dict[str, Any]] = {}
        self._channel_avatars: dict[str, str] = {}
        self._selected_task_id: str | None = None
        self._current_bundle: dict[str, Any] = {}
        self._current_logs: list[dict[str, Any]] = []
        self._current_artifacts: list[dict[str, Any]] = []
        self._log_level_filter: str = "all"
        self._date_preset: str = "all"
        self._attention_kpi_mode: bool = False
        self._raw_expanded: bool = False
        self._kpi_cache: tuple[int, int, int, int] = (0, 0, 0, 0)
        self._thumb_gen: int = 0
        self._thumb_labels_by_key: dict[tuple[str, str], list[QLabel]] = {}
        self._active_thumb_runnables: set[_ScheduleThumbBatchRunnable] = set()
        self._insp_hero_task: dict[str, Any] | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ------------------------------------------------------------------
        # 1. Unified Header Bar
        # ------------------------------------------------------------------
        header_bar = QFrame()
        header_bar.setObjectName("HistoryHeaderBar")
        header = QHBoxLayout(header_bar)
        header.setContentsMargins(20, 14, 20, 12)
        header.setSpacing(12)

        title_box = QVBoxLayout()
        title_box.setSpacing(3)
        title_row = QHBoxLayout()
        title_row.setSpacing(10)

        self._title_icon_lbl = make_page_title_icon("nav_history")
        title = QLabel(tr("Upload History"))
        title.setObjectName("PageTitle")
        self._count_badge = QLabel(tr("0 records"))
        self._count_badge.setObjectName("ChipBadge")
        title_row.addWidget(self._title_icon_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addWidget(title)
        title_row.addWidget(self._count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)

        sub = QLabel(
            tr("Audit trail of uploads, lifecycle milestones, verification evidence, and recovery decisions")
        )
        sub.setObjectName("PageSubtitle")
        title_box.addLayout(title_row)
        title_box.addWidget(sub)
        header.addLayout(title_box, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)

        self._export_btn = QPushButton(tr("Export"))
        self._export_btn.setObjectName("SecondaryButton")
        export_menu = QMenu(self._export_btn)
        for fmt, label in (("csv", "Export CSV"), ("json", "Export JSON"), ("html", "Export HTML")):
            act = export_menu.addAction(tr(label))
            act.triggered.connect(lambda _c=False, f=fmt: self._export_history(f))
        self._export_btn.setMenu(export_menu)

        self._refresh_btn = QPushButton(tr("Refresh"))
        self._refresh_btn.setObjectName("SecondaryButton")
        self._refresh_btn.clicked.connect(self.refresh)

        self.delete_btn = QPushButton(tr("Delete Record"))
        self.delete_btn.setObjectName("DangerButton")
        self.delete_btn.setEnabled(False)
        self.delete_btn.setToolTip(
            tr("Delete selected upload record(s) and any linked Publishing Calendar entries")
        )
        self.delete_btn.clicked.connect(self._delete_selected)

        self.open_url_btn = QPushButton(tr("Open YouTube URL"))
        self.open_url_btn.setObjectName("PrimaryButton")
        self.open_url_btn.setEnabled(False)
        self.open_url_btn.clicked.connect(self._open_selected_url)

        actions.addWidget(self._export_btn)
        actions.addWidget(self._refresh_btn)
        actions.addWidget(self.delete_btn)
        actions.addWidget(make_vdivider())
        actions.addWidget(self.open_url_btn)
        header.addLayout(actions)
        root.addWidget(header_bar)

        # ------------------------------------------------------------------
        # 2. Content Area: 4 Clickable KPI Cards + Horizontal Master-Detail
        # ------------------------------------------------------------------
        body = QVBoxLayout()
        body.setContentsMargins(16, 14, 16, 14)
        body.setSpacing(12)

        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(12)
        self._kpi_total = ChannelKpiCard(
            "all",
            "nav_history",
            "Total Records",
            0,
            tone="primary",
            tooltip="Show all history records",
        )
        self._kpi_completed = ChannelKpiCard(
            "completed",
            "check_circle_filled",
            "Completed",
            0,
            tone="connected",
            tooltip="Filter completed uploads",
        )
        self._kpi_verified = ChannelKpiCard(
            "verified",
            "check",
            "Verified",
            0,
            tone="info",
            tooltip="Filter verified uploads",
        )
        self._kpi_attention = ChannelKpiCard(
            "attention",
            "alert_circle_filled",
            "Failed / Attention",
            0,
            tone="warning",
            tooltip="Filter failed and attention-required uploads",
        )
        for card in (
            self._kpi_total,
            self._kpi_completed,
            self._kpi_verified,
            self._kpi_attention,
        ):
            card.clicked.connect(self._on_kpi_clicked)
            kpi_row.addWidget(card, 1)
        body.addLayout(kpi_row)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("HistorySplitter")
        splitter.setHandleWidth(12)
        splitter.setChildrenCollapsible(False)

        # --- Left Pane: Filterable Upload Records Table (~65%) ---
        table_card = QFrame()
        table_card.setObjectName("HistoryCard")
        t_lay = QVBoxLayout(table_card)
        t_lay.setContentsMargins(14, 12, 14, 12)
        t_lay.setSpacing(10)

        t_hdr = QHBoxLayout()
        t_hdr.setSpacing(8)
        t_title = QLabel(tr("Upload Records"))
        t_title.setObjectName("SectionTitle")
        self._table_count_badge = QLabel("0")
        self._table_count_badge.setObjectName("ChipBadge")
        t_hint = QLabel(tr("Select a row to inspect milestones, logs, and verification evidence"))
        t_hint.setObjectName("MetaText")
        t_hdr.addWidget(t_title)
        t_hdr.addWidget(self._table_count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        t_hdr.addStretch(1)
        t_hdr.addWidget(t_hint)
        t_lay.addLayout(t_hdr)

        # Filter Row 1: Search + Channel/Status/Visibility/Verification dropdowns
        row1 = QHBoxLayout()
        row1.setSpacing(8)

        self.search_input = QLineEdit()
        self.search_input.setObjectName("HistorySearchEdit")
        self.search_input.setPlaceholderText(tr("Search title, filename, or YouTube Video ID..."))
        self.search_input.setClearButtonEnabled(True)
        self._search_icon_action = self.search_input.addAction(
            make_icon("search", "#64748B", 14), QLineEdit.ActionPosition.LeadingPosition
        )
        self.search_input.returnPressed.connect(self._load_history)
        self.search_input.textChanged.connect(self._load_history)

        self.ch_filter = QComboBox()
        self.ch_filter.setIconSize(QSize(18, 18))
        self.ch_filter.addItem(tr("All Channels"), "all")
        self.ch_filter.setMinimumWidth(130)
        self.ch_filter.currentIndexChanged.connect(self._load_history)

        self.stage_filter = QComboBox()
        for lbl, val in [
            ("All Statuses", "all"),
            ("Completed", "completed"),
            ("Failed", "failed"),
            ("Requires Attention", "requires_attention"),
            ("Queued", "queued"),
            ("Uploading", "uploading"),
            ("Processing", "processing"),
            ("Awaiting Confirmation", "awaiting_confirmation"),
            ("Verifying", "verifying"),
            ("Cancelled", "cancelled"),
        ]:
            self.stage_filter.addItem(tr(lbl), val)
        self.stage_filter.setMinimumWidth(122)
        self.stage_filter.currentIndexChanged.connect(self._on_filter_dropdown_changed)

        self.vis_filter = QComboBox()
        for lbl, val in [
            ("All Visibilities", "all"),
            ("Public", "public"),
            ("Unlisted", "unlisted"),
            ("Private", "private"),
            ("Scheduled", "scheduled"),
        ]:
            self.vis_filter.addItem(tr(lbl), val)
        self.vis_filter.setMinimumWidth(112)
        self.vis_filter.currentIndexChanged.connect(self._load_history)

        self.ver_filter = QComboBox()
        for lbl, val in [
            ("All Verifications", "all"),
            ("Verified", "verified"),
            ("Partially Verified", "partially_verified"),
            ("Verification Failed", "verification_failed"),
            ("Requires Manual Confirmation", "requires_manual_confirmation"),
            ("Not Verified", "not_verified"),
        ]:
            self.ver_filter.addItem(tr(lbl), val)
        self.ver_filter.setMinimumWidth(132)
        self.ver_filter.currentIndexChanged.connect(self._on_filter_dropdown_changed)

        row1.addWidget(self.search_input, 2)
        row1.addWidget(self.ch_filter, 1)
        row1.addWidget(self.stage_filter, 1)
        row1.addWidget(self.vis_filter, 1)
        row1.addWidget(self.ver_filter, 1)
        t_lay.addLayout(row1)

        # Filter Row 2: Quick Date Presets + Collapsible Custom Date Inputs + Clear Filters
        row2 = QHBoxLayout()
        row2.setSpacing(6)

        dr_lbl = QLabel(tr("Date Range"))
        dr_lbl.setObjectName("MetaText")
        row2.addWidget(dr_lbl)

        self._date_preset_btns: dict[str, QPushButton] = {}
        for key, label in [
            ("all", "All Time"),
            ("today", "Today"),
            ("7d", "7D"),
            ("30d", "30D"),
            ("custom", "Custom"),
        ]:
            btn = QPushButton(tr(label))
            btn.setObjectName("HistoryDatePresetBtn")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setProperty("active", "true" if key == "all" else "false")
            btn.clicked.connect(lambda _c=False, k=key: self._apply_date_preset(k))
            self._date_preset_btns[key] = btn
            row2.addWidget(btn)

        self._custom_date_wrap = QWidget()
        self._custom_date_wrap.setObjectName("HistoryTransparentHost")
        cd_lay = QHBoxLayout(self._custom_date_wrap)
        cd_lay.setContentsMargins(6, 0, 0, 0)
        cd_lay.setSpacing(6)

        self.start_date_edit = QLineEdit()
        self.start_date_edit.setPlaceholderText("YYYY-MM-DD")
        self.start_date_edit.setFixedWidth(104)
        self.start_date_edit.returnPressed.connect(self._load_history)

        arrow_lbl = QLabel("→")
        arrow_lbl.setObjectName("MetaText")

        self.end_date_edit = QLineEdit()
        self.end_date_edit.setPlaceholderText("YYYY-MM-DD")
        self.end_date_edit.setFixedWidth(104)
        self.end_date_edit.returnPressed.connect(self._load_history)

        apply_dates_btn = QPushButton(tr("Apply"))
        apply_dates_btn.setObjectName("SecondaryButton")
        apply_dates_btn.setFixedHeight(28)
        apply_dates_btn.clicked.connect(self._load_history)

        cd_lay.addWidget(self.start_date_edit)
        cd_lay.addWidget(arrow_lbl)
        cd_lay.addWidget(self.end_date_edit)
        cd_lay.addWidget(apply_dates_btn)
        self._custom_date_wrap.setVisible(False)
        row2.addWidget(self._custom_date_wrap)

        row2.addStretch(1)
        self._clear_filters_btn = QPushButton(tr("Clear Filters"))
        self._clear_filters_btn.setObjectName("GhostButton")
        self._clear_filters_btn.setVisible(False)
        self._clear_filters_btn.clicked.connect(self._reset_filters)
        row2.addWidget(self._clear_filters_btn)
        t_lay.addLayout(row2)

        # History Table: keep cols 0..11 indices intact (col 6 = YouTube Video ID contract)
        self._table = QTableWidget(0, 12)
        self._table.setObjectName("HistoryTable")
        self._table.setHorizontalHeaderLabels(
            [
                tr("Mode"),
                tr("Title / Video"),
                tr("Channel"),
                tr("Visibility"),
                tr("Status"),
                tr("Verification"),
                tr("YouTube Video ID"),
                tr("YouTube URL"),
                tr("Retries"),
                tr("Completed / Error"),
                tr("Duration"),
                tr("Recovery"),
            ]
        )
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.setShowGrid(False)
        self._table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(60)

        hh = self._table.horizontalHeader()
        hh.setStretchLastSection(False)
        hh.setMinimumSectionSize(44)
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        col_widths = {
            0: 62,
            2: 112,
            3: 90,
            4: 92,
            5: 100,
            6: 114,
            7: 160,
            8: 46,
            9: 134,
            10: 76,
            11: 110,
        }
        for col, width in col_widths.items():
            hh.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            self._table.setColumnWidth(col, width)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        # Hide 3 low-priority technical columns (moved into right Inspector; indices preserved)
        for hidden_col in (7, 10, 11):
            self._table.setColumnHidden(hidden_col, True)
        for centered_col in (0, 4, 5, 8):
            hi = self._table.horizontalHeaderItem(centered_col)
            if hi is not None:
                hi.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

        self._table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._table.customContextMenuRequested.connect(self._on_table_context_menu)
        self._table.itemSelectionChanged.connect(self._load_selected_details)
        t_lay.addWidget(self._table, 1)
        splitter.addWidget(table_card)

        # --- Right Pane: Visual Audit & Troubleshooting Inspector (~35%) ---
        insp_card = QFrame()
        insp_card.setObjectName("HistoryCard")
        insp_card.setMinimumWidth(370)
        i_lay = QVBoxLayout(insp_card)
        i_lay.setContentsMargins(14, 14, 14, 12)
        i_lay.setSpacing(10)

        # Hero Card
        hero_row = QHBoxLayout()
        hero_row.setSpacing(12)
        self._hero_thumb = QLabel()
        self._hero_thumb.setFixedSize(96, 54)
        self._hero_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hero_thumb.setStyleSheet("background: transparent; border: none;")
        self._hero_thumb.setPixmap(make_video_thumb_placeholder_pixmap(96, 54))
        hero_row.addWidget(self._hero_thumb, 0, Qt.AlignmentFlag.AlignTop)

        hero_meta = QVBoxLayout()
        hero_meta.setSpacing(4)
        self._insp_title_lbl = QLabel(tr("Select an upload record"))
        self._insp_title_lbl.setObjectName("HistoryHeroTitle")
        self._insp_title_lbl.setWordWrap(True)
        hero_meta.addWidget(self._insp_title_lbl)

        ch_line = QHBoxLayout()
        ch_line.setSpacing(6)
        self._hero_ch_avatar = QLabel()
        self._hero_ch_avatar.setFixedSize(18, 18)
        self._hero_ch_avatar.setStyleSheet("background: transparent; border: none;")
        self._insp_meta_lbl = TemplateElidedLabel("")
        self._insp_meta_lbl.setObjectName("MetaText")
        ch_line.addWidget(self._hero_ch_avatar, 0, Qt.AlignmentFlag.AlignVCenter)
        ch_line.addWidget(self._insp_meta_lbl, 1, Qt.AlignmentFlag.AlignVCenter)
        hero_meta.addLayout(ch_line)
        hero_row.addLayout(hero_meta, 1)
        i_lay.addLayout(hero_row)

        # Badges + Quick Copy / Open Actions
        badges_row = QHBoxLayout()
        badges_row.setSpacing(6)
        self._insp_mode_badge = OverrideBadge("No Selection", "inherited")
        self._insp_status_badge = OverrideBadge("—", "inherited")
        self._insp_status_badge.setVisible(False)
        self._insp_ver_badge = OverrideBadge("—", "inherited")
        self._insp_ver_badge.setVisible(False)
        self._insp_dur_chip = QLabel("")
        self._insp_dur_chip.setObjectName("ChipBadge")
        self._insp_dur_chip.setVisible(False)
        badges_row.addWidget(self._insp_mode_badge)
        badges_row.addWidget(self._insp_status_badge)
        badges_row.addWidget(self._insp_ver_badge)
        badges_row.addStretch(1)
        badges_row.addWidget(self._insp_dur_chip)
        i_lay.addLayout(badges_row)

        quick_act_row = QHBoxLayout()
        quick_act_row.setSpacing(6)
        self._copy_id_btn = QPushButton(tr("Copy ID"))
        self._copy_id_btn.setObjectName("SecondaryButton")
        self._copy_id_btn.setFixedHeight(30)
        self._copy_id_btn.setEnabled(False)
        self._copy_id_btn.clicked.connect(self._copy_youtube_id)

        self._copy_url_btn = QPushButton(tr("Copy URL"))
        self._copy_url_btn.setObjectName("SecondaryButton")
        self._copy_url_btn.setFixedHeight(30)
        self._copy_url_btn.setEnabled(False)
        self._copy_url_btn.clicked.connect(self._copy_youtube_url)

        self._hero_open_btn = QPushButton(tr("Open"))
        self._hero_open_btn.setObjectName("SecondaryButton")
        self._hero_open_btn.setFixedHeight(30)
        self._hero_open_btn.setEnabled(False)
        self._hero_open_btn.clicked.connect(self._open_selected_url)

        quick_act_row.addWidget(self._copy_id_btn, 1)
        quick_act_row.addWidget(self._copy_url_btn, 1)
        quick_act_row.addWidget(self._hero_open_btn, 1)
        i_lay.addLayout(quick_act_row)

        # Error / Attention Alert Strip (auto-hidden when clean)
        self._error_strip = QFrame()
        self._error_strip.setObjectName("HistoryErrorStrip")
        es_lay = QHBoxLayout(self._error_strip)
        es_lay.setContentsMargins(10, 8, 8, 8)
        es_lay.setSpacing(8)
        self._error_strip_lbl = QLabel("")
        self._error_strip_lbl.setObjectName("HistoryErrorText")
        self._error_strip_lbl.setWordWrap(True)
        self._jump_logs_btn = QPushButton(tr("View Logs"))
        self._jump_logs_btn.setObjectName("SecondaryButton")
        self._jump_logs_btn.setFixedHeight(30)
        self._jump_logs_btn.clicked.connect(lambda: self._switch_tab(3))
        es_lay.addWidget(self._error_strip_lbl, 1)
        es_lay.addWidget(self._jump_logs_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        self._error_strip.setVisible(False)
        i_lay.addWidget(self._error_strip)

        # Unified Segmented Tabs (matching Channel Management & Description Template)
        tab_bar_host = QWidget()
        tab_bar_host.setObjectName("HistoryTransparentHost")
        tab_flow = FlowLayout(tab_bar_host, margin=0, h_spacing=5, v_spacing=5)
        self._tab_btns: list[QPushButton] = []
        self._tab_base_labels = [
            "Overview",
            "Attempts",
            "Recovery",
            "Logs",
            "Verification",
            "Artifacts",
        ]
        for idx, lbl in enumerate(self._tab_base_labels):
            tb = QPushButton(tr(lbl))
            tb.setObjectName("InspectorTabBtn")
            tb.setCursor(Qt.CursorShape.PointingHandCursor)
            tb.setProperty("active", "true" if idx == 0 else "false")
            tb.clicked.connect(lambda _c=False, i=idx: self._switch_tab(i))
            self._tab_btns.append(tb)
            tab_flow.addWidget(tb)
        i_lay.addWidget(tab_bar_host)

        # Stacked Tab Content
        self._tab_stack = QStackedWidget()
        self._tab_stack.setObjectName("HistoryTransparentHost")

        # Tab 0: Overview (7-Stage Milestones + Structured KV Cards + Collapsible Raw Details)
        ov_scroll = QScrollArea()
        ov_scroll.setWidgetResizable(True)
        ov_scroll.setFrameShape(QFrame.Shape.NoFrame)
        ov_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        ov_host = QWidget()
        ov_host.setObjectName("HistoryScrollHost")
        ov_lay = QVBoxLayout(ov_host)
        ov_lay.setContentsMargins(0, 2, 4, 4)
        ov_lay.setSpacing(10)

        # 7-Stage Upload Lifecycle Milestones
        ms_box = QFrame()
        ms_box.setObjectName("HistoryMilestoneCard")
        ms_outer = QVBoxLayout(ms_box)
        ms_outer.setContentsMargins(12, 10, 12, 10)
        ms_outer.setSpacing(8)
        ms_hdr = QLabel(tr("7-Stage Upload Lifecycle Milestones"))
        ms_hdr.setObjectName("FieldLabel")
        ms_outer.addWidget(ms_hdr)

        ms_flow_host = QWidget()
        ms_flow_host.setObjectName("HistoryTransparentHost")
        ms_flow = FlowLayout(ms_flow_host, margin=0, h_spacing=6, v_spacing=6)
        self._milestone_badges: dict[str, StatusBadge] = {}
        self._milestone_labels = {
            "file_uploaded": "1. File Uploaded",
            "processing_completed": "2. Processing Done",
            "metadata_saved": "3. Metadata Saved",
            "visibility_configured": "4. Visibility Set",
            "video_published": "5. Video Published",
            "scheduled_confirmed": "6. Schedule Confirmed",
            "final_verification_completed": "7. Final Verified",
        }
        for key, label in self._milestone_labels.items():
            badge = StatusBadge(f"{label}: NO", "not_verified")
            self._milestone_badges[key] = badge
            ms_flow.addWidget(badge)
        ms_outer.addWidget(ms_flow_host)
        ov_lay.addWidget(ms_box)

        # Structured KV Card
        kv_card = QFrame()
        kv_card.setObjectName("HistoryKvCard")
        kv_outer = QVBoxLayout(kv_card)
        kv_outer.setContentsMargins(12, 10, 12, 10)
        kv_outer.setSpacing(6)
        kv_title = QLabel(tr("Record Summary"))
        kv_title.setObjectName("FieldLabel")
        kv_outer.addWidget(kv_title)

        kv_grid = QGridLayout()
        kv_grid.setContentsMargins(0, 0, 0, 0)
        kv_grid.setHorizontalSpacing(10)
        kv_grid.setVerticalSpacing(6)
        kv_grid.setColumnStretch(1, 1)

        self._kv_labels: dict[str, QLabel] = {}
        kv_specs = [
            ("visibility", "Visibility"),
            ("schedule", "Schedule"),
            ("completed", "Completed"),
            ("retries", "Retries"),
            ("recovery", "Recovery"),
            ("yt_id", "YouTube ID"),
            ("filename", "Filename"),
            ("sha256", "SHA-256"),
        ]
        for r_idx, (key, lbl_text) in enumerate(kv_specs):
            k_lbl = QLabel(tr(lbl_text))
            k_lbl.setObjectName("MetaText")
            v_lbl = TemplateElidedLabel("—")
            v_lbl.setObjectName("HistoryKvValue")
            kv_grid.addWidget(k_lbl, r_idx, 0, Qt.AlignmentFlag.AlignVCenter)
            if key == "sha256":
                sh_row = QHBoxLayout()
                sh_row.setContentsMargins(0, 0, 0, 0)
                sh_row.setSpacing(4)
                sh_row.addWidget(v_lbl, 1)
                self._copy_sha_btn = QPushButton()
                self._copy_sha_btn.setObjectName("GhostButton")
                self._copy_sha_btn.setFixedSize(22, 22)
                self._copy_sha_btn.setToolTip(tr("Copy SHA-256"))
                self._copy_sha_btn.setEnabled(False)
                self._copy_sha_btn.clicked.connect(self._copy_sha256)
                sh_row.addWidget(self._copy_sha_btn)
                kv_grid.addLayout(sh_row, r_idx, 1)
            else:
                kv_grid.addWidget(v_lbl, r_idx, 1, Qt.AlignmentFlag.AlignVCenter)
            self._kv_labels[key] = v_lbl
        kv_outer.addLayout(kv_grid)
        ov_lay.addWidget(kv_card)

        # Collapsible Raw Metadata (keeps self._details_text always populated for contracts)
        self._raw_toggle_btn = QPushButton(tr("Raw Metadata"))
        self._raw_toggle_btn.setObjectName("HistoryCollapsibleHeader")
        self._raw_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._raw_toggle_btn.clicked.connect(self._toggle_raw_section)
        ov_lay.addWidget(self._raw_toggle_btn)

        self._details_text = QPlainTextEdit()
        self._details_text.setObjectName("HistoryDetailsBox")
        self._details_text.setReadOnly(True)
        self._details_text.setMinimumHeight(180)
        self._details_text.setPlaceholderText(
            tr("Select an upload record above to inspect full metadata, SHA-256 hash, session ID, description version, and error details.")
        )
        self._details_text.setVisible(False)
        ov_lay.addWidget(self._details_text)
        ov_lay.addStretch(1)

        ov_scroll.setWidget(ov_host)
        self._tab_stack.addWidget(ov_scroll)

        def _make_feed_list() -> QListWidget:
            lw = QListWidget()
            lw.setObjectName("HistoryFeedList")
            lw.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            lw.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
            lw.setSpacing(6)
            lw.setWordWrap(True)
            return lw

        # Tab 1: Attempts
        self._attempts_list = _make_feed_list()
        self._tab_stack.addWidget(self._attempts_list)

        # Tab 2: Recovery
        self._recovery_list = _make_feed_list()
        self._tab_stack.addWidget(self._recovery_list)

        # Tab 3: Logs (with level filter chips + keyword search)
        logs_pane = QWidget()
        logs_pane.setObjectName("HistoryTransparentHost")
        ll_outer = QVBoxLayout(logs_pane)
        ll_outer.setContentsMargins(0, 0, 0, 0)
        ll_outer.setSpacing(8)

        log_filter_row = QHBoxLayout()
        log_filter_row.setSpacing(4)
        self._log_level_btns: dict[str, QPushButton] = {}
        for lvl_key, lvl_lbl in [("all", "All"), ("info", "INFO"), ("warning", "WARN"), ("error", "ERROR")]:
            lb = QPushButton(tr(lvl_lbl))
            lb.setObjectName("HistoryLogFilterChip")
            lb.setCursor(Qt.CursorShape.PointingHandCursor)
            lb.setProperty("active", "true" if lvl_key == "all" else "false")
            lb.clicked.connect(lambda _c=False, k=lvl_key: self._set_log_level_filter(k))
            self._log_level_btns[lvl_key] = lb
            log_filter_row.addWidget(lb)
        log_filter_row.addStretch(1)
        ll_outer.addLayout(log_filter_row)

        self._log_search_edit = QLineEdit()
        self._log_search_edit.setPlaceholderText(tr("Filter logs..."))
        self._log_search_edit.setClearButtonEnabled(True)
        self._log_search_edit.textChanged.connect(self._render_filtered_logs)
        ll_outer.addWidget(self._log_search_edit)

        self._log_list = _make_feed_list()
        ll_outer.addWidget(self._log_list, 1)
        self._tab_stack.addWidget(logs_pane)

        # Tab 4: Verification (6-axis pill matrix cards)
        self._ver_list = _make_feed_list()
        self._tab_stack.addWidget(self._ver_list)

        # Tab 5: Artifacts (with preview button & double-click viewer)
        art_pane = QWidget()
        art_pane.setObjectName("HistoryTransparentHost")
        ap_lay = QVBoxLayout(art_pane)
        ap_lay.setContentsMargins(0, 0, 0, 0)
        ap_lay.setSpacing(6)
        self._art_list = _make_feed_list()
        self._art_list.itemDoubleClicked.connect(self._on_artifact_double_clicked)
        ap_lay.addWidget(self._art_list, 1)
        self._preview_art_btn = QPushButton(tr("Preview Screenshot"))
        self._preview_art_btn.setObjectName("SecondaryButton")
        self._preview_art_btn.setFixedHeight(30)
        self._preview_art_btn.setEnabled(False)
        self._preview_art_btn.clicked.connect(lambda: self._open_artifact_viewer(max(0, self._art_list.currentRow())))
        ap_lay.addWidget(self._preview_art_btn)
        self._tab_stack.addWidget(art_pane)

        i_lay.addWidget(self._tab_stack, 1)
        splitter.addWidget(insp_card)
        splitter.setSizes([980, 420])

        body.addWidget(splitter, 1)
        root.addLayout(body, 1)

        self._sync_icons()

    # ------------------------------------------------------------------
    # Theme & Icon Helpers
    # ------------------------------------------------------------------
    def _sync_icons(self) -> None:
        light = is_light_theme()
        fg = "#475569" if light else "#CBD5E1"
        muted = "#64748B" if light else "#8B95A5"
        self._export_btn.setIcon(make_icon("export", fg, 14))
        self._refresh_btn.setIcon(make_icon("refresh", fg, 14))
        self.delete_btn.setIcon(make_icon("trash", "#DC2626" if light else "#F16D75", 14))
        self.open_url_btn.setIcon(make_icon("video", "#FFFFFF", 14))
        self._copy_id_btn.setIcon(make_icon("copy", fg, 12))
        self._copy_url_btn.setIcon(make_icon("link", fg, 12))
        self._hero_open_btn.setIcon(make_icon("external", fg, 12))
        self._copy_sha_btn.setIcon(make_icon("copy", muted, 12))
        self._preview_art_btn.setIcon(make_icon("image", fg, 13))
        if hasattr(self, "_search_icon_action"):
            self._search_icon_action.setIcon(make_icon("search", muted, 14))
        self._raw_toggle_btn.setIcon(
            make_icon("chevron_down" if self._raw_expanded else "chevron_right", fg, 13)
        )

    def refresh_theme(self) -> None:
        self._last_table_render_fp = None
        self._sync_icons()
        for card in (
            self._kpi_total,
            self._kpi_completed,
            self._kpi_verified,
            self._kpi_attention,
        ):
            if hasattr(card, "refresh_theme"):
                card.refresh_theme()
        if self._tasks:
            self._populate_table(preserve_selection=True, force_rebuild=True)
        if self._current_bundle:
            self._render_status_bundle(self._current_bundle)
        if self._current_logs:
            self._render_filtered_logs()
        self._refresh_hero_thumb()

    # ------------------------------------------------------------------
    # Tab, Section & KPI Navigation
    # ------------------------------------------------------------------
    def _switch_tab(self, index: int) -> None:
        self._tab_stack.setCurrentIndex(index)
        for i, btn in enumerate(self._tab_btns):
            btn.setProperty("active", "true" if i == index else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _toggle_raw_section(self) -> None:
        self._raw_expanded = not self._raw_expanded
        self._details_text.setVisible(self._raw_expanded)
        fg = "#475569" if is_light_theme() else "#CBD5E1"
        self._raw_toggle_btn.setIcon(
            make_icon("chevron_down" if self._raw_expanded else "chevron_right", fg, 13)
        )

    def _sync_kpi_active(self) -> None:
        st = self.stage_filter.currentData() or "all"
        ver = self.ver_filter.currentData() or "all"
        if self._attention_kpi_mode:
            active_key = "attention"
        elif st == "completed" and ver == "all":
            active_key = "completed"
        elif ver == "verified" and st == "all":
            active_key = "verified"
        elif st in ("failed", "requires_attention") and ver == "all":
            active_key = "attention"
        elif st == "all" and ver == "all":
            active_key = "all"
        else:
            active_key = ""
        for key, card in [
            ("all", self._kpi_total),
            ("completed", self._kpi_completed),
            ("verified", self._kpi_verified),
            ("attention", self._kpi_attention),
        ]:
            card.set_active(key == active_key)

    def _on_kpi_clicked(self, key: str) -> None:
        self.stage_filter.blockSignals(True)
        self.ver_filter.blockSignals(True)
        if key == "all":
            self._attention_kpi_mode = False
            self.stage_filter.setCurrentIndex(0)
            self.ver_filter.setCurrentIndex(0)
        elif key == "completed":
            self._attention_kpi_mode = False
            idx = self.stage_filter.findData("completed")
            self.stage_filter.setCurrentIndex(idx if idx >= 0 else 0)
            self.ver_filter.setCurrentIndex(0)
        elif key == "verified":
            self._attention_kpi_mode = False
            self.stage_filter.setCurrentIndex(0)
            idx = self.ver_filter.findData("verified")
            self.ver_filter.setCurrentIndex(idx if idx >= 0 else 0)
        elif key == "attention":
            self._attention_kpi_mode = True
            self.stage_filter.setCurrentIndex(0)
            self.ver_filter.setCurrentIndex(0)
        self.stage_filter.blockSignals(False)
        self.ver_filter.blockSignals(False)
        self._load_history()

    def _on_filter_dropdown_changed(self) -> None:
        self._attention_kpi_mode = False
        self._load_history()

    def _apply_date_preset(self, key: str) -> None:
        self._date_preset = key
        for k, btn in self._date_preset_btns.items():
            btn.setProperty("active", "true" if k == key else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        self._custom_date_wrap.setVisible(key == "custom")
        if key == "custom":
            self._update_filter_clear_state()
            return

        now = datetime.now(timezone.utc).astimezone().date()
        self.start_date_edit.blockSignals(True)
        self.end_date_edit.blockSignals(True)
        if key == "all":
            self.start_date_edit.clear()
            self.end_date_edit.clear()
        elif key == "today":
            s = now.isoformat()
            self.start_date_edit.setText(s)
            self.end_date_edit.setText(s)
        elif key == "7d":
            self.start_date_edit.setText((now - timedelta(days=6)).isoformat())
            self.end_date_edit.setText(now.isoformat())
        elif key == "30d":
            self.start_date_edit.setText((now - timedelta(days=29)).isoformat())
            self.end_date_edit.setText(now.isoformat())
        self.start_date_edit.blockSignals(False)
        self.end_date_edit.blockSignals(False)
        self._load_history()

    # ------------------------------------------------------------------
    # Data Loading & Filtering
    # ------------------------------------------------------------------
    def refresh(self) -> None:
        self._core.call_async("LIST_CHANNELS", {}, on_success=self._on_channels)
        self._core.call_async(
            "LIST_BROWSER_PROFILES",
            {},
            on_success=self._cache_browser_profiles,
            on_error=lambda _e: None,
        )
        self._load_history()

    def _on_channels(self, res: dict[str, Any]) -> None:
        channels = list(res.get("channels") or [])
        self._channels_by_id = {str(c.get("id") or ""): c for c in channels}
        self._rebuild_channel_filter(channels)

    def _cache_browser_profiles(self, res: dict[str, Any]) -> None:
        avatars: dict[str, str] = {}
        for p in (res.get("profiles") or []):
            cid = str(p.get("channel_id") or "")
            ap = str(p.get("avatar_cache_path") or "").strip()
            if cid and ap:
                avatars[cid] = ap
        if avatars == self._channel_avatars:
            return
        self._channel_avatars = avatars
        if self._channels_by_id:
            self._rebuild_channel_filter(list(self._channels_by_id.values()))
        if self._tasks:
            self._populate_table(preserve_selection=True)
            self._update_hero_avatar()

    def _rebuild_channel_filter(self, channels: list[dict[str, Any]]) -> None:
        cur = self.ch_filter.currentData()
        self.ch_filter.blockSignals(True)
        self.ch_filter.clear()
        self.ch_filter.addItem(tr("All Channels"), "all")
        for ch in channels:
            cid = str(ch.get("id") or "")
            name = str(ch.get("name") or "")
            icon = make_channel_avatar_icon(
                name or "?",
                seed=cid,
                size=18,
                avatar_path=self._channel_avatars.get(cid),
            )
            self.ch_filter.addItem(icon, name, cid)
        if cur:
            idx = self.ch_filter.findData(cur)
            if idx >= 0:
                self.ch_filter.setCurrentIndex(idx)
        self.ch_filter.blockSignals(False)

    def current_filters(self) -> dict[str, Any]:
        sd = self.start_date_edit.text().strip()
        ed = self.end_date_edit.text().strip()
        start_utc = f"{sd}T00:00:00Z" if len(sd) == 10 else (sd or None)
        end_utc = f"{ed}T23:59:59Z" if len(ed) == 10 else (ed or None)
        return {
            "channel_id": self.ch_filter.currentData(),
            "stage": self.stage_filter.currentData(),
            "visibility": self.vis_filter.currentData(),
            "verification_status": self.ver_filter.currentData(),
            "search": self.search_input.text().strip() or None,
            "start_date_utc": start_utc,
            "end_date_utc": end_utc,
            "include_simulated": True,
        }

    def _update_filter_clear_state(self) -> None:
        has_filters = any(
            [
                bool(self.search_input.text().strip()),
                self.ch_filter.currentData() not in (None, "all"),
                self.stage_filter.currentData() not in (None, "all"),
                self.vis_filter.currentData() not in (None, "all"),
                self.ver_filter.currentData() not in (None, "all"),
                bool(self.start_date_edit.text().strip()),
                bool(self.end_date_edit.text().strip()),
                self._attention_kpi_mode,
            ]
        )
        self._clear_filters_btn.setVisible(has_filters)
        self._sync_kpi_active()

    def _reset_filters(self) -> None:
        self._attention_kpi_mode = False
        for w in (self.search_input, self.start_date_edit, self.end_date_edit):
            w.blockSignals(True)
            w.clear()
            w.blockSignals(False)
        for cb in (self.ch_filter, self.stage_filter, self.vis_filter, self.ver_filter):
            cb.blockSignals(True)
            cb.setCurrentIndex(0)
            cb.blockSignals(False)
        self._date_preset = "all"
        for k, btn in self._date_preset_btns.items():
            btn.setProperty("active", "true" if k == "all" else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._custom_date_wrap.setVisible(False)
        self._load_history()

    def _load_history(self) -> None:
        self._update_filter_clear_state()
        payload = {**self.current_filters(), "limit": 300}
        self._core.call_async(
            "GET_UPLOAD_HISTORY",
            payload,
            on_success=self._render_tasks,
            on_error=lambda err: self._notify(f"Failed loading upload history: {err}", True),
        )

    @staticmethod
    def _format_duration(task: dict[str, Any]) -> str:
        s_raw = task.get("started_at")
        c_raw = task.get("completed_at")
        if not s_raw or not c_raw:
            return "—"
        try:
            s_dt = datetime.fromisoformat(str(s_raw).replace("Z", "+00:00"))
            c_dt = datetime.fromisoformat(str(c_raw).replace("Z", "+00:00"))
            secs = max(0, int((c_dt - s_dt).total_seconds()))
            return _format_duration_human(secs)
        except Exception:
            return "—"

    def _render_tasks(self, res: dict[str, Any]) -> None:
        raw_tasks = list(res.get("tasks") or [])
        self._all_loaded_tasks = raw_tasks

        st_f = self.stage_filter.currentData() or "all"
        ver_f = self.ver_filter.currentData() or "all"
        if st_f == "all" and ver_f == "all":
            total_c = len(raw_tasks)
            comp_c = sum(1 for t in raw_tasks if (t.get("upload_stage") or t.get("state")) == "completed")
            ver_c = sum(1 for t in raw_tasks if t.get("verification_status") == "verified")
            att_c = sum(
                1
                for t in raw_tasks
                if (t.get("upload_stage") or t.get("state")) in ("failed", "requires_attention")
            )
            self._kpi_cache = (total_c, comp_c, ver_c, att_c)
        else:
            total_c, comp_c, ver_c, att_c = self._kpi_cache

        self._kpi_total.set_value(total_c)
        self._kpi_completed.set_value(comp_c)
        self._kpi_verified.set_value(ver_c)
        self._kpi_attention.set_value(att_c)

        if self._attention_kpi_mode:
            self._tasks = [
                t
                for t in raw_tasks
                if (t.get("upload_stage") or t.get("state")) in ("failed", "requires_attention")
            ]
        else:
            self._tasks = raw_tasks

        count = len(self._tasks)
        self._count_badge.setText(tr(f"{count} {'record' if count == 1 else 'records'}"))
        self._table_count_badge.setText(str(count))
        self._sync_kpi_active()
        self._populate_table(preserve_selection=True)

    # ------------------------------------------------------------------
    # Table Cell Builders & Async Thumbnails
    # ------------------------------------------------------------------
    @staticmethod
    def _wrap_badge(text: str, status_key: str, tooltip: str = "") -> QWidget:
        host = QWidget()
        host.setObjectName("HistoryCellHost")
        lay = QHBoxLayout(host)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge = StatusBadge(text, status_key)
        if tooltip:
            badge.setToolTip(tooltip)
        lay.addWidget(badge)
        return host

    def _lookup_task_thumb_and_video(self, t: dict[str, Any]) -> tuple[str, str, float | int | None]:
        tp = str(t.get("thumbnail_file_path") or t.get("thumbnail_path") or "").strip()
        vp = str(t.get("video_file_path") or t.get("video_path") or "").strip()
        dur = t.get("duration_sec") or t.get("duration_seconds")
        return tp, vp, dur

    def _make_video_cell(
        self,
        t: dict[str, Any],
        pending_tasks: list[tuple[str, str, str, float | int | None]],
    ) -> QWidget:
        wrap = QWidget()
        wrap.setObjectName("HistoryCellHost")
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(4, 4, 6, 4)
        lay.setSpacing(7)

        tw, th = 60, 34
        img_lbl = QLabel()
        img_lbl.setObjectName("UHThumbLabel")
        img_lbl.setFixedSize(tw, th)
        img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        tp, vp, dur = self._lookup_task_thumb_and_video(t)
        loaded_pm = QPixmap()
        if tp and Path(tp).is_file():
            cached = self._THUMB_CACHE.get(tp)
            if cached is not None:
                if not cached.isNull():
                    loaded_pm = make_rounded_pixmap(cached, tw, th, 4.5)
            else:
                self._thumb_labels_by_key.setdefault(("image", tp), []).append(img_lbl)
                pending_tasks.append((tp, "image", tp, None))
        elif vp:
            vkey = compute_video_frame_cache_key(vp, dur)
            cached_v = self._VIDEO_FRAME_CACHE.get(vkey)
            if cached_v is not None:
                if not cached_v.isNull():
                    loaded_pm = make_rounded_pixmap(cached_v, tw, th, 4.5)
            else:
                self._thumb_labels_by_key.setdefault(("video", vkey), []).append(img_lbl)
                pending_tasks.append((vkey, "video", vp, dur))

        img_lbl.setPixmap(loaded_pm if not loaded_pm.isNull() else make_video_thumb_placeholder_pixmap(tw, th))
        lay.addWidget(img_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

        title_txt = str(t.get("title") or t.get("video_filename") or "")
        fn_txt = str(t.get("video_filename") or "")
        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(2)
        text_col.setAlignment(Qt.AlignmentFlag.AlignVCenter)

        t_lbl = TemplateElidedLabel(title_txt)
        t_lbl.setObjectName("UHVideoTitleLabel")
        t_lbl.setToolTip(title_txt)
        text_col.addWidget(t_lbl)
        if fn_txt and fn_txt != title_txt:
            sub_lbl = TemplateElidedLabel(fn_txt)
            sub_lbl.setObjectName("UHVideoSubLabel")
            sub_lbl.setToolTip(fn_txt)
            text_col.addWidget(sub_lbl)
        lay.addLayout(text_col, 1)
        return wrap

    def _make_channel_cell(self, ch_name: str, ch_id: str) -> QWidget:
        wrap = QWidget()
        wrap.setObjectName("HistoryCellHost")
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(4, 4, 6, 4)
        lay.setSpacing(6)

        av_lbl = QLabel()
        av_lbl.setObjectName("UHChannelAvatarLabel")
        av_lbl.setFixedSize(22, 22)
        av_lbl.setPixmap(
            render_channel_avatar_pixmap(
                ch_name or "?",
                seed=ch_id,
                size=22,
                avatar_path=self._channel_avatars.get(ch_id),
            )
        )
        name_lbl = TemplateElidedLabel(ch_name or "—")
        name_lbl.setObjectName("UHChannelNameLabel")
        name_lbl.setToolTip(ch_name or "")
        lay.addWidget(av_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(name_lbl, 1, Qt.AlignmentFlag.AlignVCenter)
        return wrap

    def _schedule_async_thumbs(
        self,
        generation: int,
        pending_tasks: list[tuple[str, str, str, float | int | None]],
    ) -> None:
        unique_tasks: list[tuple[str, str, str, float | int | None]] = []
        seen: set[tuple[str, str]] = set()
        for item in pending_tasks:
            sig = (item[1], item[0])
            if sig not in seen:
                seen.add(sig)
                unique_tasks.append(item)
        if not unique_tasks:
            return
        runnable = _ScheduleThumbBatchRunnable(
            generation,
            unique_tasks,
            lambda g: g == self._thumb_gen,
        )
        self._active_thumb_runnables.add(runnable)
        runnable.signals.batch_ready.connect(self._on_thumb_batch_ready)
        runnable.signals.finished.connect(
            lambda _gen, r=runnable: self._active_thumb_runnables.discard(r)
        )
        QThreadPool.globalInstance().start(runnable)

    def _on_thumb_batch_ready(
        self, generation: int, batch: list[tuple[str, str, QImage]]
    ) -> None:
        try:
            _ = self.isVisible()
        except RuntimeError:
            return
        for key, kind, img in batch:
            pm = QPixmap.fromImage(img) if (img is not None and not img.isNull()) else QPixmap()
            if kind == "image":
                self._THUMB_CACHE[key] = pm
            else:
                self._VIDEO_FRAME_CACHE[key] = pm
            if generation == self._thumb_gen and not pm.isNull():
                rounded = make_rounded_pixmap(pm, 60, 34, 4.5)
                for lbl in self._thumb_labels_by_key.get((kind, key), []):
                    try:
                        lbl.setPixmap(rounded)
                    except RuntimeError:
                        pass
        self._refresh_hero_thumb()

    def _populate_table(self, *, preserve_selection: bool = False, force_rebuild: bool = False) -> None:
        render_fp = (
            bool(is_light_theme()),
            get_language(),
            tuple(
                (
                    str(t.get("id") or ""),
                    bool(t.get("is_simulated", False)),
                    str(t.get("title") or ""),
                    str(t.get("video_filename") or ""),
                    str(t.get("channel_id") or ""),
                    str(t.get("channel_name") or ""),
                    self._channel_avatars.get(str(t.get("channel_id") or ""), ""),
                    str(t.get("thumbnail_file_path") or t.get("thumbnail_path") or ""),
                    str(t.get("visibility") or ""),
                    str(t.get("upload_stage") or t.get("state") or ""),
                    str(t.get("verification_status") or ""),
                    str(t.get("youtube_video_id") or ""),
                    str(t.get("youtube_video_url") or ""),
                    int(t.get("retry_count") or 0),
                    str(t.get("error_message") or ""),
                    str(t.get("completed_at") or t.get("updated_at") or ""),
                    str(t.get("recovery_status") or ""),
                )
                for t in self._tasks
            ),
        )
        if not force_rebuild and render_fp == getattr(self, "_last_table_render_fp", None):
            return
        self._last_table_render_fp = render_fp

        target_id = self._selected_task_id if preserve_selection else None
        self._thumb_gen += 1
        self._thumb_labels_by_key.clear()
        pending_thumbs: list[tuple[str, str, str, float | int | None]] = []

        self._table.setUpdatesEnabled(False)
        self._table.blockSignals(True)
        try:
            self._table.setRowCount(0)
            self._table.setRowCount(len(self._tasks))
            restore_row = -1

            for r, t in enumerate(self._tasks):
                tid = str(t.get("id") or "")
                if target_id and tid == target_id:
                    restore_row = r

                is_sim = bool(t.get("is_simulated", False))
                self._table.setCellWidget(
                    r,
                    0,
                    self._wrap_badge(
                        "SIM" if is_sim else "REAL",
                        "simulated" if is_sim else "real",
                        tooltip="Simulated" if is_sim else "Real YouTube Upload",
                    ),
                )

                # Col 1: keep QTableWidgetItem for visualItemRect Shift/Ctrl click contract
                vid_it = QTableWidgetItem("")
                vid_it.setData(Qt.ItemDataRole.UserRole, tid)
                vid_it.setToolTip(str(t.get("title") or t.get("video_filename") or ""))
                self._table.setItem(r, 1, vid_it)
                self._table.setCellWidget(r, 1, self._make_video_cell(t, pending_thumbs))

                ch_id = str(t.get("channel_id") or "")
                ch_name = str(t.get("channel_name") or "")
                ch_it = QTableWidgetItem("")
                ch_it.setData(Qt.ItemDataRole.UserRole, ch_name)
                self._table.setItem(r, 2, ch_it)
                self._table.setCellWidget(r, 2, self._make_channel_cell(ch_name, ch_id))

                vis_txt = str(t.get("visibility", "")).capitalize()
                self._table.setItem(r, 3, QTableWidgetItem(tr(vis_txt)))

                st = str(t.get("upload_stage") or t.get("state") or "")
                self._table.setCellWidget(
                    r, 4, self._wrap_badge(_short_stage_label(st), st, tooltip=st.replace("_", " ").title())
                )

                ver = str(t.get("verification_status") or "not_verified")
                ver_label, ver_key = _short_verification_label(ver)
                self._table.setCellWidget(
                    r, 5, self._wrap_badge(ver_label, ver_key, tooltip=ver.replace("_", " ").title())
                )

                # Col 6: plain QTableWidgetItem YouTube Video ID (test_phase4_ui_qt.py contract)
                yt_id_txt = str(t.get("youtube_video_id") or "—")
                yt_it = QTableWidgetItem(yt_id_txt)
                yt_it.setToolTip(str(t.get("youtube_video_id") or ""))
                self._table.setItem(r, 6, yt_it)

                # Col 7 (hidden): YouTube URL
                self._table.setItem(r, 7, QTableWidgetItem(str(t.get("youtube_video_url") or "—")))

                # Col 8: Retries
                ret_it = QTableWidgetItem(str(t.get("retry_count", 0)))
                ret_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self._table.setItem(r, 8, ret_it)

                # Col 9: Completed timestamp or concise Error
                err_msg = str(t.get("error_message") or "").strip()
                if err_msg:
                    det_it = QTableWidgetItem(err_msg)
                    det_it.setToolTip(err_msg)
                    det_it.setForeground(QColor("#DC2626" if is_light_theme() else "#F16D75"))
                else:
                    raw_ts = t.get("completed_at") or t.get("updated_at") or ""
                    det_it = QTableWidgetItem(_format_short_ts(raw_ts))
                    det_it.setToolTip(str(raw_ts))
                self._table.setItem(r, 9, det_it)

                # Col 10 & 11 (hidden): Duration & Recovery
                self._table.setItem(r, 10, QTableWidgetItem(self._format_duration(t)))
                rec_st = str(t.get("recovery_status") or "none")
                self._table.setItem(r, 11, QTableWidgetItem(_short_recovery_label(rec_st)))
        finally:
            self._table.blockSignals(False)
            self._table.setUpdatesEnabled(True)

        if restore_row >= 0:
            self._table.selectRow(restore_row)
        elif self._tasks:
            self._table.selectRow(0)
        else:
            self._load_selected_details()

        if pending_thumbs:
            self._schedule_async_thumbs(self._thumb_gen, pending_thumbs)

    # ------------------------------------------------------------------
    # Inspector & Quick Actions
    # ------------------------------------------------------------------
    def _selected_task(self) -> dict[str, Any] | None:
        row = self._table.currentRow()
        if 0 <= row < len(self._tasks):
            return self._tasks[row]
        return None

    def _selected_tasks(self) -> list[dict[str, Any]]:
        sel_model = self._table.selectionModel()
        if sel_model is None:
            single = self._selected_task()
            return [single] if single else []
        rows = sorted({idx.row() for idx in sel_model.selectedRows()})
        tasks = [self._tasks[r] for r in rows if 0 <= r < len(self._tasks)]
        if not tasks:
            single = self._selected_task()
            if single:
                tasks.append(single)
        return tasks

    def _sync_delete_button(self, count: int) -> None:
        self.delete_btn.setEnabled(count > 0)
        if count > 1:
            self.delete_btn.setText(tr(f"Delete Records ({count})"))
        else:
            self.delete_btn.setText(tr("Delete Record"))

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Delete and self._table.hasFocus():
            if self._selected_tasks():
                self._delete_selected()
                return
        super().keyPressEvent(event)

    def _on_table_context_menu(self, pos) -> None:
        item = self._table.itemAt(pos)
        row = item.row() if item is not None else self._table.rowAt(pos.y())
        if row < 0 or row >= len(self._tasks):
            return
        sel_rows = (
            {idx.row() for idx in self._table.selectionModel().selectedRows()}
            if self._table.selectionModel() is not None
            else set()
        )
        if row not in sel_rows:
            self._table.selectRow(row)
        selected = self._selected_tasks()
        if not selected:
            return
        single = selected[0] if len(selected) == 1 else None
        menu = QMenu(self)
        act_open = None
        act_copy_id = None
        act_copy_url = None
        if single is not None:
            has_url = bool(single.get("youtube_video_url"))
            has_id = bool(single.get("youtube_video_id"))
            act_open = menu.addAction(tr("Open YouTube URL"))
            act_open.setEnabled(has_url)
            act_copy_id = menu.addAction(tr("Copy ID"))
            act_copy_id.setEnabled(has_id)
            act_copy_url = menu.addAction(tr("Copy URL"))
            act_copy_url.setEnabled(has_url)
            menu.addSeparator()
        del_lbl = tr("Delete Record") if len(selected) == 1 else tr(f"Delete Records ({len(selected)})")
        del_color = "#DC2626" if is_light_theme() else "#F16D75"
        act_del = menu.addAction(make_icon("trash", del_color, 13), del_lbl)
        chosen = menu.exec(self._table.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if act_open is not None and chosen == act_open:
            self._open_selected_url()
        elif act_copy_id is not None and chosen == act_copy_id:
            self._copy_youtube_id()
        elif act_copy_url is not None and chosen == act_copy_url:
            self._copy_youtube_url()
        elif chosen == act_del:
            self._delete_tasks(selected)

    def _delete_selected(self) -> None:
        tasks = self._selected_tasks()
        if not tasks:
            self._notify(tr("Select at least one upload record to delete."), True)
            return
        self._delete_tasks(tasks)

    def _delete_tasks(self, tasks: list[dict[str, Any]]) -> None:
        unique: list[dict[str, Any]] = []
        seen: set[str] = set()
        for t in tasks:
            tid = str(t.get("id") or "")
            if tid and tid not in seen:
                seen.add(tid)
                unique.append(t)
        if not unique:
            return

        total = len(unique)
        if total == 1:
            t0 = unique[0]
            label = str(t0.get("title") or t0.get("video_filename") or t0.get("id") or "")
            heading = tr(f"Delete '{label}'?")
            msg = tr(
                "This permanently deletes the upload history record and any linked "
                "Publishing Calendar entry. Local video files and already uploaded "
                "YouTube videos are not deleted."
            )
            confirm_txt = tr("Delete Record")
        else:
            heading = tr(f"Delete {total} selected upload records?")
            msg = tr(
                "This permanently deletes the selected upload history records and any linked "
                "Publishing Calendar entries. Local video files and already uploaded "
                "YouTube videos are not deleted."
            )
            confirm_txt = tr(f"Delete {total} Records")

        dlg = DangerConfirmDialog(
            title=tr("Delete Upload Record"),
            heading=heading,
            message=msg,
            confirm_button_text=confirm_txt,
            parent=self,
        )
        if dlg.exec() != DangerConfirmDialog.DialogCode.Accepted:
            return

        state = {"done": 0, "ok": 0, "cal_deleted": 0, "errors": []}

        def _on_one(ok: bool, res: Any = None, err: str = "") -> None:
            state["done"] += 1
            if ok:
                state["ok"] += 1
                if isinstance(res, dict) and res.get("deleted_publication_id"):
                    state["cal_deleted"] += 1
            elif err:
                state["errors"].append(err)
            if state["done"] >= total:
                if state["errors"]:
                    self._notify(
                        tr(
                            f"Deleted {state['ok']}/{total} record(s). Error: {state['errors'][0]}"
                        ),
                        True,
                    )
                elif state["cal_deleted"] > 0:
                    self._notify(
                        tr(
                            f"Deleted {state['ok']} record(s) and {state['cal_deleted']} linked calendar entry/entries."
                        )
                    )
                else:
                    self._notify(
                        tr("Upload record deleted.")
                        if total == 1
                        else tr(f"Deleted {state['ok']} records.")
                    )
                self._selected_task_id = None
                self._load_history()

        for task in unique:
            self._core.call_async(
                "DELETE_TASK",
                {"id": task["id"]},
                on_success=lambda r: _on_one(True, res=r),
                on_error=lambda err: _on_one(False, err=str(err)),
            )

    def _refresh_hero_thumb(self) -> None:
        t = self._insp_hero_task
        if not t:
            self._hero_thumb.setPixmap(make_video_thumb_placeholder_pixmap(96, 54))
            return
        tp, vp, dur = self._lookup_task_thumb_and_video(t)
        pm = QPixmap()
        if tp and tp in self._THUMB_CACHE and not self._THUMB_CACHE[tp].isNull():
            pm = self._THUMB_CACHE[tp]
        elif vp:
            vkey = compute_video_frame_cache_key(vp, dur)
            if vkey in self._VIDEO_FRAME_CACHE and not self._VIDEO_FRAME_CACHE[vkey].isNull():
                pm = self._VIDEO_FRAME_CACHE[vkey]
        self._hero_thumb.setPixmap(
            make_rounded_pixmap(pm, 96, 54, 6.0)
            if not pm.isNull()
            else make_video_thumb_placeholder_pixmap(96, 54)
        )

    def _update_hero_avatar(self) -> None:
        t = self._insp_hero_task
        if not t:
            self._hero_ch_avatar.clear()
            return
        ch_id = str(t.get("channel_id") or "")
        ch_name = str(t.get("channel_name") or "")
        self._hero_ch_avatar.setPixmap(
            render_channel_avatar_pixmap(
                ch_name or "?",
                seed=ch_id,
                size=18,
                avatar_path=self._channel_avatars.get(ch_id),
            )
        )

    def _open_selected_url(self) -> None:
        task = self._selected_task()
        if not task or not task.get("youtube_video_url"):
            self._notify("Selected upload has no verified YouTube URL yet.", True)
            return
        QDesktopServices.openUrl(QUrl(str(task["youtube_video_url"])))

    def _copy_youtube_id(self) -> None:
        task = self._selected_task()
        yt_id = str((task or {}).get("youtube_video_id") or "").strip()
        if yt_id:
            QApplication.clipboard().setText(yt_id)
            self._notify(tr(f"Copied YouTube ID: {yt_id}"))

    def _copy_youtube_url(self) -> None:
        task = self._selected_task()
        url = str((task or {}).get("youtube_video_url") or "").strip()
        if url:
            QApplication.clipboard().setText(url)
            self._notify(tr("YouTube URL copied to clipboard."))

    def _copy_sha256(self) -> None:
        t = self._current_bundle.get("task") or self._selected_task() or {}
        sha = str(t.get("video_sha256") or "").strip()
        if sha:
            QApplication.clipboard().setText(sha)
            self._notify(tr("SHA-256 copied to clipboard."))

    def _export_history(self, fmt: str) -> None:
        if self._workers is None:
            self._notify("Worker manager not attached for export.", True)
            return
        self._workers.export_upload_history_async(
            self.current_filters(),
            fmt,
            on_success=lambda res: self._notify(f"Exported upload history {res.format.upper()} -> {res.file_path}"),
            on_error=lambda err: self._notify(f"History export failed: {err}", True),
        )

    def _reset_tab_counts(self) -> None:
        for idx, base in enumerate(self._tab_base_labels):
            self._tab_btns[idx].setText(tr(base))

    def _load_selected_details(self) -> None:
        selected_count = len(self._selected_tasks())
        self._sync_delete_button(selected_count)
        task = self._selected_task()
        self._insp_hero_task = task
        self._selected_task_id = str(task.get("id") or "") if task else None
        if not task:
            self.open_url_btn.setEnabled(False)
            self._copy_id_btn.setEnabled(False)
            self._copy_url_btn.setEnabled(False)
            self._hero_open_btn.setEnabled(False)
            self._copy_sha_btn.setEnabled(False)
            self._preview_art_btn.setEnabled(False)
            self._insp_title_lbl.setText(tr("Select an upload record"))
            self._insp_mode_badge.set_state("No Selection", "inherited")
            self._insp_status_badge.setVisible(False)
            self._insp_ver_badge.setVisible(False)
            self._insp_dur_chip.setVisible(False)
            self._insp_meta_lbl.setText("")
            self._error_strip.setVisible(False)
            self._hero_ch_avatar.clear()
            self._refresh_hero_thumb()
            for lbl in self._kv_labels.values():
                lbl.setText("—")
            self._details_text.clear()
            self._attempts_list.clear()
            self._recovery_list.clear()
            self._log_list.clear()
            self._ver_list.clear()
            self._art_list.clear()
            self._current_bundle = {}
            self._current_logs = []
            self._current_artifacts = []
            self._reset_tab_counts()
            return

        has_url = bool(task.get("youtube_video_url"))
        has_id = bool(task.get("youtube_video_id"))
        self.open_url_btn.setEnabled(has_url)
        self._hero_open_btn.setEnabled(has_url)
        self._copy_url_btn.setEnabled(has_url)
        self._copy_id_btn.setEnabled(has_id)

        title = str(task.get("title") or task.get("video_filename") or "")
        self._insp_title_lbl.setText(title)
        self._insp_title_lbl.setToolTip(title)
        self._insp_meta_lbl.setText(str(task.get("channel_name") or ""))
        self._update_hero_avatar()
        self._refresh_hero_thumb()

        is_sim = bool(task.get("is_simulated", False))
        self._insp_mode_badge.set_state(
            "SIMULATED" if is_sim else "REAL", "warning" if is_sim else "ready"
        )

        st = str(task.get("upload_stage") or task.get("state") or "queued")
        st_tone = (
            "ready"
            if st == "completed"
            else ("error" if st in ("failed", "requires_attention") else "custom")
        )
        self._insp_status_badge.set_state(_short_stage_label(st), st_tone)
        self._insp_status_badge.setVisible(True)

        ver = str(task.get("verification_status") or "not_verified")
        ver_lbl, _ver_key = _short_verification_label(ver)
        ver_tone = (
            "ready"
            if ver == "verified"
            else (
                "warning"
                if ver in ("partially_verified", "requires_manual_confirmation")
                else ("error" if ver == "verification_failed" else "inherited")
            )
        )
        self._insp_ver_badge.set_state(ver_lbl, ver_tone)
        self._insp_ver_badge.setVisible(True)

        dur_txt = self._format_duration(task)
        if dur_txt != "—":
            self._insp_dur_chip.setText(dur_txt)
            self._insp_dur_chip.setVisible(True)
        else:
            self._insp_dur_chip.setVisible(False)

        err_msg = str(task.get("error_message") or "").strip()
        if err_msg:
            self._error_strip_lbl.setText(err_msg)
            self._error_strip.setVisible(True)
        else:
            self._error_strip.setVisible(False)

        # Populate quick KV values immediately
        self._kv_labels["visibility"].setText(tr(str(task.get("visibility") or "").capitalize()) or "—")
        self._kv_labels["schedule"].setText(_format_task_schedule(task))
        self._kv_labels["completed"].setText(_format_short_ts(task.get("completed_at") or task.get("updated_at")))
        self._kv_labels["retries"].setText(f"{task.get('retry_count', 0)} / {task.get('max_retries', 3)}")
        self._kv_labels["recovery"].setText(tr(_short_recovery_label(str(task.get("recovery_status") or "none"))))
        self._kv_labels["yt_id"].setText(str(task.get("youtube_video_id") or "—"))
        self._kv_labels["filename"].setText(str(task.get("video_filename") or "—"))
        sha = str(task.get("video_sha256") or "")
        self._kv_labels["sha256"].setText(f"{sha[:18]}…" if len(sha) > 18 else (sha or "—"))
        self._kv_labels["sha256"].setToolTip(sha)
        self._copy_sha_btn.setEnabled(bool(sha))

        tid = task["id"]
        self._core.call_async("LIST_TASK_LOGS", {"task_id": tid, "limit": 120}, on_success=self._render_logs)
        self._core.call_async("GET_UPLOAD_STATUS", {"task_id": tid}, on_success=self._render_status_bundle)

    # ------------------------------------------------------------------
    # Mini Card Builders for Troubleshooting Tabs
    # ------------------------------------------------------------------
    def _add_card_item(self, lw: QListWidget, card: QWidget) -> None:
        item = QListWidgetItem(lw)
        card.adjustSize()
        sh = card.sizeHint()
        item.setSizeHint(QSize(max(120, sh.width()), max(44, sh.height() + 4)))
        lw.addItem(item)
        lw.setItemWidget(item, card)

    def _set_log_level_filter(self, key: str) -> None:
        self._log_level_filter = key
        for k, btn in self._log_level_btns.items():
            btn.setProperty("active", "true" if k == key else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._render_filtered_logs()

    def _render_logs(self, res: dict[str, Any]) -> None:
        self._current_logs = list(res.get("logs") or [])
        self._tab_btns[3].setText(f"{tr('Logs')} ({len(self._current_logs)})")
        self._render_filtered_logs()

    def _render_filtered_logs(self) -> None:
        self._log_list.clear()
        q = self._log_search_edit.text().strip().lower()
        lvl_f = self._log_level_filter
        matched = 0
        for log in self._current_logs:
            lvl = str(log.get("level", "info")).strip().lower()
            if lvl_f != "all":
                if lvl_f == "warning" and lvl not in ("warning", "warn"):
                    continue
                elif lvl_f != "warning" and lvl != lvl_f:
                    continue
            msg = str(log.get("message") or "")
            ts = str(log.get("created_at", ""))[:19].replace("T", " ")
            trans = ""
            if log.get("from_state") or log.get("to_state"):
                trans = f"{log.get('from_state') or 'start'} → {log.get('to_state') or ''}"
            hay = f"{ts} {lvl} {trans} {msg}".lower()
            if q and q not in hay:
                continue
            matched += 1

            card = QFrame()
            card.setObjectName("HistoryMiniCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(10, 8, 10, 8)
            cl.setSpacing(4)

            top = QHBoxLayout()
            top.setSpacing(6)
            lvl_key = "failed" if lvl == "error" else ("warning" if lvl in ("warning", "warn") else "uploading")
            lvl_badge = StatusBadge(lvl.upper(), lvl_key)
            top.addWidget(lvl_badge)
            if trans:
                tr_lbl = QLabel(trans)
                tr_lbl.setObjectName("MetaText")
                top.addWidget(tr_lbl)
            top.addStretch(1)
            ts_lbl = QLabel(ts)
            ts_lbl.setObjectName("MetaText")
            top.addWidget(ts_lbl)
            cl.addLayout(top)

            msg_lbl = QLabel(msg)
            msg_lbl.setObjectName("HistoryLogMsg")
            msg_lbl.setWordWrap(True)
            cl.addWidget(msg_lbl)
            self._add_card_item(self._log_list, card)

        if matched == 0:
            empty = QListWidgetItem(tr("No matching logs"))
            empty.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self._log_list.addItem(empty)

    def _render_status_bundle(self, bundle: dict[str, Any]) -> None:
        self._current_bundle = bundle
        t = bundle.get("task") or {}
        milestones = bundle.get("lifecycle_milestones") or {}
        for k, badge in self._milestone_badges.items():
            ok = bool(milestones.get(k, False))
            badge.set_status(
                f"{self._milestone_labels[k]}: {'YES' if ok else 'NO'}",
                "verified" if ok else "not_verified",
            )

        dur = bundle.get("upload_duration_seconds")
        dur_str = f"{dur} seconds" if dur is not None else "N/A"
        if dur is not None:
            self._insp_dur_chip.setText(_format_duration_human(dur))
            self._insp_dur_chip.setVisible(True)

        sha = str(t.get("video_sha256") or "")
        self._kv_labels["sha256"].setText(f"{sha[:18]}…" if len(sha) > 18 else (sha or "—"))
        self._kv_labels["sha256"].setToolTip(sha)
        self._copy_sha_btn.setEnabled(bool(sha))

        lines = [
            f"Video Title:            {t.get('title') or ''}",
            f"Original Filename:      {t.get('video_filename') or ''}",
            f"Original File Path:     {t.get('video_file_path') or ''}",
            f"SHA-256:                {t.get('video_sha256') or ''}",
            f"Channel:                {t.get('channel_name') or ''} ({t.get('channel_id') or ''})",
            f"Upload Task ID:         {t.get('id') or ''}",
            f"Upload Session ID:      {t.get('last_session_id') or 'N/A'}",
            f"YouTube Video ID:       {t.get('youtube_video_id') or 'N/A'}",
            f"YouTube URL:            {t.get('youtube_video_url') or 'N/A'}",
            f"Upload Start Time:      {t.get('started_at') or 'N/A'}",
            f"Upload Completion Time: {t.get('completed_at') or 'N/A'}",
            f"Upload Duration:        {dur_str}",
            f"Description Version ID: {t.get('description_version_id') or 'N/A'}",
            f"Thumbnail Path:         {t.get('thumbnail_file_path') or 'None'}",
            f"Visibility:             {t.get('visibility') or ''}",
            f"Publication Schedule:   {_format_task_schedule(t)}",
            f"Upload Status:          {t.get('upload_stage') or ''}",
            f"Verification Status:    {t.get('verification_status') or ''}",
            f"Retry Count:            {t.get('retry_count', 0)} / {t.get('max_retries', 3)}",
            f"Recovery Status:        {t.get('recovery_status') or 'none'}",
            f"Last Recovery Decision: {t.get('last_recovery_decision') or 'None'}",
            f"Error Code / Details:   {t.get('error_code') or 'None'} — {t.get('error_message') or 'None'}",
        ]
        self._details_text.setPlainText("\n".join(lines))

        # Attempts cards
        attempts = list(bundle.get("attempts") or [])
        self._attempts_list.clear()
        for a in attempts:
            card = QFrame()
            card.setObjectName("HistoryMiniCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(10, 8, 10, 8)
            cl.setSpacing(4)
            top = QHBoxLayout()
            top.setSpacing(6)
            outcome = str(a.get("outcome") or "unknown").lower()
            out_key = "verified" if outcome in ("success", "succeeded", "completed") else ("failed" if outcome in ("failed", "error") else "warning")
            top.addWidget(QLabel(f"#{a.get('attempt_number')}"))
            top.addWidget(StatusBadge(outcome.upper(), out_key))
            top.addWidget(QLabel(f"{a.get('started_stage') or '?'} → {a.get('ended_stage') or '?'}"))
            top.addStretch(1)
            cl.addLayout(top)
            meta = QLabel(
                f"YT ID: {a.get('youtube_video_id') or 'N/A'} · Remote Checked: {a.get('remote_checked')}"
            )
            meta.setObjectName("MetaText")
            cl.addWidget(meta)
            err = str(a.get("error_message") or "").strip()
            if err:
                el = QLabel(err)
                el.setObjectName("HistoryErrorText")
                el.setWordWrap(True)
                cl.addWidget(el)
            self._add_card_item(self._attempts_list, card)
        self._tab_btns[1].setText(f"{tr('Attempts')} ({len(attempts)})")

        # Recovery decision cards
        rec_events = list(bundle.get("recovery_events") or [])
        self._recovery_list.clear()
        for r in rec_events:
            card = QFrame()
            card.setObjectName("HistoryMiniCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(10, 8, 10, 8)
            cl.setSpacing(4)
            top = QHBoxLayout()
            top.setSpacing(6)
            top.addWidget(StatusBadge(str(r.get("action") or "action").upper(), "uploading"))
            top.addWidget(QLabel(f"{r.get('previous_stage') or '?'} → {r.get('new_stage') or '?'}"))
            top.addStretch(1)
            ts_l = QLabel(str(r.get("created_at", ""))[:19].replace("T", " "))
            ts_l.setObjectName("MetaText")
            top.addWidget(ts_l)
            cl.addLayout(top)
            meta = QLabel(
                f"Rec: {r.get('recommendation') or 'none'} · SHA-256 OK: {r.get('sha256_verified')}"
            )
            meta.setObjectName("MetaText")
            cl.addWidget(meta)
            reason = str(r.get("decision_reason") or "").strip()
            if reason:
                rl = QLabel(reason)
                rl.setObjectName("HistoryLogMsg")
                rl.setWordWrap(True)
                cl.addWidget(rl)
            self._add_card_item(self._recovery_list, card)
        self._tab_btns[2].setText(f"{tr('Recovery')} ({len(rec_events)})")

        # Verification 6-axis matrix cards
        verifications = list(bundle.get("verifications") or [])
        self._ver_list.clear()
        for v in verifications:
            card = QFrame()
            card.setObjectName("HistoryMiniCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(10, 8, 10, 8)
            cl.setSpacing(6)
            top = QHBoxLayout()
            top.setSpacing(6)
            ov_st = str(v.get("overall_status") or "not_verified")
            ov_lbl, ov_key = _short_verification_label(ov_st)
            top.addWidget(StatusBadge(ov_lbl, ov_key))
            obs = QLabel(f"ID: {v.get('observed_video_id') or 'N/A'}")
            obs.setObjectName("MetaText")
            top.addWidget(obs)
            top.addStretch(1)
            ts_l = QLabel(str(v.get("verified_at", ""))[:19].replace("T", " "))
            ts_l.setObjectName("MetaText")
            top.addWidget(ts_l)
            cl.addLayout(top)

            axes_host = QWidget()
            axes_host.setObjectName("HistoryTransparentHost")
            axes_flow = FlowLayout(axes_host, margin=0, h_spacing=5, v_spacing=5)
            for axis_label, field in [
                ("Upload", "file_upload_verified"),
                ("Record", "video_record_verified"),
                ("Metadata", "metadata_verified"),
                ("Thumbnail", "thumbnail_verified"),
                ("Visibility", "visibility_verified"),
                ("Schedule", "schedule_verified"),
            ]:
                passed = bool(v.get(field, False))
                axes_flow.addWidget(
                    StatusBadge(
                        f"{axis_label}: {'✓' if passed else '✕'}",
                        "verified" if passed else "verification_failed",
                    )
                )
            cl.addWidget(axes_host)
            self._add_card_item(self._ver_list, card)
        self._tab_btns[4].setText(f"{tr('Verification')} ({len(verifications)})")

        # Artifacts cards (double-click or button opens ScreenshotViewerDialog)
        self._current_artifacts = list(bundle.get("artifacts") or [])
        self._art_list.clear()
        for a in self._current_artifacts:
            card = QFrame()
            card.setObjectName("HistoryMiniCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(10, 8, 10, 8)
            cl.setSpacing(4)
            top = QHBoxLayout()
            top.setSpacing(6)
            top.addWidget(StatusBadge(str(a.get("artifact_type") or "artifact").upper(), "uploading"))
            top.addWidget(QLabel(str(a.get("stage") or "")))
            top.addStretch(1)
            ts_l = QLabel(str(a.get("created_at", ""))[:19].replace("T", " "))
            ts_l.setObjectName("MetaText")
            top.addWidget(ts_l)
            cl.addLayout(top)
            fp = str(a.get("file_path") or "")
            fp_lbl = TemplateElidedLabel(Path(fp).name if fp else "—")
            fp_lbl.setObjectName("HistoryKvValue")
            fp_lbl.setToolTip(fp)
            cl.addWidget(fp_lbl)
            note = str(a.get("note") or "").strip()
            if note:
                nl = QLabel(note)
                nl.setObjectName("MetaText")
                nl.setWordWrap(True)
                cl.addWidget(nl)
            self._add_card_item(self._art_list, card)
        self._tab_btns[5].setText(f"{tr('Artifacts')} ({len(self._current_artifacts)})")
        self._preview_art_btn.setEnabled(bool(self._current_artifacts))

    def _on_artifact_double_clicked(self, _item: QListWidgetItem) -> None:
        self._open_artifact_viewer(max(0, self._art_list.currentRow()))

    def _open_artifact_viewer(self, initial_row: int = 0) -> None:
        if not self._current_artifacts:
            self._notify(tr("No diagnostic artifacts captured for this record."), True)
            return
        dlg = ScreenshotViewerDialog(self._current_artifacts, parent=self, initial_row=initial_row)
        dlg.exec()
