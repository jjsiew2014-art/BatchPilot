"""Antialiased HiDPI circular donut progress indicator for BatchPilot Publish view."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QConicalGradient, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from ui.i18n import tr
from ui.styles.theme_manager import is_light_theme


class CircularProgressWidget(QWidget):
    """Frame.io-inspired donut ring displaying overall batch completion percentage."""

    def __init__(self, size: int = 104, parent=None) -> None:
        super().__init__(parent)
        self._size = max(72, int(size))
        self.setFixedSize(self._size, self._size)
        self._percent = 0
        self._status = "idle"  # "idle" | "uploading" | "completed" | "failed" | "stopped" | "paused"
        self._indeterminate = False
        self._spin_angle = 0
        self._subtitle = "Overall"

        self._spin_timer = QTimer(self)
        self._spin_timer.setInterval(40)
        self._spin_timer.timeout.connect(self._tick_spin)

    def set_progress(
        self,
        percent: int,
        *,
        status: str = "uploading",
        indeterminate: bool = False,
        subtitle: str = "Overall",
    ) -> None:
        self._percent = max(0, min(100, int(percent)))
        self._status = str(status or "uploading").lower()
        self._indeterminate = bool(indeterminate)
        self._subtitle = subtitle
        if self._indeterminate:
            if not self._spin_timer.isActive():
                self._spin_timer.start()
        else:
            if self._spin_timer.isActive():
                self._spin_timer.stop()
        self.update()

    def _tick_spin(self) -> None:
        self._spin_angle = (self._spin_angle + 8) % 360
        self.update()

    def refresh_theme(self) -> None:
        self.update()

    def refresh_language(self) -> None:
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        light = is_light_theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        stroke = max(9.0, self._size * 0.095)
        pad = stroke / 2.0 + 5.0
        rect = QRectF(pad, pad, self.width() - pad * 2, self.height() - pad * 2)

        track_color = QColor("#E2E8F0" if light else "#212842")
        track_pen = QPen(track_color, stroke)
        track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(track_pen)
        painter.drawEllipse(rect)

        if self._status == "failed":
            c_start, c_end = QColor("#EF4444"), QColor("#F87171")
        elif self._status == "stopped":
            c_start, c_end = QColor("#F59E0B"), QColor("#FBBF24")
        elif self._status == "completed" or self._percent >= 100:
            c_start, c_end = QColor("#10B981"), QColor("#34D399")
        else:
            c_start, c_end = QColor("#5B6BFF"), QColor("#9C82FF")

        if self._indeterminate:
            arc_pen = QPen(c_start, stroke)
            arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(arc_pen)
            painter.drawArc(rect, int((90 - self._spin_angle) * 16), -95 * 16)
        elif self._percent > 0:
            span = -int(round(360.0 * (self._percent / 100.0) * 16))
            if not light:
                glow_col = QColor(c_start)
                glow_col.setAlpha(42)
                glow_pen = QPen(glow_col, stroke + 4.5)
                glow_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(glow_pen)
                painter.drawArc(rect, 90 * 16, span)

            grad = QConicalGradient(rect.center(), 90)
            grad.setColorAt(0.0, c_start)
            grad.setColorAt(0.45, c_end)
            grad.setColorAt(1.0, c_start)
            arc_pen = QPen(grad, stroke)
            arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(arc_pen)
            painter.drawArc(rect, 90 * 16, span)

        # Center percentage text
        pct_fg = QColor("#0F172A" if light else "#FFFFFF")
        sub_fg = QColor("#64748B" if light else "#8E9BB5")
        pct_font = QFont(self.font())
        pct_font.setPixelSize(26 if self._size >= 112 else 22)
        pct_font.setBold(True)
        painter.setFont(pct_font)
        painter.setPen(pct_fg)

        pct_rect = QRectF(0, self.height() * 0.25, self.width(), self.height() * 0.34)
        pct_text = "…" if self._indeterminate else f"{self._percent}%"
        painter.drawText(pct_rect, Qt.AlignmentFlag.AlignCenter, pct_text)

        sub_font = QFont(self.font())
        sub_font.setPixelSize(11)
        sub_font.setWeight(QFont.Weight.Medium)
        painter.setFont(sub_font)
        painter.setPen(sub_fg)
        sub_rect = QRectF(0, self.height() * 0.57, self.width(), self.height() * 0.24)
        painter.drawText(sub_rect, Qt.AlignmentFlag.AlignCenter, tr(self._subtitle))

        painter.end()
