"""Reusable 3-step horizontal wizard StepperBar inspired by YouTube Studio & Frame.io."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui.i18n import tr
from ui.styles.theme_manager import is_light_theme

from .quick_upload_widgets import make_icon


class _StepItemWidget(QPushButton):
    """Clickable step node displaying number/state badge, title, subtitle, and bottom underline."""

    def __init__(self, index: int, title: str, subtitle: str, parent=None) -> None:
        super().__init__(parent)
        self._index = index
        self._raw_title = title
        self._raw_subtitle = subtitle
        self._state = "pending"  # "pending" | "active" | "completed" | "warning" | "error"
        self._is_current = False

        self.setObjectName("StepNodeBtn")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)
        self.setMinimumHeight(56)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 7, 12, 0)
        outer.setSpacing(6)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        row.addStretch(1)

        self._badge = QLabel(str(index + 1))
        self._badge.setObjectName("StepBadge")
        self._badge.setFixedSize(26, 26)
        self._badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(1)
        self._title_lbl = QLabel(tr(title))
        self._title_lbl.setObjectName("StepTitleLbl")
        self._title_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._sub_lbl = QLabel(tr(subtitle))
        self._sub_lbl.setObjectName("StepSubLbl")
        self._sub_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        text_col.addWidget(self._title_lbl)
        text_col.addWidget(self._sub_lbl)

        row.addWidget(self._badge, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addLayout(text_col)
        row.addStretch(1)
        outer.addLayout(row, 1)

        self._underline = QFrame()
        self._underline.setObjectName("StepUnderline")
        self._underline.setFixedHeight(2)
        outer.addWidget(self._underline)

        self._apply_visual_state()

    def set_step_status(self, *, is_current: bool, state: str) -> None:
        self._is_current = is_current
        self._state = state
        self._apply_visual_state()

    def refresh_language(self) -> None:
        self._title_lbl.setText(tr(self._raw_title))
        self._sub_lbl.setText(tr(self._raw_subtitle))

    def refresh_theme(self) -> None:
        self._apply_visual_state()

    def _apply_visual_state(self) -> None:
        light = is_light_theme()
        num_txt = str(self._index + 1)

        if self._state == "completed" and not self._is_current:
            self._badge.setText("")
            self._badge.setPixmap(make_icon("check", "#FFFFFF", 13).pixmap(13, 13))
            badge_bg = "#16A34A" if light else "#22C55E"
            badge_border = "#15803D" if light else "#38C998"
            badge_fg = "#FFFFFF"
        elif self._is_current:
            self._badge.setPixmap(make_icon("check", "#FFFFFF", 1).pixmap(0, 0))
            self._badge.setText(num_txt)
            badge_bg = "#4F46E5" if light else "#6366F1"
            badge_border = "#4338CA" if light else "#818CF8"
            badge_fg = "#FFFFFF"
        elif self._state == "error":
            self._badge.setPixmap(make_icon("check", "#FFFFFF", 1).pixmap(0, 0))
            self._badge.setText("!")
            badge_bg = "#FEF2F2" if light else "#3B1820"
            badge_border = "#DC2626" if light else "#EF4444"
            badge_fg = "#DC2626" if light else "#FCA5A5"
        elif self._state == "warning":
            self._badge.setPixmap(make_icon("check", "#FFFFFF", 1).pixmap(0, 0))
            self._badge.setText(num_txt)
            badge_bg = "#FFFBEB" if light else "#332614"
            badge_border = "#D97706" if light else "#F59E0B"
            badge_fg = "#B45309" if light else "#FCD34D"
        else:
            self._badge.setPixmap(make_icon("check", "#FFFFFF", 1).pixmap(0, 0))
            self._badge.setText(num_txt)
            badge_bg = "#E2E8F0" if light else "#1E2538"
            badge_border = "#CBD5E1" if light else "#2F3954"
            badge_fg = "#475569" if light else "#94A3B8"

        self._badge.setStyleSheet(
            f"background-color: {badge_bg}; border: 1px solid {badge_border}; "
            f"color: {badge_fg}; border-radius: 13px; font-size: 11px; font-weight: 700;"
        )

        if self._is_current:
            title_fg = "#0F172A" if light else "#F8FAFC"
            sub_fg = "#475569" if light else "#A5B4FC"
            line_bg = "#4F46E5" if light else "#7C83FF"
        elif self._state == "completed":
            title_fg = "#0F172A" if light else "#E2E8F0"
            sub_fg = "#047857" if light else "#38C998"
            line_bg = "#22C55E" if light else "#246B54"
        else:
            title_fg = "#64748B" if light else "#94A3B8"
            sub_fg = "#94A3B8" if light else "#64748B"
            line_bg = "transparent"

        self._title_lbl.setStyleSheet(
            f"font-size: 13px; font-weight: {'700' if self._is_current else '600'}; color: {title_fg}; background: transparent;"
        )
        self._sub_lbl.setStyleSheet(f"font-size: 11px; color: {sub_fg}; background: transparent;")
        self._underline.setStyleSheet(f"background-color: {line_bg}; border-radius: 1px;")


class StepperBar(QFrame):
    """3-step horizontal studio workflow stepper with clickable steps and status indicators."""

    step_clicked = Signal(int)

    def __init__(
        self,
        steps: list[tuple[str, str]] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("StepperBar")
        self._steps_meta = steps or [
            ("Prepare", "Select videos & set content"),
            ("Visibility", "Choose visibility & timing"),
            ("Publish", "Monitor upload progress"),
        ]
        self._current_index = 0
        self._states: list[str] = ["active"] + ["pending"] * (len(self._steps_meta) - 1)
        self._nodes: list[_StepItemWidget] = []
        self._chevrons: list[QLabel] = []

        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 4, 18, 2)
        lay.setSpacing(8)

        for idx, (title, sub) in enumerate(self._steps_meta):
            node = _StepItemWidget(idx, title, sub, self)
            node.clicked.connect(lambda _c=False, i=idx: self.step_clicked.emit(i))
            lay.addWidget(node, 1)
            self._nodes.append(node)
            if idx < len(self._steps_meta) - 1:
                chev = QLabel()
                chev.setAlignment(Qt.AlignmentFlag.AlignCenter)
                chev.setFixedWidth(18)
                chev.setPixmap(make_icon("chevron_right", "#64748B", 14).pixmap(14, 14))
                lay.addWidget(chev, 0, Qt.AlignmentFlag.AlignVCenter)
                self._chevrons.append(chev)

        self._sync_nodes()

    def current_step(self) -> int:
        return self._current_index

    def set_current_step(self, index: int) -> None:
        if 0 <= index < len(self._nodes):
            self._current_index = index
            self._sync_nodes()

    def set_step_state(self, index: int, state: str) -> None:
        if 0 <= index < len(self._states):
            self._states[index] = state
            self._sync_nodes()

    def _sync_nodes(self) -> None:
        for i, node in enumerate(self._nodes):
            node.set_step_status(is_current=(i == self._current_index), state=self._states[i])

    def refresh_language(self) -> None:
        for node in self._nodes:
            node.refresh_language()

    def refresh_theme(self) -> None:
        chevron_col = "#94A3B8" if is_light_theme() else "#64748B"
        pm = make_icon("chevron_right", chevron_col, 14).pixmap(14, 14)
        for chev in self._chevrons:
            chev.setPixmap(pm)
        for node in self._nodes:
            node.refresh_theme()
