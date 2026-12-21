"""Read-only Monthly Calendar preview widget for Quick Upload Step 2 (Visibility -> Schedule)."""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ui.components.quick_upload_widgets import make_divider, make_icon
from ui.components.status_badge import StatusBadge
from ui.i18n import tr
from ui.styles.theme_manager import is_light_theme


def _pub_status_accent(status: str, val_status: str) -> str:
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


def _pub_status_tint(accent: str, light: bool) -> str:
    if light:
        mapping = {
            "#F16D75": "#FEF2F2",
            "#F0AD55": "#FFFBEB",
            "#38C998": "#ECFDF5",
            "#60A5FA": "#EFF6FF",
            "#8B95A5": "#F1F5F9",
            "#7C83FF": "#EEF2FF",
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


def _pub_status_label(status: str) -> str:
    st = str(status or "").strip().lower()
    if st == "handed_off":
        return "Completed"
    return st.replace("_", " ").title() or "Scheduled"


def _extract_time_hhmm(pub: dict[str, Any]) -> str:
    dt = str(pub.get("intended_local_datetime") or "")
    if "T" in dt:
        return dt.split("T", 1)[1][:5]
    raw = str(pub.get("scheduled_at_utc") or "")
    if "T" in raw:
        return raw.split("T", 1)[1][:5]
    return ""


def _extract_title(pub: dict[str, Any]) -> str:
    return str(
        pub.get("video_title")
        or pub.get("title")
        or pub.get("video_filename")
        or pub.get("filename")
        or "Untitled"
    )


class _ReadOnlyDayEventsDialog(QDialog):
    """Read-only modal listing all published/scheduled videos on a specific calendar date."""

    def __init__(self, day_ymd: str, pubs: list[dict[str, Any]], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"{tr('Monthly Calendar')} — {day_ymd}")
        self.resize(480, 380)
        light = is_light_theme()
        bg = "#F8FAFC" if light else "#0B0E17"
        card_bg = "#FFFFFF" if light else "#121624"
        border = "#CBD5E1" if light else "#22293F"
        fg = "#0F172A" if light else "#F1F5F9"
        muted = "#64748B" if light else "#8B95A5"
        self.setStyleSheet(f"QDialog {{ background-color: {bg}; color: {fg}; }}")

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        hdr = QHBoxLayout()
        title = QLabel(f"{day_ymd}  ({len(pubs)})")
        title.setStyleSheet(f"font-size: 14px; font-weight: 700; color: {fg};")
        ro_chip = QLabel(tr("Read-Only"))
        ro_chip.setStyleSheet(
            f"background-color: {'#EEF2FF' if light else '#171C2E'}; "
            f"border: 1px solid {border}; border-radius: 9px; padding: 2px 8px; "
            f"font-size: 11px; font-weight: 600; color: {muted};"
        )
        hdr.addWidget(title)
        hdr.addStretch(1)
        hdr.addWidget(ro_chip)
        root.addLayout(hdr)
        root.addWidget(make_divider())

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        host = QWidget()
        hlay = QVBoxLayout(host)
        hlay.setContentsMargins(0, 0, 0, 0)
        hlay.setSpacing(6)

        if not pubs:
            empty = QLabel(tr("No scheduled or published videos on this date."))
            empty.setStyleSheet(f"font-size: 12px; color: {muted}; padding: 16px;")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            hlay.addWidget(empty)
        else:
            for pub in pubs:
                st = str(pub.get("status") or "scheduled")
                val_st = str(pub.get("validation_status") or "ready")
                accent = _pub_status_accent(st, val_st)
                row = QFrame()
                row.setStyleSheet(
                    f"QFrame {{ background-color: {card_bg}; border: 1px solid {border}; "
                    f"border-left: 3px solid {accent}; border-radius: 8px; }}"
                )
                rl = QHBoxLayout(row)
                rl.setContentsMargins(10, 8, 10, 8)
                rl.setSpacing(8)
                col = QVBoxLayout()
                col.setContentsMargins(0, 0, 0, 0)
                col.setSpacing(2)
                t_lbl = QLabel(_extract_title(pub))
                t_lbl.setStyleSheet(
                    f"font-size: 12px; font-weight: 600; color: {fg}; border: none; background: transparent;"
                )
                t_lbl.setWordWrap(True)
                meta_bits = []
                hhmm = _extract_time_hhmm(pub)
                if hhmm:
                    meta_bits.append(hhmm)
                ch_name = str(pub.get("channel_name") or "").strip()
                if ch_name:
                    meta_bits.append(ch_name)
                tz_name = str(pub.get("timezone_name") or "").strip()
                if tz_name:
                    meta_bits.append(tz_name)
                m_lbl = QLabel(" · ".join(meta_bits) if meta_bits else day_ymd)
                m_lbl.setStyleSheet(f"font-size: 11px; color: {muted}; border: none; background: transparent;")
                col.addWidget(t_lbl)
                col.addWidget(m_lbl)
                badge = StatusBadge(_pub_status_label(st), st.lower())
                rl.addLayout(col, 1)
                rl.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)
                hlay.addWidget(row)
        hlay.addStretch(1)
        scroll.setWidget(host)
        root.addWidget(scroll, 1)

        close_btn = QPushButton(tr("Close"))
        close_btn.setObjectName("SecondaryButton")
        close_btn.clicked.connect(self.accept)
        foot = QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(close_btn)
        root.addLayout(foot)


