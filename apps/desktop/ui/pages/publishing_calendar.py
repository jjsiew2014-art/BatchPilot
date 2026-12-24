"""Phase 3 Module A — Google Calendar-inspired Publishing Calendar (Unified with Quick Upload V3)."""

from __future__ import annotations

import calendar
import json
from datetime import date, timedelta
from typing import Any

from PySide6.QtCore import QMimeData, QSize, Qt, Signal
from PySide6.QtGui import QDrag, QFontMetrics
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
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
from ui.components import StatusBadge, make_icon, make_page_title_icon, make_vdivider
from ui.dialogs import ConflictResolutionDialog, CreateScheduleDialog
from ui.i18n import get_language, tr
from ui.styles.theme_manager import is_light_theme

MIME_PUB_TYPE = "application/x-ytbs-publication"


def _status_display_label(status: str) -> str:
    st = str(status or "").strip().lower()
    if st == "handed_off":
        return "Completed"
    return st.replace("_", " ").title()


def _can_manually_mark_completed(pub: dict[str, Any] | None) -> bool:
    if not pub:
        return False
    return (
        str(pub.get("status") or "").strip().lower() == "requires_attention"
        and bool(str(pub.get("linked_upload_task_id") or "").strip())
    )


def _status_accent(status: str, val_status: str) -> str:
    if status == "handed_off":
        return "#38C998"
    if val_status == "blocked" or status in ("requires_attention", "execution_failed"):
        return "#F16D75"
    if val_status == "warning" or status == "paused":
        return "#F0AD55"
    if status == "ready":
        return "#38C998"
    if status == "execution_pending":
        return "#60A5FA"
    if status == "cancelled":
        return "#8B95A5"
    return "#7C83FF"


def _status_tint(accent: str, *, light: bool = False) -> str:
    if light:
        mapping = {
            "#F16D75": "#FEF2F2",
            "#DC2626": "#FEF2F2",
            "#F0AD55": "#FFFBEB",
            "#B45309": "#FFFBEB",
            "#38C998": "#ECFDF5",
            "#047857": "#ECFDF5",
            "#60A5FA": "#EFF6FF",
            "#2563EB": "#EFF6FF",
            "#8B95A5": "#F1F5F9",
            "#475569": "#F1F5F9",
            "#7C83FF": "#EEF2FF",
            "#4F46E5": "#EEF2FF",
        }
        return mapping.get(accent, "#EEF2FF")
    mapping = {
        "#F16D75": "#291A20",
        "#F0AD55": "#282115",
        "#38C998": "#152923",
        "#60A5FA": "#182336",
        "#8B95A5": "#1D222B",
        "#7C83FF": "#1E223D",
    }
    return mapping.get(accent, "#1E223D")


def _light_accent_for(accent: str) -> str:
    return {
        "#F16D75": "#DC2626",
        "#F0AD55": "#B45309",
        "#38C998": "#047857",
        "#60A5FA": "#2563EB",
        "#8B95A5": "#475569",
        "#7C83FF": "#4F46E5",
    }.get(accent, "#4F46E5")


class _ElidedLabel(QLabel):
    """Single-line label that elides overflow with '...' without inflating grid column width."""

    def __init__(self, text: str = "", parent=None) -> None:
        super().__init__(parent)
        self._full_text = text
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        super().setText(text)

    def setText(self, text: str) -> None:  # noqa: N802
        self._full_text = text
        self._update_elision()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._update_elision()

    def _update_elision(self) -> None:
        avail = max(12, self.width() - 2)
        fm = QFontMetrics(self.font())
        super().setText(fm.elidedText(self._full_text, Qt.TextElideMode.ElideRight, avail))


class _DraggableEventChip(QFrame):
    clicked = Signal(dict)
    double_clicked = Signal(dict)
    edit_requested = Signal(dict)
    mark_completed_requested = Signal(dict)
    cancel_requested = Signal(dict)
    delete_requested = Signal(dict)

    def __init__(
        self,
        pub: dict[str, Any],
        *,
        compact: bool = True,
        selected: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.pub = pub
        self._compact = compact
        self._drag_start = None
        light = is_light_theme()
        raw_accent = _status_accent(
            str(pub.get("status", "")), str(pub.get("validation_status", ""))
        )
        self._accent = _light_accent_for(raw_accent) if light else raw_accent
        self._tint = _status_tint(raw_accent, light=light)
        self._light = light
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

        local_dt = str(pub.get("intended_local_datetime") or "")
        hhmm = local_dt.split("T")[1][:5] if "T" in local_dt else "--:--"
        title = str(pub.get("title") or pub.get("video_filename") or "Untitled")
        ch = str(pub.get("channel_name") or "")
        st_label = _status_display_label(str(pub.get("status") or ""))
        val_label = str(pub.get("validation_status") or "").upper()

        self.setToolTip(
            f"{title}\nChannel: {ch}\nLocal Time: {local_dt} ({pub.get('timezone', '')})\n"
            f"Status: {st_label} · Validation: {val_label}"
        )

        title_color = "#0F172A" if self._light else "#F1F5F9"
        bot_color = "#475569" if self._light else "#A3B0C2"
        if compact:
            self.setFixedHeight(24)
            lay = QHBoxLayout(self)
            lay.setContentsMargins(6, 2, 6, 2)
            lay.setSpacing(5)
            time_lbl = QLabel(hhmm)
            time_lbl.setStyleSheet(
                f"font-size: 11px; font-weight: 700; color: {self._accent}; border: none; background: transparent;"
            )
            time_lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
            title_lbl = _ElidedLabel(title)
            title_lbl.setStyleSheet(
                f"font-size: 11px; font-weight: 500; color: {title_color}; border: none; background: transparent;"
            )
            lay.addWidget(time_lbl)
            lay.addWidget(title_lbl, 1)
        else:
            lay = QVBoxLayout(self)
            lay.setContentsMargins(8, 5, 8, 5)
            lay.setSpacing(2)
            top = _ElidedLabel(f"{hhmm}  {title}")
            top.setStyleSheet(
                f"font-size: 12px; font-weight: 600; color: {title_color}; border: none; background: transparent;"
            )
            bot = _ElidedLabel(f"{ch} · {st_label}")
            bot.setStyleSheet(
                f"font-size: 11px; color: {bot_color}; border: none; background: transparent;"
            )
            lay.addWidget(top)
            lay.addWidget(bot)

        self.set_selected(selected)

    def set_selected(self, selected: bool) -> None:
        if self._light:
            if selected:
                self.setStyleSheet(
                    f"QFrame {{ background: #E0E7FF; border: 1px solid #4F46E5; "
                    f"border-left: 3px solid {self._accent}; border-radius: 5px; }}"
                )
            else:
                self.setStyleSheet(
                    f"QFrame {{ background: {self._tint}; border: 1px solid #CBD5E1; "
                    f"border-left: 3px solid {self._accent}; border-radius: 5px; }}"
                    f"QFrame:hover {{ background: #E2E8F0; border-color: #94A3B8; }}"
                )
            return
        if selected:
            self.setStyleSheet(
                f"QFrame {{ background: #242A4A; border: 1px solid #7C83FF; "
                f"border-left: 3px solid {self._accent}; border-radius: 5px; }}"
            )
        else:
            self.setStyleSheet(
                f"QFrame {{ background: {self._tint}; border: 1px solid #2A3342; "
                f"border-left: 3px solid {self._accent}; border-radius: 5px; }}"
                f"QFrame:hover {{ background: #262E3D; border-color: #424E63; }}"
            )

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start = event.position().toPoint()
            self.clicked.emit(self.pub)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_start is None:
            return
        if (event.position().toPoint() - self._drag_start).manhattanLength() < 8:
            return
        drag = QDrag(self)
        mime = QMimeData()
        local_dt = str(self.pub.get("intended_local_datetime") or "")
        hhmm = local_dt.split("T")[1][:5] if "T" in local_dt else "12:00"
        payload = json.dumps(
            {
                "id": self.pub["id"],
                "time_hhmm": hhmm,
                "timezone": self.pub.get("timezone", "UTC"),
            }
        ).encode("utf-8")
        mime.setData(MIME_PUB_TYPE, payload)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.MoveAction)
        self._drag_start = None

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit(self.pub)
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        self.clicked.emit(self.pub)
        menu = QMenu(self)
        act_mark_done = None
        if _can_manually_mark_completed(self.pub):
            act_mark_done = menu.addAction(tr("Mark as Completed…"))
            menu.addSeparator()
        act_edit = menu.addAction("Edit Content & Schedule…")
        act_cancel = menu.addAction("Cancel Publication")
        menu.addSeparator()
        act_delete = menu.addAction("Delete from Calendar")
        chosen = menu.exec(event.globalPos())
        if act_mark_done is not None and chosen == act_mark_done:
            self.mark_completed_requested.emit(self.pub)
        elif chosen == act_edit:
            self.edit_requested.emit(self.pub)
        elif chosen == act_cancel:
            self.cancel_requested.emit(self.pub)
        elif chosen == act_delete:
            self.delete_requested.emit(self.pub)


