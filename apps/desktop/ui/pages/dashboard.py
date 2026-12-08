"""Dashboard page styled in the unified V3 dark desktop design system."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services.core_client import CoreClient
from ui.components import StatusBadge
from ui.i18n import tr
from ui.components.quick_upload_widgets import (
    OverrideBadge,
    format_file_size,
    make_icon,
    make_page_title_icon,
    make_vdivider,
)


class _DashKpiCard(QFrame):
    """Compact semantic KPI card with top accent rule, icon, and tabular numeral."""

    def __init__(
        self,
        title: str,
        value: str | int = "0",
        subtitle: str = "",
        icon_name: str = "video",
        accent_color: str = "#7C83FF",
        *,
        always_accent: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("DashKpiCard")
        self.setMinimumHeight(88)
        self._accent_color = accent_color
        self._icon_name = icon_name
        self._always_accent = always_accent

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self._top_bar = QFrame()
        self._top_bar.setFixedHeight(2)
        outer.addWidget(self._top_bar)

        body = QVBoxLayout()
        body.setContentsMargins(14, 10, 14, 10)
        body.setSpacing(4)

        top_row = QHBoxLayout()
        top_row.setSpacing(6)
        self._label = QLabel(title)
        self._label.setStyleSheet("font-size: 11px; font-weight: 600; color: #8B95A5;")
        self._icon_lbl = QLabel()
        self._icon_lbl.setFixedSize(16, 16)
        self._icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top_row.addWidget(self._label, 1)
        top_row.addWidget(self._icon_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        body.addLayout(top_row)

        self._value = QLabel(str(value))
        self._value.setStyleSheet("font-size: 24px; font-weight: 700; color: #F8FAFC;")
        body.addWidget(self._value)

        self._subtitle = QLabel(subtitle)
        self._subtitle.setObjectName("MetaText")
        body.addWidget(self._subtitle)
        if not subtitle:
            self._subtitle.setVisible(False)

        outer.addLayout(body, 1)
        self.set_value(value)

    def set_value(self, value: str | int, subtitle: str | None = None) -> None:
        self._value.setText(str(value))
        if subtitle is not None:
            self._subtitle.setText(subtitle)
            self._subtitle.setVisible(bool(subtitle))

        try:
            numeric = int(value)
        except Exception:
            numeric = 0

        active = self._always_accent or numeric > 0
        num_color = self._accent_color if (not self._always_accent and numeric > 0) else "#F8FAFC"
        if not active:
            num_color = "#CBD5E1"
        icon_color = self._accent_color if active else "#64748B"
        bar_color = self._accent_color if active else "#2A3342"

        self._value.setStyleSheet(f"font-size: 24px; font-weight: 700; color: {num_color};")
        self._icon_lbl.setPixmap(make_icon(self._icon_name, icon_color, 14).pixmap(14, 14))
        self._top_bar.setStyleSheet(
            f"background-color: {bar_color}; border-top-left-radius: 7px; border-top-right-radius: 7px;"
        )


class DashboardPage(QWidget):
    open_page_requested = Signal(str)

    def __init__(self, core: CoreClient, notify_fn, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("DashboardPage")
        self._core = core
        self._notify = notify_fn

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ------------------------------------------------------------------
        # Unified V3 Header Bar
        # ------------------------------------------------------------------
        header_bar = QFrame()
        header_bar.setObjectName("DashHeaderBar")
        header = QHBoxLayout(header_bar)
        header.setContentsMargins(20, 14, 20, 12)
        header.setSpacing(12)

        title_box = QVBoxLayout()
        title_box.setSpacing(3)
        title_row = QHBoxLayout()
        title_row.setSpacing(10)

        title = QLabel("Dashboard")
        title.setObjectName("PageTitle")
        self._header_badge = QLabel("Live Workspace")
        self._header_badge.setObjectName("ChipBadge")
        title_row.addWidget(make_page_title_icon("nav_dashboard"), 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addWidget(title)
        title_row.addWidget(self._header_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)

        sub = QLabel("Live operational overview powered by Rust Core and SQLite")
        sub.setObjectName("PageSubtitle")
        title_box.addLayout(title_row)
        title_box.addWidget(sub)
        header.addLayout(title_box, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        cal_btn = QPushButton("Publishing Calendar")
        cal_btn.setObjectName("SecondaryButton")
        cal_btn.setIcon(make_icon("calendar", "#CBD5E1", 14))
        cal_btn.clicked.connect(lambda: self.open_page_requested.emit("publishing_calendar"))

        refresh_btn = QPushButton("Refresh")
        refresh_btn.setObjectName("SecondaryButton")
        refresh_btn.setIcon(make_icon("refresh", "#CBD5E1", 14))
        refresh_btn.clicked.connect(self.refresh)

        quick_btn = QPushButton("Quick Upload")
        quick_btn.setObjectName("PrimaryButton")
        quick_btn.setIcon(make_icon("video", "#FFFFFF", 14))
        quick_btn.clicked.connect(lambda: self.open_page_requested.emit("quick_upload"))

        actions.addWidget(cal_btn)
        actions.addWidget(refresh_btn)
        actions.addWidget(make_vdivider())
        actions.addWidget(quick_btn)
        header.addLayout(actions)
        root.addWidget(header_bar)

        # ------------------------------------------------------------------
        # Workspace Body
        # ------------------------------------------------------------------
        body = QVBoxLayout()
        body.setContentsMargins(16, 14, 16, 14)
        body.setSpacing(12)

        # 6-Column KPI Strip
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        self._card_videos = _DashKpiCard("Videos", 0, "Imported library", "video", "#7C83FF", always_accent=True)
        self._card_channels = _DashKpiCard("Channels", 0, "Isolated profiles", "queue", "#60A5FA", always_accent=True)
        self._card_pending = _DashKpiCard("Pending", 0, "Awaiting upload", "refresh", "#F0AD55")
        self._card_scheduled = _DashKpiCard("Scheduled", 0, "Planned locally", "calendar", "#60A5FA")
        self._card_completed = _DashKpiCard("Completed", 0, "Verified uploads", "check_all", "#38C998")
        self._card_failed = _DashKpiCard("Failed", 0, "Needs review", "info", "#F16D75")

        for card in (
            self._card_videos,
            self._card_channels,
            self._card_pending,
            self._card_scheduled,
            self._card_completed,
            self._card_failed,
        ):
            kpi_row.addWidget(card, 1)
        body.addLayout(kpi_row)

        # Asymmetric 2-Column Operational Workspace (58% Left / 42% Right)
        cols = QHBoxLayout()
        cols.setSpacing(12)

        left_col = QVBoxLayout()
        left_col.setSpacing(12)

        # Card 1: Channel Overview
        ch_card = QFrame()
        ch_card.setObjectName("DashCard")
        ch_lay = QVBoxLayout(ch_card)
        ch_lay.setContentsMargins(14, 12, 14, 12)
        ch_lay.setSpacing(8)

        ch_hdr = QHBoxLayout()
        ch_hdr.setSpacing(8)
        ch_title = QLabel("Channel Overview")
        ch_title.setObjectName("SectionTitle")
        self._ch_count_badge = QLabel("0")
        self._ch_count_badge.setObjectName("ChipBadge")
        self._ch_avail_badge = OverrideBadge("0 Available", "inherited")
        ch_link = QPushButton("Manage Channels")
        ch_link.setObjectName("GhostButton")
        ch_link.setCursor(Qt.CursorShape.PointingHandCursor)
        ch_link.clicked.connect(lambda: self.open_page_requested.emit("channels"))
        ch_hdr.addWidget(ch_title)
        ch_hdr.addWidget(self._ch_count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        ch_hdr.addWidget(self._ch_avail_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        ch_hdr.addStretch(1)
        ch_hdr.addWidget(ch_link)
        ch_lay.addLayout(ch_hdr)

        self._channel_table = QTableWidget(0, 3)
        self._channel_table.setObjectName("DashTable")
        self._channel_table.setHorizontalHeaderLabels(["Channel", "Enabled", "Profile Status"])
        hdr_view = self._channel_table.horizontalHeader()
        hdr_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr_view.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        hdr_view.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self._channel_table.setColumnWidth(1, 112)
        self._channel_table.setColumnWidth(2, 146)
        self._channel_table.verticalHeader().setVisible(False)
        self._channel_table.verticalHeader().setDefaultSectionSize(40)
        self._channel_table.setAlternatingRowColors(True)
        self._channel_table.setShowGrid(False)
        self._channel_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._channel_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        ch_lay.addWidget(self._channel_table, 1)
        left_col.addWidget(ch_card, 5)

        # Card 2: Recently Imported Videos
        vid_card = QFrame()
        vid_card.setObjectName("DashCard")
        v_lay = QVBoxLayout(vid_card)
        v_lay.setContentsMargins(14, 12, 14, 12)
        v_lay.setSpacing(8)

        v_hdr = QHBoxLayout()
        v_hdr.setSpacing(8)
        v_title = QLabel("Recently Imported Videos")
        v_title.setObjectName("SectionTitle")
        self._vid_count_badge = QLabel("0")
        self._vid_count_badge.setObjectName("ChipBadge")
        v_link = QPushButton("Video Library")
        v_link.setObjectName("GhostButton")
        v_link.setCursor(Qt.CursorShape.PointingHandCursor)
        v_link.clicked.connect(lambda: self.open_page_requested.emit("video_library"))
        v_hdr.addWidget(v_title)
        v_hdr.addWidget(self._vid_count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        v_hdr.addStretch(1)
        v_hdr.addWidget(v_link)
        v_lay.addLayout(v_hdr)

        self._recent_videos_list = QListWidget()
        self._recent_videos_list.setObjectName("DashFeedList")
        self._recent_videos_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._recent_videos_list.setWordWrap(True)
        v_lay.addWidget(self._recent_videos_list, 1)
        left_col.addWidget(vid_card, 4)

        right_col = QVBoxLayout()
        right_col.setSpacing(12)

        # Card 3: Upcoming Schedules & Pipeline Summary
        sched_card = QFrame()
        sched_card.setObjectName("DashCard")
        sc_lay = QVBoxLayout(sched_card)
        sc_lay.setContentsMargins(14, 12, 14, 12)
        sc_lay.setSpacing(8)

        sc_hdr = QHBoxLayout()
        sc_hdr.setSpacing(8)
        sc_title = QLabel("Upcoming Schedules")
        sc_title.setObjectName("SectionTitle")
        self._sched_count_badge = QLabel("0")
        self._sched_count_badge.setObjectName("ChipBadge")
        sc_link = QPushButton("Open Calendar")
        sc_link.setObjectName("GhostButton")
        sc_link.setCursor(Qt.CursorShape.PointingHandCursor)
        sc_link.clicked.connect(lambda: self.open_page_requested.emit("publishing_calendar"))
        sc_hdr.addWidget(sc_title)
        sc_hdr.addWidget(self._sched_count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        sc_hdr.addStretch(1)
        sc_hdr.addWidget(sc_link)
        sc_lay.addLayout(sc_hdr)

        pipe_strip = QFrame()
        pipe_strip.setObjectName("SubtleGroup")
        pl = QVBoxLayout(pipe_strip)
        pl.setContentsMargins(10, 7, 10, 7)
        pl.setSpacing(2)
        pipe_lbl = QLabel("Task Pipeline")
        pipe_lbl.setStyleSheet("font-size: 11px; font-weight: 600; color: #8B95A5;")
        self._task_summary_label = QLabel("No tasks queued yet.")
        self._task_summary_label.setStyleSheet("font-size: 12px; color: #E2E8F0;")
        self._task_summary_label.setWordWrap(True)
        pl.addWidget(pipe_lbl)
        pl.addWidget(self._task_summary_label)
        sc_lay.addWidget(pipe_strip)

        self._schedule_list = QListWidget()
        self._schedule_list.setObjectName("DashFeedList")
        self._schedule_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._schedule_list.setWordWrap(True)
        sc_lay.addWidget(self._schedule_list, 1)
        right_col.addWidget(sched_card, 5)

        # Card 4: Recent Activity Feed
        act_card = QFrame()
        act_card.setObjectName("DashCard")
        a_lay = QVBoxLayout(act_card)
        a_lay.setContentsMargins(14, 12, 14, 12)
        a_lay.setSpacing(8)

        a_hdr = QHBoxLayout()
        a_hdr.setSpacing(8)
        a_title = QLabel("Recent Activity")
        a_title.setObjectName("SectionTitle")
        self._act_count_badge = QLabel("0")
        self._act_count_badge.setObjectName("ChipBadge")
        a_link = QPushButton("Upload History")
        a_link.setObjectName("GhostButton")
        a_link.setCursor(Qt.CursorShape.PointingHandCursor)
        a_link.clicked.connect(lambda: self.open_page_requested.emit("history"))
        a_hdr.addWidget(a_title)
        a_hdr.addWidget(self._act_count_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        a_hdr.addStretch(1)
        a_hdr.addWidget(a_link)
        a_lay.addLayout(a_hdr)

        self._activity_list = QListWidget()
        self._activity_list.setObjectName("DashFeedList")
        self._activity_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._activity_list.setWordWrap(True)
        a_lay.addWidget(self._activity_list, 1)
        right_col.addWidget(act_card, 4)

        cols.addLayout(left_col, 58)
        cols.addLayout(right_col, 42)
        body.addLayout(cols, 1)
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
        self._core.call_async(
            "GET_DASHBOARD_STATS",
            {},
            on_success=self._apply_stats,
            on_error=lambda err: self._notify(f"Dashboard load failed: {err}", True),
        )

    def _apply_stats(self, stats: dict[str, Any]) -> None:
        total_videos = int(stats.get("total_videos", 0) or 0)
        total_channels = int(stats.get("total_channels", 0) or 0)
        self._card_videos.set_value(total_videos)
        self._card_channels.set_value(total_channels)
        self._card_pending.set_value(stats.get("pending_tasks", 0))
        self._card_scheduled.set_value(stats.get("scheduled_tasks", 0))
        self._card_completed.set_value(stats.get("completed_tasks", 0))
        self._card_failed.set_value(stats.get("failed_tasks", 0))

        self._header_badge.setText(tr(f"{total_channels} channels · {total_videos} videos"))

        # Task summary text
        summary_rows = stats.get("task_summary") or []
        if summary_rows:
            parts = [f"{tr(r['state'].replace('_', ' ').title())}: {r['count']}" for r in summary_rows]
            self._task_summary_label.setText("  ·  ".join(parts))
        else:
            self._task_summary_label.setText(tr("No tasks queued yet."))

        # Channel overview table
        channels = stats.get("channel_overview") or []
        self._ch_count_badge.setText(str(len(channels)))
        avail_count = sum(1 for c in channels if c.get("profile_status") == "profile_available")
        if not channels:
            self._ch_avail_badge.set_state("No Channels", "inherited")
        elif avail_count > 0:
            self._ch_avail_badge.set_state(f"{avail_count} Available", "ready")
        else:
            self._ch_avail_badge.set_state("Setup Needed", "warning")

        self._channel_table.setRowCount(0)
        self._channel_table.setRowCount(len(channels))
        for r, ch in enumerate(channels):
            name_item = QTableWidgetItem(str(ch.get("name", "")))
            self._channel_table.setItem(r, 0, name_item)

            enabled = bool(ch.get("is_enabled"))
            self._channel_table.setCellWidget(
                r,
                1,
                self._wrap_badge("Enabled" if enabled else "Disabled", "ready" if enabled else "not_configured"),
            )
            st = ch.get("profile_status") or "not_configured"
            badge_label = "Available" if st == "profile_available" else st.replace("_", " ").title()
            self._channel_table.setCellWidget(r, 2, self._wrap_badge(badge_label, st))

        # Upcoming schedules
        self._schedule_list.clear()
        schedules = stats.get("upcoming_schedules") or []
        self._sched_count_badge.setText(str(len(schedules)))
        if not schedules:
            self._schedule_list.addItem(QListWidgetItem(tr("No upcoming schedules.")))
        else:
            for sc in schedules:
                ch_name = sc.get("channel_name") or sc.get("channel_id", "")
                when = str(sc.get("scheduled_at", "")).replace("T", " ")[:16]
                self._schedule_list.addItem(
                    QListWidgetItem(f"{sc.get('name', '')}\n{when} · {ch_name}")
                )

        # Recent imported videos
        self._recent_videos_list.clear()
        videos = stats.get("recent_videos") or []
        self._vid_count_badge.setText(str(len(videos)))
        if not videos:
            self._recent_videos_list.addItem(QListWidgetItem(tr("No videos imported yet.")))
        else:
            for v in videos:
                size_str = format_file_size(int(v.get("file_size") or 0))
                ts = str(v.get("imported_at", "")).replace("T", " ")[:16]
                self._recent_videos_list.addItem(
                    QListWidgetItem(f"{v.get('filename', '')}\n{size_str} · {tr('Imported')} {ts}")
                )

        # Recent activity
        self._activity_list.clear()
        logs = stats.get("recent_activity") or []
        self._act_count_badge.setText(str(len(logs)))
        if not logs:
            self._activity_list.addItem(QListWidgetItem(tr("No task activity recorded yet.")))
        else:
            for log in logs:
                ts = str(log.get("created_at", "")).replace("T", " ")[:19]
                self._activity_list.addItem(QListWidgetItem(f"{log.get('message', '')}\n{ts}"))
