"""Dashboard page styled in the unified V3 dark desktop design system."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from services.core_client import CoreClient
from ui.components.channel_widgets import (
    ChannelListCard,
    _KpiIconBadge,
    channel_connection_state,
)
from ui.i18n import tr
from ui.components.quick_upload_widgets import (
    OverrideBadge,
    make_icon,
    make_page_title_icon,
    make_vdivider,
)
from ui.styles.theme_manager import is_light_theme


class _DashKpiCard(QFrame):
    """Elevated Premium Dark/Light KPI card with smooth circular icon badge, gradient wash, and large tabular numeral."""

    # (dark_grad_start, dark_border, light_grad_start, light_border, icon_bg_dark, icon_bg_light, fg_light)
    _ACCENT_STYLES: dict[str, tuple[str, str, str, str, str, str, str]] = {
        "#7C83FF": ("#1B1F3F", "#363D78", "#EEF2FF", "#C7D2FE", "#232854", "#E0E7FF", "#4F46E5"),
        "#60A5FA": ("#13223A", "#264673", "#EFF6FF", "#BFDBFE", "#1A3054", "#DBEAFE", "#2563EB"),
        "#38BDF8": ("#102636", "#1F4F6E", "#F0F9FF", "#BAE6FD", "#15364C", "#E0F2FE", "#0284C7"),
        "#F0AD55": ("#292014", "#5B4423", "#FFFBEB", "#FDE68A", "#382A16", "#FEF3C7", "#D97706"),
        "#38C998": ("#112721", "#205947", "#ECFDF5", "#A7F3D0", "#16382E", "#D1FAE5", "#059669"),
        "#F16D75": ("#2C171E", "#652C38", "#FEF2F2", "#FECACA", "#3D1E27", "#FEE2E2", "#DC2626"),
    }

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
        self.setMinimumHeight(112)
        self._raw_title = title
        self._raw_subtitle = subtitle
        self._last_value: str | int = value
        self._accent_color = accent_color
        self._icon_name = icon_name
        self._always_accent = always_accent

        lay = QHBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(16)

        self._icon_badge = _KpiIconBadge(icon_name, size=52, icon_size=24)
        lay.addWidget(self._icon_badge, 0, Qt.AlignmentFlag.AlignVCenter)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(3)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)
        self._label = QLabel(tr(title))
        self._status_dot = QLabel("●")
        self._status_dot.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        top_row.addWidget(self._label, 1)
        top_row.addWidget(self._status_dot, 0, Qt.AlignmentFlag.AlignVCenter)
        text_col.addLayout(top_row)

        self._value = QLabel(str(value))
        text_col.addWidget(self._value)

        self._subtitle = QLabel(tr(subtitle) if subtitle else "")
        self._subtitle.setObjectName("MetaText")
        text_col.addWidget(self._subtitle)
        if not subtitle:
            self._subtitle.setVisible(False)

        lay.addLayout(text_col, 1)
        self.set_value(value)

    def refresh_theme(self) -> None:
        self.set_value(self._last_value, self._raw_subtitle)

    def set_value(self, value: str | int, subtitle: str | None = None) -> None:
        self._last_value = value
        self._value.setText(str(value))
        if subtitle is not None:
            self._raw_subtitle = subtitle
            self._subtitle.setText(tr(subtitle) if subtitle else "")
            self._subtitle.setVisible(bool(subtitle))

        try:
            numeric = int(value)
        except Exception:
            numeric = 0

        light = is_light_theme()
        active = self._always_accent or numeric > 0
        style_tuple = self._ACCENT_STYLES.get(
            self._accent_color, self._ACCENT_STYLES["#7C83FF"]
        )
        d_bg, d_bd, l_bg, l_bd, d_ic_bg, l_ic_bg, l_fg = style_tuple
        fg = l_fg if light else self._accent_color

        if active:
            card_bg = (
                f"qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {l_bg}, stop:0.65 #FFFFFF, stop:1 #FFFFFF)"
                if light
                else f"qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {d_bg}, stop:0.75 #131726, stop:1 #131726)"
            )
            card_bd = l_bd if light else d_bd
            ic_bg = l_ic_bg if light else d_ic_bg
            ic_bd = l_bd if light else d_bd
            ic_fg = fg
            num_color = ("#0F172A" if self._always_accent else fg) if light else ("#F8FAFC" if self._always_accent else self._accent_color)
            dot_color = fg
        else:
            card_bg = "#FFFFFF" if light else "#131726"
            card_bd = "#E2E8F0" if light else "#232A42"
            ic_bg = "#F1F5F9" if light else "#1B2133"
            ic_bd = "#E2E8F0" if light else "#2A324B"
            ic_fg = "#94A3B8" if light else "#64748B"
            num_color = "#64748B" if light else "#94A3B8"
            dot_color = "transparent"

        lbl_color = "#475569" if light else "#94A3B8"
        sub_color = "#64748B" if light else "#7B879B"

        self.setStyleSheet(
            f"QFrame#DashKpiCard {{ background-color: {card_bg}; border: 1px solid {card_bd}; border-radius: 14px; }}"
            f"QFrame#DashKpiCard:hover {{ border-color: {fg}; }}"
        )
        self._icon_badge.set_colors(ic_bg, ic_fg, border_alpha=95 if active else 55)
        self._label.setStyleSheet(
            f"font-size: 12px; font-weight: 600; color: {lbl_color}; letter-spacing: 0.2px; background: transparent; border: none;"
        )
        self._value.setStyleSheet(
            f"font-size: 32px; font-weight: 700; color: {num_color}; background: transparent; border: none;"
        )
        self._subtitle.setStyleSheet(
            f"font-size: 11.5px; color: {sub_color}; background: transparent; border: none;"
        )
        self._status_dot.setStyleSheet(
            f"font-size: 9px; color: {dot_color}; background: transparent; border: none;"
        )


class DashboardPage(QWidget):
    open_page_requested = Signal(str)

    def __init__(self, core: CoreClient, notify_fn, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("DashboardPage")
        self._core = core
        self._notify = notify_fn
        self._channels: list[dict[str, Any]] = []
        self._overview_by_id: dict[str, dict[str, Any]] = {}
        self._profiles_v4: dict[str, dict[str, Any]] = {}
        self._channel_cards: list[ChannelListCard] = []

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

        quick_btn = QPushButton("Batch Upload")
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

        # 2×3 Enlarged KPI Grid (3 cards per row)
        kpi_grid = QGridLayout()
        kpi_grid.setContentsMargins(0, 0, 0, 0)
        kpi_grid.setHorizontalSpacing(14)
        kpi_grid.setVerticalSpacing(14)
        for col_idx in range(3):
            kpi_grid.setColumnStretch(col_idx, 1)

        self._card_videos = _DashKpiCard("Videos", 0, "Imported library", "video", "#7C83FF", always_accent=True)
        self._card_channels = _DashKpiCard("Channels", 0, "Isolated profiles", "users", "#60A5FA", always_accent=True)
        self._card_pending = _DashKpiCard("Pending", 0, "Awaiting upload", "clock", "#F0AD55")
        self._card_scheduled = _DashKpiCard("Scheduled", 0, "Planned locally", "calendar", "#38BDF8")
        self._card_completed = _DashKpiCard("Completed", 0, "Verified uploads", "check_circle_filled", "#38C998")
        self._card_failed = _DashKpiCard("Failed", 0, "Needs review", "alert_circle_filled", "#F16D75")

        self._kpi_cards = [
            self._card_videos,
            self._card_channels,
            self._card_pending,
            self._card_scheduled,
            self._card_completed,
            self._card_failed,
        ]
        for idx, card in enumerate(self._kpi_cards):
            kpi_grid.addWidget(card, idx // 3, idx % 3)
        body.addLayout(kpi_grid)

        # 2-Column Full-Height Operational Workspace (58% Left / 42% Right)
        cols = QHBoxLayout()
        cols.setSpacing(12)

        # Left: Channel Overview (expands to full height)
        ch_card = QFrame()
        ch_card.setObjectName("DashCard")
        ch_lay = QVBoxLayout(ch_card)
        ch_lay.setContentsMargins(16, 14, 16, 14)
        ch_lay.setSpacing(10)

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

        self._ch_scroll = QScrollArea()
        self._ch_scroll.setObjectName("DashChListScroll")
        self._ch_scroll.setWidgetResizable(True)
        self._ch_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._ch_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._ch_list_host = QWidget()
        self._ch_list_host.setObjectName("DashScrollHost")
        self._ch_list_layout = QVBoxLayout(self._ch_list_host)
        self._ch_list_layout.setContentsMargins(0, 2, 2, 2)
        self._ch_list_layout.setSpacing(8)
        self._ch_list_layout.addStretch(1)
        self._ch_scroll.setWidget(self._ch_list_host)
        ch_lay.addWidget(self._ch_scroll, 1)

        # Right: Upcoming Schedules & Pipeline Summary (expands to full height)
        sched_card = QFrame()
        sched_card.setObjectName("DashCard")
        sc_lay = QVBoxLayout(sched_card)
        sc_lay.setContentsMargins(16, 14, 16, 14)
        sc_lay.setSpacing(10)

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
        pl.setContentsMargins(12, 9, 12, 9)
        pl.setSpacing(3)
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

        cols.addWidget(ch_card, 58)
        cols.addWidget(sched_card, 42)
        body.addLayout(cols, 1)
        root.addLayout(body, 1)

    def refresh_theme(self) -> None:
        for card in getattr(self, "_kpi_cards", []):
            card.refresh_theme()
        self._render_channel_cards()

    def refresh(self) -> None:
        self._core.call_async(
            "GET_CHANNEL_MANAGEMENT_OVERVIEW",
            {},
            on_success=self._on_channel_overview_meta,
            on_error=lambda _e: None,
        )
        self._core.call_async(
            "LIST_BROWSER_PROFILES",
            {},
            on_success=self._on_profiles_v4,
            on_error=lambda _e: None,
        )
        self._core.call_async(
            "GET_DASHBOARD_STATS",
            {},
            on_success=self._apply_stats,
            on_error=lambda err: self._notify(f"Dashboard load failed: {err}", True),
        )

    def _on_channel_overview_meta(self, res: dict[str, Any]) -> None:
        rows = res.get("channels") or res.get("items") or []
        new_ov = {
            str(r.get("channel_id") or r.get("id") or ""): r
            for r in rows
            if (r.get("channel_id") or r.get("id"))
        }
        if new_ov == self._overview_by_id:
            return
        self._overview_by_id = new_ov
        if self._channels:
            self._render_channel_cards()

    def _on_profiles_v4(self, res: dict[str, Any]) -> None:
        new_pv = {
            str(p.get("channel_id") or ""): p
            for p in (res.get("profiles") or [])
            if p.get("channel_id")
        }
        if new_pv == self._profiles_v4:
            return
        self._profiles_v4 = new_pv
        if self._channels:
            self._render_channel_cards()

    def _clear_channel_cards(self) -> None:
        while self._ch_list_layout.count() > 1:
            it = self._ch_list_layout.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._channel_cards.clear()

    def _render_channel_cards(self) -> None:
        self._clear_channel_cards()
        channels = self._channels
        self._ch_count_badge.setText(str(len(channels)))

        connected_count = 0
        for ch in channels:
            cid = str(ch.get("id") or "")
            ov = self._overview_by_id.get(cid, {})
            pv = self._profiles_v4.get(cid, {})
            _auth, _lbl, st_key = channel_connection_state(ch, ov, pv)
            if st_key == "connected":
                connected_count += 1

        if not channels:
            self._ch_avail_badge.set_state("No Channels", "inherited")
            empty = QLabel(tr("No channels added yet."))
            empty.setObjectName("MetaText")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setContentsMargins(12, 24, 12, 24)
            self._ch_list_layout.insertWidget(0, empty)
            return

        if connected_count > 0:
            self._ch_avail_badge.set_state(f"{connected_count} Connected", "ready")
        else:
            self._ch_avail_badge.set_state("Setup Needed", "warning")

        for ch in channels:
            cid = str(ch.get("id") or "")
            ov = self._overview_by_id.get(cid, {})
            pv = self._profiles_v4.get(cid, {})
            card = ChannelListCard(ch, ov, pv, is_selected=False, parent=self._ch_list_host)
            card._menu_btn.setVisible(False)
            card.selected.connect(lambda _cid: self.open_page_requested.emit("channels"))
            self._channel_cards.append(card)
            self._ch_list_layout.insertWidget(self._ch_list_layout.count() - 1, card)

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

        # Channel overview cards (unified with Channel Management)
        self._channels = list(stats.get("channel_overview") or [])
        self._render_channel_cards()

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