class _DayOverflowDialog(QDialog):
    """Modal popover listing all scheduled publications for a busy day (Google Calendar '+N more' UX)."""

    publication_selected = Signal(dict)
    publication_edit_requested = Signal(dict)
    open_day_requested = Signal(str)

    def __init__(self, day_ymd: str, pubs: list[dict[str, Any]], parent=None) -> None:
        super().__init__(parent)
        self._day_ymd = day_ymd
        self.setWindowTitle(f"Publications on {day_ymd}")
        self.resize(420, 380)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        hdr = QHBoxLayout()
        ttl = QLabel(f"{day_ymd} · {len(pubs)} scheduled")
        ttl.setStyleSheet("font-size: 14px; font-weight: 700; color: #F1F5F9;")
        day_btn = QPushButton("Open Day View")
        day_btn.clicked.connect(self._open_day)
        hdr.addWidget(ttl, 1)
        hdr.addWidget(day_btn)
        lay.addLayout(hdr)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        host = QWidget()
        hlay = QVBoxLayout(host)
        hlay.setContentsMargins(0, 0, 4, 0)
        hlay.setSpacing(6)
        for pub in pubs:
            chip = _DraggableEventChip(pub, compact=False)
            chip.clicked.connect(lambda p: self.publication_selected.emit(p))
            chip.double_clicked.connect(lambda p: (self.publication_edit_requested.emit(p), self.accept()))
            hlay.addWidget(chip)
        hlay.addStretch(1)
        scroll.setWidget(host)
        lay.addWidget(scroll, 1)

        close_row = QHBoxLayout()
        close_row.addStretch(1)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        close_row.addWidget(close_btn)
        lay.addLayout(close_row)

    def _open_day(self) -> None:
        self.open_day_requested.emit(self._day_ymd)
        self.accept()


