"""Upload Queue page styled in V3 Master-Detail design with merged Recovery & Diagnostic tools."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services.core_client import CoreClient
from services.worker_manager import WorkerManager
from ui.components import StatusBadge
from ui.i18n import tr
from ui.components.quick_upload_widgets import (
    OverrideBadge,
    make_divider,
    make_icon,
    make_page_title_icon,
    make_vdivider,
)
from ui.dialogs import CreateTaskDialog, CreateUploadTaskV4Dialog
from ytbs_workers.scheduling import detect_system_iana_timezone, format_utc_in_timezone
from ytbs_workers.upload import MockUploadMode


def _format_task_schedule(t: dict[str, Any]) -> str:
    raw = str(t.get("scheduled_publish_utc") or t.get("scheduled_at") or "").strip()
    if not raw:
        return ""
    tz = str(t.get("scheduled_timezone") or "").strip() or detect_system_iana_timezone()
    try:
        return format_utc_in_timezone(raw, tz)
    except Exception:
        return raw


class _ResolveManualDialog(QDialog):
    def __init__(self, task: dict[str, Any], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Resolve Upload Manually — {task.get('video_filename', '')}")
        self.resize(520, 300)
        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.vid_edit = QLineEdit(str(task.get("youtube_video_id") or ""))
        self.vid_edit.setPlaceholderText("Optional confirmed YouTube Video ID (leave blank to re-queue after remote check)")
        self.url_edit = QLineEdit(str(task.get("youtube_video_url") or ""))
        self.url_edit.setPlaceholderText("Optional YouTube URL")
        self.remote_cb = QCheckBox("I inspected YouTube Studio and confirmed this action will not create a duplicate.")
        self.note_edit = QLineEdit("Operator verified remote Studio status manually")

        form.addRow("YouTube Video ID:", self.vid_edit)
        form.addRow("YouTube Video URL:", self.url_edit)
        form.addRow("Remote Check:", self.remote_cb)
        form.addRow("Operator Note:", self.note_edit)
        lay.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def payload(self) -> dict[str, Any]:
        vid = self.vid_edit.text().strip() or None
        url = self.url_edit.text().strip() or (f"https://youtu.be/{vid}" if vid else None)
        return {
            "youtube_video_id": vid,
            "youtube_video_url": url,
            "remote_check_confirmed": self.remote_cb.isChecked(),
            "note": self.note_edit.text().strip() or None,
        }


class _ScreenshotViewerDialog(QDialog):
    def __init__(self, artifacts: list[dict[str, Any]], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Diagnostic Screenshots & Artifacts")
        self.resize(840, 560)
        lay = QVBoxLayout(self)
        self._list = QListWidget()
        self._preview = QLabel("Select an artifact above to view screenshot.")
        self._preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview.setMinimumHeight(320)
        lay.addWidget(self._list, 1)
        lay.addWidget(self._preview, 2)
        self._artifacts = artifacts
        for a in artifacts:
            self._list.addItem(
                f"[{str(a.get('created_at', ''))[:19]}] {a.get('artifact_type')} @ {a.get('stage')}: {a.get('file_path')}"
            )
        self._list.currentRowChanged.connect(self._show_idx)
        if artifacts:
            self._list.setCurrentRow(0)

    def _show_idx(self, row: int) -> None:
        if not (0 <= row < len(self._artifacts)):
            return
        fp = Path(str(self._artifacts[row].get("file_path") or ""))
        if fp.is_file() and fp.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
            pix = QPixmap(str(fp))
            if not pix.isNull():
                self._preview.setPixmap(pix.scaled(780, 340, Qt.AspectRatioMode.KeepAspectRatio))
                return
        self._preview.setText(f"Artifact path: {fp}\nNote: {self._artifacts[row].get('note', '')}")


class UploadQueuePage(QWidget):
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
        self._selected_task_id: str | None = None
        self._current_artifacts: list[dict[str, Any]] = []
        self._last_diagnostic_text: str = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ------------------------------------------------------------------
        # 1. Unified V3 Header Bar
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

        title = QLabel("Upload Queue")
        title.setObjectName("PageTitle")
        self._count_badge = QLabel("0 tasks")
        self._count_badge.setObjectName("ChipBadge")
        title_row.addWidget(make_page_title_icon("nav_queue"), 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addWidget(title)
        title_row.addWidget(self._count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)

        sub = QLabel(
            "Pending and active uploads waiting to run or needing attention · Completed uploads move to Upload History"
        )
        sub.setObjectName("PageSubtitle")
        title_box.addLayout(title_row)
        title_box.addWidget(sub)
        header.addLayout(title_box, 1)

        hdr_actions = QHBoxLayout()
        hdr_actions.setSpacing(8)

        self._hdr_remove_selected_btn = QPushButton("Remove Selected")
        self._hdr_remove_selected_btn.setObjectName("SecondaryButton")
        self._hdr_remove_selected_btn.setIcon(make_icon("trash", "#F87171", 14))
        self._hdr_remove_selected_btn.setToolTip("Remove selected upload task(s) from the queue")
        self._hdr_remove_selected_btn.setEnabled(False)
        self._hdr_remove_selected_btn.clicked.connect(self._remove_selected)

        dispatch_btn = QPushButton("Dispatch Due")
        dispatch_btn.setObjectName("SecondaryButton")
        dispatch_btn.setIcon(make_icon("calendar", "#CBD5E1", 14))
        dispatch_btn.clicked.connect(self._dispatch_due_scheduled)

        add_sim_btn = QPushButton("Simulated Task")
        add_sim_btn.setObjectName("SecondaryButton")
        add_sim_btn.setIcon(make_icon("queue", "#CBD5E1", 14))
        add_sim_btn.clicked.connect(self._create_task)

        refresh_btn = QPushButton("Refresh")
        refresh_btn.setObjectName("SecondaryButton")
        refresh_btn.setIcon(make_icon("refresh", "#CBD5E1", 14))
        refresh_btn.clicked.connect(self.refresh)

        add_real_btn = QPushButton("Create Upload Task")
        add_real_btn.setObjectName("PrimaryButton")
        add_real_btn.setIcon(make_icon("plus", "#FFFFFF", 14))
        add_real_btn.clicked.connect(self._create_real_task)

        self._hdr_upload_selected_btn = QPushButton("Upload Selected")
        self._hdr_upload_selected_btn.setObjectName("PrimaryButton")
        self._hdr_upload_selected_btn.setIcon(make_icon("upload", "#FFFFFF", 14))
        self._hdr_upload_selected_btn.setToolTip("Batch upload selected task(s) belonging to the same channel")
        self._hdr_upload_selected_btn.setEnabled(False)
        self._hdr_upload_selected_btn.clicked.connect(self._upload_selected_tasks)

        hdr_actions.addWidget(self._hdr_remove_selected_btn)
        hdr_actions.addWidget(dispatch_btn)
        hdr_actions.addWidget(add_sim_btn)
        hdr_actions.addWidget(refresh_btn)
        hdr_actions.addWidget(make_vdivider())
        hdr_actions.addWidget(add_real_btn)
        hdr_actions.addWidget(self._hdr_upload_selected_btn)
        header.addLayout(hdr_actions)
        root.addWidget(header_bar)

        # ------------------------------------------------------------------
        # 2. Compact Filter & Fleet Status Strip
        # ------------------------------------------------------------------
        filter_bar = QFrame()
        filter_bar.setObjectName("UQFilterBar")
        f_lay = QHBoxLayout(filter_bar)
        f_lay.setContentsMargins(20, 10, 20, 10)
        f_lay.setSpacing(8)

        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("Search video, channel, or YouTube ID...")
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.setMaximumWidth(320)
        self._search_edit.textChanged.connect(lambda _t: self._apply_filter_and_render(preserve_selection=True))

        self._state_filter = QComboBox()
        for label, val in [
            ("Pending & Active", "pending_active"),
            ("Queued Only", "queued"),
            ("Uploading / Active", "active"),
            ("Awaiting Confirmation", "awaiting_confirmation"),
            ("Requires Attention", "requires_attention"),
            ("Failed", "failed"),
            ("Completed (History)", "completed"),
            ("Cancelled", "cancelled"),
            ("All Stages", "all"),
        ]:
            self._state_filter.addItem(label, val)
        self._state_filter.setMinimumWidth(175)
        self._state_filter.currentIndexChanged.connect(lambda _i: self.refresh())

        self._clear_filters_btn = QPushButton("Clear")
        self._clear_filters_btn.setObjectName("GhostButton")
        self._clear_filters_btn.setVisible(False)
        self._clear_filters_btn.clicked.connect(self._reset_filters)

        self._sum_queued_badge = OverrideBadge("0 Queued", "inherited")
        self._sum_active_badge = OverrideBadge("0 Active", "inherited")
        self._sum_attention_badge = OverrideBadge("0 Attention", "inherited")

        f_lay.addWidget(self._search_edit, 2)
        f_lay.addWidget(self._state_filter)
        f_lay.addWidget(self._clear_filters_btn)
        f_lay.addStretch(1)
        f_lay.addWidget(self._sum_queued_badge)
        f_lay.addWidget(self._sum_active_badge)
        f_lay.addWidget(self._sum_attention_badge)
        root.addWidget(filter_bar)

        # ------------------------------------------------------------------
        # 3. Horizontal Master-Detail Workspace
        # ------------------------------------------------------------------
        body = QVBoxLayout()
        body.setContentsMargins(16, 12, 16, 14)
        body.setSpacing(0)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("UQMainSplitter")
        splitter.setChildrenCollapsible(False)

        table_card = QFrame()
        table_card.setObjectName("UQCard")
        table_card.setMinimumWidth(460)
        tl = QVBoxLayout(table_card)
        tl.setContentsMargins(14, 12, 14, 12)
        tl.setSpacing(8)

        t_hdr = QHBoxLayout()
        t_hdr.setSpacing(8)
        t_title = QLabel("Queue Tasks")
        t_title.setObjectName("SectionTitle")
        self._table_count_badge = QLabel("0")
        self._table_count_badge.setObjectName("ChipBadge")
        self.resource_lbl = QLabel(
            "Active Uploads 0/1 · Max Browsers 2 · 2FA/CAPTCHA pauses manually"
        )
        self.resource_lbl.setObjectName("MetaText")
        t_hdr.addWidget(t_title)
        t_hdr.addWidget(self._table_count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        t_hdr.addStretch(1)
        t_hdr.addWidget(self.resource_lbl)
        tl.addLayout(t_hdr)

        # Strictly preserve cols 0..9 contract (col 7 = YouTube ID)
        self._table = QTableWidget(0, 10)
        self._table.setObjectName("UQTable")
        self._table.setHorizontalHeaderLabels(
            [
                "Mode",
                "Video",
                "Channel",
                "Visibility",
                "Stage",
                "Progress",
                "Verification",
                "YouTube ID",
                "Retries",
                "Scheduled / Error",
            ]
        )
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.setShowGrid(False)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(44)

        hh = self._table.horizontalHeader()
        hh.setStretchLastSection(True)
        hh.setMinimumSectionSize(56)
        col_widths = {
            0: 92,
            2: 130,
            3: 82,
            4: 136,
            5: 104,
            6: 132,
            7: 112,
            8: 62,
        }
        for col, width in col_widths.items():
            hh.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            self._table.setColumnWidth(col, width)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(9, QHeaderView.ResizeMode.Stretch)

        self._table.itemSelectionChanged.connect(self._update_inspector)
        tl.addWidget(self._table, 1)
        splitter.addWidget(table_card)

        # Right Pane: Contextual Task Inspector & Merged Recovery Controls
        insp_card = QFrame()
        insp_card.setObjectName("UQCard")
        insp_card.setMinimumWidth(340)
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
        il.setContentsMargins(14, 12, 14, 12)
        il.setSpacing(10)

        self._insp_title_lbl = QLabel("Select an upload task")
        self._insp_title_lbl.setObjectName("SectionTitle")
        self._insp_title_lbl.setWordWrap(True)
        self._insp_title_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        il.addWidget(self._insp_title_lbl)

        badges_row = QHBoxLayout()
        badges_row.setSpacing(6)
        self._insp_mode_badge = OverrideBadge("No Selection", "inherited")
        self._insp_stage_badge = OverrideBadge("—", "inherited")
        self._insp_stage_badge.setVisible(False)
        self._insp_ver_badge = OverrideBadge("—", "inherited")
        self._insp_ver_badge.setVisible(False)
        badges_row.addWidget(self._insp_mode_badge)
        badges_row.addWidget(self._insp_stage_badge)
        badges_row.addWidget(self._insp_ver_badge)
        badges_row.addStretch(1)
        il.addLayout(badges_row)

        det_group = QFrame()
        det_group.setObjectName("SubtleGroup")
        dl = QVBoxLayout(det_group)
        dl.setContentsMargins(12, 10, 12, 10)
        dl.setSpacing(8)

        pr_hdr = QHBoxLayout()
        pr_lbl = QLabel("Upload Progress")
        pr_lbl.setObjectName("MetaText")
        self._insp_pct_lbl = QLabel("0%")
        self._insp_pct_lbl.setObjectName("MetaText")
        pr_hdr.addWidget(pr_lbl)
        pr_hdr.addStretch(1)
        pr_hdr.addWidget(self._insp_pct_lbl)
        dl.addLayout(pr_hdr)

        self._insp_pbar = QProgressBar()
        self._insp_pbar.setObjectName("UQProgressBar")
        self._insp_pbar.setTextVisible(False)
        self._insp_pbar.setRange(0, 100)
        self._insp_pbar.setValue(0)
        dl.addWidget(self._insp_pbar)

        self._insp_meta_lbl = QLabel(
            "Select a task from the queue table to start Playwright upload, confirm publication, or inspect recovery."
        )
        self._insp_meta_lbl.setWordWrap(True)
        self._insp_meta_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._insp_meta_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._insp_meta_lbl.setStyleSheet("font-size: 12px; color: #CBD5E1; line-height: 1.4;")
        dl.addWidget(self._insp_meta_lbl)
        il.addWidget(det_group)

        # Execution Group
        exec_lbl = QLabel("Execution")
        exec_lbl.setObjectName("FieldLabel")
        il.addWidget(exec_lbl)

        self._start_btn = QPushButton("Start Playwright Upload")
        self._start_btn.setObjectName("AccentButton")
        self._start_btn.setIcon(make_icon("play", "#A5AAFF", 13))
        self._start_btn.clicked.connect(self._start_selected_real)
        il.addWidget(self._start_btn)

        exec_grid = QGridLayout()
        exec_grid.setContentsMargins(0, 0, 0, 0)
        exec_grid.setSpacing(6)

        self._confirm_btn = QPushButton("Confirm Publish")
        self._confirm_btn.setObjectName("SecondaryButton")
        self._confirm_btn.setIcon(make_icon("check_all", "#CBD5E1", 13))
        self._confirm_btn.clicked.connect(self._confirm_selected)

        self._run_sim_btn = QPushButton("Run Simulated")
        self._run_sim_btn.setObjectName("SecondaryButton")
        self._run_sim_btn.setIcon(make_icon("play", "#CBD5E1", 13))
        self._run_sim_btn.clicked.connect(lambda: self._run_selected(MockUploadMode.SUCCESS))

        exec_grid.addWidget(self._confirm_btn, 0, 0)
        exec_grid.addWidget(self._run_sim_btn, 0, 1)
        il.addLayout(exec_grid)

        # Recovery & Diagnostics Group (absorbed from Recovery Center)
        rec_lbl = QLabel("Recovery & Diagnostics")
        rec_lbl.setObjectName("FieldLabel")
        il.addWidget(rec_lbl)

        rec_grid = QGridLayout()
        rec_grid.setContentsMargins(0, 0, 0, 0)
        rec_grid.setSpacing(6)

        self._diagnose_btn = QPushButton("Diagnose")
        self._diagnose_btn.setObjectName("SecondaryButton")
        self._diagnose_btn.setIcon(make_icon("info", "#CBD5E1", 13))
        self._diagnose_btn.clicked.connect(self._run_local_diagnostic)

        self._safe_retry_btn = QPushButton("Safe Retry")
        self._safe_retry_btn.setObjectName("SecondaryButton")
        self._safe_retry_btn.setIcon(make_icon("reset", "#CBD5E1", 13))
        self._safe_retry_btn.clicked.connect(lambda: self._execute_recovery_action("retry"))

        self._resolve_manual_btn = QPushButton("Resolve Manually")
        self._resolve_manual_btn.setObjectName("SecondaryButton")
        self._resolve_manual_btn.setIcon(make_icon("rename", "#CBD5E1", 13))
        self._resolve_manual_btn.clicked.connect(self._resolve_manually)

        self._view_shots_btn = QPushButton("Screenshots")
        self._view_shots_btn.setObjectName("SecondaryButton")
        self._view_shots_btn.setIcon(make_icon("image", "#CBD5E1", 13))
        self._view_shots_btn.clicked.connect(self._open_screenshots)

        self._recover_btn = QPushButton("Inspect && Recover")
        self._recover_btn.setObjectName("SecondaryButton")
        self._recover_btn.clicked.connect(self._inspect_and_recover_selected)

        self._resolve_btn = QPushButton("Resolve Attention")
        self._resolve_btn.setObjectName("SecondaryButton")
        self._resolve_btn.clicked.connect(self._resolve_attention_selected)

        rec_grid.addWidget(self._diagnose_btn, 0, 0)
        rec_grid.addWidget(self._safe_retry_btn, 0, 1)
        rec_grid.addWidget(self._resolve_manual_btn, 1, 0)
        rec_grid.addWidget(self._view_shots_btn, 1, 1)
        rec_grid.addWidget(self._recover_btn, 2, 0)
        rec_grid.addWidget(self._resolve_btn, 2, 1)
        il.addLayout(rec_grid)

        self._diag_banner = QFrame()
        self._diag_banner.setObjectName("SubtleGroup")
        self._diag_banner.setVisible(False)
        dbl = QVBoxLayout(self._diag_banner)
        dbl.setContentsMargins(10, 8, 10, 8)
        self._diag_lbl = QLabel("")
        self._diag_lbl.setWordWrap(True)
        self._diag_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._diag_lbl.setStyleSheet("font-size: 11px; color: #A5AAFF;")
        dbl.addWidget(self._diag_lbl)
        il.addWidget(self._diag_banner)

        il.addWidget(make_divider())

        act_row = QHBoxLayout()
        act_row.setSpacing(8)

        self._cancel_btn = QPushButton("Cancel Task")
        self._cancel_btn.setObjectName("SecondaryButton")
        self._cancel_btn.setIcon(make_icon("stop", "#CBD5E1", 12))
        self._cancel_btn.clicked.connect(self._cancel_selected)

        self._remove_btn = QPushButton("Remove")
        self._remove_btn.setObjectName("DangerButton")
        self._remove_btn.setIcon(make_icon("trash", "#F16D75", 13))
        self._remove_btn.clicked.connect(self._remove_selected)

        act_row.addWidget(self._cancel_btn, 1)
        act_row.addWidget(self._remove_btn, 1)
        il.addLayout(act_row)

        il.addStretch(1)
        insp_scroll.setWidget(insp_host)
        insp_outer.addWidget(insp_scroll, 1)
        splitter.addWidget(insp_card)

        splitter.setStretchFactor(0, 7)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([960, 380])
        body.addWidget(splitter, 1)
        root.addLayout(body, 1)

        self._task_buttons = (
            self._start_btn,
            self._confirm_btn,
            self._run_sim_btn,
            self._diagnose_btn,
            self._safe_retry_btn,
            self._resolve_manual_btn,
            self._view_shots_btn,
            self._recover_btn,
            self._resolve_btn,
            self._cancel_btn,
            self._remove_btn,
        )
        self._set_actions_enabled(False)

    @staticmethod
    def _wrap_badge(text: str, status_key: str) -> QWidget:
        host = QWidget()
        lay = QHBoxLayout(host)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(StatusBadge(text, status_key))
        return host

    @staticmethod
    def _wrap_progress(pct: int, indeterminate: bool, stage: str) -> QWidget:
        host = QWidget()
        lay = QHBoxLayout(host)
        lay.setContentsMargins(8, 2, 8, 2)
        lay.setSpacing(6)
        pbar = QProgressBar()
        pbar.setObjectName("UQProgressBar")
        pbar.setTextVisible(False)
        if stage == "completed":
            pbar.setProperty("done", "true")
        elif stage in ("failed", "requires_attention", "cancelled"):
            pbar.setProperty("error", "true")

        if indeterminate:
            pbar.setRange(0, 0)
            pct_text = "…"
        else:
            pbar.setRange(0, 100)
            pbar.setValue(pct)
            pct_text = f"{pct}%"

        lbl = QLabel(pct_text)
        lbl.setStyleSheet("font-size: 11px; font-weight: 600; color: #A3B0C2; min-width: 30px;")
        lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(pbar, 1)
        lay.addWidget(lbl)
        return host

    def _set_actions_enabled(self, enabled: bool) -> None:
        for btn in self._task_buttons:
            btn.setEnabled(enabled)

    def refresh(self) -> None:
        snap = self._workers.get_browser_resource_snapshot()
        self.resource_lbl.setText(
            tr(
                f"Active Uploads {snap['active_uploads']}/{snap['max_concurrent_uploads']} · "
                f"Max Browsers {snap['max_active_browsers']} · 2FA/CAPTCHA pauses manually"
            )
        )
        self._core.call_async("LIST_CHANNELS", {}, on_success=self._cache_channels)
        self._core.call_async(
            "GET_UPLOAD_QUEUE",
            {"stage": self._state_filter.currentData(), "include_simulated": True, "limit": 300},
            on_success=self._render_tasks,
            on_error=lambda err: self._notify(f"Failed loading upload queue: {err}", True),
        )

    def _cache_channels(self, res: dict[str, Any]) -> None:
        self._channels_by_id = {c["id"]: c for c in (res.get("channels") or [])}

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

    def _apply_filter_and_render(self, *, preserve_selection: bool = False) -> None:
        cur = self._raw_selected_task() if preserve_selection else None
        target_id = str(cur["id"]) if cur else self._selected_task_id

        query = self._search_edit.text().strip().lower()
        stage_val = self._state_filter.currentData() or "pending_active"
        self._clear_filters_btn.setVisible(bool(query) or stage_val != "pending_active")

        total = len(self._tasks)
        self._count_badge.setText(tr(f"{total} {'task' if total == 1 else 'tasks'}"))

        active_stages = {"preparing", "browser_starting", "authenticating", "uploading", "processing", "details_saving", "thumbnail_saving", "visibility_configuring", "verifying"}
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
                hay = f"{t.get('video_filename', '')} {t.get('channel_name', '')} {t.get('youtube_video_id', '')}".lower()
                if query not in hay:
                    continue
            filtered.append(t)

        self._sum_queued_badge.set_state(
            f"{queued_cnt} Queued", "ready" if queued_cnt else "inherited"
        )
        self._sum_active_badge.set_state(
            f"{active_cnt} Active", "custom" if active_cnt else "inherited"
        )
        self._sum_attention_badge.set_state(
            f"{attn_cnt} Attention", "error" if attn_cnt else "inherited"
        )

        self._filtered_tasks = filtered
        self._table_count_badge.setText(str(len(filtered)))

        self._table.blockSignals(True)
        self._table.setRowCount(0)
        self._table.setRowCount(len(filtered))
        restore_row = 0 if filtered else -1

        for r, t in enumerate(filtered):
            tid = str(t.get("id") or "")
            if target_id and tid == target_id:
                restore_row = r
            is_sim = bool(t.get("is_simulated", False))
            self._table.setCellWidget(
                r, 0, self._wrap_badge("SIMULATED" if is_sim else "REAL", "simulated" if is_sim else "real")
            )
            self._table.setItem(r, 1, QTableWidgetItem(str(t.get("video_filename", ""))))
            self._table.setItem(r, 2, QTableWidgetItem(str(t.get("channel_name", ""))))
            self._table.setItem(r, 3, QTableWidgetItem(str(t.get("visibility", "private")).upper()))

            stage = str(t.get("upload_stage") or t.get("state") or "queued")
            self._table.setCellWidget(
                r, 4, self._wrap_badge(stage.replace("_", " ").title(), stage)
            )

            is_indet = bool(
                t.get("progress_indeterminate") and stage in ("uploading", "processing", "verifying")
            )
            pct = int(t.get("progress_percent") or 0)
            self._table.setCellWidget(r, 5, self._wrap_progress(pct, is_indet, stage))

            ver = str(t.get("verification_status") or "not_verified")
            self._table.setCellWidget(
                r, 6, self._wrap_badge(ver.replace("_", " ").title(), ver)
            )
            self._table.setItem(r, 7, QTableWidgetItem(str(t.get("youtube_video_id") or "—")))
            self._table.setItem(
                r, 8, QTableWidgetItem(f"{t.get('retry_count', 0)}/{t.get('max_retries', 3)}")
            )
            detail = t.get("error_message") or _format_task_schedule(t) or ""
            self._table.setItem(r, 9, QTableWidgetItem(str(detail)))

        if restore_row >= 0:
            self._table.selectRow(restore_row)
        self._table.blockSignals(False)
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

    def _update_inspector(self) -> None:
        selected_tasks = self._selected_tasks()
        has_any_sel = len(selected_tasks) > 0
        has_already_uploaded = any(self._is_task_already_uploaded(st) for st in selected_tasks)
        self._hdr_remove_selected_btn.setEnabled(has_any_sel)
        self._hdr_upload_selected_btn.setEnabled(has_any_sel and not has_already_uploaded)

        t = self._raw_selected_task()
        self._current_artifacts = []
        self._diag_banner.setVisible(False)
        self._last_diagnostic_text = ""

        if t is None:
            self._selected_task_id = None
            self._set_actions_enabled(False)
            self._insp_title_lbl.setText("Select an upload task")
            self._insp_mode_badge.set_state("No Selection", "inherited")
            self._insp_stage_badge.setVisible(False)
            self._insp_ver_badge.setVisible(False)
            self._insp_pct_lbl.setText("0%")
            self._insp_pbar.setProperty("done", "false")
            self._insp_pbar.setProperty("error", "false")
            self._insp_pbar.setRange(0, 100)
            self._insp_pbar.setValue(0)
            self._insp_pbar.style().unpolish(self._insp_pbar)
            self._insp_pbar.style().polish(self._insp_pbar)
            self._insp_meta_lbl.setText(
                "Select a task from the queue table to start Playwright upload, confirm publication, or inspect recovery."
            )
            return

        self._selected_task_id = str(t.get("id") or "")
        self._set_actions_enabled(True)
        if self._is_task_already_uploaded(t):
            self._start_btn.setEnabled(False)

        title = str(t.get("title") or t.get("video_filename") or "")
        self._insp_title_lbl.setText(title)

        is_sim = bool(t.get("is_simulated", False))
        self._insp_mode_badge.set_state(
            "SIMULATED" if is_sim else "REAL", "warning" if is_sim else "ready"
        )

        stage = str(t.get("upload_stage") or t.get("state") or "queued")
        st_tone = (
            "ready"
            if stage == "completed"
            else ("error" if stage in ("failed", "requires_attention", "cancelled") else "custom")
        )
        self._insp_stage_badge.set_state(stage.replace("_", " ").title(), st_tone)
        self._insp_stage_badge.setVisible(True)

        ver = str(t.get("verification_status") or "not_verified")
        ver_tone = (
            "ready"
            if ver == "verified"
            else ("warning" if ver == "partially_verified" else ("error" if ver == "verification_failed" else "inherited"))
        )
        self._insp_ver_badge.set_state(ver.replace("_", " ").title(), ver_tone)
        self._insp_ver_badge.setVisible(True)

        is_indet = bool(
            t.get("progress_indeterminate") and stage in ("uploading", "processing", "verifying")
        )
        pct = int(t.get("progress_percent") or 0)
        self._insp_pbar.setProperty("done", "true" if stage == "completed" else "false")
        self._insp_pbar.setProperty("error", "true" if stage in ("failed", "requires_attention", "cancelled") else "false")
        if is_indet:
            self._insp_pbar.setRange(0, 0)
            self._insp_pct_lbl.setText(tr("In progress"))
        else:
            self._insp_pbar.setRange(0, 100)
            self._insp_pbar.setValue(pct)
            self._insp_pct_lbl.setText(f"{pct}%")
        self._insp_pbar.style().unpolish(self._insp_pbar)
        self._insp_pbar.style().polish(self._insp_pbar)

        yt_id = str(t.get("youtube_video_id") or "—")
        sched = _format_task_schedule(t) or "Immediate"
        err = str(t.get("error_message") or "").strip()
        err_wrap = err.replace("\\", "\\\u200b").replace("/", "/\u200b") if err else "None"
        self._insp_meta_lbl.setText(
            tr(
                f"Channel: {t.get('channel_name') or ''}\n"
                f"Visibility: {str(t.get('visibility', 'private')).upper()}  ·  Retries: {t.get('retry_count', 0)}/{t.get('max_retries', 3)}\n"
                f"YouTube ID: {yt_id}\n"
                f"Schedule: {sched}\n"
                f"Last Error: {err_wrap}"
            )
        )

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

    def _dispatch_due_scheduled(self) -> None:
        self._core.call_async(
            "DISPATCH_DUE_SCHEDULED_PUBLICATIONS",
            {"limit": 20},
            on_success=lambda res: (
                self._notify(
                    f"Dispatched {len(res.get('dispatched') or [])} due scheduled publication(s) to Upload Queue "
                    f"({len(res.get('blocked') or [])} blocked)."
                ),
                self.refresh(),
            ),
            on_error=lambda err: self._notify(f"Dispatch failed: {err}", True),
        )

    def _create_real_task(self) -> None:
        self._core.call_async(
            "LIST_VIDEOS",
            {"limit": 500, "offset": 0},
            on_success=lambda vres: self._core.call_async(
                "LIST_CHANNELS",
                {},
                on_success=lambda cres: self._show_real_create_dialog(
                    vres.get("videos") or [], cres.get("channels") or []
                ),
            ),
        )

    def _show_real_create_dialog(
        self, videos: list[dict[str, Any]], channels: list[dict[str, Any]]
    ) -> None:
        dlg = CreateUploadTaskV4Dialog(videos, channels, parent=self)
        if dlg.exec():
            self._core.call_async(
                "CREATE_UPLOAD_TASK_V4",
                dlg.payload(),
                on_success=lambda _r: (
                    self._notify("YouTube Studio upload task created and queued."),
                    self.refresh(),
                ),
                on_error=lambda err: self._notify(f"Create upload task failed: {err}", True),
            )

    def _create_task(self) -> None:
        self._core.call_async(
            "LIST_VIDEOS",
            {},
            on_success=lambda vres: self._core.call_async(
                "LIST_CHANNELS",
                {},
                on_success=lambda cres: self._show_create_dialog(
                    vres.get("videos") or [], cres.get("channels") or []
                ),
            ),
        )

    def _show_create_dialog(
        self, videos: list[dict[str, Any]], channels: list[dict[str, Any]]
    ) -> None:
        dlg = CreateTaskDialog(videos, channels, parent=self)
        if dlg.exec():
            self._core.call_async(
                "CREATE_TASK",
                dlg.payload(),
                on_success=lambda _r: (self._notify("[SIMULATED] Task added to queue."), self.refresh()),
                on_error=lambda err: self._notify(f"Create task failed: {err}", True),
            )

    def _start_selected_real(self) -> None:
        task = self._selected_task()
        if not task:
            return
        if task.get("is_simulated"):
            self._run_selected(MockUploadMode.SUCCESS)
            return
        stage = str(task.get("upload_stage") or "queued")
        if stage not in ("queued", "failed", "requires_attention"):
            self._notify(f"Task in stage '{stage}' cannot be started directly.", True)
            return
        self._notify(f"Starting Playwright YouTube Studio upload for '{task['video_filename']}'…")
        self._workers.run_playwright_upload_async(
            task["id"],
            on_success=lambda out: (self._notify(out.summary, out.final_stage != "completed"), self.refresh()),
            on_error=lambda err: (self._notify(f"Upload failed: {err}", True), self.refresh()),
        )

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
        dlg = _ScreenshotViewerDialog(self._current_artifacts, parent=self)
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
            "Interrupted Upload Recovery",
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
            "Resolve Attention Item",
            "Choose resolution action:",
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

    def _run_selected(self, mode: MockUploadMode) -> None:
        task = self._selected_task()
        if not task:
            return
        if task.get("state") not in ("pending", "ready", "paused"):
            self._notify(
                f"Task in state '{task.get('state')}' cannot start directly.",
                True,
            )
            return
        ch = self._channels_by_id.get(task["channel_id"], {})
        profile_dir = str(ch.get("profile_dir") or "")
        self._notify(f"[SIMULATED] Running MockUploadAdapter for '{task['video_filename']}'…")
        self._workers.run_simulated_upload_async(
            task,
            profile_dir,
            mode=mode,
            on_success=lambda res: (self._notify(res.summary), self.refresh()),
            on_error=lambda err: (self._notify(f"Mock run failed: {err}", True), self.refresh()),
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

        sim_flags = {bool(t.get("is_simulated")) for t in tasks}
        if len(sim_flags) > 1:
            self._notify("Cannot batch upload real and simulated tasks together.", True)
            return

        if len(tasks) == 1:
            self._start_selected_real()
            return

        if all(bool(t.get("is_simulated")) for t in tasks):
            eligible_sim = [t for t in tasks if t.get("state") in ("pending", "ready", "paused")]
            if len(eligible_sim) != len(tasks):
                self._notify("Some selected simulated tasks are not in a startable state.", True)
                return
            for t in eligible_sim:
                ch = self._channels_by_id.get(t["channel_id"], {})
                profile_dir = str(ch.get("profile_dir") or "")
                self._workers.run_simulated_upload_async(
                    t,
                    profile_dir,
                    mode=MockUploadMode.SUCCESS,
                    on_success=lambda _res: self.refresh(),
                    on_error=lambda err: (self._notify(f"Mock run failed: {err}", True), self.refresh()),
                )
            self._notify(f"[SIMULATED] Started batch mock upload for {len(eligible_sim)} task(s).")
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

        task_ids = [str(t["id"]) for t in tasks]
        ch_name = str(tasks[0].get("channel_name") or "selected channel")
        self._notify(f"Starting batch Playwright upload for {len(task_ids)} task(s) on {ch_name}…")
        self._workers.run_quick_upload_batch_async(
            task_ids,
            on_task_progress=lambda _p: self.refresh(),
            on_success=lambda res: (
                self._notify(
                    f"Batch upload finished: {res.get('completed', 0)}/{len(task_ids)} completed."
                ),
                self.refresh(),
            ),
            on_error=lambda err: (self._notify(f"Batch upload failed: {err}", True), self.refresh()),
        )

    def _remove_selected(self) -> None:
        tasks = self._selected_tasks()
        if not tasks:
            self._notify("Please select one or more upload tasks first.", True)
            return
        self._selected_task_id = None
        total = len(tasks)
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
