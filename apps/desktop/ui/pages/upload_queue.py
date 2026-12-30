"""Upload Queue page — Premium Dark/Light Master-Detail layout aligned with Batch Upload & Channel Management."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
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
from ui.components.auto_upload_dialog import AutoUploadScheduleDialog
from ui.components.channel_widgets import (
    ChannelKpiCard,
    DangerConfirmDialog,
    render_channel_avatar_pixmap,
)
from ui.components.quick_upload_controls import (
    _ScheduleThumbBatchRunnable,
    compute_video_frame_cache_key,
    make_video_thumb_placeholder_pixmap,
)
from ui.components.quick_upload_widgets import (
    OverrideBadge,
    PublishProgressPillBar,
    make_icon,
    make_page_title_icon,
    make_rounded_pixmap,
    make_vdivider,
)
from ui.components.diagnostic_dialogs import ScreenshotViewerDialog
from ui.components.template_widgets import TemplateElidedLabel
from ui.dialogs.edit_upload_task_dialog import (
    BulkEditUploadTasksDialog,
    EditUploadTaskDialog,
    extract_task_playlists,
    parse_json_string_list,
)
from ui.i18n import get_language, tr
from ui.pages.upload_queue_views import UploadQueueProgressView
from ui.styles.theme_manager import is_light_theme
from ytbs_workers.scheduling import detect_system_iana_timezone, format_utc_in_timezone


def _format_task_schedule(t: dict[str, Any]) -> str:
    raw = str(t.get("scheduled_publish_utc") or t.get("scheduled_at") or "").strip()
    if not raw:
        return ""
    tz = str(t.get("scheduled_timezone") or "").strip() or detect_system_iana_timezone()
    try:
        return format_utc_in_timezone(raw, tz)
    except Exception:
        return raw


def _short_verification_label(ver: str) -> tuple[str, str]:
    key = (ver or "not_verified").strip().lower()
    if key == "verified":
        return ("Verified", "verified")
    if key == "partially_verified":
        return ("Partial", "partially_verified")
    if key == "verification_failed":
        return ("Verify Failed", "verification_failed")
    return ("Not Verified", "not_verified")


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


class _ResolveManualDialog(QDialog):
    """Premium Dark/Light dialog for manual YouTube upload resolution."""

    def __init__(self, task: dict[str, Any], parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("ResolveManualDialog")
        self.setWindowTitle(tr(f"Resolve Upload Manually — {task.get('video_filename', '')}"))
        self.setMinimumWidth(520)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(14)

        # Header
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        ic = QLabel()
        ic.setFixedSize(36, 36)
        ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ic.setStyleSheet(
            "background-color: #22264B; border: 1px solid #4950A8; border-radius: 18px;"
            if not is_light_theme()
            else "background-color: #EEF2FF; border: 1px solid #A5B4FC; border-radius: 18px;"
        )
        ic.setPixmap(make_icon("rename", "#818CF8" if not is_light_theme() else "#4F46E5", 17).pixmap(17, 17))
        tcol = QVBoxLayout()
        tcol.setSpacing(2)
        ttl = QLabel(tr("Resolve Upload Manually"))
        ttl.setObjectName("DialogTitle")
        sub = QLabel(str(task.get("title") or task.get("video_filename") or ""))
        sub.setObjectName("MetaText")
        sub.setWordWrap(True)
        tcol.addWidget(ttl)
        tcol.addWidget(sub)
        hdr.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
        hdr.addLayout(tcol, 1)
        root.addLayout(hdr)

        # Form card
        card = QFrame()
        card.setObjectName("SubtleGroup")
        form = QFormLayout(card)
        form.setContentsMargins(14, 14, 14, 14)
        form.setSpacing(10)

        self.vid_edit = QLineEdit(str(task.get("youtube_video_id") or ""))
        self.vid_edit.setPlaceholderText(
            tr("Optional confirmed YouTube Video ID (leave blank to re-queue after remote check)")
        )
        self.url_edit = QLineEdit(str(task.get("youtube_video_url") or ""))
        self.url_edit.setPlaceholderText(tr("Optional YouTube URL"))
        self.note_edit = QLineEdit("Operator verified remote Studio status manually")
        self.remote_cb = QCheckBox(
            tr("I inspected YouTube Studio and confirmed this action will not create a duplicate.")
        )

        form.addRow(tr("YouTube Video ID"), self.vid_edit)
        form.addRow(tr("YouTube Video URL"), self.url_edit)
        form.addRow(tr("Operator Note"), self.note_edit)
        form.addRow("", self.remote_cb)
        root.addWidget(card)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        btns.addStretch(1)
        cancel_btn = QPushButton(tr("Cancel"))
        cancel_btn.setObjectName("SecondaryButton")
        cancel_btn.clicked.connect(self.reject)
        ok_btn = QPushButton(tr("Apply Resolution"))
        ok_btn.setObjectName("PrimaryButton")
        ok_btn.clicked.connect(self.accept)
        btns.addWidget(cancel_btn)
        btns.addWidget(ok_btn)
        root.addLayout(btns)

    def payload(self) -> dict[str, Any]:
        vid = self.vid_edit.text().strip() or None
        url = self.url_edit.text().strip() or (f"https://youtu.be/{vid}" if vid else None)
        return {
            "youtube_video_id": vid,
            "youtube_video_url": url,
            "remote_check_confirmed": self.remote_cb.isChecked(),
            "note": self.note_edit.text().strip() or None,
        }


class UploadQueuePage(QWidget):
    open_page_requested = Signal(str)
    _THUMB_CACHE: dict[str, QPixmap] = {}
    _VIDEO_FRAME_CACHE: dict[str, QPixmap] = {}

    def __init__(
        self, core: CoreClient, workers: WorkerManager, notify_fn, parent=None
    ) -> None:
        super().__init__(parent)
        self.setObjectName("UploadQueuePage")
        self._core = core
        self._workers = workers
        self._notify = notify_fn
        self._tasks: list[dict[str, Any]] = []
        self._filtered_tasks: list[dict[str, Any]] = []
        self._channels_by_id: dict[str, dict[str, Any]] = {}
        self._channel_avatars: dict[str, str] = {}
        self._selected_task_id: str | None = None
        self._current_artifacts: list[dict[str, Any]] = []
        self._last_diagnostic_text: str = ""
        self._recovery_expanded: bool = False
        self._section: str = "queue"
        self._active_batch_run_id: str | None = None
        self._active_single_task_ids: set[str] = set()
        self._inflight_status_syncs: set[str] = set()
        self._uq_thumb_gen: int = 0
        self._uq_thumb_labels_by_key: dict[tuple[str, str], list[QLabel]] = {}
        self._active_thumb_runnables: set[_ScheduleThumbBatchRunnable] = set()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ------------------------------------------------------------------
        # 1. Unified Header Bar (button order strictly preserved for tests)
        # ------------------------------------------------------------------
        header_bar = QFrame()
        header_bar.setObjectName("UQHeaderBar")
        header = QHBoxLayout(header_bar)
        header.setContentsMargins(20, 14, 20, 12)
        header.setSpacing(12)

        title_box = QVBoxLayout()
        title_box.setSpacing(3)
        title_row = QHBoxLayout()
        title_row.setSpacing(10)

        self.title_label = QLabel(tr("Upload Queue"))
        self.title_label.setObjectName("PageTitle")
        self._count_badge = QLabel(tr("0 tasks"))
        self._count_badge.setObjectName("ChipBadge")

        seg_host = QFrame()
        seg_host.setObjectName("UQSegHost")
        seg_lay = QHBoxLayout(seg_host)
        seg_lay.setContentsMargins(3, 3, 3, 3)
        seg_lay.setSpacing(3)
        self._seg_btns: dict[str, QPushButton] = {}
        for sec_key, sec_lbl in (
            ("queue", "Queue Tasks"),
            ("progress", "Upload Progress"),
        ):
            sbtn = QPushButton(tr(sec_lbl))
            sbtn.setObjectName("ViewSegBtn")
            sbtn.setProperty("active", "true" if sec_key == "queue" else "false")
            sbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            sbtn.clicked.connect(lambda _c=False, s=sec_key: self.set_section(s))
            seg_lay.addWidget(sbtn)
            self._seg_btns[sec_key] = sbtn

        title_row.addWidget(make_page_title_icon("nav_queue"), 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addWidget(self.title_label)
        title_row.addWidget(self._count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addWidget(seg_host, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)

        self._subtitle_label = QLabel(
            tr("Pending and active uploads waiting to run or needing attention · Completed uploads move to Upload History")
        )
        self._subtitle_label.setObjectName("PageSubtitle")
        title_box.addLayout(title_row)
        title_box.addWidget(self._subtitle_label)
        header.addLayout(title_box, 1)

        hdr_actions = QHBoxLayout()
        hdr_actions.setSpacing(8)

        self._hdr_remove_selected_btn = QPushButton(tr("Remove Selected"))
        self._hdr_remove_selected_btn.setObjectName("SecondaryButton")
        self._hdr_remove_selected_btn.setFixedHeight(34)
        self._hdr_remove_selected_btn.setToolTip(tr("Remove selected upload task(s) from the queue"))
        self._hdr_remove_selected_btn.setEnabled(False)
        self._hdr_remove_selected_btn.clicked.connect(self._remove_selected)

        self._refresh_btn = QPushButton(tr("Refresh"))
        self._refresh_btn.setObjectName("SecondaryButton")
        self._refresh_btn.setFixedHeight(34)
        self._refresh_btn.clicked.connect(self.refresh)

        self._hdr_upload_selected_btn = QPushButton(tr("Upload Selected"))
        self._hdr_upload_selected_btn.setObjectName("PrimaryButton")
        self._hdr_upload_selected_btn.setFixedHeight(34)
        self._hdr_upload_selected_btn.setToolTip(tr("Batch upload selected task(s) belonging to the same channel"))
        self._hdr_upload_selected_btn.setEnabled(False)
        self._hdr_upload_selected_btn.clicked.connect(self._upload_selected_tasks)

        hdr_actions.addWidget(self._hdr_remove_selected_btn)
        hdr_actions.addWidget(self._refresh_btn)
        hdr_actions.addWidget(make_vdivider())
        hdr_actions.addWidget(self._hdr_upload_selected_btn)
        header.addLayout(hdr_actions)
        root.addWidget(header_bar)

        # ------------------------------------------------------------------
        # 2. Body: 4 Compact Clickable KPI Cards + Master-Detail Bento Cards
        # ------------------------------------------------------------------
        body = QVBoxLayout()
        body.setContentsMargins(16, 12, 16, 14)
        body.setSpacing(12)

        kpi_row = QHBoxLayout()
        kpi_row.setContentsMargins(0, 0, 0, 0)
        kpi_row.setSpacing(12)

        self._kpi_total = ChannelKpiCard(
            "pending_active",
            "nav_queue",
            "Total Tasks",
            "0",
            tone="primary",
            tooltip="Show pending and active tasks",
        )
        self._kpi_queued = ChannelKpiCard(
            "queued",
            "clock_filled",
            "Queued",
            "0",
            tone="connected",
            tooltip="Filter queued tasks",
        )
        self._kpi_active = ChannelKpiCard(
            "active",
            "upload",
            "Active",
            "0",
            tone="info",
            tooltip="Filter currently uploading or processing tasks",
        )
        self._kpi_attention = ChannelKpiCard(
            "requires_attention",
            "alert_circle_filled",
            "Attention / Failed",
            "0",
            tone="warning",
            tooltip="Filter tasks requiring attention or failed",
        )
        self._kpi_cards = (self._kpi_total, self._kpi_queued, self._kpi_active, self._kpi_attention)
        for card in self._kpi_cards:
            card.clicked.connect(self._on_kpi_clicked)
            kpi_row.addWidget(card, 1)
        body.addLayout(kpi_row)

        # Keep legacy summary badges silently updated for backward attribute parity
        self._sum_queued_badge = OverrideBadge("0 Queued", "inherited")
        self._sum_active_badge = OverrideBadge("0 Active", "inherited")
        self._sum_attention_badge = OverrideBadge("0 Attention", "inherited")

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("UQMainSplitter")
        splitter.setChildrenCollapsible(False)

        # --- Left Pane: Queue Tasks Card (~74%) ---
        table_card = QFrame()
        table_card.setObjectName("UQCard")
        table_card.setMinimumWidth(520)
        tl = QVBoxLayout(table_card)
        tl.setContentsMargins(16, 14, 16, 14)
        tl.setSpacing(10)

        t_hdr = QHBoxLayout()
        t_hdr.setSpacing(8)
        t_title = QLabel(tr("Queue Tasks"))
        t_title.setObjectName("SectionTitle")
        self._table_count_badge = QLabel("0")
        self._table_count_badge.setObjectName("ChipBadge")
        self.resource_lbl = QLabel(
            tr("Active Uploads 0/1 · Max Browsers 2 · 2FA/CAPTCHA pauses manually")
        )
        self.resource_lbl.setObjectName("MetaText")
        t_hdr.addWidget(t_title)
        t_hdr.addWidget(self._table_count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        t_hdr.addStretch(1)
        t_hdr.addWidget(self.resource_lbl)
        tl.addLayout(t_hdr)

        # Inline Search + State Filter Toolbar
        flt_row = QHBoxLayout()
        flt_row.setSpacing(8)
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText(tr("Search video, channel, or YouTube ID..."))
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.setMaximumWidth(340)
        self._search_action = self._search_edit.addAction(
            make_icon("search", "#64748B" if is_light_theme() else "#8B95A5", 13),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self._search_edit.textChanged.connect(lambda _t: self._apply_filter_and_render(preserve_selection=True))

        self._state_filter = QComboBox()
        for label, val in [
            ("Pending & Active", "pending_active"),
            ("Queued Only", "queued"),
            ("Auto-Upload Scheduled", "auto_upload"),
            ("Uploading / Active", "active"),
            ("Awaiting Confirmation", "awaiting_confirmation"),
            ("Requires Attention", "requires_attention"),
            ("Failed", "failed"),
            ("Completed (History)", "completed"),
            ("Cancelled", "cancelled"),
            ("All Stages", "all"),
        ]:
            self._state_filter.addItem(tr(label), val)
        self._state_filter.setMinimumWidth(175)
        self._state_filter.currentIndexChanged.connect(lambda _i: self.refresh())

        self._clear_filters_btn = QPushButton(tr("Clear"))
        self._clear_filters_btn.setObjectName("GhostButton")
        self._clear_filters_btn.setVisible(False)
        self._clear_filters_btn.clicked.connect(self._reset_filters)

        self._edit_btn = QPushButton(tr("Edit…"))
        self._edit_btn.setObjectName("SecondaryButton")
        self._edit_btn.setFixedHeight(32)
        self._edit_btn.setToolTip(
            tr("Edit title, description, thumbnail, subtitles, playlists, tags, or schedule before batch upload")
        )
        self._edit_btn.setEnabled(False)
        self._edit_btn.clicked.connect(self._open_edit_dialog_for_selected)

        self._auto_upload_btn = QPushButton(tr("Auto-Upload…"))
        self._auto_upload_btn.setObjectName("SecondaryButton")
        self._auto_upload_btn.setFixedHeight(32)
        self._auto_upload_btn.setToolTip(
            tr("Set or clear local Auto-Upload Start Time for selected task(s)")
        )
        self._auto_upload_btn.setEnabled(False)
        self._auto_upload_btn.clicked.connect(self._open_auto_upload_dialog_for_selected)

        flt_row.addWidget(self._search_edit, 2)
        flt_row.addWidget(self._state_filter)
        flt_row.addWidget(self._clear_filters_btn)
        flt_row.addStretch(1)
        flt_row.addWidget(self._edit_btn)
        flt_row.addWidget(self._auto_upload_btn)
        tl.addLayout(flt_row)

        # 9-column table (Mode/REAL/SIM column removed), Stretch on Video (0) & Schedule/Error (8)
        self._table = QTableWidget(0, 9)
        self._table.setObjectName("UQTable")
        self._table.setHorizontalHeaderLabels(
            [
                tr("Video"),
                tr("Channel"),
                tr("Visibility"),
                tr("Stage"),
                tr("Progress"),
                tr("Verification"),
                tr("YouTube ID"),
                tr("Retries"),
                tr("Schedule / Error"),
            ]
        )
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.setShowGrid(False)
        self._table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._table.setHorizontalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(60)

        hh = self._table.horizontalHeader()
        hh.setStretchLastSection(True)
        hh.setMinimumSectionSize(48)
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        col_widths = {
            1: 124,
            2: 88,
            3: 94,
            4: 104,
            5: 104,
            6: 88,
            7: 52,
        }
        for col, width in col_widths.items():
            hh.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            self._table.setColumnWidth(col, width)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(8, QHeaderView.ResizeMode.Stretch)
        for centered_col in (3, 5, 7):
            hi = self._table.horizontalHeaderItem(centered_col)
            if hi is not None:
                hi.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

        self._table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._table.customContextMenuRequested.connect(self._on_table_context_menu)
        self._table.cellDoubleClicked.connect(self._on_table_double_clicked)
        self._table.itemSelectionChanged.connect(self._update_inspector)
        tl.addWidget(self._table, 1)
        splitter.addWidget(table_card)

        # --- Right Pane: Single-Page Inspector with Collapsible Recovery & Diagnostics (~26%) ---
        insp_card = QFrame()
        insp_card.setObjectName("UQCard")
        insp_card.setMinimumWidth(320)
        insp_outer = QVBoxLayout(insp_card)
        insp_outer.setContentsMargins(0, 0, 0, 0)
        insp_outer.setSpacing(0)

        insp_scroll = QScrollArea()
        insp_scroll.setWidgetResizable(True)
        insp_scroll.setFrameShape(QFrame.Shape.NoFrame)
        insp_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        insp_host = QWidget()
        insp_host.setObjectName("UQScrollHost")
        il = QVBoxLayout(insp_host)
        il.setContentsMargins(16, 14, 16, 14)
        il.setSpacing(12)

        # Hero Card: Thumbnail + Title + Channel Avatar + Semantic Pills
        hero_row = QHBoxLayout()
        hero_row.setSpacing(10)
        self._insp_thumb = QLabel()
        self._insp_thumb.setFixedSize(96, 54)
        self._insp_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._insp_thumb.setStyleSheet("background: transparent; border: none;")
        self._insp_thumb.setPixmap(make_video_thumb_placeholder_pixmap(96, 54))
        hero_row.addWidget(self._insp_thumb, 0, Qt.AlignmentFlag.AlignTop)

        hero_txt = QVBoxLayout()
        hero_txt.setSpacing(4)
        self._insp_title_lbl = QLabel(tr("Select an upload task"))
        self._insp_title_lbl.setObjectName("SectionTitle")
        self._insp_title_lbl.setWordWrap(True)
        self._insp_title_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        hero_txt.addWidget(self._insp_title_lbl)

        self._insp_channel_row = QWidget()
        self._insp_channel_row.setObjectName("TransparentHost")
        cr_lay = QHBoxLayout(self._insp_channel_row)
        cr_lay.setContentsMargins(0, 0, 0, 0)
        cr_lay.setSpacing(6)
        self._insp_ch_avatar = QLabel()
        self._insp_ch_avatar.setFixedSize(18, 18)
        self._insp_ch_avatar.setStyleSheet("background: transparent; border: none;")
        self._insp_ch_name = TemplateElidedLabel("—")
        self._insp_ch_name.setObjectName("MetaText")
        cr_lay.addWidget(self._insp_ch_avatar)
        cr_lay.addWidget(self._insp_ch_name, 1)
        self._insp_channel_row.setVisible(False)
        hero_txt.addWidget(self._insp_channel_row)
        hero_row.addLayout(hero_txt, 1)
        il.addLayout(hero_row)

        badges_row = QHBoxLayout()
        badges_row.setSpacing(6)
        self._insp_stage_badge = OverrideBadge("—", "inherited")
        self._insp_stage_badge.setVisible(False)
        self._insp_ver_badge = OverrideBadge("—", "inherited")
        self._insp_ver_badge.setVisible(False)
        badges_row.addWidget(self._insp_stage_badge)
        badges_row.addWidget(self._insp_ver_badge)
        badges_row.addStretch(1)
        il.addLayout(badges_row)

        # Progress + Structured KV Details Card
        det_group = QFrame()
        det_group.setObjectName("SubtleGroup")
        dl = QVBoxLayout(det_group)
        dl.setContentsMargins(12, 11, 12, 11)
        dl.setSpacing(8)

        pr_hdr = QHBoxLayout()
        pr_lbl = QLabel(tr("Upload Progress"))
        pr_lbl.setObjectName("MetaText")
        self._insp_pct_lbl = QLabel("0%")
        self._insp_pct_lbl.setObjectName("FieldLabel")
        pr_hdr.addWidget(pr_lbl)
        pr_hdr.addStretch(1)
        pr_hdr.addWidget(self._insp_pct_lbl)
        dl.addLayout(pr_hdr)

        self._insp_pbar = PublishProgressPillBar(7)
        self._insp_pbar.set_progress(0, "pending")
        dl.addWidget(self._insp_pbar)

        kv = QGridLayout()
        kv.setContentsMargins(0, 4, 0, 0)
        kv.setHorizontalSpacing(10)
        kv.setVerticalSpacing(6)

        def _make_kv_val() -> QLabel:
            lbl = QLabel("—")
            lbl.setObjectName("UQKvValue")
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            lbl.setWordWrap(True)
            lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            return lbl

        def _make_kv_key(txt: str) -> QLabel:
            lbl = QLabel(tr(txt))
            lbl.setObjectName("MetaText")
            return lbl

        self._kv_vis = _make_kv_val()
        self._kv_retries = _make_kv_val()
        self._kv_yt_id = _make_kv_val()
        self._kv_sched = _make_kv_val()
        self._kv_auto_upload = _make_kv_val()
        self._kv_playlists = _make_kv_val()
        self._kv_tags = _make_kv_val()
        self._kv_assets = _make_kv_val()

        kv.addWidget(_make_kv_key("Visibility"), 0, 0)
        kv.addWidget(self._kv_vis, 0, 1)
        kv.addWidget(_make_kv_key("Retries"), 1, 0)
        kv.addWidget(self._kv_retries, 1, 1)
        kv.addWidget(_make_kv_key("YouTube ID"), 2, 0)
        yt_row = QHBoxLayout()
        yt_row.setContentsMargins(0, 0, 0, 0)
        yt_row.setSpacing(4)
        yt_row.addWidget(self._kv_yt_id, 1)
        self._copy_yt_id_btn = QPushButton()
        self._copy_yt_id_btn.setObjectName("GhostButton")
        self._copy_yt_id_btn.setFixedSize(22, 22)
        self._copy_yt_id_btn.setToolTip(tr("Copy YouTube ID"))
        self._copy_yt_id_btn.clicked.connect(self._copy_selected_yt_id)
        self._copy_yt_id_btn.setVisible(False)
        yt_row.addWidget(self._copy_yt_id_btn)
        kv.addLayout(yt_row, 2, 1)
        kv.addWidget(_make_kv_key("Schedule"), 3, 0)
        kv.addWidget(self._kv_sched, 3, 1)
        kv.addWidget(_make_kv_key("Auto-Upload"), 4, 0)
        au_row = QHBoxLayout()
        au_row.setContentsMargins(0, 0, 0, 0)
        au_row.setSpacing(4)
        au_row.addWidget(self._kv_auto_upload, 1)
        self._insp_auto_set_btn = QPushButton(tr("Set"))
        self._insp_auto_set_btn.setObjectName("GhostButton")
        self._insp_auto_set_btn.setFixedHeight(22)
        self._insp_auto_set_btn.clicked.connect(self._open_auto_upload_dialog_for_selected)
        self._insp_auto_clear_btn = QPushButton(tr("Clear"))
        self._insp_auto_clear_btn.setObjectName("GhostButton")
        self._insp_auto_clear_btn.setFixedHeight(22)
        self._insp_auto_clear_btn.clicked.connect(self._clear_auto_upload_for_selected)
        self._insp_auto_clear_btn.setVisible(False)
        au_row.addWidget(self._insp_auto_set_btn)
        au_row.addWidget(self._insp_auto_clear_btn)
        kv.addLayout(au_row, 4, 1)
        kv.addWidget(_make_kv_key("Playlists"), 5, 0)
        kv.addWidget(self._kv_playlists, 5, 1)
        kv.addWidget(_make_kv_key("Tags"), 6, 0)
        kv.addWidget(self._kv_tags, 6, 1)
        kv.addWidget(_make_kv_key("Assets"), 7, 0)
        kv.addWidget(self._kv_assets, 7, 1)
        kv.setColumnStretch(1, 1)
        dl.addLayout(kv)

        self._auto_countdown_timer = QTimer(self)
        self._auto_countdown_timer.setInterval(30_000)
        self._auto_countdown_timer.timeout.connect(self._refresh_auto_countdown_only)
        self._auto_countdown_timer.start()

        # Compatibility summary label (hidden visual replacement, still updated for diagnostics)
        self._insp_meta_lbl = QLabel(
            tr("Select a task from the queue table to start Playwright upload, confirm publication, or inspect recovery.")
        )
        self._insp_meta_lbl.setWordWrap(True)
        self._insp_meta_lbl.setObjectName("MetaText")
        dl.addWidget(self._insp_meta_lbl)

        self._insp_error_box = QFrame()
        self._insp_error_box.setObjectName("UQErrorStrip")
        self._insp_error_box.setVisible(False)
        ebl = QVBoxLayout(self._insp_error_box)
        ebl.setContentsMargins(10, 7, 10, 7)
        self._insp_error_lbl = QLabel("")
        self._insp_error_lbl.setWordWrap(True)
        self._insp_error_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._insp_error_lbl.setStyleSheet("background: transparent; font-size: 11px; color: #F16D75;")
        ebl.addWidget(self._insp_error_lbl)
        dl.addWidget(self._insp_error_box)
        il.addWidget(det_group)

        # Execution Actions Group
        exec_lbl = QLabel(tr("Execution"))
        exec_lbl.setObjectName("FieldLabel")
        il.addWidget(exec_lbl)

        self._start_btn = QPushButton(tr("Start Playwright Upload"))
        self._start_btn.setObjectName("AccentButton")
        self._start_btn.setFixedHeight(36)
        self._start_btn.clicked.connect(self._start_selected_real)
        il.addWidget(self._start_btn)

        exec_row = QHBoxLayout()
        exec_row.setContentsMargins(0, 0, 0, 0)
        exec_row.setSpacing(8)

        self._edit_insp_btn = QPushButton(tr("Edit Details"))
        self._edit_insp_btn.setObjectName("SecondaryButton")
        self._edit_insp_btn.setFixedHeight(32)
        self._edit_insp_btn.setToolTip(tr("Edit metadata, assets, or schedule for this queued task"))
        self._edit_insp_btn.clicked.connect(self._open_edit_dialog_for_selected)

        self._confirm_btn = QPushButton(tr("Confirm Publish"))
        self._confirm_btn.setObjectName("SecondaryButton")
        self._confirm_btn.setFixedHeight(32)
        self._confirm_btn.clicked.connect(self._confirm_selected)

        exec_row.addWidget(self._edit_insp_btn, 1)
        exec_row.addWidget(self._confirm_btn, 1)
        il.addLayout(exec_row)

        # Collapsible Recovery & Diagnostics Section (Default Collapsed)
        rec_card = QFrame()
        rec_card.setObjectName("SubtleGroup")
        rc_lay = QVBoxLayout(rec_card)
        rc_lay.setContentsMargins(0, 0, 0, 0)
        rc_lay.setSpacing(0)

        self._recovery_toggle_btn = QPushButton(tr("Recovery && Diagnostics"))
        self._recovery_toggle_btn.setObjectName("UQCollapsibleHeader")
        self._recovery_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._recovery_toggle_btn.clicked.connect(self._toggle_recovery_section)
        rc_lay.addWidget(self._recovery_toggle_btn)

        self._recovery_body = QWidget()
        self._recovery_body.setObjectName("TransparentHost")
        self._recovery_body.setVisible(False)
        rb_lay = QVBoxLayout(self._recovery_body)
        rb_lay.setContentsMargins(10, 4, 10, 10)
        rb_lay.setSpacing(8)

        rec_grid = QGridLayout()
        rec_grid.setContentsMargins(0, 0, 0, 0)
        rec_grid.setSpacing(6)

        self._diagnose_btn = QPushButton(tr("Diagnose"))
        self._diagnose_btn.setObjectName("SecondaryButton")
        self._diagnose_btn.clicked.connect(self._run_local_diagnostic)

        self._safe_retry_btn = QPushButton(tr("Safe Retry"))
        self._safe_retry_btn.setObjectName("SecondaryButton")
        self._safe_retry_btn.clicked.connect(lambda: self._execute_recovery_action("retry"))

        self._resolve_manual_btn = QPushButton(tr("Resolve Manually"))
        self._resolve_manual_btn.setObjectName("SecondaryButton")
        self._resolve_manual_btn.clicked.connect(self._resolve_manually)

        self._view_shots_btn = QPushButton(tr("Screenshots"))
        self._view_shots_btn.setObjectName("SecondaryButton")
        self._view_shots_btn.clicked.connect(self._open_screenshots)

        self._recover_btn = QPushButton(tr("Inspect && Recover"))
        self._recover_btn.setObjectName("SecondaryButton")
        self._recover_btn.clicked.connect(self._inspect_and_recover_selected)

        self._resolve_btn = QPushButton(tr("Resolve Attention"))
        self._resolve_btn.setObjectName("SecondaryButton")
        self._resolve_btn.clicked.connect(self._resolve_attention_selected)

        rec_grid.addWidget(self._diagnose_btn, 0, 0)
        rec_grid.addWidget(self._safe_retry_btn, 0, 1)
        rec_grid.addWidget(self._resolve_manual_btn, 1, 0)
        rec_grid.addWidget(self._view_shots_btn, 1, 1)
        rec_grid.addWidget(self._recover_btn, 2, 0)
        rec_grid.addWidget(self._resolve_btn, 2, 1)
        rb_lay.addLayout(rec_grid)

        self._diag_banner = QFrame()
        self._diag_banner.setObjectName("UQDiagBanner")
        self._diag_banner.setVisible(False)
        dbl = QVBoxLayout(self._diag_banner)
        dbl.setContentsMargins(10, 8, 10, 8)
        self._diag_lbl = QLabel("")
        self._diag_lbl.setWordWrap(True)
        self._diag_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._diag_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._diag_lbl.setStyleSheet("background: transparent; font-size: 11px; color: #A5AAFF;")
        dbl.addWidget(self._diag_lbl)
        rb_lay.addWidget(self._diag_banner)
        rc_lay.addWidget(self._recovery_body)
        il.addWidget(rec_card)

        # Isolated Danger Zone Card (matches Channel Management)
        danger_card = QFrame()
        danger_card.setObjectName("DangerZoneCard")
        dcl = QVBoxLayout(danger_card)
        dcl.setContentsMargins(12, 10, 12, 10)
        dcl.setSpacing(8)

        act_row = QHBoxLayout()
        act_row.setSpacing(8)
        self._cancel_btn = QPushButton(tr("Cancel Task"))
        self._cancel_btn.setObjectName("SecondaryButton")
        self._cancel_btn.setFixedHeight(32)
        self._cancel_btn.clicked.connect(self._cancel_selected)

        self._remove_btn = QPushButton(tr("Remove"))
        self._remove_btn.setObjectName("DangerButton")
        self._remove_btn.setFixedHeight(32)
        self._remove_btn.clicked.connect(self._remove_selected)

        act_row.addWidget(self._cancel_btn, 1)
        act_row.addWidget(self._remove_btn, 1)
        dcl.addLayout(act_row)
        il.addWidget(danger_card)

        il.addStretch(1)
        insp_scroll.setWidget(insp_host)
        insp_outer.addWidget(insp_scroll, 1)
        splitter.addWidget(insp_card)

        splitter.setStretchFactor(0, 74)
        splitter.setStretchFactor(1, 26)
        splitter.setSizes([1080, 330])
        body.addWidget(splitter, 1)

        self._queue_view_widget = QWidget()
        self._queue_view_widget.setObjectName("TransparentHost")
        self._queue_view_widget.setLayout(body)

        self._progress_view = UploadQueueProgressView()
        self._progress_view.back_to_queue_requested.connect(lambda: self.set_section("queue"))
        self._progress_view.inspect_task_requested.connect(self._inspect_task_in_queue)
        self._progress_view.open_history_requested.connect(
            lambda: self.open_page_requested.emit("history")
        )
        self._progress_view.confirm_task_requested.connect(self._confirm_task_by_id)
        self._progress_view.retry_tasks_requested.connect(self._retry_progress_tasks)
        self._progress_view.open_screenshots_requested.connect(self._open_screenshots_for_task)
        self._progress_view.pause_requested.connect(self._pause_active_run)
        self._progress_view.resume_requested.connect(self._resume_active_run)
        self._progress_view.stop_requested.connect(self._stop_active_run)
        self._progress_view.run_summary_changed.connect(self._on_progress_run_summary_changed)

        self._view_stack = QStackedWidget()
        self._view_stack.setObjectName("TransparentHost")
        self._view_stack.addWidget(self._queue_view_widget)
        self._view_stack.addWidget(self._progress_view)
        root.addWidget(self._view_stack, 1)

        self._task_buttons = (
            self._start_btn,
            self._edit_insp_btn,
            self._confirm_btn,
            self._diagnose_btn,
            self._safe_retry_btn,
            self._resolve_manual_btn,
            self._view_shots_btn,
            self._recover_btn,
            self._resolve_btn,
            self._cancel_btn,
            self._remove_btn,
        )
        self._sync_icons()
        self._set_actions_enabled(False)

    # ------------------------------------------------------------------
    # Theme, Icons & Collapsible Recovery
    # ------------------------------------------------------------------
    def _toggle_recovery_section(self) -> None:
        self._set_recovery_expanded(not self._recovery_expanded)

    def _set_recovery_expanded(self, expanded: bool) -> None:
        self._recovery_expanded = bool(expanded)
        self._recovery_body.setVisible(self._recovery_expanded)
        fg = "#475569" if is_light_theme() else "#CBD5E1"
        self._recovery_toggle_btn.setIcon(
            make_icon("chevron_down" if self._recovery_expanded else "chevron_right", fg, 13)
        )

    def _sync_icons(self) -> None:
        light = is_light_theme()
        fg = "#475569" if light else "#CBD5E1"
        muted = "#64748B" if light else "#8B95A5"
        danger = "#DC2626" if light else "#F16D75"

        self._hdr_remove_selected_btn.setIcon(make_icon("trash", danger, 14))
        self._refresh_btn.setIcon(make_icon("refresh", fg, 14))
        self._hdr_upload_selected_btn.setIcon(make_icon("upload", "#FFFFFF", 14))
        if hasattr(self, "_edit_btn"):
            self._edit_btn.setIcon(make_icon("rename", fg, 14))
        if hasattr(self, "_auto_upload_btn"):
            self._auto_upload_btn.setIcon(make_icon("clock", fg, 14))

        self._search_action.setIcon(make_icon("search", muted, 13))
        self._copy_yt_id_btn.setIcon(make_icon("copy", muted, 12))
        self._start_btn.setIcon(make_icon("play", "#FFFFFF", 13))
        if hasattr(self, "_edit_insp_btn"):
            self._edit_insp_btn.setIcon(make_icon("rename", fg, 13))
        self._confirm_btn.setIcon(make_icon("check_all", fg, 13))
        self._diagnose_btn.setIcon(make_icon("info", fg, 13))
        self._safe_retry_btn.setIcon(make_icon("reset", fg, 13))
        self._resolve_manual_btn.setIcon(make_icon("rename", fg, 13))
        self._view_shots_btn.setIcon(make_icon("image", fg, 13))
        self._cancel_btn.setIcon(make_icon("stop", fg, 12))
        self._remove_btn.setIcon(make_icon("trash", danger, 13))
        self._recovery_toggle_btn.setIcon(
            make_icon("chevron_down" if self._recovery_expanded else "chevron_right", fg, 13)
        )
        for card in self._kpi_cards:
            card.refresh_theme()

    def refresh_theme(self) -> None:
        self._last_table_render_fp = None
        self._sync_icons()
        if hasattr(self, "_progress_view"):
            self._progress_view.refresh_theme()
        if self._tasks:
            self._apply_filter_and_render(preserve_selection=True, force_rebuild=True)

    # ------------------------------------------------------------------
    # Section Navigation & Live Upload Progress Integration
    # ------------------------------------------------------------------
    def set_section(self, section: str) -> None:
        sec = "progress" if str(section).strip().lower() == "progress" else "queue"
        self._section = sec
        self._view_stack.setCurrentIndex(1 if sec == "progress" else 0)
        for key, btn in self._seg_btns.items():
            btn.setProperty("active", "true" if key == sec else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if sec == "progress":
            self._progress_view.hydrate_from_queue_tasks(self._tasks, self._channel_avatars)

    def _on_progress_run_summary_changed(self, is_running: bool, suffix: str) -> None:
        btn = self._seg_btns.get("progress")
        if btn is not None:
            base = tr("Upload Progress")
            btn.setText(f"{base} · {suffix}" if (is_running and suffix) else base)

    def on_upload_event(self, name: str, payload: dict[str, Any]) -> None:
        """Non-destructively sync live upload telemetry into the Upload Progress view."""
        if name == "TASK_DELETED":
            return
        tid = str((payload or {}).get("task_id") or "")
        if not tid or not hasattr(self, "_progress_view"):
            return
        if not self._progress_view.has_task(tid):
            return
        if tid in self._inflight_status_syncs:
            return
        self._inflight_status_syncs.add(tid)

        def _on_ok(bundle: dict[str, Any]) -> None:
            self._inflight_status_syncs.discard(tid)
            try:
                _ = self.isVisible()
            except RuntimeError:
                return
            task = (bundle or {}).get("task")
            if isinstance(task, dict):
                self._progress_view.on_task_snapshot_updated(task)

        def _on_err(_exc: Exception) -> None:
            self._inflight_status_syncs.discard(tid)

        self._core.call_async(
            "GET_UPLOAD_STATUS",
            {"task_id": tid},
            on_success=_on_ok,
            on_error=_on_err,
        )

    def attach_external_batch_run(self, run_id: str, tasks: list[dict[str, Any]]) -> None:
        """Silently attach a scheduler-triggered Auto-Upload batch into Upload Progress without switching pages."""
        if not tasks:
            return
        self._active_batch_run_id = run_id
        self._active_single_task_ids.clear()
        self._progress_view.start_run(
            tasks,
            run_id=run_id,
            channel_avatars=self._channel_avatars,
            pausable=True,
        )
        self.refresh()

    def _on_batch_progress(self, ev: dict[str, Any]) -> None:
        try:
            _ = self.isVisible()
        except RuntimeError:
            return
        self._progress_view.on_worker_progress(ev)
        if ev.get("completed_item"):
            self.refresh()

    def _on_batch_finished(self, summary: dict[str, Any], total: int) -> None:
        try:
            _ = self.isVisible()
        except RuntimeError:
            return
        self._active_batch_run_id = None
        self._active_single_task_ids.clear()
        self._progress_view.on_worker_finished(summary or {})
        cancelled = bool((summary or {}).get("cancelled"))
        if cancelled:
            self._notify("Batch upload stopped by user.")
        else:
            self._notify(
                f"Batch upload finished: {(summary or {}).get('completed', 0)}/{total} completed."
            )
        self.refresh()

    def _on_batch_error(self, exc: Exception) -> None:
        try:
            _ = self.isVisible()
        except RuntimeError:
            return
        self._active_batch_run_id = None
        self._active_single_task_ids.clear()
        self._progress_view.on_worker_error(exc)
        self._notify(f"Batch upload failed: {exc}", True)
        self.refresh()

    def _launch_real_batch_run(self, tasks: list[dict[str, Any]]) -> None:
        task_ids = [str(t["id"]) for t in tasks if t.get("id")]
        if not task_ids:
            return
        ch_name = str(tasks[0].get("channel_name") or "selected channel")
        self._active_single_task_ids = set(task_ids)
        self._progress_view.start_run(
            tasks,
            run_id=None,
            channel_avatars=self._channel_avatars,
            pausable=True,
        )
        self.set_section("progress")
        if len(task_ids) == 1:
            self._notify(
                f"Starting Playwright YouTube Studio upload for '{tasks[0].get('video_filename', '')}'…"
            )
        else:
            self._notify(
                f"Starting batch Playwright upload for {len(task_ids)} task(s) on {ch_name}…"
            )
        run_id = self._workers.run_quick_upload_batch_async(
            task_ids,
            min_delay_sec=0.0 if len(task_ids) == 1 else 5.0,
            max_delay_sec=0.0 if len(task_ids) == 1 else 10.0,
            on_task_progress=self._on_batch_progress,
            on_success=lambda res, tot=len(task_ids): self._on_batch_finished(res, tot),
            on_error=self._on_batch_error,
        )
        self._active_batch_run_id = run_id
        self._progress_view.set_run_id(run_id)

    def _pause_active_run(self) -> None:
        if self._active_batch_run_id and hasattr(self._workers, "pause_quick_batch"):
            if self._workers.pause_quick_batch(self._active_batch_run_id):
                self._progress_view.set_paused(True)

    def _resume_active_run(self) -> None:
        if self._active_batch_run_id and hasattr(self._workers, "resume_quick_batch"):
            if self._workers.resume_quick_batch(self._active_batch_run_id):
                self._progress_view.set_paused(False)

    def _stop_active_run(self) -> None:
        stopped = False
        if self._active_batch_run_id and hasattr(self._workers, "cancel_quick_batch"):
            stopped = bool(self._workers.cancel_quick_batch(self._active_batch_run_id)) or stopped
        if hasattr(self._workers, "cancel_playwright_upload"):
            for tid in list(self._active_single_task_ids):
                stopped = bool(self._workers.cancel_playwright_upload(tid)) or stopped
        if stopped:
            self._progress_view.add_activity_event(tr("Stop requested by user…"), "warning")
            self._notify("Stopping active upload run…")

    def _inspect_task_in_queue(self, task_id: str) -> None:
        self.set_section("queue")
        row_idx = next(
            (i for i, t in enumerate(self._filtered_tasks) if str(t.get("id") or "") == task_id),
            -1,
        )
        if row_idx >= 0:
            self._table.selectRow(row_idx)
            self._table.scrollToItem(self._table.item(row_idx, 0))
            self._update_inspector()
            return
        self._selected_task_id = task_id
        self._search_edit.blockSignals(True)
        self._search_edit.clear()
        self._search_edit.blockSignals(False)
        all_idx = self._state_filter.findData("all")
        if all_idx >= 0 and self._state_filter.currentIndex() != all_idx:
            self._state_filter.setCurrentIndex(all_idx)
        else:
            self.refresh()

    def _confirm_task_by_id(self, task_id: str) -> None:
        if hasattr(self._workers, "confirm_playwright_upload") and self._workers.confirm_playwright_upload(task_id):
            self._progress_view.add_activity_event(
                tr("Confirmed final publication settings — continuing to verification."), "info"
            )
            self._notify("Confirmed final publication settings — continuing to verification.")
            return
        self._core.call_async(
            "CONFIRM_UPLOAD_PUBLICATION",
            {"task_id": task_id},
            on_success=lambda _r: (
                self._progress_view.add_activity_event(tr("Publication confirmed."), "info"),
                self._notify("Publication confirmed."),
                self.refresh(),
            ),
            on_error=lambda err: self._notify(f"Confirm failed: {err}", True),
        )

    def _retry_progress_tasks(self, tasks: list[dict[str, Any]]) -> None:
        if not tasks:
            return
        channel_ids = {str(t.get("channel_id") or "") for t in tasks}
        if len(channel_ids) > 1:
            self._notify(
                "Selected tasks belong to different channels. Please retry tasks from the same channel.",
                True,
            )
            return
        self._launch_real_batch_run(tasks)

    def _open_screenshots_for_task(self, task_id: str) -> None:
        def _on_ok(bundle: dict[str, Any]) -> None:
            arts = list((bundle or {}).get("artifacts") or [])
            if not arts:
                self._notify("No diagnostic screenshots recorded for the selected task.", True)
                return
            dlg = ScreenshotViewerDialog(arts, parent=self)
            dlg.exec()

        self._core.call_async(
            "GET_UPLOAD_STATUS",
            {"task_id": task_id},
            on_success=_on_ok,
            on_error=lambda err: self._notify(f"Failed loading screenshots: {err}", True),
        )

    # ------------------------------------------------------------------
    # Cell Builders & Async Thumbnails
    # ------------------------------------------------------------------
    @staticmethod
    def _wrap_badge(text: str, status_key: str, tooltip: str = "") -> QWidget:
        host = QWidget()
        host.setObjectName("UQCellHost")
        lay = QHBoxLayout(host)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge = StatusBadge(text, status_key)
        if tooltip:
            badge.setToolTip(tooltip)
        lay.addWidget(badge)
        return host

    @staticmethod
    def _wrap_progress(pct: int, indeterminate: bool, stage: str) -> QWidget:
        host = QWidget()
        host.setObjectName("UQCellHost")
        lay = QHBoxLayout(host)
        lay.setContentsMargins(6, 2, 6, 2)
        lay.setSpacing(6)
        tone = (
            "completed"
            if stage == "completed"
            else ("failed" if stage in ("failed", "requires_attention", "cancelled") else ("uploading" if stage in ("uploading", "processing", "details_saving", "thumbnail_saving", "visibility_configuring", "verifying") else "pending"))
        )
        pbar = PublishProgressPillBar(7)
        pbar.set_progress(100 if stage == "completed" else (55 if indeterminate else pct), tone)

        lbl = QLabel("…" if indeterminate else f"{pct}%")
        lbl.setObjectName("UQCellPctLabel")
        lbl.setFixedWidth(36)
        lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(pbar, 1)
        lay.addWidget(lbl)
        return host

    def _lookup_task_thumb_and_video(self, t: dict[str, Any]) -> tuple[str, str, float | int | None]:
        tp = str(t.get("thumbnail_file_path") or t.get("thumbnail_path") or "").strip()
        vp = str(t.get("video_path") or t.get("video_file_path") or "").strip()
        dur = t.get("duration_sec") or t.get("duration_seconds")
        return tp, vp, dur

    def _make_video_cell(
        self,
        t: dict[str, Any],
        pending_tasks: list[tuple[str, str, str, float | int | None]],
    ) -> QWidget:
        wrap = QWidget()
        wrap.setObjectName("UQCellHost")
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(4, 4, 6, 4)
        lay.setSpacing(7)

        tw, th = 60, 34
        img_lbl = QLabel()
        img_lbl.setObjectName("UQThumbLabel")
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
                self._uq_thumb_labels_by_key.setdefault(("image", tp), []).append(img_lbl)
                pending_tasks.append((tp, "image", tp, None))
        elif vp:
            vkey = compute_video_frame_cache_key(vp, dur)
            cached_v = self._VIDEO_FRAME_CACHE.get(vkey)
            if cached_v is not None:
                if not cached_v.isNull():
                    loaded_pm = make_rounded_pixmap(cached_v, tw, th, 4.5)
            else:
                self._uq_thumb_labels_by_key.setdefault(("video", vkey), []).append(img_lbl)
                pending_tasks.append((vkey, "video", vp, dur))

        if not loaded_pm.isNull():
            img_lbl.setPixmap(loaded_pm)
        else:
            img_lbl.setPixmap(make_video_thumb_placeholder_pixmap(tw, th))
        lay.addWidget(img_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

        title_txt = str(t.get("title") or t.get("video_filename") or "")
        fn_txt = str(t.get("video_filename") or "")
        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(2)
        text_col.setAlignment(Qt.AlignmentFlag.AlignVCenter)

        t_lbl = TemplateElidedLabel(title_txt)
        t_lbl.setObjectName("UQVideoTitleLabel")
        t_lbl.setToolTip(title_txt)
        text_col.addWidget(t_lbl)
        if fn_txt and fn_txt != title_txt:
            sub_lbl = TemplateElidedLabel(fn_txt)
            sub_lbl.setObjectName("UQVideoSubLabel")
            sub_lbl.setToolTip(fn_txt)
            text_col.addWidget(sub_lbl)
        lay.addLayout(text_col, 1)
        return wrap

    def _make_channel_cell(self, ch_name: str, ch_id: str) -> QWidget:
        wrap = QWidget()
        wrap.setObjectName("UQCellHost")
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(4, 4, 6, 4)
        lay.setSpacing(6)

        av_lbl = QLabel()
        av_lbl.setObjectName("UQChannelAvatarLabel")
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
        name_lbl.setObjectName("UQChannelNameLabel")
        name_lbl.setToolTip(ch_name or "")
        lay.addWidget(av_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(name_lbl, 1, Qt.AlignmentFlag.AlignVCenter)
        return wrap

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

        gen = self._uq_thumb_gen
        runnable = _ScheduleThumbBatchRunnable(
            gen,
            dedup,
            lambda g: g == self._uq_thumb_gen,
        )
        self._active_thumb_runnables.add(runnable)

        def _on_batch(batch_gen: int, results: list[tuple[str, str, QImage]]) -> None:
            try:
                _ = self.isVisible()
            except RuntimeError:
                return
            if batch_gen != self._uq_thumb_gen:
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
                labels = self._uq_thumb_labels_by_key.pop((mode, cache_key), [])
                if not pm.isNull():
                    rounded = make_rounded_pixmap(pm, 64, 36, 4.5)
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

    def _copy_selected_yt_id(self) -> None:
        yt_id = self._kv_yt_id.text().strip()
        if not yt_id or yt_id == "—":
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(yt_id)
        self._notify(f"Copied YouTube ID: {yt_id}")

    def _set_actions_enabled(self, enabled: bool) -> None:
        for btn in self._task_buttons:
            btn.setEnabled(enabled)

    # ------------------------------------------------------------------
    # Data Loading & KPI Filtering
    # ------------------------------------------------------------------
    def _on_kpi_clicked(self, stage_key: str) -> None:
        idx = self._state_filter.findData(stage_key)
        if idx >= 0:
            self._state_filter.setCurrentIndex(idx)

    def _sync_kpi_active_state(self) -> None:
        cur_stage = str(self._state_filter.currentData() or "pending_active")
        for card in self._kpi_cards:
            card.set_active(card._filter_key == cur_stage)

    def refresh(self) -> None:
        if hasattr(self._workers, "get_fast_resource_counts"):
            snap = self._workers.get_fast_resource_counts()
        else:
            snap = self._workers.get_browser_resource_snapshot()
        self.resource_lbl.setText(
            tr(
                f"Active Uploads {snap['active_uploads']}/{snap['max_concurrent_uploads']} · "
                f"Max Browsers {snap['max_active_browsers']} · 2FA/CAPTCHA pauses manually"
            )
        )
        self._core.call_async("LIST_CHANNELS", {}, on_success=self._cache_channels)
        self._core.call_async(
            "LIST_BROWSER_PROFILES",
            {},
            on_success=self._cache_browser_profiles,
            on_error=lambda _e: None,
        )
        self._core.call_async(
            "GET_UPLOAD_QUEUE",
            {"stage": self._state_filter.currentData(), "include_simulated": True, "limit": 300},
            on_success=self._render_tasks,
            on_error=lambda err: self._notify(f"Failed loading upload queue: {err}", True),
        )

    def _cache_channels(self, res: dict[str, Any]) -> None:
        self._channels_by_id = {c["id"]: c for c in (res.get("channels") or [])}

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
        if self._tasks:
            self._apply_filter_and_render(preserve_selection=True)

    def _render_tasks(self, res: dict[str, Any]) -> None:
        self._tasks = list(res.get("tasks") or [])
        self._apply_filter_and_render(preserve_selection=True)

    def _reset_filters(self) -> None:
        self._search_edit.blockSignals(True)
        self._search_edit.clear()
        self._search_edit.blockSignals(False)
        self._state_filter.blockSignals(True)
        self._state_filter.setCurrentIndex(0)
        self._state_filter.blockSignals(False)
        self.refresh()

    def _apply_filter_and_render(self, *, preserve_selection: bool = False, force_rebuild: bool = False) -> None:
        cur = self._raw_selected_task() if preserve_selection else None
        target_id = str(cur["id"]) if cur else self._selected_task_id

        query = self._search_edit.text().strip().lower()
        stage_val = self._state_filter.currentData() or "pending_active"
        self._clear_filters_btn.setVisible(bool(query) or stage_val != "pending_active")
        self._sync_kpi_active_state()

        total = len(self._tasks)
        self._count_badge.setText(tr(f"{total} {'task' if total == 1 else 'tasks'}"))

        active_stages = {
            "preparing",
            "browser_starting",
            "authenticating",
            "uploading",
            "processing",
            "details_saving",
            "thumbnail_saving",
            "visibility_configuring",
            "verifying",
        }
        queued_cnt = 0
        active_cnt = 0
        attn_cnt = 0
        filtered: list[dict[str, Any]] = []

        for t in self._tasks:
            st = str(t.get("upload_stage") or t.get("state") or "queued")
            if st == "queued":
                queued_cnt += 1
            elif st in active_stages:
                active_cnt += 1
            elif st in ("failed", "requires_attention", "awaiting_confirmation"):
                attn_cnt += 1

            if query:
                hay = f"{t.get('title', '')} {t.get('video_filename', '')} {t.get('channel_name', '')} {t.get('youtube_video_id', '')}".lower()
                if query not in hay:
                    continue
            filtered.append(t)

        self._kpi_total.set_value(total)
        self._kpi_queued.set_value(queued_cnt)
        self._kpi_active.set_value(active_cnt)
        self._kpi_attention.set_value(attn_cnt)

        self._sum_queued_badge.set_state(f"{queued_cnt} Queued", "ready" if queued_cnt else "inherited")
        self._sum_active_badge.set_state(f"{active_cnt} Active", "custom" if active_cnt else "inherited")
        self._sum_attention_badge.set_state(f"{attn_cnt} Attention", "error" if attn_cnt else "inherited")

        self._filtered_tasks = filtered
        self._table_count_badge.setText(str(len(filtered)))

        render_fp = (
            bool(is_light_theme()),
            get_language(),
            str(stage_val),
            query,
            tuple(
                (
                    str(t.get("id") or ""),
                    str(t.get("title") or ""),
                    str(t.get("video_filename") or ""),
                    str(t.get("channel_id") or ""),
                    str(t.get("channel_name") or ""),
                    self._channel_avatars.get(str(t.get("channel_id") or ""), ""),
                    str(t.get("thumbnail_file_path") or t.get("thumbnail_path") or ""),
                    str(t.get("visibility") or ""),
                    str(t.get("upload_stage") or t.get("state") or ""),
                    int(t.get("progress_percent") or 0),
                    bool(t.get("progress_indeterminate")),
                    str(t.get("verification_status") or ""),
                    str(t.get("youtube_video_id") or ""),
                    int(t.get("retry_count") or 0),
                    int(t.get("max_retries") or 3),
                    str(t.get("scheduled_publish_utc") or t.get("scheduled_at") or ""),
                    str(t.get("scheduled_timezone") or ""),
                    bool(t.get("set_as_premiere")),
                    str(t.get("description") or ""),
                    str(t.get("tags_json") or ""),
                    str(t.get("playlist_name") or ""),
                    str(t.get("playlist_names_json") or ""),
                    str(t.get("audience_setting") or ""),
                    str(t.get("altered_content") or ""),
                    str(t.get("confirmation_mode") or ""),
                    str(t.get("subtitle_file_path") or ""),
                    str(t.get("subtitle_language") or ""),
                    bool(t.get("subtitle_enabled")),
                    bool(t.get("auto_upload_enabled")),
                    str(t.get("auto_upload_at_utc") or ""),
                    str(t.get("auto_upload_misfired_at_utc") or ""),
                    str(t.get("error_message") or ""),
                )
                for t in filtered
            ),
        )
        if not force_rebuild and render_fp == getattr(self, "_last_table_render_fp", None):
            self._update_inspector()
            return
        self._last_table_render_fp = render_fp

        self._uq_thumb_gen += 1
        self._uq_thumb_labels_by_key.clear()
        pending_thumbs: list[tuple[str, str, str, float | int | None]] = []

        self._table.setUpdatesEnabled(False)
        self._table.blockSignals(True)
        try:
            self._table.setRowCount(0)
            self._table.setRowCount(len(filtered))
            restore_row = 0 if filtered else -1

            for r, t in enumerate(filtered):
                tid = str(t.get("id") or "")
                if target_id and tid == target_id:
                    restore_row = r

                # Col 0: Keep QTableWidgetItem for visualItemRect click contracts + mount cellWidget
                vid_it = QTableWidgetItem("")
                vid_it.setData(Qt.ItemDataRole.UserRole, tid)
                vid_it.setToolTip(str(t.get("title") or t.get("video_filename") or ""))
                self._table.setItem(r, 0, vid_it)
                self._table.setCellWidget(r, 0, self._make_video_cell(t, pending_thumbs))

                ch_id = str(t.get("channel_id") or "")
                ch_name = str(t.get("channel_name") or "")
                ch_it = QTableWidgetItem("")
                ch_it.setData(Qt.ItemDataRole.UserRole, ch_name)
                self._table.setItem(r, 1, ch_it)
                self._table.setCellWidget(r, 1, self._make_channel_cell(ch_name, ch_id))

                vis_txt = str(t.get("visibility", "private")).capitalize()
                vis_it = QTableWidgetItem(tr(vis_txt))
                vis_it.setForeground(QColor("#CBD5E1" if not is_light_theme() else "#334155"))
                self._table.setItem(r, 2, vis_it)

                stage = str(t.get("upload_stage") or t.get("state") or "queued")
                self._table.setCellWidget(
                    r,
                    3,
                    self._wrap_badge(_short_stage_label(stage), stage, tooltip=stage.replace("_", " ").title()),
                )

                is_indet = bool(
                    t.get("progress_indeterminate") and stage in ("uploading", "processing", "verifying")
                )
                pct = int(t.get("progress_percent") or 0)
                self._table.setCellWidget(r, 4, self._wrap_progress(pct, is_indet, stage))

                ver = str(t.get("verification_status") or "not_verified")
                ver_label, ver_key = _short_verification_label(ver)
                self._table.setCellWidget(
                    r,
                    5,
                    self._wrap_badge(ver_label, ver_key, tooltip=ver.replace("_", " ").title()),
                )

                # Col 6: Plain QTableWidgetItem YouTube ID
                yt_it = QTableWidgetItem(str(t.get("youtube_video_id") or "—"))
                yt_it.setToolTip(str(t.get("youtube_video_id") or ""))
                self._table.setItem(r, 6, yt_it)

                ret_it = QTableWidgetItem(f"{t.get('retry_count', 0)}/{t.get('max_retries', 3)}")
                ret_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self._table.setItem(r, 7, ret_it)

                sched_txt = _format_task_schedule(t) or ""
                auto_enabled = bool(t.get("auto_upload_enabled"))
                auto_raw = str(t.get("auto_upload_at_utc") or "").strip()
                auto_misfired = bool(t.get("auto_upload_misfired_at_utc"))
                auto_short = self._format_auto_upload_short(auto_raw) if (auto_enabled and auto_raw) else ""

                if t.get("error_message") and not auto_misfired:
                    detail = str(t.get("error_message"))
                    det_it = QTableWidgetItem(detail)
                    det_it.setToolTip(detail)
                    det_it.setForeground(QColor("#F16D75" if not is_light_theme() else "#DC2626"))
                elif auto_misfired:
                    detail = tr("Missed Auto-Upload")
                    det_it = QTableWidgetItem(detail)
                    tip_parts = [str(t.get("error_message") or detail)]
                    if sched_txt:
                        tip_parts.append(f"YouTube Publish: {sched_txt}")
                    det_it.setToolTip("\n".join(tip_parts))
                    det_it.setForeground(QColor("#D97706" if is_light_theme() else "#F0AD55"))
                elif auto_short:
                    detail = tr(f"⏱ Auto: {auto_short}")
                    det_it = QTableWidgetItem(detail)
                    tip_parts = [f"Auto-Upload Start: {auto_short}"]
                    if sched_txt:
                        tip_parts.append(f"YouTube Publish: {sched_txt}")
                    det_it.setToolTip("\n".join(tip_parts))
                    det_it.setForeground(QColor("#4F46E5" if is_light_theme() else "#A5AAFF"))
                else:
                    detail = sched_txt
                    det_it = QTableWidgetItem(detail)
                    det_it.setToolTip(detail)
                self._table.setItem(r, 8, det_it)

            if restore_row >= 0:
                self._table.selectRow(restore_row)
        finally:
            self._table.blockSignals(False)
            self._table.setUpdatesEnabled(True)

        if pending_thumbs:
            self._schedule_async_thumbs(pending_thumbs)
        self._update_inspector()

    def _raw_selected_task(self) -> dict[str, Any] | None:
        row = self._table.currentRow()
        if 0 <= row < len(self._filtered_tasks):
            return self._filtered_tasks[row]
        return None

    @staticmethod
    def _is_task_already_uploaded(task: dict[str, Any]) -> bool:
        stage = str(task.get("upload_stage") or "").strip().lower()
        state = str(task.get("state") or "").strip().lower()
        ver = str(task.get("verification_status") or "").strip().lower()
        return stage == "completed" or state == "completed" or ver == "verified"

    @classmethod
    def _is_task_editable(cls, task: dict[str, Any]) -> bool:
        if cls._is_task_already_uploaded(task):
            return False
        if task.get("lock_owner"):
            return False
        stage = str(task.get("upload_stage") or task.get("state") or "queued").strip().lower()
        return stage in ("queued", "pending", "failed", "requires_attention", "cancelled")

    @staticmethod
    def _format_auto_upload_short(raw_utc: str) -> str:
        try:
            dt = datetime.fromisoformat(str(raw_utc).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone().strftime("%b %d %H:%M")
        except Exception:
            return str(raw_utc)[:16].replace("T", " ")

    @staticmethod
    def _format_auto_upload_inspector(task: dict[str, Any]) -> str:
        if task.get("auto_upload_misfired_at_utc"):
            return tr("Missed Auto-Upload")
        if not task.get("auto_upload_enabled"):
            return tr("Not scheduled")
        raw = str(task.get("auto_upload_at_utc") or "").strip()
        if not raw:
            return tr("Not scheduled")
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            local_txt = dt.astimezone().strftime("%Y-%m-%d %H:%M")
            mins = int((dt - datetime.now(timezone.utc)).total_seconds() // 60)
            if mins <= 0:
                return tr(f"{local_txt} · due now")
            hrs, rem = divmod(mins, 60)
            days, hrs = divmod(hrs, 24)
            cd = f"{days}d {hrs}h" if days > 0 else (f"{hrs}h {rem}m" if hrs > 0 else f"{rem}m")
            return tr(f"{local_txt} · in {cd}")
        except Exception:
            return raw[:16].replace("T", " ")

    def _refresh_auto_countdown_only(self) -> None:
        if not self.isVisible():
            return
        t = self._raw_selected_task()
        if t is not None:
            self._kv_auto_upload.setText(self._format_auto_upload_inspector(t))

    def _on_table_context_menu(self, pos) -> None:
        item = self._table.itemAt(pos)
        row = item.row() if item is not None else self._table.rowAt(pos.y())
        if row < 0 or row >= len(self._filtered_tasks):
            return
        sm = self._table.selectionModel()
        sel_rows = {idx.row() for idx in sm.selectedRows()} if sm is not None else set()
        if row not in sel_rows:
            self._table.selectRow(row)
        tasks = self._selected_tasks()
        if not tasks:
            return
        can_edit = all(self._is_task_editable(t) for t in tasks)
        can_auto = not any(self._is_task_already_uploaded(t) for t in tasks)
        has_any_auto = any(bool(t.get("auto_upload_enabled")) for t in tasks)
        fg = "#475569" if is_light_theme() else "#CBD5E1"
        danger = "#DC2626" if is_light_theme() else "#F16D75"
        menu = QMenu(self)
        edit_lbl = (
            tr("Edit Task…")
            if len(tasks) == 1
            else tr(f"Batch Edit {len(tasks)} Tasks…")
        )
        act_edit = menu.addAction(make_icon("rename", fg, 13), edit_lbl)
        act_edit.setEnabled(can_edit)
        menu.addSeparator()
        act_auto = menu.addAction(make_icon("clock", fg, 13), tr("Set Auto-Upload Time…"))
        act_auto.setEnabled(can_auto)
        act_clear_auto = None
        if has_any_auto:
            act_clear_auto = menu.addAction(tr("Clear Auto-Upload Time"))
        menu.addSeparator()
        act_start = menu.addAction(make_icon("play", fg, 13), tr("Start Playwright Upload"))
        act_start.setEnabled(can_auto)
        menu.addSeparator()
        act_remove = menu.addAction(make_icon("trash", danger, 13), tr("Remove Selected"))
        chosen = menu.exec(self._table.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen == act_edit:
            self._open_edit_dialog_for_selected()
        elif chosen == act_auto:
            self._open_auto_upload_dialog_for_selected()
        elif act_clear_auto is not None and chosen == act_clear_auto:
            self._clear_auto_upload_for_selected()
        elif chosen == act_start:
            self._upload_selected_tasks()
        elif chosen == act_remove:
            self._remove_selected()

    def _on_table_double_clicked(self, row: int, _col: int) -> None:
        if row < 0 or row >= len(self._filtered_tasks):
            return
        task = self._filtered_tasks[row]
        if not self._is_task_editable(task):
            stage = str(task.get("upload_stage") or task.get("state") or "")
            self._notify(
                tr(f"Task in stage '{stage}' cannot be edited while uploading or after completion."),
                True,
            )
            return
        self._open_single_edit_dialog(task)

    def _open_edit_dialog_for_selected(self) -> None:
        tasks = self._selected_tasks()
        if not tasks:
            self._notify(tr("Please select one or more upload tasks first."), True)
            return
        non_editable = [t for t in tasks if not self._is_task_editable(t)]
        if non_editable:
            self._notify(
                tr("Only queued, failed, attention, or cancelled tasks can be edited before upload."),
                True,
            )
            return
        if len(tasks) == 1:
            self._open_single_edit_dialog(tasks[0])
        else:
            self._open_bulk_edit_dialog(tasks)

    def _open_single_edit_dialog(self, task: dict[str, Any]) -> None:
        channels = list(self._channels_by_id.values())
        dlg = EditUploadTaskDialog(task, channels=channels, core=self._core, parent=self)
        if dlg.exec() != EditUploadTaskDialog.DialogCode.Accepted:
            return
        payload = dlg.payload()
        old_thumb = str(task.get("thumbnail_file_path") or task.get("thumbnail_path") or "").strip()

        def _on_ok(updated: dict[str, Any]) -> None:
            if old_thumb:
                self._THUMB_CACHE.pop(old_thumb, None)
            new_thumb = str((updated or {}).get("thumbnail_file_path") or "").strip()
            if new_thumb:
                self._THUMB_CACHE.pop(new_thumb, None)
            title = str((updated or {}).get("title") or task.get("video_filename") or "")
            self._notify(tr(f"Updated queued task '{title}'."))
            self.refresh()

        self._core.call_async(
            "UPDATE_UPLOAD_TASK_V4",
            payload,
            on_success=_on_ok,
            on_error=lambda err: self._notify(f"Failed to update task: {err}", True),
        )

    def _open_bulk_edit_dialog(self, tasks: list[dict[str, Any]]) -> None:
        channels = list(self._channels_by_id.values())
        dlg = BulkEditUploadTasksDialog(tasks, channels=channels, core=self._core, parent=self)
        if dlg.exec() != BulkEditUploadTasksDialog.DialogCode.Accepted:
            return
        payload = dlg.payload()

        def _on_ok(res: dict[str, Any]) -> None:
            updated_cnt = len((res or {}).get("tasks") or []) or len(tasks)
            self._notify(tr(f"Updated {updated_cnt} queued task(s)."))
            self.refresh()

        self._core.call_async(
            "BULK_UPDATE_UPLOAD_TASKS_V4",
            payload,
            on_success=_on_ok,
            on_error=lambda err: self._notify(f"Batch edit failed: {err}", True),
        )

    def _open_auto_upload_dialog_for_selected(self) -> None:
        tasks = self._selected_tasks()
        if not tasks:
            self._notify(tr("Please select one or more upload tasks first."), True)
            return
        if any(self._is_task_already_uploaded(t) for t in tasks):
            self._notify(tr("Completed uploads cannot be scheduled for Auto-Upload."), True)
            return
        dlg = AutoUploadScheduleDialog(tasks, parent=self)
        if dlg.exec() != AutoUploadScheduleDialog.DialogCode.Accepted:
            return
        payload = dlg.payload()
        is_clear = not bool(payload.get("enabled"))
        self._core.call_async(
            "UPDATE_TASKS_AUTO_UPLOAD_SCHEDULE",
            payload,
            on_success=lambda res: (
                self._notify(
                    tr("Cleared Auto-Upload Start Time.")
                    if is_clear
                    else tr(f"Saved Auto-Upload Start Time for {len((res or {}).get('tasks') or [])} task(s).")
                ),
                self.refresh(),
            ),
            on_error=lambda err: self._notify(f"Auto-Upload update failed: {err}", True),
        )

    def _clear_auto_upload_for_selected(self) -> None:
        tasks = self._selected_tasks()
        task_ids = [str(t["id"]) for t in tasks if t.get("id")]
        if not task_ids:
            return
        self._core.call_async(
            "UPDATE_TASKS_AUTO_UPLOAD_SCHEDULE",
            {"task_ids": task_ids, "enabled": False},
            on_success=lambda _r: (
                self._notify(tr("Cleared Auto-Upload Start Time.")),
                self.refresh(),
            ),
            on_error=lambda err: self._notify(f"Clear Auto-Upload failed: {err}", True),
        )

    def _update_inspector(self) -> None:
        selected_tasks = self._selected_tasks()
        has_any_sel = len(selected_tasks) > 0
        has_already_uploaded = any(self._is_task_already_uploaded(st) for st in selected_tasks)
        all_editable = has_any_sel and all(self._is_task_editable(st) for st in selected_tasks)
        self._hdr_remove_selected_btn.setEnabled(has_any_sel)
        self._hdr_upload_selected_btn.setEnabled(has_any_sel and not has_already_uploaded)
        if hasattr(self, "_edit_btn"):
            self._edit_btn.setEnabled(all_editable)
            self._edit_btn.setText(tr("Batch Edit…") if len(selected_tasks) > 1 else tr("Edit…"))
        if hasattr(self, "_auto_upload_btn"):
            self._auto_upload_btn.setEnabled(has_any_sel and not has_already_uploaded)

        t = self._raw_selected_task()
        self._current_artifacts = []
        self._diag_banner.setVisible(False)
        self._last_diagnostic_text = ""

        if t is None:
            self._selected_task_id = None
            self._set_actions_enabled(False)
            self._insp_thumb.setPixmap(make_video_thumb_placeholder_pixmap(96, 54))
            self._insp_title_lbl.setText(tr("Select an upload task"))
            self._insp_channel_row.setVisible(False)
            self._insp_stage_badge.setVisible(False)
            self._insp_ver_badge.setVisible(False)
            self._insp_pct_lbl.setText("0%")
            self._insp_pbar.set_progress(0, "pending")
            self._kv_vis.setText("—")
            self._kv_retries.setText("—")
            self._kv_yt_id.setText("—")
            self._copy_yt_id_btn.setVisible(False)
            self._kv_sched.setText("—")
            self._kv_auto_upload.setText("—")
            self._kv_playlists.setText("—")
            self._kv_tags.setText("—")
            self._kv_assets.setText("—")
            self._insp_auto_set_btn.setEnabled(False)
            self._insp_auto_clear_btn.setVisible(False)
            self._insp_error_box.setVisible(False)
            self._insp_meta_lbl.setVisible(True)
            self._insp_meta_lbl.setText(
                tr("Select a task from the queue table to start Playwright upload, confirm publication, or inspect recovery.")
            )
            return

        self._selected_task_id = str(t.get("id") or "")
        self._set_actions_enabled(True)
        if self._is_task_already_uploaded(t):
            self._start_btn.setEnabled(False)
        if hasattr(self, "_edit_insp_btn"):
            self._edit_insp_btn.setEnabled(self._is_task_editable(t))

        title = str(t.get("title") or t.get("video_filename") or "")
        self._insp_title_lbl.setText(title)

        tp, vp, dur = self._lookup_task_thumb_and_video(t)
        hero_pm = QPixmap()
        if tp and Path(tp).is_file():
            hero_pm = self._THUMB_CACHE.get(tp) or QPixmap(tp)
        elif vp:
            vkey = compute_video_frame_cache_key(vp, dur)
            cached_v = self._VIDEO_FRAME_CACHE.get(vkey)
            if cached_v is not None and not cached_v.isNull():
                hero_pm = cached_v
        if not hero_pm.isNull():
            self._insp_thumb.setPixmap(make_rounded_pixmap(hero_pm, 96, 54, 6.0))
        else:
            self._insp_thumb.setPixmap(make_video_thumb_placeholder_pixmap(96, 54))

        ch_id = str(t.get("channel_id") or "")
        ch_name = str(t.get("channel_name") or "—")
        self._insp_ch_avatar.setPixmap(
            render_channel_avatar_pixmap(
                ch_name,
                seed=ch_id,
                size=18,
                avatar_path=self._channel_avatars.get(ch_id),
            )
        )
        self._insp_ch_name.setText(ch_name)
        self._insp_channel_row.setVisible(True)

        stage = str(t.get("upload_stage") or t.get("state") or "queued")
        st_tone = (
            "ready"
            if stage == "completed"
            else ("error" if stage in ("failed", "requires_attention", "cancelled") else "custom")
        )
        self._insp_stage_badge.set_state(_short_stage_label(stage), st_tone)
        self._insp_stage_badge.setVisible(True)

        ver = str(t.get("verification_status") or "not_verified")
        ver_label, _ver_k = _short_verification_label(ver)
        ver_tone = (
            "ready"
            if ver == "verified"
            else ("warning" if ver == "partially_verified" else ("error" if ver == "verification_failed" else "inherited"))
        )
        self._insp_ver_badge.set_state(ver_label, ver_tone)
        self._insp_ver_badge.setVisible(True)

        is_indet = bool(
            t.get("progress_indeterminate") and stage in ("uploading", "processing", "verifying")
        )
        pct = int(t.get("progress_percent") or 0)
        pbar_tone = (
            "completed"
            if stage == "completed"
            else ("failed" if stage in ("failed", "requires_attention", "cancelled") else ("uploading" if stage in ("uploading", "processing", "details_saving", "thumbnail_saving", "visibility_configuring", "verifying") else "pending"))
        )
        self._insp_pbar.set_progress(100 if stage == "completed" else (55 if is_indet else pct), pbar_tone)
        self._insp_pct_lbl.setText(tr("In progress") if is_indet else f"{pct}%")

        yt_id = str(t.get("youtube_video_id") or "—")
        sched = _format_task_schedule(t) or tr("Immediate")
        err = str(t.get("error_message") or "").strip()
        self._kv_vis.setText(tr(str(t.get("visibility", "private")).capitalize()))
        self._kv_retries.setText(f"{t.get('retry_count', 0)}/{t.get('max_retries', 3)}")
        self._kv_yt_id.setText(yt_id)
        self._copy_yt_id_btn.setVisible(bool(yt_id and yt_id != "—"))
        self._kv_sched.setText(sched)
        self._kv_auto_upload.setText(self._format_auto_upload_inspector(t))
        playlists = extract_task_playlists(t)
        self._kv_playlists.setText(", ".join(playlists) if playlists else tr("None"))
        tags = parse_json_string_list(t.get("tags_json"))
        if tags:
            tags_preview = ", ".join(tags[:5]) + (f" (+{len(tags) - 5})" if len(tags) > 5 else "")
            self._kv_tags.setText(tags_preview)
            self._kv_tags.setToolTip(", ".join(tags))
        else:
            self._kv_tags.setText(tr("None"))
            self._kv_tags.setToolTip("")
        has_thumb = bool(str(t.get("thumbnail_file_path") or t.get("thumbnail_path") or "").strip())
        has_srt = bool(t.get("subtitle_enabled")) and bool(str(t.get("subtitle_file_path") or "").strip())
        srt_lang = str(t.get("subtitle_language") or "").strip()
        thumb_txt = tr("Custom Thumb ✓") if has_thumb else tr("Auto Thumb")
        srt_txt = (
            tr(f"SRT ({srt_lang})") if (has_srt and srt_lang) else (tr("SRT ✓") if has_srt else tr("No SRT"))
        )
        self._kv_assets.setText(f"{thumb_txt} · {srt_txt}")
        self._insp_auto_set_btn.setEnabled(not self._is_task_already_uploaded(t))
        self._insp_auto_clear_btn.setVisible(
            bool(t.get("auto_upload_enabled") or t.get("auto_upload_misfired_at_utc"))
        )
        self._insp_meta_lbl.setVisible(False)

        if err:
            err_wrap = err.replace("\\", "\\\u200b").replace("/", "/\u200b")
            self._insp_error_lbl.setText(err_wrap)
            self._insp_error_box.setVisible(True)
        else:
            self._insp_error_box.setVisible(False)

        self._core.call_async(
            "GET_UPLOAD_STATUS",
            {"task_id": self._selected_task_id},
            on_success=self._cache_selected_artifacts,
        )

    def _cache_selected_artifacts(self, bundle: dict[str, Any]) -> None:
        task_id = str((bundle.get("task") or {}).get("id") or "")
        if task_id and task_id == self._selected_task_id:
            self._current_artifacts = list(bundle.get("artifacts") or [])

    def _selected_tasks(self) -> list[dict[str, Any]]:
        sel_model = self._table.selectionModel()
        if sel_model is not None:
            rows = sorted({idx.row() for idx in sel_model.selectedRows()})
            tasks = [self._filtered_tasks[r] for r in rows if 0 <= r < len(self._filtered_tasks)]
            if tasks:
                return tasks
        cur = self._raw_selected_task()
        return [cur] if cur is not None else []

    def _selected_task(self) -> dict[str, Any] | None:
        task = self._raw_selected_task()
        if task is not None:
            return task
        self._notify("Select an upload task first.", True)
        return None

    # ------------------------------------------------------------------
    # Actions (Execution, Recovery & Danger Zone)
    # ------------------------------------------------------------------
    def _start_selected_real(self) -> None:
        task = self._selected_task()
        if not task:
            return
        stage = str(task.get("upload_stage") or "queued")
        if stage not in ("queued", "failed", "requires_attention"):
            self._notify(f"Task in stage '{stage}' cannot be started directly.", True)
            return
        self._launch_real_batch_run([task])

    def _confirm_selected(self) -> None:
        task = self._selected_task()
        if not task:
            return
        if self._workers.confirm_playwright_upload(task["id"]):
            self._notify("Confirmed final publication settings — continuing to verification.")
        else:
            self._core.call_async(
                "CONFIRM_UPLOAD_PUBLICATION",
                {"task_id": task["id"]},
                on_success=lambda _r: (self._notify("Publication confirmed."), self.refresh()),
                on_error=lambda err: self._notify(f"Confirm failed: {err}", True),
            )

    def _run_local_diagnostic(self) -> None:
        task = self._selected_task()
        if not task:
            return
        self._set_recovery_expanded(True)
        self._core.call_async(
            "RUN_RECOVERY_DIAGNOSTIC",
            {"task_id": task["id"]},
            on_success=self._on_diagnostic,
            on_error=lambda err: self._notify(f"Diagnostic failed: {err}", True),
        )

    def _on_diagnostic(self, diag: dict[str, Any]) -> None:
        lines = [
            f"Recommendation: {diag.get('recommendation')} · Status: {diag.get('recovery_status')}",
            f"Local File: {diag.get('local_file_exists')} · SHA-256 OK: {diag.get('sha256_verified')} · Profile Isolated: {diag.get('profile_isolated')}",
            f"May Have Remote: {diag.get('may_have_remote_upload')} · Known ID: {diag.get('known_youtube_video_id') or 'None'}",
            f"Details: {diag.get('explanation')}",
        ]
        self._last_diagnostic_text = "\n".join(lines)
        self._diag_lbl.setText(self._last_diagnostic_text)
        self._diag_banner.setVisible(True)
        self._set_recovery_expanded(True)
        self._notify(f"Recovery diagnostic complete: {diag.get('recommendation')}")

    def _execute_recovery_action(self, action: str) -> None:
        task = self._selected_task()
        if not task:
            return
        self._core.call_async(
            "EXECUTE_RECOVERY_ACTION",
            {"task_id": task["id"], "action": action, "remote_check_confirmed": False},
            on_success=lambda res: (
                self._notify(f"Recovery '{action}' applied -> {(res.get('task') or {}).get('upload_stage', '')}"),
                self.refresh(),
            ),
            on_error=lambda err: self._notify(f"Recovery '{action}' blocked: {err}", True),
        )

    def _resolve_manually(self) -> None:
        task = self._selected_task()
        if not task:
            return
        dlg = _ResolveManualDialog(task, parent=self)
        if dlg.exec():
            pl = dlg.payload()
            self._core.call_async(
                "EXECUTE_RECOVERY_ACTION",
                {"task_id": task["id"], "action": "resolve_manual", **pl},
                on_success=lambda _r: (
                    self._notify("Upload task manually resolved."),
                    self.refresh(),
                ),
                on_error=lambda err: self._notify(f"Manual resolution failed: {err}", True),
            )

    def _open_screenshots(self) -> None:
        if not self._current_artifacts:
            self._notify("No diagnostic screenshots recorded for the selected task.", True)
            return
        dlg = ScreenshotViewerDialog(self._current_artifacts, parent=self)
        dlg.exec()

    def _inspect_and_recover_selected(self) -> None:
        task = self._selected_task()
        if not task:
            return
        self._core.call_async(
            "RECOVER_INTERRUPTED_UPLOAD",
            {"task_id": task["id"]},
            on_success=lambda assess: self._show_recovery_prompt(task, assess),
            on_error=lambda err: self._notify(f"Recovery inspection failed: {err}", True),
        )

    def _show_recovery_prompt(self, task: dict[str, Any], assess: dict[str, Any]) -> None:
        rec = assess.get("recommendation", "")
        msg = (
            f"Recommendation: {rec}\n"
            f"Known YouTube Video ID: {assess.get('known_youtube_video_id') or 'None'}\n"
            f"Prior Attempts: {assess.get('attempt_count', 0)}\n\n"
            f"{assess.get('explanation', '')}\n\n"
            "Queue safe retry now? (Only confirm after verifying no duplicate draft exists if advised.)"
        )
        reply = QMessageBox.question(
            self,
            tr("Interrupted Upload Recovery"),
            msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._core.call_async(
                "RETRY_UPLOAD_TASK",
                {"task_id": task["id"], "remote_check_confirmed": True},
                on_success=lambda _r: (self._notify("Task safely re-queued for recovery."), self.refresh()),
                on_error=lambda err: self._notify(f"Retry failed: {err}", True),
            )

    def _resolve_attention_selected(self) -> None:
        task = self._selected_task()
        if not task:
            return
        action, ok = QInputDialog.getItem(
            self,
            tr("Resolve Attention Item"),
            tr("Choose resolution action:"),
            ["retry_queued", "mark_verified_manual", "cancel"],
            0,
            False,
        )
        if not ok:
            return
        self._core.call_async(
            "RESOLVE_UPLOAD_ATTENTION_ITEM",
            {"task_id": task["id"], "action": action},
            on_success=lambda _r: (self._notify(f"Attention item resolved ({action})."), self.refresh()),
            on_error=lambda err: self._notify(f"Resolution failed: {err}", True),
        )

    def _cancel_selected(self) -> None:
        task = self._selected_task()
        if not task:
            return
        self._workers.cancel_playwright_upload(task["id"])
        self._core.call_async(
            "CANCEL_UPLOAD_TASK",
            {"task_id": task["id"], "reason": "Cancelled by user"},
            on_success=lambda _r: (self._notify("Upload task cancelled."), self.refresh()),
            on_error=lambda err: self._notify(f"Cancel failed: {err}", True),
        )

    def _upload_selected_tasks(self) -> None:
        tasks = self._selected_tasks()
        if not tasks:
            self._notify("Please select one or more upload tasks first.", True)
            return

        channel_ids = {str(t.get("channel_id") or "") for t in tasks}
        if len(channel_ids) > 1:
            self._notify(
                "Selected tasks belong to different channels. Please select tasks from the same channel to batch upload.",
                True,
            )
            return

        if len(tasks) == 1:
            self._start_selected_real()
            return

        startable_stages = ("queued", "failed", "requires_attention")
        invalid = [
            t for t in tasks if str(t.get("upload_stage") or "queued") not in startable_stages
        ]
        if invalid:
            self._notify(
                f"Task '{invalid[0].get('video_filename')}' in stage '{invalid[0].get('upload_stage')}' cannot be started.",
                True,
            )
            return

        self._launch_real_batch_run(tasks)

    def _remove_selected(self) -> None:
        tasks = self._selected_tasks()
        if not tasks:
            self._notify("Please select one or more upload tasks first.", True)
            return

        total = len(tasks)
        if total == 1:
            t_name = str(tasks[0].get("title") or tasks[0].get("video_filename") or tr("this task"))
            heading = f"Remove '{t_name}'?"
            msg = tr(
                "This removes the selected task from the upload queue. "
                "Local video files and already uploaded YouTube videos are not deleted."
            )
            confirm_txt = "Remove Task"
        else:
            heading = f"Remove {total} selected upload tasks?"
            msg = tr(
                "This removes all selected tasks from the upload queue. "
                "Local video files and already uploaded YouTube videos are not deleted."
            )
            confirm_txt = f"Remove {total} Tasks"

        dlg = DangerConfirmDialog(
            title="Remove Upload Task",
            heading=heading,
            message=msg,
            confirm_button_text=confirm_txt,
            parent=self,
        )
        if dlg.exec() != DangerConfirmDialog.DialogCode.Accepted:
            return

        self._selected_task_id = None
        state = {"done": 0, "ok": 0, "errors": []}

        def _on_one(ok: bool, err: str = "") -> None:
            state["done"] += 1
            if ok:
                state["ok"] += 1
            elif err:
                state["errors"].append(err)
            if state["done"] >= total:
                if state["errors"]:
                    self._notify(
                        f"Removed {state['ok']}/{total} task(s). Error: {state['errors'][0]}",
                        True,
                    )
                else:
                    self._notify(
                        "Task removed." if total == 1 else f"Removed {total} tasks."
                    )
                self.refresh()

        for task in tasks:
            self._core.call_async(
                "DELETE_TASK",
                {"id": task["id"]},
                on_success=lambda _r: _on_one(True),
                on_error=lambda err: _on_one(False, str(err)),
            )