class _CalendarDropCell(QFrame):
    publication_dropped = Signal(str, str, str)  # pub_id, target_ymd, target_hhmm
    overflow_requested = Signal(str, list)  # day_ymd, all_pubs

    def __init__(
        self,
        day_ymd: str,
        day_label: str,
        *,
        is_current_month: bool = True,
        is_today: bool = False,
        default_hhmm: str | None = None,
        show_header: bool = True,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("CalDayCell")
        self.setProperty("outside", not is_current_month)
        self.setProperty("today", is_today)
        self.setProperty("dragOver", False)
        self.day_ymd = day_ymd
        self._default_hhmm = default_hhmm
        self._pubs: list[dict[str, Any]] = []
        self.setAcceptDrops(True)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(6, 5, 6, 5)
        self._layout.setSpacing(4)

        if show_header:
            hdr = QHBoxLayout()
            hdr.setContentsMargins(0, 0, 0, 0)
            hdr.setSpacing(4)
            lbl = QLabel(day_label)
            light = is_light_theme()
            if is_today:
                pill_bg = "#4F46E5" if light else "#7C83FF"
                lbl.setStyleSheet(
                    f"background-color: {pill_bg}; color: #FFFFFF; border-radius: 10px; "
                    "padding: 1px 7px; font-size: 11px; font-weight: 700;"
                )
            else:
                color = (
                    ("#1E293B" if is_current_month else "#94A3B8")
                    if light
                    else ("#E2E8F0" if is_current_month else "#596477")
                )
                lbl.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {color};")

            hdr.addWidget(lbl)
            hdr.addStretch(1)
            self._layout.addLayout(hdr)

        self._chips_layout = QVBoxLayout()
        self._chips_layout.setContentsMargins(0, 0, 0, 0)
        self._chips_layout.setSpacing(3)
        self._layout.addLayout(self._chips_layout)
        self._layout.addStretch(1)

    def add_chip(self, chip: _DraggableEventChip) -> None:
        self._chips_layout.addWidget(chip)

    def set_overflow(self, total_pubs: list[dict[str, Any]], hidden_count: int) -> None:
        self._pubs = total_pubs
        if hidden_count > 0:
            more_btn = QPushButton(f"+{hidden_count} more")
            more_btn.setObjectName("CalMoreBtn")
            more_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            more_btn.clicked.connect(lambda: self.overflow_requested.emit(self.day_ymd, self._pubs))
            self._chips_layout.addWidget(more_btn)

    def _set_drag_over(self, active: bool) -> None:
        self.setProperty("dragOver", active)
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasFormat(MIME_PUB_TYPE):
            event.acceptProposedAction()
            self._set_drag_over(True)

    def dragLeaveEvent(self, _event) -> None:  # noqa: N802
        self._set_drag_over(False)

    def dropEvent(self, event) -> None:  # noqa: N802
        self._set_drag_over(False)
        if not event.mimeData().hasFormat(MIME_PUB_TYPE):
            return
        raw = bytes(event.mimeData().data(MIME_PUB_TYPE)).decode("utf-8")
        data = json.loads(raw)
        hhmm = self._default_hhmm or str(data.get("time_hhmm") or "12:00")
        event.acceptProposedAction()
        self.publication_dropped.emit(str(data["id"]), self.day_ymd, hhmm)


class PublishingCalendarPage(QWidget):
    """Google Calendar-inspired Publishing Calendar unified with Quick Upload V3."""

    open_page_requested = Signal(str)

    def __init__(self, core: CoreClient, notify_fn, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("PublishingCalendarPage")
        self._core = core
        self._notify = notify_fn
        self._anchor_date = date.today()
        self._view_mode = "month"  # month | week | day | list
        self._publications: list[dict[str, Any]] = []
        self._channels: list[dict[str, Any]] = []
        self._videos: list[dict[str, Any]] = []
        self._profiles_by_ch: dict[str, dict[str, Any]] = {}
        self._selected_pub: dict[str, Any] | None = None
        self._chips_by_pub_id: dict[str, list[_DraggableEventChip]] = {}
        self._theme_dirty = False

        self._build_ui()
        self.set_view_mode("month")

    def refresh_theme(self) -> None:
        if self.isVisible():
            self._theme_dirty = False
            self._render_current_view()
        else:
            self._theme_dirty = True

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self._theme_dirty:
            self._theme_dirty = False
            self._render_current_view()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 1. Unified Application Header Bar
        hdr_bar = QFrame()
        hdr_bar.setObjectName("CalHeaderBar")
        hdr_lay = QHBoxLayout(hdr_bar)
        hdr_lay.setContentsMargins(20, 11, 20, 11)
        hdr_lay.setSpacing(12)

        tbox = QVBoxLayout()
        tbox.setSpacing(2)
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(10)
        title = QLabel("Publishing Calendar")
        title.setObjectName("PageTitle")
        title_row.addWidget(make_page_title_icon("calendar"), 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addWidget(title)
        title_row.addStretch(1)
        sub = QLabel(
            "Plan and reschedule multi-channel uploads · Scheduled tasks run locally while BatchPilot is open"
        )
        sub.setObjectName("PageSubtitle")
        sub.setToolTip(
            "Local Scheduler Notice: Scheduled tasks run locally while BatchPilot is open and your computer is powered on and awake. "
            "Use Batch Upload or Upload Queue to submit scheduled videos to YouTube Studio."
        )
        tbox.addLayout(title_row)
        tbox.addWidget(sub)
        hdr_lay.addLayout(tbox, 1)

        root.addWidget(hdr_bar)

        # 2. Google Calendar-style Navigation Toolbar
        nav_bar = QFrame()
        nav_bar.setObjectName("CalToolbarBar")
        tb = QHBoxLayout(nav_bar)
        tb.setContentsMargins(20, 8, 20, 8)
        tb.setSpacing(8)

        self.today_btn = QPushButton("Today")
        self.today_btn.setObjectName("SecondaryButton")
        self.today_btn.setToolTip("Jump to today's date")
        self.today_btn.clicked.connect(self._go_today)

        self.prev_btn = QPushButton()
        self.prev_btn.setObjectName("IconToolBtn")
        self.prev_btn.setIcon(make_icon("chevron_left", "#CBD5E1", 14))
        self.prev_btn.setToolTip("Previous period")
        self.prev_btn.setAccessibleName("Previous")
        self.prev_btn.clicked.connect(self._go_prev)

        self.next_btn = QPushButton()
        self.next_btn.setObjectName("IconToolBtn")
        self.next_btn.setIcon(make_icon("chevron_right", "#CBD5E1", 14))
        self.next_btn.setToolTip("Next period")
        self.next_btn.setAccessibleName("Next")
        self.next_btn.clicked.connect(self._go_next)

        self.period_lbl = QLabel("")
        self.period_lbl.setObjectName("CalPeriodLabel")

        self._summary_chip = QLabel("0 scheduled")
        self._summary_chip.setObjectName("ChipBadge")

        tb.addWidget(self.today_btn)
        tb.addWidget(self.prev_btn)
        tb.addWidget(self.next_btn)
        tb.addWidget(self.period_lbl)
        tb.addWidget(self._summary_chip)
        tb.addStretch(1)

        seg_host = QFrame()
        seg_host.setObjectName("CalViewSegmentHost")
        seg_lay = QHBoxLayout(seg_host)
        seg_lay.setContentsMargins(3, 3, 3, 3)
        seg_lay.setSpacing(2)
        self._mode_buttons: dict[str, QPushButton] = {}
        for mode_key, label in (
            ("month", "Month"),
            ("week", "Week"),
            ("day", "Day"),
            ("list", "List"),
        ):
            btn = QPushButton(label)
            btn.setObjectName("ViewSegBtn")
            btn.setProperty("active", "false")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, mk=mode_key: self.set_view_mode(mk))
            self._mode_buttons[mode_key] = btn
            seg_lay.addWidget(btn)
        tb.addWidget(seg_host)

        tb.addWidget(make_vdivider())
        self._inspector_toggle_btn = QPushButton("Details")
        self._inspector_toggle_btn.setObjectName("GhostButton")
        self._inspector_toggle_btn.setIcon(make_icon("info", "#A3B0C2", 14))
        self._inspector_toggle_btn.setToolTip("Show or hide Publication Inspector drawer")
        self._inspector_toggle_btn.clicked.connect(self._toggle_inspector_drawer)
        tb.addWidget(self._inspector_toggle_btn)
        root.addWidget(nav_bar)

        # 3. Slim Search & Filter Strip
        flt_bar = QFrame()
        flt_bar.setObjectName("CalFilterBar")
        flt = QHBoxLayout(flt_bar)
        flt.setContentsMargins(20, 6, 20, 6)
        flt.setSpacing(8)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search title or filename…")
        self.search_edit.setMinimumWidth(180)
        self.search_edit.setMaximumWidth(260)
        self.search_edit.returnPressed.connect(self._load_publications)
        flt.addWidget(self.search_edit)

        self.channel_filter = QComboBox()
        self.channel_filter.setMinimumWidth(145)
        self.channel_filter.addItem("All Channels", None)
        self.channel_filter.currentIndexChanged.connect(self._on_filter_changed)
        flt.addWidget(self.channel_filter)

        self.status_filter = QComboBox()
        self.status_filter.setMinimumWidth(135)
        self.status_filter.addItem("All Statuses", None)
        for st in (
            "scheduled",
            "ready",
            "handed_off",
            "requires_attention",
            "paused",
            "execution_pending",
            "execution_failed",
            "cancelled",
        ):
            self.status_filter.addItem(_status_display_label(st), st)
        self.status_filter.currentIndexChanged.connect(self._on_filter_changed)
        flt.addWidget(self.status_filter)

        self.desc_filter = QComboBox()
        self.desc_filter.setMinimumWidth(135)
        self.desc_filter.addItem("Any Description", None)
        for ds in ("approved", "draft", "not_generated", "needs_review"):
            self.desc_filter.addItem(f"Desc: {ds.replace('_', ' ').title()}", ds)
        self.desc_filter.currentIndexChanged.connect(self._on_filter_changed)
        flt.addWidget(self.desc_filter)

        self._clear_filters_btn = QPushButton("Clear Filters")
        self._clear_filters_btn.setObjectName("GhostButton")
        self._clear_filters_btn.setVisible(False)
        self._clear_filters_btn.clicked.connect(self._clear_filters)
        flt.addWidget(self._clear_filters_btn)

        flt.addStretch(1)

        ref_btn = QPushButton("Refresh")
        ref_btn.setObjectName("SecondaryButton")
        ref_btn.setIcon(make_icon("refresh", "#CBD5E1", 13))
        ref_btn.clicked.connect(self.refresh)
        flt.addWidget(ref_btn)
        root.addWidget(flt_bar)

        # 4. Full-Width Calendar Canvas + Contextual Slide-Out Publication Inspector Drawer
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("CalMainSplitter")
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(4)
        self._splitter = splitter

        self.view_stack = QStackedWidget()

        # Page 0: Month View (Pinned Mon-Sun header + Equal-Width 7-col grid, no horizontal scroll)
        month_page = QWidget()
        mp_lay = QVBoxLayout(month_page)
        mp_lay.setContentsMargins(0, 0, 0, 0)
        mp_lay.setSpacing(0)

        wk_hdr = QFrame()
        wk_hdr.setObjectName("CalWeekdayHeader")
        wk_lay = QGridLayout(wk_hdr)
        wk_lay.setContentsMargins(12, 6, 12, 6)
        wk_lay.setSpacing(6)
        for col, name in enumerate(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]):
            h = QLabel(name)
            h.setAlignment(Qt.AlignmentFlag.AlignCenter)
            h.setStyleSheet("font-size: 11px; font-weight: 700; color: #8B95A5;")
            wk_lay.addWidget(h, 0, col)
            wk_lay.setColumnStretch(col, 1)
        mp_lay.addWidget(wk_hdr)

        self.month_scroll = QScrollArea()
        self.month_scroll.setWidgetResizable(True)
        self.month_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.month_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.month_container = QWidget()
        self.month_container.setObjectName("CalScrollHost")
        self.month_grid = QGridLayout(self.month_container)
        self.month_grid.setContentsMargins(12, 8, 12, 12)
        self.month_grid.setSpacing(6)
        for col in range(7):
            self.month_grid.setColumnStretch(col, 1)
        self.month_scroll.setWidget(self.month_container)
        mp_lay.addWidget(self.month_scroll, 1)
        self.view_stack.addWidget(month_page)

        # Page 1: Week View (7 equal columns, zero horizontal scroll)
        self.week_scroll = QScrollArea()
        self.week_scroll.setWidgetResizable(True)
        self.week_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.week_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.week_container = QWidget()
        self.week_container.setObjectName("CalScrollHost")
        self.week_grid = QGridLayout(self.week_container)
        self.week_grid.setContentsMargins(12, 10, 12, 12)
        self.week_grid.setSpacing(6)
        for col in range(7):
            self.week_grid.setColumnStretch(col, 1)
        self.week_scroll.setWidget(self.week_container)
        self.view_stack.addWidget(self.week_scroll)

        # Page 2: Day Timeline View
        self.day_scroll = QScrollArea()
        self.day_scroll.setWidgetResizable(True)
        self.day_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.day_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.day_container = QWidget()
        self.day_container.setObjectName("CalScrollHost")
        self.day_layout = QVBoxLayout(self.day_container)
        self.day_layout.setContentsMargins(16, 12, 16, 12)
        self.day_layout.setSpacing(6)
        self.day_scroll.setWidget(self.day_container)
        self.view_stack.addWidget(self.day_scroll)

        # Page 3: List Table View
        list_wrap = QWidget()
        lw_lay = QVBoxLayout(list_wrap)
        lw_lay.setContentsMargins(16, 12, 16, 12)
        self.list_table = QTableWidget(0, 7)
        self.list_table.setObjectName("CalendarListTable")
        self.list_table.setShowGrid(False)
        self.list_table.setAlternatingRowColors(True)
        self.list_table.setHorizontalHeaderLabels(
            ["Local Time", "Timezone", "Channel", "Title / Video", "Description", "Validation", "Status"]
        )
        self.list_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.list_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.list_table.verticalHeader().setVisible(False)
        self.list_table.verticalHeader().setDefaultSectionSize(42)
        lh = self.list_table.horizontalHeader()
        lh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        lh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        lh.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        lh.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        lh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        lh.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        lh.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        lh.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        self.list_table.setColumnWidth(0, 152)
        self.list_table.setColumnWidth(1, 145)
        self.list_table.setColumnWidth(2, 165)
        self.list_table.setColumnWidth(4, 134)
        self.list_table.setColumnWidth(5, 112)
        self.list_table.setColumnWidth(6, 158)
        self.list_table.itemSelectionChanged.connect(self._on_list_selection)
        self.list_table.doubleClicked.connect(lambda _idx: self._edit_selected())
        self.list_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list_table.customContextMenuRequested.connect(self._on_list_context_menu)
        lw_lay.addWidget(self.list_table)
        self.view_stack.addWidget(list_wrap)

        splitter.addWidget(self.view_stack)

        # Contextual Right Details Drawer (Hidden by default until an event is selected)
        details = QFrame()
        details.setObjectName("CalInspectorDrawer")
        details.setMinimumWidth(295)
        details.setMaximumWidth(350)
        self._inspector_drawer = details

        d_scroll = QScrollArea(details)
        d_scroll.setWidgetResizable(True)
        d_scroll.setFrameShape(QFrame.Shape.NoFrame)
        d_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        drawer_outer = QVBoxLayout(details)
        drawer_outer.setContentsMargins(0, 0, 0, 0)
        drawer_outer.addWidget(d_scroll)

        d_host = QWidget()
        d_host.setObjectName("TransparentHost")
        dlay = QVBoxLayout(d_host)
        dlay.setContentsMargins(14, 14, 14, 14)
        dlay.setSpacing(10)

        dhdr = QHBoxLayout()
        dtitle = QLabel("Publication Details")
        dtitle.setObjectName("SectionTitle")
        close_btn = QPushButton()
        close_btn.setObjectName("GhostButton")
        close_btn.setIcon(make_icon("close", "#A3B0C2", 12))
        close_btn.setFixedSize(26, 26)
        close_btn.setToolTip("Close Inspector drawer (Esc)")
        close_btn.clicked.connect(self._close_inspector_drawer)
        dhdr.addWidget(dtitle, 1)
        dhdr.addWidget(close_btn)
        dlay.addLayout(dhdr)

        self.det_title = QLabel("Select a scheduled item")
        self.det_title.setWordWrap(True)
        self.det_title.setObjectName("CalDetailTitle")
        dlay.addWidget(self.det_title)

        self.det_badge_row = QHBoxLayout()
        self.det_badge_row.setSpacing(6)
        self.det_status_badge = StatusBadge("—", "draft")
        self.det_val_badge = StatusBadge("—", "draft")
        self.det_badge_row.addWidget(self.det_status_badge)
        self.det_badge_row.addWidget(self.det_val_badge)
        self.det_badge_row.addStretch(1)
        dlay.addLayout(self.det_badge_row)

        meta_card = QFrame()
        meta_card.setObjectName("SubtleGroup")
        mc_lay = QVBoxLayout(meta_card)
        mc_lay.setContentsMargins(10, 8, 10, 8)
        self.det_meta = QLabel("Click any event pill on the calendar to inspect or edit it.")
        self.det_meta.setWordWrap(True)
        self.det_meta.setStyleSheet("font-size: 12px; color: #A3B0C2; line-height: 1.4;")
        mc_lay.addWidget(self.det_meta)
        dlay.addWidget(meta_card)

        iss_card = QFrame()
        iss_card.setObjectName("SubtleGroup")
        ic_lay = QVBoxLayout(iss_card)
        ic_lay.setContentsMargins(10, 8, 10, 8)
        ic_lay.setSpacing(4)
        iss_hdr = QLabel("Validation & Conflicts")
        iss_hdr.setObjectName("FieldLabel")
        self.det_issues = QLabel("")
        self.det_issues.setWordWrap(True)
        self.det_issues.setStyleSheet("font-size: 11px; color: #F16D75;")
        ic_lay.addWidget(iss_hdr)
        ic_lay.addWidget(self.det_issues)
        dlay.addWidget(iss_card)

        # Hierarchical Inspector Actions
        self.btn_mark_completed = QPushButton("Mark as Completed")
        self.btn_mark_completed.setObjectName("PrimaryButton")
        self.btn_mark_completed.setIcon(make_icon("check", "#FFFFFF", 13))
        self.btn_mark_completed.setToolTip(
            "After manually confirming/publishing this uploaded video in YouTube Studio, mark it as Completed."
        )
        self.btn_mark_completed.clicked.connect(self._mark_selected_completed)
        self.btn_mark_completed.setVisible(False)
        dlay.addWidget(self.btn_mark_completed)

        self.btn_edit = QPushButton("Edit Content / Time")
        self.btn_edit.setObjectName("PrimaryButton")
        self.btn_edit.setIcon(make_icon("rename", "#FFFFFF", 13))
        self.btn_edit.clicked.connect(self._edit_selected)
        dlay.addWidget(self.btn_edit)

        self.btn_resolve = QPushButton("Resolve Conflicts")
        self.btn_resolve.setObjectName("SecondaryButton")
        self.btn_resolve.clicked.connect(self._resolve_selected)
        dlay.addWidget(self.btn_resolve)

        act_grid = QGridLayout()
        act_grid.setContentsMargins(0, 0, 0, 0)
        act_grid.setSpacing(6)
        self.btn_validate = QPushButton("Re-Validate")
        self.btn_validate.setObjectName("SecondaryButton")
        self.btn_dup = QPushButton("Duplicate")
        self.btn_dup.setObjectName("SecondaryButton")
        self.btn_pause = QPushButton("Pause")
        self.btn_pause.setObjectName("SecondaryButton")
        self.btn_resume = QPushButton("Resume")
        self.btn_resume.setObjectName("SecondaryButton")
        self.btn_open_desc = QPushButton("Open Description")
        self.btn_open_desc.setObjectName("SecondaryButton")

        self.btn_validate.clicked.connect(self._validate_selected)
        self.btn_dup.clicked.connect(self._duplicate_selected)
        self.btn_pause.clicked.connect(lambda: self._transition_selected("PAUSE_SCHEDULED_PUBLICATION"))
        self.btn_resume.clicked.connect(lambda: self._transition_selected("RESUME_SCHEDULED_PUBLICATION"))
        self.btn_open_desc.clicked.connect(lambda: self.open_page_requested.emit("descriptions"))

        act_grid.addWidget(self.btn_validate, 0, 0)
        act_grid.addWidget(self.btn_dup, 0, 1)
        act_grid.addWidget(self.btn_pause, 1, 0)
        act_grid.addWidget(self.btn_resume, 1, 1)
        act_grid.addWidget(self.btn_open_desc, 2, 0, 1, 2)
        dlay.addLayout(act_grid)

        div = QFrame()
        div.setObjectName("CalDivider")
        div.setFixedHeight(1)
        dlay.addWidget(div)

        destr_row = QHBoxLayout()
        destr_row.setSpacing(6)
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.setObjectName("GhostButton")
        self.btn_cancel.clicked.connect(lambda: self._transition_selected("CANCEL_SCHEDULED_PUBLICATION"))
        self.btn_delete = QPushButton("Delete")
        self.btn_delete.setObjectName("DangerButton")
        self.btn_delete.setIcon(make_icon("trash", "#F16D75", 13))
        self.btn_delete.clicked.connect(self._delete_selected)
        destr_row.addWidget(self.btn_cancel, 1)
        destr_row.addWidget(self.btn_delete, 1)
        dlay.addLayout(destr_row)

        dlay.addStretch(1)
        d_scroll.setWidget(d_host)

        details.setVisible(False)
        splitter.addWidget(details)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        root.addWidget(splitter, 1)

    def _toggle_inspector_drawer(self) -> None:
        self._inspector_drawer.setVisible(not self._inspector_drawer.isVisible())

    def _close_inspector_drawer(self) -> None:
        self._inspector_drawer.setVisible(False)

    def _on_filter_changed(self) -> None:
        has_filter = bool(
            self.channel_filter.currentData()
            or self.status_filter.currentData()
            or self.desc_filter.currentData()
            or self.search_edit.text().strip()
        )
        self._clear_filters_btn.setVisible(has_filter)
        self._load_publications()

    def _clear_filters(self) -> None:
        self.search_edit.clear()
        for cb in (self.channel_filter, self.status_filter, self.desc_filter):
            cb.blockSignals(True)
            cb.setCurrentIndex(0)
            cb.blockSignals(False)
        self._clear_filters_btn.setVisible(False)
        self._load_publications()

    def set_view_mode(self, mode: str) -> None:
        self._view_mode = mode
        idx_map = {"month": 0, "week": 1, "day": 2, "list": 3}
        self.view_stack.setCurrentIndex(idx_map.get(mode, 0))
        for k, btn in self._mode_buttons.items():
            btn.setProperty("active", "true" if k == mode else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._render_current_view()

    def refresh(self) -> None:
        self._core.call_async("LIST_CHANNELS", {}, on_success=self._on_channels_loaded)
        self._core.call_async("LIST_CHANNEL_SCHEDULE_PROFILES", {}, on_success=self._on_profiles_loaded)
        if not self._videos:
            self._core.call_async("LIST_VIDEOS", {"limit": 500, "offset": 0}, on_success=self._on_videos_loaded)
        self._load_publications()

    def _on_channels_loaded(self, res: dict[str, Any]) -> None:
        self._channels = list(res.get("channels") or [])
        cur = self.channel_filter.currentData()
        self.channel_filter.blockSignals(True)
        self.channel_filter.clear()
        self.channel_filter.addItem("All Channels", None)
        for ch in self._channels:
            self.channel_filter.addItem(str(ch.get("name", "")), ch.get("id"))
        if cur:
            idx = self.channel_filter.findData(cur)
            if idx >= 0:
                self.channel_filter.setCurrentIndex(idx)
        self.channel_filter.blockSignals(False)

    def _on_profiles_loaded(self, res: dict[str, Any]) -> None:
        self._profiles_by_ch = {
            str(p["channel_id"]): p for p in (res.get("profiles") or [])
        }

    def _on_videos_loaded(self, res: dict[str, Any]) -> None:
        self._videos = list(res.get("videos") or [])

    def _load_publications(self) -> None:
        payload: dict[str, Any] = {"limit": 500, "offset": 0}
        if self.channel_filter.currentData():
            payload["channel_id"] = self.channel_filter.currentData()
        if self.status_filter.currentData():
            payload["status"] = self.status_filter.currentData()
        if self.desc_filter.currentData():
            payload["description_status"] = self.desc_filter.currentData()
        q = self.search_edit.text().strip()
        if q:
            payload["search"] = q

        self._clear_filters_btn.setVisible(
            bool(
                self.channel_filter.currentData()
                or self.status_filter.currentData()
                or self.desc_filter.currentData()
                or q
            )
        )

        self._core.call_async(
            "GET_CALENDAR_EVENTS",
            payload,
            on_success=self._on_publications_loaded,
            on_error=lambda err: self._notify(f"Failed loading calendar events: {err}", True),
        )

    def _on_publications_loaded(self, res: dict[str, Any]) -> None:
        self._publications = list(res.get("publications") or [])
        self._summary_chip.setText(tr(f"{len(self._publications)} scheduled"))
        self._render_current_view()
        if self._selected_pub:
            match = next((p for p in self._publications if p["id"] == self._selected_pub["id"]), None)
            if match:
                self._select_publication(match)

    def _go_prev(self) -> None:
        if self._view_mode == "month":
            first = self._anchor_date.replace(day=1)
            self._anchor_date = (first - timedelta(days=1)).replace(day=1)
        elif self._view_mode == "week":
            self._anchor_date -= timedelta(days=7)
        else:
            self._anchor_date -= timedelta(days=1)
        self._render_current_view()

    def _go_today(self) -> None:
        self._anchor_date = date.today()
        self._render_current_view()

    def _go_next(self) -> None:
        if self._view_mode == "month":
            last_day = calendar.monthrange(self._anchor_date.year, self._anchor_date.month)[1]
            self._anchor_date = self._anchor_date.replace(day=last_day) + timedelta(days=1)
        elif self._view_mode == "week":
            self._anchor_date += timedelta(days=7)
        else:
            self._anchor_date += timedelta(days=1)
        self._render_current_view()

    def _pubs_by_local_date(self) -> dict[str, list[dict[str, Any]]]:
        grouped: dict[str, list[dict[str, Any]]] = {}
        for p in self._publications:
            dt = str(p.get("intended_local_datetime") or "")
            ymd = dt.split("T")[0] if "T" in dt else str(p.get("scheduled_at_utc", ""))[:10]
            grouped.setdefault(ymd, []).append(p)
        return grouped

    def _clear_layout(self, lay) -> None:
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _render_current_view(self, *, force_rebuild: bool = False) -> None:
        render_fp = (
            self._view_mode,
            self._anchor_date.isoformat(),
            bool(is_light_theme()),
            get_language(),
            str(self._selected_pub["id"]) if self._selected_pub else "",
            tuple(
                (
                    str(p.get("id") or ""),
                    str(p.get("title") or ""),
                    str(p.get("status") or ""),
                    str(p.get("scheduled_at_utc") or ""),
                    str(p.get("local_datetime") or ""),
                    str(p.get("channel_id") or ""),
                    str(p.get("channel_name") or ""),
                    str(p.get("validation_status") or ""),
                    int(p.get("conflict_count") or 0),
                )
                for p in self._publications
            ),
        )
        if not force_rebuild and render_fp == getattr(self, "_last_cal_render_fp", None):
            return
        self._last_cal_render_fp = render_fp

        self._chips_by_pub_id.clear()
        if self._view_mode == "month":
            self._render_month_view()
        elif self._view_mode == "week":
            self._render_week_view()
        elif self._view_mode == "day":
            self._render_day_view()
        else:
            self._render_list_view()

    def _render_month_view(self) -> None:
        self.month_container.setUpdatesEnabled(False)
        try:
            self._clear_layout(self.month_grid)
            year, month = self._anchor_date.year, self._anchor_date.month
            self.period_lbl.setText(tr(f"{calendar.month_name[month]} {year}"))

            today_dt = date.today()
            grouped = self._pubs_by_local_date()
            cal = calendar.Calendar(firstweekday=0)
            weeks = cal.monthdatescalendar(year, month)
            sel_id = str(self._selected_pub["id"]) if self._selected_pub else ""

            max_visible = 3
            for row_idx, week in enumerate(weeks):
                self.month_grid.setRowStretch(row_idx, 1)
                for col_idx, day_dt in enumerate(week):
                    ymd = day_dt.isoformat()
                    day_lbl = (
                        f"{calendar.month_abbr[day_dt.month]} {day_dt.day}"
                        if day_dt.day == 1
                        else str(day_dt.day)
                    )
                    cell = _CalendarDropCell(
                        ymd,
                        day_lbl,
                        is_current_month=(day_dt.month == month),
                        is_today=(day_dt == today_dt),
                    )
                    cell.setMinimumHeight(98)
                    cell.publication_dropped.connect(self.move_publication_to_slot)
                    cell.overflow_requested.connect(self._open_day_overflow)

                    day_pubs = grouped.get(ymd, [])
                    for pub in day_pubs[:max_visible]:
                        chip = _DraggableEventChip(
                            pub,
                            compact=True,
                            selected=(str(pub.get("id")) == sel_id),
                        )
                        self._bind_chip(chip)
                        cell.add_chip(chip)
                    if len(day_pubs) > max_visible:
                        cell.set_overflow(day_pubs, len(day_pubs) - max_visible)

                    self.month_grid.addWidget(cell, row_idx, col_idx)
                    cell.show()
            self.month_grid.activate()
            self.month_container.updateGeometry()
        finally:
            self.month_container.setUpdatesEnabled(True)

    def _render_week_view(self) -> None:
        self.week_container.setUpdatesEnabled(False)
        try:
            self._clear_layout(self.week_grid)
            monday = self._anchor_date - timedelta(days=self._anchor_date.weekday())
            sunday = monday + timedelta(days=6)
            self.period_lbl.setText(f"{monday.strftime('%b %d')} – {sunday.strftime('%b %d, %Y')}")
            today_dt = date.today()
            grouped = self._pubs_by_local_date()
            sel_id = str(self._selected_pub["id"]) if self._selected_pub else ""

            for col in range(7):
                d = monday + timedelta(days=col)
                ymd = d.isoformat()
                cell = _CalendarDropCell(
                    ymd,
                    d.strftime("%a %d"),
                    is_current_month=True,
                    is_today=(d == today_dt),
                )
                cell.setMinimumHeight(460)
                cell.publication_dropped.connect(self.move_publication_to_slot)
                for pub in grouped.get(ymd, []):
                    chip = _DraggableEventChip(
                        pub,
                        compact=False,
                        selected=(str(pub.get("id")) == sel_id),
                    )
                    self._bind_chip(chip)
                    cell.add_chip(chip)
                self.week_grid.addWidget(cell, 0, col)
                cell.show()
            self.week_grid.activate()
            self.week_container.updateGeometry()
        finally:
            self.week_container.setUpdatesEnabled(True)

    def _render_day_view(self) -> None:
        self.day_container.setUpdatesEnabled(False)
        try:
            self._clear_layout(self.day_layout)
            ymd = self._anchor_date.isoformat()
            self.period_lbl.setText(self._anchor_date.strftime("%A, %b %d, %Y"))
            grouped = self._pubs_by_local_date()
            day_pubs = grouped.get(ymd, [])
            sel_id = str(self._selected_pub["id"]) if self._selected_pub else ""

            bands = [(0, 6), (6, 9), (9, 12), (12, 15), (15, 18), (18, 21), (21, 24)]
            for start_h, end_h in bands:
                hhmm = f"{start_h:02d}:00"
                row_w = QWidget()
                row_lay = QHBoxLayout(row_w)
                row_lay.setContentsMargins(0, 0, 0, 0)
                row_lay.setSpacing(10)

                gutter = QLabel(f"{start_h:02d}:00 – {end_h - 1:02d}:59")
                gutter.setFixedWidth(94)
                gutter.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
                gutter.setStyleSheet("font-size: 11px; font-weight: 600; color: #8B95A5; padding-top: 8px;")
                row_lay.addWidget(gutter)

                cell = _CalendarDropCell(
                    ymd,
                    hhmm,
                    is_current_month=True,
                    default_hhmm=hhmm,
                    show_header=False,
                )
                cell.setMinimumHeight(68)
                cell.publication_dropped.connect(self.move_publication_to_slot)
                for pub in day_pubs:
                    dt = str(pub.get("intended_local_datetime") or "")
                    try:
                        pub_h = int(dt.split("T")[1].split(":")[0])
                    except Exception:
                        pub_h = 12
                    if start_h <= pub_h < end_h:
                        chip = _DraggableEventChip(
                            pub,
                            compact=False,
                            selected=(str(pub.get("id")) == sel_id),
                        )
                        self._bind_chip(chip)
                        cell.add_chip(chip)
                row_lay.addWidget(cell, 1)
                self.day_layout.addWidget(row_w)
                row_w.show()
            self.day_layout.addStretch(1)
            self.day_layout.activate()
            self.day_container.updateGeometry()
        finally:
            self.day_container.setUpdatesEnabled(True)

    def _render_list_view(self) -> None:
        self.period_lbl.setText(tr(f"Schedule List ({len(self._publications)})"))
        self.list_table.setRowCount(0)
        self.list_table.setRowCount(len(self._publications))
        for r, p in enumerate(self._publications):
            self.list_table.setItem(r, 0, QTableWidgetItem(str(p.get("intended_local_datetime", ""))))
            self.list_table.setItem(r, 1, QTableWidgetItem(str(p.get("timezone", ""))))
            self.list_table.setItem(r, 2, QTableWidgetItem(str(p.get("channel_name", ""))))
            self.list_table.setItem(
                r, 3, QTableWidgetItem(str(p.get("title") or p.get("video_filename", "")))
            )
            ds = str(p.get("description_status", "not_generated"))
            self.list_table.setCellWidget(r, 4, self._wrap_badge(ds.replace("_", " ").title(), ds))
            st = str(p.get("status", "scheduled"))
            vs = str(p.get("validation_status", "warning"))
            if st == "handed_off" and vs == "warning":
                vs = "pass"
            self.list_table.setCellWidget(r, 5, self._wrap_badge(vs.upper(), vs))
            self.list_table.setCellWidget(r, 6, self._wrap_badge(_status_display_label(st), st))

    @staticmethod
    def _wrap_badge(text: str, status_key: str) -> QWidget:
        wrap = QWidget()
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(StatusBadge(text, status_key))
        return wrap

    def _open_day_overflow(self, day_ymd: str, pubs: list[dict[str, Any]]) -> None:
        dlg = _DayOverflowDialog(day_ymd, pubs, parent=self)
        dlg.publication_selected.connect(self._select_publication)
        dlg.publication_edit_requested.connect(self._edit_publication)
        dlg.open_day_requested.connect(self._jump_to_day_view)
        dlg.exec()

    def _jump_to_day_view(self, day_ymd: str) -> None:
        try:
            self._anchor_date = date.fromisoformat(day_ymd)
        except Exception:
            pass
        self.set_view_mode("day")

    def _on_list_selection(self) -> None:
        row = self.list_table.currentRow()
        if 0 <= row < len(self._publications):
            self._select_publication(self._publications[row])

    def _select_publication(self, pub: dict[str, Any]) -> None:
        self._selected_pub = pub
        self._inspector_drawer.setVisible(True)

        sel_id = str(pub.get("id") or "")
        for pid, chips in self._chips_by_pub_id.items():
            for chip in chips:
                try:
                    chip.set_selected(pid == sel_id)
                except RuntimeError:
                    pass

        self.det_title.setText(str(pub.get("title") or pub.get("video_filename") or ""))
        dst_line = (
            f"\nDST Note: {pub['dst_resolution_note']}" if pub.get("dst_resolution_note") else ""
        )
        yt_url = str(pub.get("youtube_video_url") or "").strip()
        yt_line = f"\nYouTube URL: {yt_url}" if yt_url else ""
        self.det_meta.setText(
            tr(
                f"Video: {pub.get('video_filename', '')}\n"
                f"Channel: {pub.get('channel_name', '')}\n"
                f"Local: {pub.get('intended_local_datetime', '')} ({pub.get('timezone', '')})\n"
                f"UTC: {pub.get('scheduled_at_utc', '')}\n"
                f"Visibility: {pub.get('visibility', '')} · Mode: {pub.get('publishing_mode', '')}\n"
                f"Description: {pub.get('description_status', '')}{yt_line}{dst_line}"
            )
        )
        st = str(pub.get("status", "scheduled"))
        vs = str(pub.get("validation_status", "warning"))
        if st == "handed_off" and vs == "warning":
            vs = "pass"
        self.det_status_badge.set_status(_status_display_label(st), st)
        self.det_val_badge.set_status(f"Val: {vs.upper()}", vs)
        self.btn_mark_completed.setVisible(_can_manually_mark_completed(pub))
        self.det_issues.setStyleSheet("font-size: 11px; color: #8B95A5;")
        self.det_issues.setText(tr("Checking validation & conflicts..."))

        if st == "handed_off":
            self.det_issues.setStyleSheet("font-size: 11px; color: #38C998;")
            self.det_issues.setText(tr("Completed · Uploaded and confirmed in YouTube Studio."))
            self.btn_resolve.setEnabled(False)
            return

        self._core.call_async(
            "DETECT_SCHEDULE_CONFLICTS",
            {"publication_id": pub["id"]},
            on_success=self._render_selected_issues,
        )

    def _render_selected_issues(self, res: dict[str, Any]) -> None:
        conflicts = list(res.get("conflicts") or [])
        checks = list(res.get("validations") or [])
        lines = []
        for c in conflicts:
            sev = str(c.get("severity") or "").upper()
            lines.append(f"[{sev}] {c.get('message', '')}")
        for ck in checks:
            sev_low = str(ck.get("severity") or "").lower()
            if sev_low in ("warning", "blocked"):
                msg = f"[{sev_low.upper()}] {ck.get('message', '')}"
                if msg not in lines:
                    lines.append(msg)
        if lines:
            self.det_issues.setStyleSheet("font-size: 11px; color: #F16D75;")
            self.det_issues.setText("\n".join(lines[:6]))
            self.btn_resolve.setEnabled(True)
        else:
            self.det_issues.setStyleSheet("font-size: 11px; color: #38C998;")
            self.det_issues.setText("No active conflicts or validation blockers.")
            self.btn_resolve.setEnabled(True)

    def move_publication_to_slot(self, pub_id: str, target_ymd: str, target_hhmm: str) -> None:
        """Real backend drag-and-drop reschedule via Rust Core MOVE_SCHEDULED_PUBLICATION."""
        local_dt = f"{target_ymd}T{target_hhmm}"
        self._core.call_async(
            "MOVE_SCHEDULED_PUBLICATION",
            {
                "id": pub_id,
                "local_datetime": local_dt,
                "allow_blocked_override": False,
            },
            on_success=lambda res: self._on_move_completed(res, target_ymd),
            on_error=lambda err: self._on_move_blocked(pub_id, target_ymd, str(err)),
        )

    def _on_move_completed(self, res: dict[str, Any], target_ymd: str) -> None:
        pub = res.get("publication") or {}
        val = res.get("validation") or {}
        self._notify(
            f"Rescheduled '{pub.get('title', '')}' to {pub.get('intended_local_datetime', target_ymd)} ({val.get('overall_status', 'ok')})."
        )
        self._load_publications()

    def _on_move_blocked(self, pub_id: str, target_ymd: str, err_msg: str) -> None:
        self._notify(f"Move blocked by validation/conflict: {err_msg}", True)
        self._load_publications()
        dlg = ConflictResolutionDialog(
            self._core,
            [pub_id],
            start_date=target_ymd,
            parent=self,
        )
        if dlg.exec():
            self._load_publications()

    def _open_create_dialog(self, default_date: str | None) -> None:
        if not self._videos or not self._channels:
            self._notify("Import at least one video and create a channel before scheduling.", True)
            return
        dlg = CreateScheduleDialog(
            self._videos,
            self._channels,
            self._profiles_by_ch,
            default_date=default_date,
            parent=self,
            core=self._core,
        )
        if dlg.exec():
            try:
                dlg.save_description_if_modified()
            except Exception as exc:
                self._notify(f"Warning: description update failed: {exc}", True)
            self._core.call_async(
                "CREATE_SCHEDULED_PUBLICATION",
                dlg.payload(),
                on_success=lambda _r: (self._notify("Publication scheduled."), self._load_publications()),
                on_error=lambda err: self._notify(f"Schedule creation failed: {err}", True),
            )

    def _bind_chip(self, chip: _DraggableEventChip) -> None:
        pid = str(chip.pub.get("id") or "")
        self._chips_by_pub_id.setdefault(pid, []).append(chip)
        chip.clicked.connect(self._select_publication)
        chip.double_clicked.connect(self._edit_publication)
        chip.edit_requested.connect(self._edit_publication)
        chip.mark_completed_requested.connect(self._mark_publication_completed)
        chip.cancel_requested.connect(
            lambda pub: self._transition_publication(pub, "CANCEL_SCHEDULED_PUBLICATION")
        )
        chip.delete_requested.connect(self._delete_publication)

    def _on_list_context_menu(self, pos) -> None:
        row = self.list_table.rowAt(pos.y())
        if 0 <= row < len(self._publications):
            pub = self._publications[row]
            self._select_publication(pub)
            menu = QMenu(self)
            act_mark_done = None
            if _can_manually_mark_completed(pub):
                act_mark_done = menu.addAction(tr("Mark as Completed…"))
                menu.addSeparator()
            act_edit = menu.addAction("Edit Content & Schedule…")
            act_cancel = menu.addAction("Cancel Publication")
            menu.addSeparator()
            act_delete = menu.addAction("Delete from Calendar")
            chosen = menu.exec(self.list_table.viewport().mapToGlobal(pos))
            if act_mark_done is not None and chosen == act_mark_done:
                self._mark_publication_completed(pub)
            elif chosen == act_edit:
                self._edit_publication(pub)
            elif chosen == act_cancel:
                self._transition_publication(pub, "CANCEL_SCHEDULED_PUBLICATION")
            elif chosen == act_delete:
                self._delete_publication(pub)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape and self._inspector_drawer.isVisible():
            self._close_inspector_drawer()
            return
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self._selected_pub:
            self._delete_selected()
            return
        super().keyPressEvent(event)

    def _edit_selected(self) -> None:
        if not self._selected_pub:
            self._notify("Select a scheduled publication first.", True)
            return
        self._edit_publication(self._selected_pub)

    def _edit_publication(self, pub: dict[str, Any]) -> None:
        self._select_publication(pub)
        dlg = CreateScheduleDialog(
            self._videos,
            self._channels,
            self._profiles_by_ch,
            publication=pub,
            parent=self,
            core=self._core,
        )
        if dlg.exec():
            try:
                dlg.save_description_if_modified()
            except Exception as exc:
                self._notify(f"Warning: description update failed: {exc}", True)
            self._core.call_async(
                "UPDATE_SCHEDULED_PUBLICATION",
                dlg.payload(),
                on_success=lambda _r: (self._notify("Publication content & schedule updated."), self._load_publications()),
                on_error=lambda err: self._notify(f"Update failed: {err}", True),
            )

    def _validate_selected(self) -> None:
        if not self._selected_pub:
            return
        self._core.call_async(
            "VALIDATE_SCHEDULED_PUBLICATION",
            {"id": self._selected_pub["id"]},
            on_success=lambda res: (
                self._notify(
                    f"Validation completed: {(res.get('validation') or {}).get('overall_status', 'ok').upper()}"
                ),
                self._load_publications(),
            ),
            on_error=lambda err: self._notify(f"Validation failed: {err}", True),
        )

    def _resolve_selected(self) -> None:
        if not self._selected_pub:
            return
        dlg = ConflictResolutionDialog(self._core, [self._selected_pub["id"]], parent=self)
        if dlg.exec():
            self._notify("Conflicts resolved.")
            self._load_publications()

    def _mark_selected_completed(self) -> None:
        if not self._selected_pub:
            return
        self._mark_publication_completed(self._selected_pub)

    def _mark_publication_completed(self, pub: dict[str, Any]) -> None:
        if not _can_manually_mark_completed(pub):
            self._notify(
                "Only uploaded publications in Requires Attention status can be marked as Completed.",
                True,
            )
            return
        title = str(pub.get("title") or pub.get("video_filename") or pub.get("id") or "")
        ans = QMessageBox.question(
            self,
            tr("Confirm Manual Completion"),
            tr(
                f"Have you manually confirmed / published '{title}' in YouTube Studio?\n\n"
                "This will mark this publication and its linked upload task as Completed."
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self._core.call_async(
            "MARK_PUBLICATION_COMPLETED",
            {
                "id": pub["id"],
                "note": "Manually confirmed as completed by user in Publishing Calendar.",
            },
            on_success=lambda _r: (
                self._notify("Publication marked as Completed."),
                self._load_publications(),
            ),
            on_error=lambda err: self._notify(f"Mark completed failed: {err}", True),
        )

    def _transition_selected(self, cmd: str) -> None:
        if not self._selected_pub:
            return
        self._transition_publication(self._selected_pub, cmd)

    def _transition_publication(self, pub: dict[str, Any], cmd: str) -> None:
        self._core.call_async(
            cmd,
            {"id": pub["id"]},
            on_success=lambda _r: (self._notify("Publication state updated."), self._load_publications()),
            on_error=lambda err: self._notify(f"State update failed: {err}", True),
        )

    def _delete_selected(self) -> None:
        if not self._selected_pub:
            self._notify("Select a scheduled publication first.", True)
            return
        self._delete_publication(self._selected_pub)

    def _delete_publication(self, pub: dict[str, Any]) -> None:
        title = str(pub.get("title") or pub.get("video_filename") or pub.get("id") or "")
        ans = QMessageBox.question(
            self,
            tr("Delete Scheduled Publication"),
            tr(
                f"Permanently delete scheduled publication '{title}' from the Publishing Calendar?\n\n"
                "Any linked Upload History record will also be deleted. "
                "Local video files and already uploaded YouTube videos are not deleted."
            ),
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        pub_id = str(pub["id"])
        self._core.call_async(
            "DELETE_SCHEDULED_PUBLICATION",
            {"id": pub_id},
            on_success=lambda r: self._on_publication_deleted(pub_id, title, r),
            on_error=lambda err: self._notify(f"Delete failed: {err}", True),
        )

    def _on_publication_deleted(self, pub_id: str, title: str, res: Any = None) -> None:
        if self._selected_pub and str(self._selected_pub.get("id")) == pub_id:
            self._selected_pub = None
            self.det_title.setText("Select a scheduled item")
            self.det_meta.setText("Click any event pill on the calendar to inspect or edit it.")
            self.det_issues.setText("")
            self.det_status_badge.set_status("—", "draft")
            self.det_val_badge.set_status("—", "draft")
            self.btn_mark_completed.setVisible(False)
            self._inspector_drawer.setVisible(False)
        linked_cnt = (
            len(res.get("deleted_task_ids") or []) if isinstance(res, dict) else 0
        )
        if linked_cnt > 0:
            self._notify(
                tr(
                    f"Deleted scheduled publication '{title}' and {linked_cnt} linked upload history record(s)."
                )
            )
        else:
            self._notify(f"Deleted scheduled publication '{title}'.")
        self._load_publications()

    def _duplicate_selected(self) -> None:
        if not self._selected_pub:
            return
        self._core.call_async(
            "DUPLICATE_SCHEDULED_PUBLICATION",
            {"id": self._selected_pub["id"]},
            on_success=lambda _r: (self._notify("Publication duplicated."), self._load_publications()),
            on_error=lambda err: self._notify(f"Duplicate failed: {err}", True),
        )

    def _run_due_tick(self) -> None:
        self._core.call_async(
            "RUN_LOCAL_SCHEDULER_TICK",
            {},
            on_success=lambda res: (
                self._notify(
                    f"Checked due schedules · Ready: {len(res.get('ready_ids') or [])} · "
                    f"Waiting: {len(res.get('waiting_ids') or [])}"
                ),
                self._load_publications(),
            ),
            on_error=lambda err: self._notify(f"Check due tasks failed: {err}", True),
        )