class _ElidedChipLabel(QLabel):
    """Single-line event pill label that elides dynamically to its actual rendered width."""

    def __init__(self, full_text: str, parent=None) -> None:
        super().__init__(parent)
        self._full_text = full_text
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(16)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._sync_elided()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._sync_elided()

    def _sync_elided(self) -> None:
        avail = max(24, self.width() - 8)
        fm = QFontMetrics(self.font())
        elided = fm.elidedText(self._full_text, Qt.TextElideMode.ElideRight, avail)
        if self.text() != elided:
            self.setText(elided)


class _ReadOnlyCalCell(QFrame):
    """Compact read-only day cell matching PublishingCalendarPage's monthly view."""

    day_clicked = Signal(str, list)

    def __init__(
        self,
        day_ymd: str,
        day_label: str,
        day_pubs: list[dict[str, Any]],
        *,
        is_current_month: bool,
        is_today: bool,
        light: bool,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.day_ymd = day_ymd
        self._pubs = day_pubs
        self.setMinimumWidth(0)
        self.setMinimumHeight(64)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        if light:
            cell_bg = "#FFFFFF" if is_current_month else "#F8FAFC"
            border = "#6366F1" if is_today else "#E2E8F0"
            day_fg = "#0F172A" if is_current_month else "#94A3B8"
        else:
            cell_bg = "#131827" if is_current_month else "#0D111C"
            border = "#6366F1" if is_today else "#20273D"
            day_fg = "#E2E8F0" if is_current_month else "#4E5869"

        self.setStyleSheet(
            f"QFrame {{ background-color: {cell_bg}; border: 1px solid {border}; border-radius: 6px; }}"
        )
        if day_pubs:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(2)

        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        hdr.setSpacing(2)
        d_lbl = QLabel(day_label)
        if is_today:
            d_lbl.setStyleSheet(
                "background-color: #6366F1; color: #FFFFFF; border: none; border-radius: 8px; "
                "padding: 0px 5px; font-size: 10px; font-weight: 700;"
            )
        else:
            d_lbl.setStyleSheet(
                f"color: {day_fg}; border: none; background: transparent; font-size: 10px; font-weight: 600;"
            )
        hdr.addWidget(d_lbl)
        hdr.addStretch(1)
        if day_pubs:
            cnt = QLabel(str(len(day_pubs)))
            cnt.setStyleSheet(
                f"color: {'#4F46E5' if light else '#A5AAFF'}; border: none; background: transparent; "
                "font-size: 9px; font-weight: 700;"
            )
            hdr.addWidget(cnt)
        lay.addLayout(hdr)

        max_visible = 2
        for pub in day_pubs[:max_visible]:
            st = str(pub.get("status") or "scheduled")
            val_st = str(pub.get("validation_status") or "ready")
            accent = _pub_status_accent(st, val_st)
            tint = _pub_status_tint(accent, light)
            hhmm = _extract_time_hhmm(pub)
            title = _extract_title(pub)
            raw_txt = f"{hhmm} {title}".strip()
            chip = _ElidedChipLabel(raw_txt)
            chip.setStyleSheet(
                f"background-color: {tint}; color: {'#1E293B' if light else '#E2E8F0'}; "
                f"border: none; border-left: 2px solid {accent}; border-radius: 3px; "
                "padding: 0px 3px; font-size: 9px; font-weight: 500;"
            )
            ch_name = str(pub.get("channel_name") or "").strip()
            tip_parts = [title]
            if hhmm:
                tip_parts.append(f"{day_ymd} {hhmm}")
            if ch_name:
                tip_parts.append(ch_name)
            tip_parts.append(tr(_pub_status_label(st)))
            chip.setToolTip("\n".join(tip_parts))
            lay.addWidget(chip)

        if len(day_pubs) > max_visible:
            more = QLabel(f"+{len(day_pubs) - max_visible}")
            more.setStyleSheet(
                f"color: {'#4F46E5' if light else '#A5AAFF'}; border: none; background: transparent; "
                "font-size: 9px; font-weight: 700; padding-left: 2px;"
            )
            lay.addWidget(more)

        lay.addStretch(1)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._pubs:
            self.day_clicked.emit(self.day_ymd, self._pubs)
        super().mouseReleaseEvent(event)


class QuickMonthlyCalendar(QFrame):
    """Compact, strictly read-only Monthly Calendar preview embedded under Visibility -> Schedule."""

    scope_changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("QuickSectionCard")
        self._anchor_date: date = date.today().replace(day=1)
        self._publications: list[dict[str, Any]] = []
        self._weekday_labels: list[QLabel] = []
        self._theme_dirty = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        # Top header bar
        hdr = QHBoxLayout()
        hdr.setSpacing(6)
        self._icon_lbl = QLabel()
        self._icon_lbl.setPixmap(make_icon("calendar", "#8E95FF", 15).pixmap(15, 15))
        self._title_lbl = QLabel(tr("Monthly Calendar"))
        self._title_lbl.setObjectName("SectionTitle")

        self._ro_chip = QLabel(tr("Read-Only"))
        self._ro_chip.setObjectName("ChipBadge")
        self._ro_chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._ro_chip.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

        self.scope_combo = QComboBox()
        self.scope_combo.setMinimumWidth(104)
        self.scope_combo.addItem(tr("This Channel"), "channel")
        self.scope_combo.addItem(tr("All Channels"), "all")
        self.scope_combo.currentIndexChanged.connect(lambda _i: self.scope_changed.emit())

        hdr.addWidget(self._icon_lbl)
        hdr.addWidget(self._title_lbl)
        hdr.addWidget(self._ro_chip, 0, Qt.AlignmentFlag.AlignVCenter)
        hdr.addStretch(1)
        hdr.addWidget(self.scope_combo)
        lay.addLayout(hdr)

        # Month navigation bar
        nav = QHBoxLayout()
        nav.setSpacing(6)
        self._prev_btn = QPushButton("‹")
        self._prev_btn.setObjectName("SecondaryButton")
        self._prev_btn.setFixedSize(28, 26)
        self._prev_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._prev_btn.clicked.connect(self.go_prev_month)

        self._today_btn = QPushButton(tr("Today"))
        self._today_btn.setObjectName("SecondaryButton")
        self._today_btn.setFixedHeight(26)
        self._today_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._today_btn.clicked.connect(self.go_today)

        self._next_btn = QPushButton("›")
        self._next_btn.setObjectName("SecondaryButton")
        self._next_btn.setFixedSize(28, 26)
        self._next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._next_btn.clicked.connect(self.go_next_month)

        self._period_lbl = QLabel("")
        self._period_lbl.setObjectName("SubSectionTitle")

        self._count_lbl = QLabel("")
        self._count_lbl.setObjectName("MetaText")

        nav.addWidget(self._prev_btn)
        nav.addWidget(self._today_btn)
        nav.addWidget(self._next_btn)
        nav.addSpacing(4)
        nav.addWidget(self._period_lbl)
        nav.addStretch(1)
        nav.addWidget(self._count_lbl)
        lay.addLayout(nav)

        # Weekday header row (Mon - Sun)
        wk_row = QGridLayout()
        wk_row.setContentsMargins(0, 0, 0, 0)
        wk_row.setSpacing(4)
        self._raw_weekdays = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        for col, name in enumerate(self._raw_weekdays):
            wl = QLabel(tr(name))
            wl.setObjectName("MetaText")
            wl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            wk_row.addWidget(wl, 0, col)
            self._weekday_labels.append(wl)
        lay.addLayout(wk_row)

        # Month cells grid
        self._grid_host = QWidget()
        self._grid = QGridLayout(self._grid_host)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(4)
        lay.addWidget(self._grid_host)

        self._render()

    def use_all_channels(self) -> bool:
        return str(self.scope_combo.currentData() or "channel") == "all"

    def set_publications(self, publications: list[dict[str, Any]]) -> None:
        self._publications = list(publications or [])
        self._render()

    def go_prev_month(self) -> None:
        first = self._anchor_date.replace(day=1)
        self._anchor_date = (first - timedelta(days=1)).replace(day=1)
        self._render()

    def go_today(self) -> None:
        self._anchor_date = date.today().replace(day=1)
        self._render()

    def go_next_month(self) -> None:
        last_day = calendar.monthrange(self._anchor_date.year, self._anchor_date.month)[1]
        self._anchor_date = self._anchor_date.replace(day=last_day) + timedelta(days=1)
        self._render()

    def refresh_theme(self) -> None:
        if self.isVisible():
            self._theme_dirty = False
            self._render()
        else:
            self._theme_dirty = True

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self._theme_dirty:
            self._theme_dirty = False
            self._render()

    def refresh_language(self) -> None:
        self._title_lbl.setText(tr("Monthly Calendar"))
        self._ro_chip.setText(tr("Read-Only"))
        self._today_btn.setText(tr("Today"))
        self.scope_combo.blockSignals(True)
        self.scope_combo.setItemText(0, tr("This Channel"))
        self.scope_combo.setItemText(1, tr("All Channels"))
        self.scope_combo.blockSignals(False)
        for lbl, raw in zip(self._weekday_labels, self._raw_weekdays):
            lbl.setText(tr(raw))
        self._render()

    def _grouped_by_date(self) -> dict[str, list[dict[str, Any]]]:
        grouped: dict[str, list[dict[str, Any]]] = {}
        for p in self._publications:
            dt = str(p.get("intended_local_datetime") or "")
            ymd = dt.split("T")[0] if "T" in dt else str(p.get("scheduled_at_utc") or "")[:10]
            if ymd:
                grouped.setdefault(ymd, []).append(p)
        return grouped

    def _open_day_dialog(self, day_ymd: str, pubs: list[dict[str, Any]]) -> None:
        dlg = _ReadOnlyDayEventsDialog(day_ymd, pubs, parent=self)
        dlg.exec()

    def _render(self) -> None:
        self._grid_host.setUpdatesEnabled(False)
        try:
            while self._grid.count():
                it = self._grid.takeAt(0)
                w = it.widget()
                if w is not None:
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()

            year, month = self._anchor_date.year, self._anchor_date.month
            self._period_lbl.setText(tr(f"{calendar.month_name[month]} {year}"))
            light = is_light_theme()
            today_dt = date.today()
            grouped = self._grouped_by_date()
            month_prefix = f"{year:04d}-{month:02d}-"
            month_count = sum(len(v) for k, v in grouped.items() if k.startswith(month_prefix))
            self._count_lbl.setText(tr(f"{month_count} scheduled"))

            cal = calendar.Calendar(firstweekday=0)
            weeks = cal.monthdatescalendar(year, month)
            for row_idx, week in enumerate(weeks):
                for col_idx, day_dt in enumerate(week):
                    ymd = day_dt.isoformat()
                    day_lbl = (
                        f"{calendar.month_abbr[day_dt.month]} {day_dt.day}"
                        if day_dt.day == 1
                        else str(day_dt.day)
                    )
                    cell = _ReadOnlyCalCell(
                        ymd,
                        day_lbl,
                        grouped.get(ymd, []),
                        is_current_month=(day_dt.month == month),
                        is_today=(day_dt == today_dt),
                        light=light,
                    )
                    cell.day_clicked.connect(self._open_day_dialog)
                    self._grid.addWidget(cell, row_idx, col_idx)
                    cell.show()
            for col in range(7):
                self._grid.setColumnStretch(col, 1)
        finally:
            self._grid_host.setUpdatesEnabled(True)
