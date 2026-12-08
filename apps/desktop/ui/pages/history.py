"""Upload History page styled in the unified V3 dark desktop design system."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from services.core_client import CoreClient
from services.worker_manager import WorkerManager
from ui.components import StatusBadge
from ui.i18n import tr
from ui.components.quick_upload_widgets import (
    FlowLayout,
    OverrideBadge,
    make_icon,
    make_page_title_icon,
    make_vdivider,
)
from ytbs_workers.scheduling import detect_system_iana_timezone, format_utc_in_timezone


def _format_task_schedule(t: dict[str, Any]) -> str:
    raw = str(t.get("scheduled_publish_utc") or t.get("scheduled_at") or "").strip()
    if not raw:
        return "Immediate"
    tz = str(t.get("scheduled_timezone") or "").strip() or detect_system_iana_timezone()
    try:
        return format_utc_in_timezone(raw, tz)
    except Exception:
        return raw


class HistoryPage(QWidget):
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

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ------------------------------------------------------------------
        # 1. Unified V3 Header Bar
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

        title = QLabel("Upload History")
        title.setObjectName("PageTitle")
        self._count_badge = QLabel("0 records")
        self._count_badge.setObjectName("ChipBadge")
        title_row.addWidget(make_page_title_icon("nav_history"), 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addWidget(title)
        title_row.addWidget(self._count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)

        sub = QLabel(
            "Audit trail of uploads, lifecycle milestones, verification evidence, and recovery decisions"
        )
        sub.setObjectName("PageSubtitle")
        title_box.addLayout(title_row)
        title_box.addWidget(sub)
        header.addLayout(title_box, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)

        export_btn = QPushButton("Export")
        export_btn.setObjectName("SecondaryButton")
        export_btn.setIcon(make_icon("export", "#CBD5E1", 14))
        export_menu = QMenu(export_btn)
        for fmt, label in (("csv", "Export CSV"), ("json", "Export JSON"), ("html", "Export HTML")):
            act = export_menu.addAction(label)
            act.triggered.connect(lambda _c=False, f=fmt: self._export_history(f))
        export_btn.setMenu(export_menu)

        refresh_btn = QPushButton("Refresh")
        refresh_btn.setObjectName("SecondaryButton")
        refresh_btn.setIcon(make_icon("refresh", "#CBD5E1", 14))
        refresh_btn.clicked.connect(self.refresh)

        self.open_url_btn = QPushButton("Open YouTube URL")
        self.open_url_btn.setObjectName("PrimaryButton")
        self.open_url_btn.setIcon(make_icon("video", "#FFFFFF", 14))
        self.open_url_btn.setEnabled(False)
        self.open_url_btn.clicked.connect(self._open_selected_url)

        actions.addWidget(export_btn)
        actions.addWidget(refresh_btn)
        actions.addWidget(make_vdivider())
        actions.addWidget(self.open_url_btn)
        header.addLayout(actions)
        root.addWidget(header_bar)

        # ------------------------------------------------------------------
        # 2. Compact 2-Row Filter & Summary Strip
        # ------------------------------------------------------------------
        filter_bar = QFrame()
        filter_bar.setObjectName("HistoryFilterBar")
        fb_lay = QVBoxLayout(filter_bar)
        fb_lay.setContentsMargins(20, 10, 20, 10)
        fb_lay.setSpacing(8)

        row1 = QHBoxLayout()
        row1.setSpacing(8)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search title, filename, or YouTube Video ID...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.returnPressed.connect(self._load_history)
        self.search_input.textChanged.connect(self._load_history)

        self.ch_filter = QComboBox()
        self.ch_filter.addItem("All Channels", "all")
        self.ch_filter.setMinimumWidth(140)
        self.ch_filter.currentIndexChanged.connect(self._load_history)

        self.stage_filter = QComboBox()
        for lbl, val in [
            ("All Statuses", "all"),
            ("Queued", "queued"),
            ("Uploading", "uploading"),
            ("Processing", "processing"),
            ("Awaiting Confirmation", "awaiting_confirmation"),
            ("Verifying", "verifying"),
            ("Completed", "completed"),
            ("Failed", "failed"),
            ("Requires Attention", "requires_attention"),
            ("Cancelled", "cancelled"),
        ]:
            self.stage_filter.addItem(lbl, val)
        self.stage_filter.setMinimumWidth(135)
        self.stage_filter.currentIndexChanged.connect(self._load_history)

        self.vis_filter = QComboBox()
        for lbl, val in [
            ("All Visibilities", "all"),
            ("Public", "public"),
            ("Unlisted", "unlisted"),
            ("Private", "private"),
            ("Scheduled", "scheduled"),
        ]:
            self.vis_filter.addItem(lbl, val)
        self.vis_filter.setMinimumWidth(120)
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
            self.ver_filter.addItem(lbl, val)
        self.ver_filter.setMinimumWidth(145)
        self.ver_filter.currentIndexChanged.connect(self._load_history)

        row1.addWidget(self.search_input, 2)
        row1.addWidget(self.ch_filter, 1)
        row1.addWidget(self.stage_filter, 1)
        row1.addWidget(self.vis_filter, 1)
        row1.addWidget(self.ver_filter, 1)
        fb_lay.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        dr_lbl = QLabel("Date Range")
        dr_lbl.setObjectName("MetaText")

        self.start_date_edit = QLineEdit()
        self.start_date_edit.setPlaceholderText("From YYYY-MM-DD")
        self.start_date_edit.setFixedWidth(138)
        self.start_date_edit.returnPressed.connect(self._load_history)

        arrow_lbl = QLabel("→")
        arrow_lbl.setObjectName("MetaText")

        self.end_date_edit = QLineEdit()
        self.end_date_edit.setPlaceholderText("To YYYY-MM-DD")
        self.end_date_edit.setFixedWidth(138)
        self.end_date_edit.returnPressed.connect(self._load_history)

        apply_dates_btn = QPushButton("Apply Dates")
        apply_dates_btn.setObjectName("SecondaryButton")
        apply_dates_btn.clicked.connect(self._load_history)

        self._clear_filters_btn = QPushButton("Clear Filters")
        self._clear_filters_btn.setObjectName("GhostButton")
        self._clear_filters_btn.setVisible(False)
        self._clear_filters_btn.clicked.connect(self._reset_filters)

        self._sum_completed_badge = OverrideBadge("0 Completed", "inherited")
        self._sum_verified_badge = OverrideBadge("0 Verified", "inherited")
        self._sum_failed_badge = OverrideBadge("0 Failed", "inherited")

        row2.addWidget(dr_lbl)
        row2.addWidget(self.start_date_edit)
        row2.addWidget(arrow_lbl)
        row2.addWidget(self.end_date_edit)
        row2.addWidget(apply_dates_btn)
        row2.addWidget(self._clear_filters_btn)
        row2.addStretch(1)
        row2.addWidget(self._sum_completed_badge)
        row2.addWidget(self._sum_verified_badge)
        row2.addWidget(self._sum_failed_badge)
        fb_lay.addLayout(row2)
        root.addWidget(filter_bar)

        # ------------------------------------------------------------------
        # 3. Main Vertical Splitter Workspace
        # ------------------------------------------------------------------
        body = QVBoxLayout()
        body.setContentsMargins(16, 12, 16, 14)
        body.setSpacing(0)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setObjectName("HistorySplitter")
        splitter.setChildrenCollapsible(False)

        # Top Card: Upload Records Table
        table_card = QFrame()
        table_card.setObjectName("HistoryCard")
        t_lay = QVBoxLayout(table_card)
        t_lay.setContentsMargins(14, 12, 14, 12)
        t_lay.setSpacing(8)

        t_hdr = QHBoxLayout()
        t_hdr.setSpacing(8)
        t_title = QLabel("Upload Records")
        t_title.setObjectName("SectionTitle")
        self._table_count_badge = QLabel("0")
        self._table_count_badge.setObjectName("ChipBadge")
        t_hint = QLabel("Select a row to inspect lifecycle milestones, attempts, and logs")
        t_hint.setObjectName("MetaText")
        t_hdr.addWidget(t_title)
        t_hdr.addWidget(self._table_count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        t_hdr.addStretch(1)
        t_hdr.addWidget(t_hint)
        t_lay.addLayout(t_hdr)

        # Keep cols 0..11 identical to Phase 4/5 contract (col 6 = YouTube Video ID)
        self._table = QTableWidget(0, 12)
        self._table.setObjectName("HistoryTable")
        self._table.setHorizontalHeaderLabels(
            [
                "Mode",
                "Title / Video",
                "Channel",
                "Visibility",
                "Status",
                "Verification",
                "YouTube Video ID",
                "YouTube URL",
                "Retries",
                "Completed / Error",
                "Duration",
                "Recovery",
            ]
        )
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.setShowGrid(False)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(42)

        hh = self._table.horizontalHeader()
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        col_widths = {
            0: 114,
            2: 148,
            3: 84,
            4: 144,
            5: 152,
            6: 132,
            7: 195,
            8: 64,
            9: 185,
            10: 76,
            11: 128,
        }
        for col, width in col_widths.items():
            hh.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            self._table.setColumnWidth(col, width)

        self._table.itemSelectionChanged.connect(self._load_selected_details)
        t_lay.addWidget(self._table, 1)
        splitter.addWidget(table_card)

        # Bottom Card: Audit Inspector
        insp_card = QFrame()
        insp_card.setObjectName("HistoryCard")
        i_lay = QVBoxLayout(insp_card)
        i_lay.setContentsMargins(14, 12, 14, 12)
        i_lay.setSpacing(8)

        insp_hdr = QHBoxLayout()
        insp_hdr.setSpacing(8)
        self._insp_title_lbl = QLabel("Select an upload record")
        self._insp_title_lbl.setObjectName("SectionTitle")
        self._insp_status_badge = OverrideBadge("No Selection", "inherited")
        self._insp_ver_badge = OverrideBadge("—", "inherited")
        self._insp_ver_badge.setVisible(False)
        self._insp_meta_lbl = QLabel("")
        self._insp_meta_lbl.setObjectName("MetaText")

        insp_hdr.addWidget(self._insp_title_lbl)
        insp_hdr.addWidget(self._insp_status_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        insp_hdr.addWidget(self._insp_ver_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        insp_hdr.addStretch(1)
        insp_hdr.addWidget(self._insp_meta_lbl)
        i_lay.addLayout(insp_hdr)

        self._detail_tabs = QTabWidget()
        self._detail_tabs.setObjectName("HistoryDetailTabs")

        # Tab 0: Complete Record Details & 7 Distinct Lifecycle Milestones
        det_widget = QWidget()
        det_lay = QVBoxLayout(det_widget)
        det_lay.setContentsMargins(10, 10, 10, 10)
        det_lay.setSpacing(8)

        ms_box = QFrame()
        ms_box.setObjectName("SubtleGroup")
        ms_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        ms_outer = QVBoxLayout(ms_box)
        ms_outer.setContentsMargins(10, 8, 10, 8)
        ms_outer.setSpacing(6)
        ms_hdr = QLabel("7-Stage Upload Lifecycle Milestones")
        ms_hdr.setObjectName("MetaText")
        ms_outer.addWidget(ms_hdr)

        ms_flow_host = QWidget()
        ms_flow_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        ms_flow = FlowLayout(ms_flow_host, margin=0, h_spacing=6, v_spacing=6)
        self._milestone_badges: dict[str, StatusBadge] = {}
        for key, label in [
            ("file_uploaded", "1. File Uploaded"),
            ("processing_completed", "2. Processing Done"),
            ("metadata_saved", "3. Metadata Saved"),
            ("visibility_configured", "4. Visibility Set"),
            ("video_published", "5. Video Published"),
            ("scheduled_confirmed", "6. Schedule Confirmed"),
            ("final_verification_completed", "7. Final Verified"),
        ]:
            badge = StatusBadge(f"{label}: NO", "not_verified")
            self._milestone_badges[key] = badge
            ms_flow.addWidget(badge)
        ms_outer.addWidget(ms_flow_host)
        det_lay.addWidget(ms_box)

        self._details_text = QPlainTextEdit()
        self._details_text.setObjectName("HistoryDetailsBox")
        self._details_text.setReadOnly(True)
        self._details_text.setPlaceholderText(
            "Select an upload record above to inspect full metadata, SHA-256 hash, session ID, description version, and error details."
        )
        det_lay.addWidget(self._details_text, 1)
        self._detail_tabs.addTab(det_widget, "Details && Milestones")

        def _make_feed_list() -> QListWidget:
            lw = QListWidget()
            lw.setObjectName("HistoryFeedList")
            lw.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            lw.setWordWrap(True)
            return lw

        self._attempts_list = _make_feed_list()
        self._detail_tabs.addTab(self._attempts_list, "Attempts")

        self._recovery_list = _make_feed_list()
        self._detail_tabs.addTab(self._recovery_list, "Recovery")

        self._log_list = _make_feed_list()
        self._detail_tabs.addTab(self._log_list, "Logs")

        self._ver_list = _make_feed_list()
        self._detail_tabs.addTab(self._ver_list, "Verification")

        self._art_list = _make_feed_list()
        self._detail_tabs.addTab(self._art_list, "Artifacts")

        i_lay.addWidget(self._detail_tabs, 1)
        splitter.addWidget(insp_card)
        splitter.setSizes([370, 310])

        body.addWidget(splitter, 1)
        root.addLayout(body, 1)

    @staticmethod
    def _wrap_badge(text: str, status_key: str) -> QWidget:
        host = QWidget()
        lay = QHBoxLayout(host)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(StatusBadge(text, status_key))
        return host

    def refresh(self) -> None:
        self._core.call_async("LIST_CHANNELS", {}, on_success=self._on_channels)
        self._load_history()

    def _on_channels(self, res: dict[str, Any]) -> None:
        cur = self.ch_filter.currentData()
        self.ch_filter.blockSignals(True)
        self.ch_filter.clear()
        self.ch_filter.addItem("All Channels", "all")
        for ch in res.get("channels") or []:
            self.ch_filter.addItem(str(ch.get("name", "")), ch.get("id"))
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
            ]
        )
        self._clear_filters_btn.setVisible(has_filters)

    def _reset_filters(self) -> None:
        for w in (self.search_input, self.start_date_edit, self.end_date_edit):
            w.blockSignals(True)
            w.clear()
            w.blockSignals(False)
        for cb in (self.ch_filter, self.stage_filter, self.vis_filter, self.ver_filter):
            cb.blockSignals(True)
            cb.setCurrentIndex(0)
            cb.blockSignals(False)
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
            return f"{secs}s"
        except Exception:
            return "—"

    def _render_tasks(self, res: dict[str, Any]) -> None:
        self._tasks = list(res.get("tasks") or [])
        count = len(self._tasks)
        self._count_badge.setText(tr(f"{count} {'record' if count == 1 else 'records'}"))
        self._table_count_badge.setText(str(count))

        completed_cnt = sum(1 for t in self._tasks if (t.get("upload_stage") or t.get("state")) == "completed")
        verified_cnt = sum(1 for t in self._tasks if t.get("verification_status") == "verified")
        failed_cnt = sum(
            1
            for t in self._tasks
            if (t.get("upload_stage") or t.get("state")) in ("failed", "requires_attention")
        )
        self._sum_completed_badge.set_state(
            f"{completed_cnt} Completed", "ready" if completed_cnt else "inherited"
        )
        self._sum_verified_badge.set_state(
            f"{verified_cnt} Verified", "custom" if verified_cnt else "inherited"
        )
        self._sum_failed_badge.set_state(
            f"{failed_cnt} Failed", "error" if failed_cnt else "inherited"
        )

        self._table.setRowCount(0)
        self._table.setRowCount(count)
        for r, t in enumerate(self._tasks):
            is_sim = bool(t.get("is_simulated", False))
            self._table.setCellWidget(
                r, 0, self._wrap_badge("SIMULATED" if is_sim else "REAL", "simulated" if is_sim else "real")
            )
            self._table.setItem(r, 1, QTableWidgetItem(str(t.get("title") or t.get("video_filename", ""))))
            self._table.setItem(r, 2, QTableWidgetItem(str(t.get("channel_name", ""))))
            self._table.setItem(r, 3, QTableWidgetItem(str(t.get("visibility", "")).upper()))
            st = str(t.get("upload_stage") or t.get("state") or "")
            self._table.setCellWidget(r, 4, self._wrap_badge(st.replace("_", " ").title(), st))
            ver = str(t.get("verification_status") or "not_verified")
            self._table.setCellWidget(r, 5, self._wrap_badge(ver.replace("_", " ").title(), ver))
            self._table.setItem(r, 6, QTableWidgetItem(str(t.get("youtube_video_id") or "—")))
            self._table.setItem(r, 7, QTableWidgetItem(str(t.get("youtube_video_url") or "—")))
            self._table.setItem(r, 8, QTableWidgetItem(str(t.get("retry_count", 0))))
            summary = t.get("error_message") or t.get("completed_at") or t.get("updated_at") or ""
            self._table.setItem(r, 9, QTableWidgetItem(str(summary)))
            self._table.setItem(r, 10, QTableWidgetItem(self._format_duration(t)))
            rec_st = str(t.get("recovery_status") or "none")
            self._table.setCellWidget(
                r, 11, self._wrap_badge(rec_st.replace("_", " ").title(), rec_st)
            )

    def _selected_task(self) -> dict[str, Any] | None:
        row = self._table.currentRow()
        if 0 <= row < len(self._tasks):
            return self._tasks[row]
        return None

    def _open_selected_url(self) -> None:
        task = self._selected_task()
        if not task or not task.get("youtube_video_url"):
            self._notify("Selected upload has no verified YouTube URL yet.", True)
            return
        QDesktopServices.openUrl(QUrl(str(task["youtube_video_url"])))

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

    def _load_selected_details(self) -> None:
        task = self._selected_task()
        if not task:
            self.open_url_btn.setEnabled(False)
            self._insp_title_lbl.setText("Select an upload record")
            self._insp_status_badge.set_state("No Selection", "inherited")
            self._insp_ver_badge.setVisible(False)
            self._insp_meta_lbl.setText("")
            self._details_text.clear()
            self._attempts_list.clear()
            self._recovery_list.clear()
            self._log_list.clear()
            self._ver_list.clear()
            self._art_list.clear()
            self._reset_tab_counts()
            return

        self.open_url_btn.setEnabled(bool(task.get("youtube_video_url")))
        title = str(task.get("title") or task.get("video_filename") or "")
        self._insp_title_lbl.setText(title if len(title) <= 64 else f"{title[:61]}...")

        st = str(task.get("upload_stage") or task.get("state") or "queued")
        st_tone = (
            "ready"
            if st == "completed"
            else ("error" if st in ("failed", "requires_attention") else "custom")
        )
        self._insp_status_badge.set_state(st.replace("_", " ").title(), st_tone)

        ver = str(task.get("verification_status") or "not_verified")
        ver_tone = (
            "ready"
            if ver == "verified"
            else ("warning" if ver == "partially_verified" else ("error" if ver == "verification_failed" else "inherited"))
        )
        self._insp_ver_badge.set_state(ver.replace("_", " ").title(), ver_tone)
        self._insp_ver_badge.setVisible(True)

        yt_id = task.get("youtube_video_id") or "—"
        ch_name = task.get("channel_name") or ""
        self._insp_meta_lbl.setText(f"{ch_name} · YT ID: {yt_id}")

        tid = task["id"]
        self._core.call_async("LIST_TASK_LOGS", {"task_id": tid, "limit": 100}, on_success=self._render_logs)
        self._core.call_async("GET_UPLOAD_STATUS", {"task_id": tid}, on_success=self._render_status_bundle)

    def _reset_tab_counts(self) -> None:
        self._detail_tabs.setTabText(1, tr("Attempts"))
        self._detail_tabs.setTabText(2, tr("Recovery"))
        self._detail_tabs.setTabText(3, tr("Logs"))
        self._detail_tabs.setTabText(4, tr("Verification"))
        self._detail_tabs.setTabText(5, tr("Artifacts"))

    def _render_logs(self, res: dict[str, Any]) -> None:
        logs = list(res.get("logs") or [])
        self._log_list.clear()
        for log in logs:
            ts = str(log.get("created_at", ""))[:19]
            lvl = str(log.get("level", "info")).upper()
            trans = ""
            if log.get("from_state") or log.get("to_state"):
                trans = f" ({log.get('from_state') or 'start'} → {log.get('to_state') or ''})"
            self._log_list.addItem(QListWidgetItem(f"[{ts}] [{lvl}]{trans} {log.get('message', '')}"))
        self._detail_tabs.setTabText(3, tr(f"Logs ({len(logs)})"))

    def _render_status_bundle(self, bundle: dict[str, Any]) -> None:
        t = bundle.get("task") or {}
        milestones = bundle.get("lifecycle_milestones") or {}
        labels = {
            "file_uploaded": "1. File Uploaded",
            "processing_completed": "2. Processing Done",
            "metadata_saved": "3. Metadata Saved",
            "visibility_configured": "4. Visibility Set",
            "video_published": "5. Video Published",
            "scheduled_confirmed": "6. Schedule Confirmed",
            "final_verification_completed": "7. Final Verified",
        }
        for k, badge in self._milestone_badges.items():
            ok = bool(milestones.get(k, False))
            badge.set_status(f"{labels[k]}: {'YES' if ok else 'NO'}", "verified" if ok else "not_verified")

        dur = bundle.get("upload_duration_seconds")
        dur_str = f"{dur} seconds" if dur is not None else "N/A"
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

        attempts = list(bundle.get("attempts") or [])
        self._attempts_list.clear()
        for a in attempts:
            self._attempts_list.addItem(
                QListWidgetItem(
                    f"Attempt #{a.get('attempt_number')} [{a.get('outcome')}] "
                    f"{a.get('started_stage')} → {a.get('ended_stage')} | "
                    f"Video ID: {a.get('youtube_video_id') or 'N/A'} | "
                    f"Remote Checked: {a.get('remote_checked')} | "
                    f"{a.get('error_message') or ''}"
                )
            )
        self._detail_tabs.setTabText(1, tr(f"Attempts ({len(attempts)})"))

        rec_events = list(bundle.get("recovery_events") or [])
        self._recovery_list.clear()
        for r in rec_events:
            self._recovery_list.addItem(
                QListWidgetItem(
                    f"[{str(r.get('created_at', ''))[:19]}] {str(r.get('action', '')).upper()} "
                    f"({r.get('previous_stage')} → {r.get('new_stage')}) | Rec: {r.get('recommendation')} | "
                    f"SHA256 OK: {r.get('sha256_verified')} | {r.get('decision_reason', '')}"
                )
            )
        self._detail_tabs.setTabText(2, tr(f"Recovery ({len(rec_events)})"))

        verifications = list(bundle.get("verifications") or [])
        self._ver_list.clear()
        for v in verifications:
            line = (
                f"[{str(v.get('verified_at', ''))[:19]}] {str(v.get('overall_status', '')).upper()} | "
                f"Upload:{v.get('file_upload_verified')} Record:{v.get('video_record_verified')} "
                f"Meta:{v.get('metadata_verified')} Thumb:{v.get('thumbnail_verified')} "
                f"Vis:{v.get('visibility_verified')} Sched:{v.get('schedule_verified')} | "
                f"ID:{v.get('observed_video_id') or 'N/A'}"
            )
            self._ver_list.addItem(QListWidgetItem(line))
        self._detail_tabs.setTabText(4, tr(f"Verification ({len(verifications)})"))

        artifacts = list(bundle.get("artifacts") or [])
        self._art_list.clear()
        for a in artifacts:
            self._art_list.addItem(
                QListWidgetItem(
                    f"[{str(a.get('created_at', ''))[:19]}] {a.get('artifact_type')} @ {a.get('stage')}: "
                    f"{a.get('file_path')} ({a.get('note')})"
                )
            )
        self._detail_tabs.setTabText(5, tr(f"Artifacts ({len(artifacts)})"))
