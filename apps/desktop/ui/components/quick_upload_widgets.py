"""Reusable Quick Upload V3 UI primitives: tokens, vector icons, flow layout, badges, and empty states."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

from ui.i18n import tr
from ui.styles.theme_manager import is_light_theme
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLayoutItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)


QU_TOKENS: dict[str, str] = {
    "app_bg": "#0B0E17",
    "header_bg": "#101420",
    "surface": "#121624",
    "subtle": "#171C2E",
    "elevated": "#181E30",
    "hover": "#202840",
    "divider": "#252D45",
    "border": "#22293F",
    "primary": "#6366F1",
    "primary_hover": "#7C83FF",
    "primary_pressed": "#4F46E5",
    "success": "#38C998",
    "warning": "#F0AD55",
    "error": "#F16D75",
    "info": "#60A5FA",
    "muted": "#8B95A5",
    "text_primary": "#F1F5F9",
    "text_secondary": "#A3B0C2",
    "text_muted": "#758398",
}


def format_file_size(num_bytes: int) -> str:
    """Format byte count into concise human-readable desktop units."""
    size = max(0.0, float(num_bytes or 0))
    if size < 1024.0:
        return f"{int(size)} B"
    if size < 1024.0 * 1024.0:
        return f"{size / 1024.0:.0f} KB"
    if size < 1024.0 * 1024.0 * 1024.0:
        return f"{size / (1024.0 * 1024.0):.1f} MB"
    return f"{size / (1024.0 * 1024.0 * 1024.0):.2f} GB"


def format_duration(seconds: float | int | None) -> str:
    """Format duration seconds into MM:SS or H:MM:SS, returning '—' when unavailable."""
    if seconds is None:
        return "—"
    try:
        total = int(round(float(seconds)))
    except (TypeError, ValueError):
        return "—"
    if total < 0:
        return "—"
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs:d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


_ICON_CACHE: dict[tuple[str, str, int], QIcon] = {}


def make_icon(name: str, color: str = "#CBD5E1", size: int = 15) -> QIcon:
    """Render a crisp HiDPI anti-aliased vector QIcon without external asset files."""
    cache_key = (str(name), str(color), int(size))
    cached = _ICON_CACHE.get(cache_key)
    if cached is not None and not cached.isNull():
        return cached
    scale = 2
    px = QPixmap(size * scale, size * scale)
    px.fill(Qt.GlobalColor.transparent)
    px.setDevicePixelRatio(scale)

    painter = QPainter(px)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(QColor(color))
    pen.setWidthF(1.55)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    s = float(size)
    p = s / 16.0

    if name == "folder":
        path = QPainterPath()
        path.moveTo(2 * p, 4.5 * p)
        path.lineTo(6.2 * p, 4.5 * p)
        path.lineTo(7.7 * p, 6.2 * p)
        path.lineTo(14 * p, 6.2 * p)
        path.lineTo(14 * p, 12.5 * p)
        path.lineTo(2 * p, 12.5 * p)
        path.closeSubpath()
        painter.drawPath(path)
    elif name == "scan":
        painter.drawLine(QPoint(int(2.5 * p), int(4.5 * p)), QPoint(int(2.5 * p), int(2.5 * p)))
        painter.drawLine(QPoint(int(2.5 * p), int(2.5 * p)), QPoint(int(5 * p), int(2.5 * p)))
        painter.drawLine(QPoint(int(13.5 * p), int(4.5 * p)), QPoint(int(13.5 * p), int(2.5 * p)))
        painter.drawLine(QPoint(int(11 * p), int(2.5 * p)), QPoint(int(13.5 * p), int(2.5 * p)))
        painter.drawLine(QPoint(int(2.5 * p), int(11.5 * p)), QPoint(int(2.5 * p), int(13.5 * p)))
        painter.drawLine(QPoint(int(2.5 * p), int(13.5 * p)), QPoint(int(5 * p), int(13.5 * p)))
        painter.drawLine(QPoint(int(13.5 * p), int(11.5 * p)), QPoint(int(13.5 * p), int(13.5 * p)))
        painter.drawLine(QPoint(int(11 * p), int(13.5 * p)), QPoint(int(13.5 * p), int(13.5 * p)))
        painter.drawLine(QPoint(int(3.5 * p), int(8 * p)), QPoint(int(12.5 * p), int(8 * p)))
    elif name == "refresh":
        painter.drawArc(QRectF(2.8 * p, 2.8 * p, 10.4 * p, 10.4 * p), 35 * 16, 285 * 16)
        painter.drawLine(QPoint(int(11 * p), int(2.5 * p)), QPoint(int(13.4 * p), int(4.8 * p)))
        painter.drawLine(QPoint(int(13.4 * p), int(4.8 * p)), QPoint(int(10.6 * p), int(5.6 * p)))
    elif name == "trash":
        painter.drawLine(QPoint(int(3 * p), int(4.2 * p)), QPoint(int(13 * p), int(4.2 * p)))
        painter.drawRect(QRectF(5.8 * p, 2.2 * p, 4.4 * p, 2.0 * p))
        painter.drawRect(QRectF(4.2 * p, 4.2 * p, 7.6 * p, 9.2 * p))
        painter.drawLine(QPoint(int(6.6 * p), int(6.6 * p)), QPoint(int(6.6 * p), int(11.2 * p)))
        painter.drawLine(QPoint(int(9.4 * p), int(6.6 * p)), QPoint(int(9.4 * p), int(11.2 * p)))
    elif name == "check_all":
        painter.drawRoundedRect(QRectF(2.3 * p, 2.3 * p, 11.4 * p, 11.4 * p), 2.5 * p, 2.5 * p)
        path = QPainterPath()
        path.moveTo(5.0 * p, 8.2 * p)
        path.lineTo(7.1 * p, 10.4 * p)
        path.lineTo(11.3 * p, 5.8 * p)
        painter.drawPath(path)
    elif name == "uncheck_all":
        painter.drawRoundedRect(QRectF(2.3 * p, 2.3 * p, 11.4 * p, 11.4 * p), 2.5 * p, 2.5 * p)
        painter.drawLine(QPoint(int(5.2 * p), int(8 * p)), QPoint(int(10.8 * p), int(8 * p)))
    elif name == "arrow_up":
        painter.drawLine(QPoint(int(8 * p), int(13 * p)), QPoint(int(8 * p), int(3.2 * p)))
        painter.drawLine(QPoint(int(4.2 * p), int(6.8 * p)), QPoint(int(8 * p), int(3.0 * p)))
        painter.drawLine(QPoint(int(11.8 * p), int(6.8 * p)), QPoint(int(8 * p), int(3.0 * p)))
    elif name == "upload":
        painter.drawLine(QPoint(int(8 * p), int(10.5 * p)), QPoint(int(8 * p), int(2.6 * p)))
        painter.drawLine(QPoint(int(4.6 * p), int(5.8 * p)), QPoint(int(8 * p), int(2.4 * p)))
        painter.drawLine(QPoint(int(11.4 * p), int(5.8 * p)), QPoint(int(8 * p), int(2.4 * p)))
        path = QPainterPath()
        path.moveTo(2.8 * p, 10.6 * p)
        path.lineTo(2.8 * p, 13.2 * p)
        path.lineTo(13.2 * p, 13.2 * p)
        path.lineTo(13.2 * p, 10.6 * p)
        painter.drawPath(path)
    elif name == "arrow_down":
        painter.drawLine(QPoint(int(8 * p), int(3 * p)), QPoint(int(8 * p), int(12.8 * p)))
        painter.drawLine(QPoint(int(4.2 * p), int(9.2 * p)), QPoint(int(8 * p), int(13.0 * p)))
        painter.drawLine(QPoint(int(11.8 * p), int(9.2 * p)), QPoint(int(8 * p), int(13.0 * p)))
    elif name == "rename":
        path = QPainterPath()
        path.moveTo(3.0 * p, 13.0 * p)
        path.lineTo(3.6 * p, 10.2 * p)
        path.lineTo(10.8 * p, 3.0 * p)
        path.lineTo(13.0 * p, 5.2 * p)
        path.lineTo(5.8 * p, 12.4 * p)
        path.closeSubpath()
        painter.drawPath(path)
    elif name == "plus":
        painter.drawLine(QPoint(int(8 * p), int(3.2 * p)), QPoint(int(8 * p), int(12.8 * p)))
        painter.drawLine(QPoint(int(3.2 * p), int(8 * p)), QPoint(int(12.8 * p), int(8 * p)))
    elif name == "chevron_down":
        path = QPainterPath()
        path.moveTo(4.0 * p, 6.0 * p)
        path.lineTo(8.0 * p, 10.2 * p)
        path.lineTo(12.0 * p, 6.0 * p)
        painter.drawPath(path)
    elif name == "chevron_up":
        path = QPainterPath()
        path.moveTo(4.0 * p, 10.0 * p)
        path.lineTo(8.0 * p, 5.8 * p)
        path.lineTo(12.0 * p, 10.0 * p)
        painter.drawPath(path)
    elif name == "chevron_right":
        path = QPainterPath()
        path.moveTo(6.0 * p, 4.0 * p)
        path.lineTo(10.2 * p, 8.0 * p)
        path.lineTo(6.0 * p, 12.0 * p)
        painter.drawPath(path)
    elif name == "video":
        painter.drawRoundedRect(QRectF(2.0 * p, 3.5 * p, 12.0 * p, 9.0 * p), 2.0 * p, 2.0 * p)
        tri = QPainterPath()
        tri.moveTo(6.6 * p, 5.8 * p)
        tri.lineTo(10.6 * p, 8.0 * p)
        tri.lineTo(6.6 * p, 10.2 * p)
        tri.closeSubpath()
        painter.setBrush(QColor(color))
        painter.drawPath(tri)
    elif name == "play":
        tri = QPainterPath()
        tri.moveTo(4.5 * p, 3.0 * p)
        tri.lineTo(12.5 * p, 8.0 * p)
        tri.lineTo(4.5 * p, 13.0 * p)
        tri.closeSubpath()
        painter.setBrush(QColor(color))
        painter.drawPath(tri)
    elif name == "stop":
        painter.setBrush(QColor(color))
        painter.drawRoundedRect(QRectF(3.5 * p, 3.5 * p, 9.0 * p, 9.0 * p), 1.8 * p, 1.8 * p)
    elif name == "save":
        path = QPainterPath()
        path.moveTo(2.8 * p, 2.8 * p)
        path.lineTo(11.2 * p, 2.8 * p)
        path.lineTo(13.2 * p, 4.8 * p)
        path.lineTo(13.2 * p, 13.2 * p)
        path.lineTo(2.8 * p, 13.2 * p)
        path.closeSubpath()
        painter.drawPath(path)
        painter.drawRect(QRectF(5.0 * p, 8.8 * p, 6.0 * p, 4.4 * p))
        painter.drawRect(QRectF(5.2 * p, 2.8 * p, 4.8 * p, 3.2 * p))
    elif name == "queue":
        for y in (4.2, 8.0, 11.8):
            painter.drawLine(QPoint(int(3.0 * p), int(y * p)), QPoint(int(13.0 * p), int(y * p)))
    elif name == "reset":
        painter.drawArc(QRectF(3.0 * p, 3.0 * p, 10.0 * p, 10.0 * p), 30 * 16, 270 * 16)
        painter.drawLine(QPoint(int(5.2 * p), int(3.0 * p)), QPoint(int(2.8 * p), int(5.2 * p)))
        painter.drawLine(QPoint(int(2.8 * p), int(5.2 * p)), QPoint(int(5.6 * p), int(6.2 * p)))
    elif name == "subtitles":
        painter.drawRoundedRect(QRectF(2.0 * p, 3.5 * p, 12.0 * p, 9.0 * p), 2.0 * p, 2.0 * p)
        painter.drawLine(QPoint(int(4.5 * p), int(7.5 * p)), QPoint(int(11.5 * p), int(7.5 * p)))
        painter.drawLine(QPoint(int(4.5 * p), int(10.0 * p)), QPoint(int(9.5 * p), int(10.0 * p)))
    elif name == "image":
        painter.drawRoundedRect(QRectF(2.2 * p, 3.0 * p, 11.6 * p, 10.0 * p), 2.0 * p, 2.0 * p)
        path = QPainterPath()
        path.moveTo(3.5 * p, 11.5 * p)
        path.lineTo(6.5 * p, 8.2 * p)
        path.lineTo(8.8 * p, 10.4 * p)
        path.lineTo(10.8 * p, 7.6 * p)
        path.lineTo(12.8 * p, 11.5 * p)
        painter.drawPath(path)
    elif name == "search":
        painter.drawEllipse(QRectF(2.6 * p, 2.6 * p, 7.8 * p, 7.8 * p))
        painter.drawLine(QPoint(int(9.4 * p), int(9.4 * p)), QPoint(int(13.2 * p), int(13.2 * p)))
    elif name == "calendar":
        painter.drawRoundedRect(QRectF(2.4 * p, 3.6 * p, 11.2 * p, 10.0 * p), 1.8 * p, 1.8 * p)
        painter.drawLine(QPoint(int(2.4 * p), int(6.8 * p)), QPoint(int(13.6 * p), int(6.8 * p)))
        painter.drawLine(QPoint(int(5.5 * p), int(2.2 * p)), QPoint(int(5.5 * p), int(4.6 * p)))
        painter.drawLine(QPoint(int(10.5 * p), int(2.2 * p)), QPoint(int(10.5 * p), int(4.6 * p)))
    elif name == "close":
        painter.drawLine(QPoint(int(3.5 * p), int(3.5 * p)), QPoint(int(12.5 * p), int(12.5 * p)))
        painter.drawLine(QPoint(int(12.5 * p), int(3.5 * p)), QPoint(int(3.5 * p), int(12.5 * p)))
    elif name == "chevron_left":
        path = QPainterPath()
        path.moveTo(10.0 * p, 4.0 * p)
        path.lineTo(5.8 * p, 8.0 * p)
        path.lineTo(10.0 * p, 12.0 * p)
        painter.drawPath(path)
    elif name == "info":
        painter.drawEllipse(QRectF(2.2 * p, 2.2 * p, 11.6 * p, 11.6 * p))
        painter.drawLine(QPoint(int(8.0 * p), int(7.4 * p)), QPoint(int(8.0 * p), int(11.4 * p)))
        painter.setBrush(QColor(color))
        painter.drawEllipse(QRectF(7.3 * p, 4.7 * p, 1.4 * p, 1.4 * p))
    elif name == "copy":
        painter.drawRoundedRect(QRectF(5.2 * p, 5.2 * p, 8.2 * p, 8.2 * p), 1.6 * p, 1.6 * p)
        path = QPainterPath()
        path.moveTo(5.0 * p, 10.6 * p)
        path.lineTo(3.4 * p, 10.6 * p)
        path.quadTo(2.6 * p, 10.6 * p, 2.6 * p, 9.8 * p)
        path.lineTo(2.6 * p, 3.4 * p)
        path.quadTo(2.6 * p, 2.6 * p, 3.4 * p, 2.6 * p)
        path.lineTo(9.8 * p, 2.6 * p)
        path.quadTo(10.6 * p, 2.6 * p, 10.6 * p, 3.4 * p)
        path.lineTo(10.6 * p, 5.0 * p)
        painter.drawPath(path)
    elif name == "import":
        painter.drawLine(QPoint(int(8.0 * p), int(2.6 * p)), QPoint(int(8.0 * p), int(9.8 * p)))
        painter.drawLine(QPoint(int(5.4 * p), int(7.2 * p)), QPoint(int(8.0 * p), int(9.8 * p)))
        painter.drawLine(QPoint(int(10.6 * p), int(7.2 * p)), QPoint(int(8.0 * p), int(9.8 * p)))
        path = QPainterPath()
        path.moveTo(2.6 * p, 10.2 * p)
        path.lineTo(2.6 * p, 13.0 * p)
        path.lineTo(13.4 * p, 13.0 * p)
        path.lineTo(13.4 * p, 10.2 * p)
        painter.drawPath(path)
    elif name == "export":
        painter.drawLine(QPoint(int(8.0 * p), int(9.8 * p)), QPoint(int(8.0 * p), int(2.6 * p)))
        painter.drawLine(QPoint(int(5.4 * p), int(5.2 * p)), QPoint(int(8.0 * p), int(2.6 * p)))
        painter.drawLine(QPoint(int(10.6 * p), int(5.2 * p)), QPoint(int(8.0 * p), int(2.6 * p)))
        path = QPainterPath()
        path.moveTo(2.6 * p, 10.2 * p)
        path.lineTo(2.6 * p, 13.0 * p)
        path.lineTo(13.4 * p, 13.0 * p)
        path.lineTo(13.4 * p, 10.2 * p)
        painter.drawPath(path)
    elif name == "pause":
        painter.setBrush(QColor(color))
        painter.drawRoundedRect(QRectF(4.2 * p, 3.2 * p, 2.6 * p, 9.6 * p), 0.9 * p, 0.9 * p)
        painter.drawRoundedRect(QRectF(9.2 * p, 3.2 * p, 2.6 * p, 9.6 * p), 0.9 * p, 0.9 * p)
    elif name == "volume":
        path = QPainterPath()
        path.moveTo(2.8 * p, 6.4 * p)
        path.lineTo(5.4 * p, 6.4 * p)
        path.lineTo(8.8 * p, 3.6 * p)
        path.lineTo(8.8 * p, 12.4 * p)
        path.lineTo(5.4 * p, 9.6 * p)
        path.lineTo(2.8 * p, 9.6 * p)
        path.closeSubpath()
        painter.setBrush(QColor(color))
        painter.drawPath(path)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawArc(QRectF(9.2 * p, 5.2 * p, 3.4 * p, 5.6 * p), -55 * 16, 110 * 16)
        painter.drawArc(QRectF(10.2 * p, 3.4 * p, 4.6 * p, 9.2 * p), -55 * 16, 110 * 16)
    elif name == "mute":
        path = QPainterPath()
        path.moveTo(2.8 * p, 6.4 * p)
        path.lineTo(5.2 * p, 6.4 * p)
        path.lineTo(8.4 * p, 3.6 * p)
        path.lineTo(8.4 * p, 12.4 * p)
        path.lineTo(5.2 * p, 9.6 * p)
        path.lineTo(2.8 * p, 9.6 * p)
        path.closeSubpath()
        painter.setBrush(QColor(color))
        painter.drawPath(path)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawLine(QPoint(int(10.2 * p), int(5.8 * p)), QPoint(int(13.8 * p), int(10.2 * p)))
        painter.drawLine(QPoint(int(13.8 * p), int(5.8 * p)), QPoint(int(10.2 * p), int(10.2 * p)))
    elif name == "external":
        path = QPainterPath()
        path.moveTo(7.5 * p, 3.2 * p)
        path.lineTo(3.2 * p, 3.2 * p)
        path.lineTo(3.2 * p, 12.8 * p)
        path.lineTo(12.8 * p, 12.8 * p)
        path.lineTo(12.8 * p, 8.5 * p)
        painter.drawPath(path)
        painter.drawLine(QPoint(int(8.2 * p), int(7.8 * p)), QPoint(int(13.2 * p), int(2.8 * p)))
        painter.drawLine(QPoint(int(9.6 * p), int(2.8 * p)), QPoint(int(13.2 * p), int(2.8 * p)))
        painter.drawLine(QPoint(int(13.2 * p), int(2.8 * p)), QPoint(int(13.2 * p), int(6.4 * p)))
    elif name == "nav_dashboard":
        painter.drawRoundedRect(QRectF(2.4 * p, 2.4 * p, 4.6 * p, 4.6 * p), 1.1 * p, 1.1 * p)
        painter.drawRoundedRect(QRectF(9.0 * p, 2.4 * p, 4.6 * p, 4.6 * p), 1.1 * p, 1.1 * p)
        painter.drawRoundedRect(QRectF(2.4 * p, 9.0 * p, 4.6 * p, 4.6 * p), 1.1 * p, 1.1 * p)
        painter.drawRoundedRect(QRectF(9.0 * p, 9.0 * p, 4.6 * p, 4.6 * p), 1.1 * p, 1.1 * p)
    elif name == "nav_upload":
        painter.drawLine(QPoint(int(8.0 * p), int(9.8 * p)), QPoint(int(8.0 * p), int(2.6 * p)))
        painter.drawLine(QPoint(int(5.1 * p), int(5.5 * p)), QPoint(int(8.0 * p), int(2.6 * p)))
        painter.drawLine(QPoint(int(10.9 * p), int(5.5 * p)), QPoint(int(8.0 * p), int(2.6 * p)))
        path = QPainterPath()
        path.moveTo(2.6 * p, 10.2 * p)
        path.lineTo(2.6 * p, 13.0 * p)
        path.lineTo(13.4 * p, 13.0 * p)
        path.lineTo(13.4 * p, 10.2 * p)
        painter.drawPath(path)
    elif name == "nav_channels":
        painter.drawRoundedRect(QRectF(2.0 * p, 3.0 * p, 12.0 * p, 10.0 * p), 2.2 * p, 2.2 * p)
        tri = QPainterPath()
        tri.moveTo(6.6 * p, 5.6 * p)
        tri.lineTo(10.8 * p, 8.0 * p)
        tri.lineTo(6.6 * p, 10.4 * p)
        tri.closeSubpath()
        painter.setBrush(QColor(color))
        painter.drawPath(tri)
    elif name == "nav_template":
        path = QPainterPath()
        path.moveTo(3.4 * p, 2.4 * p)
        path.lineTo(10.2 * p, 2.4 * p)
        path.lineTo(12.6 * p, 4.8 * p)
        path.lineTo(12.6 * p, 13.6 * p)
        path.lineTo(3.4 * p, 13.6 * p)
        path.closeSubpath()
        painter.drawPath(path)
        painter.drawLine(QPoint(int(5.4 * p), int(6.6 * p)), QPoint(int(10.6 * p), int(6.6 * p)))
        painter.drawLine(QPoint(int(5.4 * p), int(9.2 * p)), QPoint(int(10.6 * p), int(9.2 * p)))
        painter.drawLine(QPoint(int(5.4 * p), int(11.6 * p)), QPoint(int(8.8 * p), int(11.6 * p)))
    elif name == "nav_library":
        painter.drawRoundedRect(QRectF(2.2 * p, 2.8 * p, 11.6 * p, 10.4 * p), 1.8 * p, 1.8 * p)
        painter.drawLine(QPoint(int(4.8 * p), int(2.8 * p)), QPoint(int(4.8 * p), int(13.2 * p)))
        painter.drawLine(QPoint(int(11.2 * p), int(2.8 * p)), QPoint(int(11.2 * p), int(13.2 * p)))
        painter.drawLine(QPoint(int(2.2 * p), int(6.4 * p)), QPoint(int(4.8 * p), int(6.4 * p)))
        painter.drawLine(QPoint(int(2.2 * p), int(9.6 * p)), QPoint(int(4.8 * p), int(9.6 * p)))
        painter.drawLine(QPoint(int(11.2 * p), int(6.4 * p)), QPoint(int(13.8 * p), int(6.4 * p)))
        painter.drawLine(QPoint(int(11.2 * p), int(9.6 * p)), QPoint(int(13.8 * p), int(9.6 * p)))
        tri = QPainterPath()
        tri.moveTo(7.1 * p, 6.2 * p)
        tri.lineTo(9.8 * p, 8.0 * p)
        tri.lineTo(7.1 * p, 9.8 * p)
        tri.closeSubpath()
        painter.setBrush(QColor(color))
        painter.drawPath(tri)
    elif name == "nav_queue":
        for y in (4.2, 8.0, 11.8):
            painter.setBrush(QColor(color))
            painter.drawEllipse(QRectF(2.4 * p, (y - 0.8) * p, 1.6 * p, 1.6 * p))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawLine(QPoint(int(5.6 * p), int(y * p)), QPoint(int(13.4 * p), int(y * p)))
    elif name == "nav_history":
        painter.drawArc(QRectF(2.6 * p, 2.6 * p, 10.8 * p, 10.8 * p), 35 * 16, 285 * 16)
        painter.drawLine(QPoint(int(2.6 * p), int(3.0 * p)), QPoint(int(2.6 * p), int(6.2 * p)))
        painter.drawLine(QPoint(int(2.6 * p), int(6.2 * p)), QPoint(int(5.8 * p), int(6.2 * p)))
        painter.drawLine(QPoint(int(8.0 * p), int(5.2 * p)), QPoint(int(8.0 * p), int(8.2 * p)))
        painter.drawLine(QPoint(int(8.0 * p), int(8.2 * p)), QPoint(int(10.4 * p), int(9.6 * p)))
    elif name == "nav_settings":
        painter.drawLine(QPoint(int(2.6 * p), int(4.4 * p)), QPoint(int(13.4 * p), int(4.4 * p)))
        painter.drawLine(QPoint(int(2.6 * p), int(8.0 * p)), QPoint(int(13.4 * p), int(8.0 * p)))
        painter.drawLine(QPoint(int(2.6 * p), int(11.6 * p)), QPoint(int(13.4 * p), int(11.6 * p)))
        painter.setBrush(QColor("#11141C"))
        painter.drawEllipse(QRectF(4.4 * p, 3.0 * p, 2.8 * p, 2.8 * p))
        painter.drawEllipse(QRectF(9.0 * p, 6.6 * p, 2.8 * p, 2.8 * p))
        painter.drawEllipse(QRectF(5.2 * p, 10.2 * p, 2.8 * p, 2.8 * p))
    elif name == "grid":
        painter.drawRoundedRect(QRectF(2.4 * p, 2.4 * p, 4.6 * p, 4.6 * p), 1.0 * p, 1.0 * p)
        painter.drawRoundedRect(QRectF(9.0 * p, 2.4 * p, 4.6 * p, 4.6 * p), 1.0 * p, 1.0 * p)
        painter.drawRoundedRect(QRectF(2.4 * p, 9.0 * p, 4.6 * p, 4.6 * p), 1.0 * p, 1.0 * p)
        painter.drawRoundedRect(QRectF(9.0 * p, 9.0 * p, 4.6 * p, 4.6 * p), 1.0 * p, 1.0 * p)
    elif name == "list":
        for y in (4.2, 8.0, 11.8):
            painter.drawLine(QPoint(int(2.8 * p), int(y * p)), QPoint(int(13.2 * p), int(y * p)))
    elif name == "filter":
        path = QPainterPath()
        path.moveTo(2.4 * p, 3.4 * p)
        path.lineTo(13.6 * p, 3.4 * p)
        path.lineTo(9.4 * p, 8.2 * p)
        path.lineTo(9.4 * p, 12.6 * p)
        path.lineTo(6.6 * p, 11.4 * p)
        path.lineTo(6.6 * p, 8.2 * p)
        path.closeSubpath()
        painter.drawPath(path)
    elif name == "sort":
        painter.drawLine(QPoint(int(5.2 * p), int(3.0 * p)), QPoint(int(5.2 * p), int(13.0 * p)))
        painter.drawLine(QPoint(int(3.0 * p), int(5.2 * p)), QPoint(int(5.2 * p), int(3.0 * p)))
        painter.drawLine(QPoint(int(7.4 * p), int(5.2 * p)), QPoint(int(5.2 * p), int(3.0 * p)))
        painter.drawLine(QPoint(int(10.8 * p), int(3.0 * p)), QPoint(int(10.8 * p), int(13.0 * p)))
        painter.drawLine(QPoint(int(8.6 * p), int(10.8 * p)), QPoint(int(10.8 * p), int(13.0 * p)))
        painter.drawLine(QPoint(int(13.0 * p), int(10.8 * p)), QPoint(int(10.8 * p), int(13.0 * p)))
    elif name == "more_vert":
        painter.setBrush(QColor(color))
        for y in (3.8, 8.0, 12.2):
            painter.drawEllipse(QRectF(7.1 * p, (y - 0.9) * p, 1.8 * p, 1.8 * p))
    elif name == "help":
        painter.drawEllipse(QRectF(2.2 * p, 2.2 * p, 11.6 * p, 11.6 * p))
        path = QPainterPath()
        path.moveTo(6.0 * p, 6.2 * p)
        path.cubicTo(6.0 * p, 4.4 * p, 10.0 * p, 4.4 * p, 10.0 * p, 6.4 * p)
        path.cubicTo(10.0 * p, 7.8 * p, 8.0 * p, 7.8 * p, 8.0 * p, 9.4 * p)
        painter.drawPath(path)
        painter.setBrush(QColor(color))
        painter.drawEllipse(QRectF(7.3 * p, 11.0 * p, 1.4 * p, 1.4 * p))
    elif name == "lock":
        painter.drawRoundedRect(QRectF(3.4 * p, 7.2 * p, 9.2 * p, 6.2 * p), 1.6 * p, 1.6 * p)
        path = QPainterPath()
        path.moveTo(5.2 * p, 7.2 * p)
        path.lineTo(5.2 * p, 5.2 * p)
        path.cubicTo(5.2 * p, 3.0 * p, 10.8 * p, 3.0 * p, 10.8 * p, 5.2 * p)
        path.lineTo(10.8 * p, 7.2 * p)
        painter.drawPath(path)
    elif name == "link":
        painter.drawRoundedRect(QRectF(2.2 * p, 6.0 * p, 6.0 * p, 4.0 * p), 2.0 * p, 2.0 * p)
        painter.drawRoundedRect(QRectF(7.8 * p, 6.0 * p, 6.0 * p, 4.0 * p), 2.0 * p, 2.0 * p)
    elif name == "globe":
        painter.drawEllipse(QRectF(2.4 * p, 2.4 * p, 11.2 * p, 11.2 * p))
        painter.drawEllipse(QRectF(5.2 * p, 2.4 * p, 5.6 * p, 11.2 * p))
        painter.drawLine(QPoint(int(2.6 * p), int(8.0 * p)), QPoint(int(13.4 * p), int(8.0 * p)))
    elif name == "clock":
        painter.drawEllipse(QRectF(2.4 * p, 2.4 * p, 11.2 * p, 11.2 * p))
        painter.drawLine(QPoint(int(8.0 * p), int(4.6 * p)), QPoint(int(8.0 * p), int(8.2 * p)))
        painter.drawLine(QPoint(int(8.0 * p), int(8.2 * p)), QPoint(int(10.6 * p), int(9.8 * p)))
    elif name == "check":
        path = QPainterPath()
        path.moveTo(3.4 * p, 8.4 * p)
        path.lineTo(6.6 * p, 11.6 * p)
        path.lineTo(12.6 * p, 4.6 * p)
        painter.drawPath(path)
    elif name == "sparkles":
        path = QPainterPath()
        path.moveTo(8.0 * p, 2.0 * p)
        path.lineTo(9.4 * p, 6.6 * p)
        path.lineTo(14.0 * p, 8.0 * p)
        path.lineTo(9.4 * p, 9.4 * p)
        path.lineTo(8.0 * p, 14.0 * p)
        path.lineTo(6.6 * p, 9.4 * p)
        path.lineTo(2.0 * p, 8.0 * p)
        path.lineTo(6.6 * p, 6.6 * p)
        path.closeSubpath()
        painter.drawPath(path)
    elif name == "rocket":
        path = QPainterPath()
        path.moveTo(8.0 * p, 2.2 * p)
        path.cubicTo(11.4 * p, 4.2 * p, 12.2 * p, 8.0 * p, 10.2 * p, 11.0 * p)
        path.lineTo(5.8 * p, 11.0 * p)
        path.cubicTo(3.8 * p, 8.0 * p, 4.6 * p, 4.2 * p, 8.0 * p, 2.2 * p)
        painter.drawPath(path)
        painter.drawLine(QPoint(int(6.4 * p), int(12.8 * p)), QPoint(int(9.6 * p), int(12.8 * p)))
    elif name == "playlist":
        painter.drawLine(QPoint(int(2.6 * p), int(4.4 * p)), QPoint(int(11.0 * p), int(4.4 * p)))
        painter.drawLine(QPoint(int(2.6 * p), int(8.0 * p)), QPoint(int(11.0 * p), int(8.0 * p)))
        painter.drawLine(QPoint(int(2.6 * p), int(11.6 * p)), QPoint(int(7.8 * p), int(11.6 * p)))
        painter.drawLine(QPoint(int(11.6 * p), int(9.4 * p)), QPoint(int(11.6 * p), int(13.4 * p)))
        painter.drawLine(QPoint(int(9.6 * p), int(11.4 * p)), QPoint(int(13.6 * p), int(11.4 * p)))
    elif name == "tag":
        path = QPainterPath()
        path.moveTo(3.0 * p, 3.0 * p)
        path.lineTo(8.2 * p, 3.0 * p)
        path.lineTo(13.2 * p, 8.0 * p)
        path.lineTo(8.0 * p, 13.2 * p)
        path.lineTo(3.0 * p, 8.2 * p)
        path.closeSubpath()
        painter.drawPath(path)
        painter.setBrush(QColor(color))
        painter.drawEllipse(QRectF(5.0 * p, 5.0 * p, 1.4 * p, 1.4 * p))
    elif name == "users":
        painter.drawEllipse(QRectF(4.0 * p, 3.2 * p, 4.2 * p, 4.2 * p))
        path = QPainterPath()
        path.moveTo(2.4 * p, 13.0 * p)
        path.cubicTo(2.4 * p, 10.0 * p, 9.8 * p, 10.0 * p, 9.8 * p, 13.0 * p)
        painter.drawPath(path)
        painter.drawEllipse(QRectF(9.4 * p, 4.2 * p, 3.2 * p, 3.2 * p))
    elif name == "sliders":
        painter.drawLine(QPoint(int(2.6 * p), int(4.4 * p)), QPoint(int(13.4 * p), int(4.4 * p)))
        painter.drawLine(QPoint(int(2.6 * p), int(8.0 * p)), QPoint(int(13.4 * p), int(8.0 * p)))
        painter.drawLine(QPoint(int(2.6 * p), int(11.6 * p)), QPoint(int(13.4 * p), int(11.6 * p)))
        painter.setBrush(QColor(color))
        painter.drawEllipse(QRectF(4.6 * p, 3.3 * p, 2.2 * p, 2.2 * p))
        painter.drawEllipse(QRectF(9.2 * p, 6.9 * p, 2.2 * p, 2.2 * p))
        painter.drawEllipse(QRectF(5.4 * p, 10.5 * p, 2.2 * p, 2.2 * p))
    elif name == "waveform":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        bars = [(2.2, 6.2, 3.6), (5.0, 4.0, 8.0), (7.8, 2.2, 11.6), (10.6, 4.8, 6.4), (13.4, 6.2, 3.6)]
        for bx, by, bh in bars:
            painter.drawRoundedRect(QRectF(bx * p, by * p, 1.5 * p, bh * p), 0.75 * p, 0.75 * p)
    elif name == "check_circle_filled":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawEllipse(QRectF(1.6 * p, 1.6 * p, 12.8 * p, 12.8 * p))
        wpen = QPen(QColor("#FFFFFF"), 1.8 * p)
        wpen.setCapStyle(Qt.PenCapStyle.RoundCap)
        wpen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(wpen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath()
        path.moveTo(4.7 * p, 8.2 * p)
        path.lineTo(7.1 * p, 10.5 * p)
        path.lineTo(11.4 * p, 5.6 * p)
        painter.drawPath(path)
    elif name == "clock_filled":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawEllipse(QRectF(1.6 * p, 1.6 * p, 12.8 * p, 12.8 * p))
        cpen = QPen(QColor("#0F1422"), 1.55 * p)
        cpen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(cpen)
        painter.drawLine(QPoint(int(8.0 * p), int(4.4 * p)), QPoint(int(8.0 * p), int(8.2 * p)))
        painter.drawLine(QPoint(int(8.0 * p), int(8.2 * p)), QPoint(int(10.6 * p), int(9.8 * p)))
    elif name == "alert_circle_filled":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawEllipse(QRectF(1.6 * p, 1.6 * p, 12.8 * p, 12.8 * p))
        epen = QPen(QColor("#0F1422"), 1.8 * p)
        epen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(epen)
        painter.drawLine(QPoint(int(8.0 * p), int(4.6 * p)), QPoint(int(8.0 * p), int(8.8 * p)))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#0F1422"))
        painter.drawEllipse(QRectF(7.1 * p, 10.4 * p, 1.8 * p, 1.8 * p))
    elif name == "upload_circle_filled":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawEllipse(QRectF(1.6 * p, 1.6 * p, 12.8 * p, 12.8 * p))
        upen = QPen(QColor("#FFFFFF"), 1.7 * p)
        upen.setCapStyle(Qt.PenCapStyle.RoundCap)
        upen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(upen)
        painter.drawLine(QPoint(int(8.0 * p), int(10.8 * p)), QPoint(int(8.0 * p), int(5.0 * p)))
        painter.drawLine(QPoint(int(5.4 * p), int(7.4 * p)), QPoint(int(8.0 * p), int(4.8 * p)))
        painter.drawLine(QPoint(int(10.6 * p), int(7.4 * p)), QPoint(int(8.0 * p), int(4.8 * p)))
    elif name == "play_total":
        tri = QPainterPath()
        tri.moveTo(4.0 * p, 3.0 * p)
        tri.lineTo(13.2 * p, 8.0 * p)
        tri.lineTo(4.0 * p, 13.0 * p)
        tri.closeSubpath()
        painter.drawPath(tri)
        painter.drawLine(QPoint(int(3.6 * p), int(8.0 * p)), QPoint(int(9.2 * p), int(8.0 * p)))
    elif name == "chart":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawRoundedRect(QRectF(2.5 * p, 8.5 * p, 2.6 * p, 5.0 * p), 0.7 * p, 0.7 * p)
        painter.drawRoundedRect(QRectF(6.7 * p, 5.2 * p, 2.6 * p, 8.3 * p), 0.7 * p, 0.7 * p)
        painter.drawRoundedRect(QRectF(10.9 * p, 2.8 * p, 2.6 * p, 10.7 * p), 0.7 * p, 0.7 * p)
    elif name == "trending_up":
        path = QPainterPath()
        path.moveTo(2.4 * p, 11.4 * p)
        path.lineTo(6.2 * p, 7.6 * p)
        path.lineTo(9.0 * p, 10.2 * p)
        path.lineTo(13.6 * p, 4.8 * p)
        painter.drawPath(path)
        painter.drawLine(QPoint(int(10.4 * p), int(4.8 * p)), QPoint(int(13.6 * p), int(4.8 * p)))
        painter.drawLine(QPoint(int(13.6 * p), int(4.8 * p)), QPoint(int(13.6 * p), int(8.0 * p)))
    elif name == "settings_gear":
        painter.drawEllipse(QRectF(5.5 * p, 5.5 * p, 5.0 * p, 5.0 * p))
        painter.drawEllipse(QRectF(2.6 * p, 2.6 * p, 10.8 * p, 10.8 * p))
        for dx, dy in ((0, -6.0), (0, 6.0), (-6.0, 0), (6.0, 0)):
            painter.drawLine(
                QPoint(int((8.0 + dx * 0.78) * p), int((8.0 + dy * 0.78) * p)),
                QPoint(int((8.0 + dx * 1.0) * p), int((8.0 + dy * 1.0) * p)),
            )
    elif name == "user_card":
        painter.drawEllipse(QRectF(5.2 * p, 2.6 * p, 5.6 * p, 5.4 * p))
        path = QPainterPath()
        path.moveTo(2.8 * p, 13.4 * p)
        path.cubicTo(2.8 * p, 9.8 * p, 13.2 * p, 9.8 * p, 13.2 * p, 13.4 * p)
        painter.drawPath(path)
    elif name == "more_horiz":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        for x in (3.8, 8.0, 12.2):
            painter.drawEllipse(QRectF((x - 1.05) * p, 6.95 * p, 2.1 * p, 2.1 * p))
    elif name == "pause_circle":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawEllipse(QRectF(1.6 * p, 1.6 * p, 12.8 * p, 12.8 * p))
        cpen = QPen(QColor("#0F1422"), 1.9 * p)
        cpen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(cpen)
        painter.drawLine(QPoint(int(6.4 * p), int(5.6 * p)), QPoint(int(6.4 * p), int(10.4 * p)))
        painter.drawLine(QPoint(int(9.6 * p), int(5.6 * p)), QPoint(int(9.6 * p), int(10.4 * p)))
    elif name == "shield_alert":
        path = QPainterPath()
        path.moveTo(8.0 * p, 2.0 * p)
        path.lineTo(13.2 * p, 4.0 * p)
        path.lineTo(13.2 * p, 8.2 * p)
        path.cubicTo(13.2 * p, 11.4 * p, 10.7 * p, 13.3 * p, 8.0 * p, 14.2 * p)
        path.cubicTo(5.3 * p, 13.3 * p, 2.8 * p, 11.4 * p, 2.8 * p, 8.2 * p)
        path.lineTo(2.8 * p, 4.0 * p)
        path.closeSubpath()
        painter.drawPath(path)
        painter.drawLine(QPoint(int(8.0 * p), int(5.4 * p)), QPoint(int(8.0 * p), int(9.0 * p)))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawEllipse(QRectF(7.2 * p, 10.4 * p, 1.6 * p, 1.6 * p))

    painter.end()
    icon = QIcon(px)
    if len(_ICON_CACHE) > 512:
        _ICON_CACHE.clear()
    _ICON_CACHE[cache_key] = icon
    return icon


def make_rounded_pixmap(
    src: QPixmap,
    width: int,
    height: int,
    radius: float = 6.0,
) -> QPixmap:
    """Scale `src` to cover `(width, height)` cleanly and clip with antialiased rounded corners."""
    if src.isNull() or width <= 0 or height <= 0:
        return QPixmap()
    scaled = src.scaled(
        width,
        height,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    cx = max(0, (scaled.width() - width) // 2)
    cy = max(0, (scaled.height() - height) // 2)
    cropped = scaled.copy(cx, cy, width, height)

    out = QPixmap(width, height)
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0.0, 0.0, float(width), float(height)), radius, radius)
    painter.setClipPath(clip)
    painter.drawPixmap(0, 0, cropped)
    painter.end()
    return out


NAV_ICON_MAP: dict[str, str] = {
    "dashboard": "nav_dashboard",
    "quick_upload": "nav_upload",
    "channels": "nav_channels",
    "descriptions": "nav_template",
    "upload_queue": "nav_queue",
    "publishing_calendar": "calendar",
    "history": "nav_history",
    "settings": "nav_settings",
}


def make_page_title_icon(
    icon_name: str,
    *,
    color: str = "#8E95FF",
    size: int = 16,
    box_size: int = 28,
) -> QLabel:
    """Create a framed V3 vector icon badge to pair beside main PageTitle headings."""
    light = is_light_theme()
    eff_color = "#4F46E5" if (light and color == "#8E95FF") else color
    lbl = QLabel()
    lbl.setObjectName("PageTitleIcon")
    lbl.setFixedSize(box_size, box_size)
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lbl.setPixmap(make_icon(icon_name, eff_color, size).pixmap(size, size))
    lbl.setStyleSheet(
        "QLabel#PageTitleIcon { "
        + (
            "background-color: #EEF2FF; border: 1px solid #C7D2FE; border-radius: 7px; }"
            if light
            else "background-color: #1B2133; border: 1px solid #2E3752; border-radius: 7px; }"
        )
    )
    return lbl


class FlowLayout(QLayout):
    """Standard Qt wrapping flow layout for variable-width tag chips."""

    def __init__(self, parent: QWidget | None = None, margin: int = 0, h_spacing: int = 6, v_spacing: int = 6) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._h_space = h_spacing
        self._v_space = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def __del__(self) -> None:
        while self._items:
            self.takeAt(0)

    def addItem(self, item: QLayoutItem) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:  # noqa: N802
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> QLayoutItem | None:  # noqa: N802
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientation:  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        effective = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x = effective.x()
        y = effective.y()
        line_height = 0

        for item in self._items:
            w = item.sizeHint().width()
            h = item.sizeHint().height()
            next_x = x + w + self._h_space
            if next_x - self._h_space > effective.right() and line_height > 0:
                x = effective.x()
                y = y + line_height + self._v_space
                next_x = x + w + self._h_space
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), item.sizeHint()))
            x = next_x
            line_height = max(line_height, h)

        return y + line_height - rect.y() + m.bottom()


class StatPill(QFrame):
    """Compact two-line metric pill used in Section 01 scan breakdown."""

    def __init__(self, label_text: str, value: str | int = "0", tone: str = "muted", parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("StatPill")
        self._tone = tone
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(1)
        self._lbl = QLabel(label_text)
        self._lbl.setObjectName("StatPillLabel")
        self._val = QLabel(str(value))
        self._val.setObjectName("StatPillValue")
        lay.addWidget(self._lbl)
        lay.addWidget(self._val)
        self.set_value(value, tone)

    def set_value(self, value: str | int, tone: str = "muted") -> None:
        self._tone = tone
        self._val.setText(str(value))
        if is_light_theme():
            color_map = {
                "success": "#047857",
                "warning": "#B45309",
                "error": "#DC2626",
                "info": "#2563EB",
                "primary": "#4338CA",
                "muted": "#0F172A",
            }
        else:
            color_map = {
                "success": QU_TOKENS["success"],
                "warning": QU_TOKENS["warning"],
                "error": QU_TOKENS["error"],
                "info": QU_TOKENS["info"],
                "primary": "#A5AAFF",
                "muted": QU_TOKENS["text_primary"],
            }
        self._val.setStyleSheet(f"font-size: 13px; font-weight: 700; color: {color_map.get(tone, color_map['muted'])};")
        self.setProperty("tone", tone)
        self.style().unpolish(self)
        self.style().polish(self)

    def refresh_theme(self) -> None:
        self.set_value(self._val.text(), self._tone)


class OverrideBadge(QLabel):
    """Compact semantic state badge for Inherited vs Custom vs Unavailable states."""

    def __init__(self, text: str = "Inherited", tone: str = "inherited", parent=None) -> None:
        super().__init__(text, parent)
        self._raw_text = text
        self._tone = tone
        self._last_style_sig: tuple[str, str, str] | None = None
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.set_state(text, tone)

    def _apply_tone_style(self) -> None:
        if is_light_theme():
            palette = {
                "inherited": ("#F1F5F9", "#CBD5E1", "#64748B"),
                "custom": ("#EEF2FF", "#A5B4FC", "#4338CA"),
                "ready": ("#ECFDF5", "#6EE7B7", "#047857"),
                "warning": ("#FFFBEB", "#FCD34D", "#B45309"),
                "none": ("#ECFEFF", "#67E8F9", "#0E7490"),
                "error": ("#FEF2F2", "#FCA5A5", "#B91C1C"),
                "unavailable": ("#F1F5F9", "#CBD5E1", "#64748B"),
                "disabled": ("#F1F5F9", "#CBD5E1", "#64748B"),
            }
        else:
            palette = {
                "inherited": ("#222A34", "#343E4D", "#8B95A5"),
                "custom": ("#1D2140", "#4950A8", "#A5AAFF"),
                "ready": ("#132E26", "#246B54", "#38C998"),
                "warning": ("#2E2414", "#7A5622", "#F0AD55"),
                "none": ("#112A32", "#1F6275", "#22D3EE"),
                "error": ("#311A20", "#7D2F3A", "#F16D75"),
                "unavailable": ("#1C212A", "#2C3544", "#758398"),
                "disabled": ("#1C212A", "#2C3544", "#758398"),
            }
        colors = palette.get(self._tone, palette["inherited"])
        if colors != self._last_style_sig:
            bg, border, fg = colors
            self._last_style_sig = colors
            self.setStyleSheet(
                f"background-color: {bg}; border: 1px solid {border}; color: {fg}; "
                "border-radius: 9px; padding: 2px 8px; font-size: 11px; font-weight: 600;"
            )

    def set_state(self, text: str, tone: str = "inherited") -> None:
        self._raw_text = text
        self._tone = tone
        new_txt = tr(text)
        if new_txt != self.text():
            self.setText(new_txt)
        self._apply_tone_style()

    def refresh_language(self) -> None:
        new_txt = tr(self._raw_text)
        if new_txt != self.text():
            self.setText(new_txt)

    def refresh_theme(self) -> None:
        self._apply_tone_style()


class EmptyStateWidget(QFrame):
    """Restrained desktop empty-state placeholder with optional primary action."""

    def __init__(
        self,
        icon_name: str,
        title_text: str,
        description_text: str,
        *,
        action_text: str | None = None,
        on_action=None,
        compact: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("EmptyStateCard")
        lay = QVBoxLayout(self)
        if compact:
            lay.setContentsMargins(16, 14, 16, 14)
            lay.setSpacing(6)
        else:
            lay.setContentsMargins(24, 28, 24, 28)
            lay.setSpacing(10)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        icon_box = QLabel()
        icon_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box_sz = 34 if compact else 44
        icon_sz = 16 if compact else 20
        icon_box.setFixedSize(box_sz, box_sz)
        self._icon_lbl = icon_box
        self._icon_sz = icon_sz
        self._icon_name = icon_name
        icon_box.setProperty("_ytbs_self_themed", True)
        lay.addWidget(icon_box, 0, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)

        title = QLabel(title_text)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._title_lbl = title
        title.setProperty("_ytbs_self_themed", True)
        lay.addWidget(title)

        desc = QLabel(description_text)
        desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        desc.setWordWrap(True)
        desc.setMaximumWidth(420)
        self._desc_lbl = desc
        desc.setProperty("_ytbs_self_themed", True)
        self._compact = compact
        lay.addWidget(desc)
        self.refresh_theme()

        self.action_btn: QPushButton | None = None
        if action_text:
            btn = QPushButton(action_text)
            btn.setObjectName("PrimaryButton")
            btn.setIcon(make_icon("folder", "#FFFFFF", 14))
            if on_action is not None:
                btn.clicked.connect(on_action)
            lay.addSpacing(4)
            lay.addWidget(btn, 0, Qt.AlignmentFlag.AlignCenter)
            self.action_btn = btn

    def refresh_theme(self) -> None:
        light = is_light_theme()
        box_sz = 34 if self._compact else 44
        ic_col = "#4F46E5" if light else "#8B95A5"
        box_bg = "#EEF2FF" if light else "#222A34"
        box_bd = "#C7D2FE" if light else "#343E4D"
        title_col = "#0F172A" if light else "#F1F5F9"
        desc_col = "#475569" if light else "#8B95A5"
        self._icon_lbl.setPixmap(make_icon(self._icon_name, ic_col, self._icon_sz).pixmap(self._icon_sz, self._icon_sz))
        self._icon_lbl.setStyleSheet(
            f"background-color: {box_bg}; border: 1px solid {box_bd}; border-radius: {box_sz // 2}px;"
        )
        self._title_lbl.setStyleSheet(
            f"font-size: {'13px' if self._compact else '15px'}; font-weight: 600; color: {title_col};"
        )
        self._desc_lbl.setStyleSheet(f"font-size: 12px; color: {desc_col};")


def make_field_group(label_text: str, widget: QWidget, badge: QWidget | None = None) -> QWidget:
    """Create a label-above-control wrapper to prevent horizontal form clipping."""
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    hdr = QHBoxLayout()
    hdr.setContentsMargins(0, 0, 0, 0)
    hdr.setSpacing(6)
    lbl = QLabel(label_text)
    lbl.setObjectName("FieldLabel")
    hdr.addWidget(lbl)
    hdr.addStretch(1)
    if badge is not None:
        hdr.addWidget(badge)
    lay.addLayout(hdr)
    lay.addWidget(widget)
    return box


def make_divider() -> QFrame:
    """1px subtle horizontal divider."""
    line = QFrame()
    line.setObjectName("QuickDivider")
    line.setFixedHeight(1)
    return line


def make_vdivider() -> QFrame:
    """1px subtle vertical toolbar divider."""
    line = QFrame()
    line.setObjectName("QuickVDivider")
    line.setFixedWidth(1)
    line.setFixedHeight(20)
    return line


class SettingTileCard(QFrame):
    """Clickable summary tile inside Batch Settings that toggles its inline editor drawer."""

    clicked = Signal(str)

    def __init__(
        self,
        key: str,
        icon_name: str,
        title_text: str,
        summary_text: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.key = key
        self._icon_name = icon_name
        self._raw_title = title_text
        self._raw_summary = summary_text
        self._active = False
        self._override_count = 0

        self.setObjectName("SettingTileCard")
        self.setProperty("active", False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(54)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(8)

        self._icon_lbl = QLabel()
        self._icon_lbl.setProperty("_ytbs_self_themed", True)
        self._icon_lbl.setFixedSize(26, 26)
        self._icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._icon_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(2)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(4)
        self._title_lbl = QLabel(tr(title_text))
        self._title_lbl.setObjectName("SettingTileTitle")
        self._title_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._ovr_dot = QLabel("")
        self._ovr_dot.setObjectName("SettingTileOverrideBadge")
        self._ovr_dot.setVisible(False)
        self._ovr_dot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        top_row.addWidget(self._title_lbl, 1)
        top_row.addWidget(self._ovr_dot, 0)

        self._summary_lbl = QLabel(tr(summary_text))
        self._summary_lbl.setObjectName("SettingTileSummary")
        self._summary_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        col.addLayout(top_row)
        col.addWidget(self._summary_lbl)

        lay.addWidget(self._icon_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(col, 1)
        self._sync_styles()

    def set_active(self, active: bool) -> None:
        if self._active == active:
            return
        self._active = active
        self.setProperty("active", active)
        self.style().unpolish(self)
        self.style().polish(self)
        self._sync_styles()

    def set_summary(self, summary_text: str, override_count: int = 0) -> None:
        self._raw_summary = summary_text
        self._override_count = max(0, int(override_count))
        self._summary_lbl.setText(tr(summary_text))
        if self._override_count > 0:
            self._ovr_dot.setText(f"{self._override_count}")
            self._ovr_dot.setToolTip(tr(f"{self._override_count} video(s) have custom overrides"))
            self._ovr_dot.setVisible(True)
        else:
            self._ovr_dot.setVisible(False)

    def refresh_language(self) -> None:
        self._title_lbl.setText(tr(self._raw_title))
        self._summary_lbl.setText(tr(self._raw_summary))
        if self._override_count > 0:
            self._ovr_dot.setToolTip(tr(f"{self._override_count} video(s) have custom overrides"))

    def refresh_theme(self) -> None:
        self._sync_styles()

    def _sync_styles(self) -> None:
        light = is_light_theme()
        if self._active:
            ic_color = "#4F46E5" if light else "#A5AAFF"
            bg_col = "#E0E7FF" if light else "#252D52"
        else:
            ic_color = "#475569" if light else "#8E95FF"
            bg_col = "#F1F5F9" if light else "#1D243C"
        self._icon_lbl.setPixmap(make_icon(self._icon_name, ic_color, 14).pixmap(14, 14))
        self._icon_lbl.setStyleSheet(f"background-color: {bg_col}; border-radius: 7px;")

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.pos()):
            self.clicked.emit(self.key)
        super().mouseReleaseEvent(event)


class PublishProgressPillBar(QWidget):
    """Slim antialiased gradient progress bar for Upload Queue rows (Dark & Light self-themed)."""

    def __init__(self, height: int = 7, parent=None) -> None:
        super().__init__(parent)
        self._ytbs_self_themed = True
        self._percent = 0
        self._tone = "active"
        self.setFixedHeight(max(6, int(height)))
        self.setMinimumWidth(68)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_progress(self, percent: int, tone: str = "active") -> None:
        self._percent = max(0, min(100, int(percent)))
        self._tone = str(tone or "active").lower()
        self.update()

    def refresh_theme(self) -> None:
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        light = is_light_theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.0, 0.0, float(self.width()), float(self.height()))
        radius = rect.height() / 2.0

        track = QColor("#E2E8F0" if light else "#232A42")
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track)
        painter.drawRoundedRect(rect, radius, radius)

        if self._percent > 0:
            fill_w = max(rect.height(), rect.width() * (self._percent / 100.0))
            fill_w = min(rect.width(), fill_w)
            fill_rect = QRectF(0.0, 0.0, fill_w, rect.height())
            grad = QLinearGradient(0.0, 0.0, fill_w, 0.0)
            if self._tone in ("completed", "scheduled", "verified"):
                grad.setColorAt(0.0, QColor("#22C55E" if light else "#34D399"))
                grad.setColorAt(1.0, QColor("#10B981"))
            elif self._tone in ("failed", "cancelled", "error"):
                grad.setColorAt(0.0, QColor("#EF4444"))
                grad.setColorAt(1.0, QColor("#F87171"))
            elif self._tone in ("warning", "requires_attention", "awaiting_confirmation", "paused", "stopped"):
                grad.setColorAt(0.0, QColor("#F59E0B"))
                grad.setColorAt(1.0, QColor("#FBBF24"))
            else:
                grad.setColorAt(0.0, QColor("#4F46E5" if light else "#5B6BFF"))
                grad.setColorAt(1.0, QColor("#7C3AED" if light else "#917BFF"))
            painter.setBrush(grad)
            painter.drawRoundedRect(fill_rect, radius, radius)
        painter.end()


class PublishStatusBadge(QFrame):
    """Icon + soft-tinted rounded capsule badge for Upload Queue status column."""

    def __init__(self, text: str, status_key: str, parent=None) -> None:
        super().__init__(parent)
        self._ytbs_self_themed = True
        self._raw_text = text
        self._status_key = status_key
        self.setFixedHeight(26)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(7, 2, 8, 2)
        lay.setSpacing(5)

        self._ic_lbl = QLabel()
        self._ic_lbl._ytbs_self_themed = True
        self._ic_lbl.setFixedSize(14, 14)
        self._txt_lbl = QLabel()
        self._txt_lbl._ytbs_self_themed = True
        lay.addWidget(self._ic_lbl)
        lay.addWidget(self._txt_lbl)
        self.set_status(text, status_key)

    def set_status(self, text: str, status_key: str) -> None:
        self._raw_text = text
        self._status_key = status_key
        self._txt_lbl.setText(tr(text))
        light = is_light_theme()
        key = (status_key or "").strip().lower()
        if key in ("completed", "scheduled", "verified"):
            bg, bd, ic_col, fg = (
                ("#ECFDF5", "#6EE7B7", "#10B981", "#047857")
                if light
                else ("#11322A", "#1F5D4A", "#22C55E", "#4ADE80")
            )
            ic_name = "check_circle_filled"
        elif key in (
            "uploading",
            "processing",
            "details_saving",
            "thumbnail_saving",
            "visibility_configuring",
            "verifying",
            "authenticating",
            "preparing",
            "browser_starting",
        ):
            bg, bd, ic_col, fg = (
                ("#EEF2FF", "#A5B4FC", "#4F46E5", "#3730A3")
                if light
                else ("#1D254D", "#3B4A96", "#6B78FF", "#97A5FF")
            )
            ic_name = "upload_circle_filled"
        elif key in ("failed", "cancelled", "error"):
            bg, bd, ic_col, fg = (
                ("#FEF2F2", "#FCA5A5", "#DC2626", "#991B1B")
                if light
                else ("#341822", "#7C2D3A", "#EF4444", "#FCA5A5")
            )
            ic_name = "alert_circle_filled"
        elif key in ("requires_attention", "awaiting_confirmation", "paused", "stopped"):
            bg, bd, ic_col, fg = (
                ("#FFFBEB", "#FCD34D", "#D97706", "#92400E")
                if light
                else ("#312414", "#785322", "#F59E0B", "#FCD34D")
            )
            ic_name = "alert_circle_filled"
        else:
            bg, bd, ic_col, fg = (
                ("#F1F5F9", "#CBD5E1", "#64748B", "#475569")
                if light
                else ("#21273A", "#333D58", "#8A96B0", "#CBD5E1")
            )
            ic_name = "clock_filled"

        self.setStyleSheet(
            f"PublishStatusBadge {{ background-color: {bg}; border: 1px solid {bd}; border-radius: 13px; }}"
        )
        self._ic_lbl.setPixmap(make_icon(ic_name, ic_col, 14).pixmap(14, 14))
        self._ic_lbl.setStyleSheet("background: transparent; border: none;")
        self._txt_lbl.setStyleSheet(
            f"background: transparent; border: none; color: {fg}; font-size: 12px; font-weight: 600;"
        )

    def refresh_theme(self) -> None:
        self.set_status(self._raw_text, self._status_key)

    def refresh_language(self) -> None:
        self.set_status(self._raw_text, self._status_key)


class _TimelineGutter(QWidget):
    """Left vertical rail + node indicator for one Live Activity event row."""

    def __init__(self, tone: str = "info", parent=None) -> None:
        super().__init__(parent)
        self._ytbs_self_themed = True
        self._tone = tone
        self._has_prev = False
        self._has_next = False
        self.setFixedWidth(22)
        self.setMinimumHeight(26)

    def set_links(self, *, has_prev: bool, has_next: bool) -> None:
        self._has_prev = bool(has_prev)
        self._has_next = bool(has_next)
        self.update()

    def set_tone(self, tone: str) -> None:
        self._tone = tone
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        light = is_light_theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        cx = self.width() / 2.0
        cy = 12.0
        r = 6.5

        if self._tone == "success":
            node_col = QColor("#10B981" if light else "#22C55E")
            rail_col = QColor("#A7F3D0" if light else "#1E6B47")
        elif self._tone == "error":
            node_col = QColor("#DC2626" if light else "#EF4444")
            rail_col = QColor("#FECACA" if light else "#7A2D39")
        elif self._tone == "warning":
            node_col = QColor("#D97706" if light else "#F59E0B")
            rail_col = QColor("#FDE68A" if light else "#7A5622")
        else:
            node_col = QColor("#4F46E5" if light else "#6172FF")
            rail_col = QColor("#C7D2FE" if light else "#384685")

        rail_pen = QPen(rail_col, 2.0)
        painter.setPen(rail_pen)
        if self._has_prev:
            painter.drawLine(QPoint(int(cx), 0), QPoint(int(cx), int(cy - r)))
        if self._has_next:
            painter.drawLine(QPoint(int(cx), int(cy + r)), QPoint(int(cx), self.height()))

        # Subtle glow ring on active/info nodes in Dark Mode
        if self._tone == "info":
            halo = QColor(node_col)
            halo.setAlpha(60 if not light else 45)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(halo)
            painter.drawEllipse(QRectF(cx - (r + 3.0), cy - (r + 3.0), (r + 3.0) * 2, (r + 3.0) * 2))

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(node_col)
        painter.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

        if self._tone == "success":
            cpen = QPen(QColor("#FFFFFF"), 1.65)
            cpen.setCapStyle(Qt.PenCapStyle.RoundCap)
            cpen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(cpen)
            path = QPainterPath()
            path.moveTo(cx - 3.1, cy + 0.3)
            path.lineTo(cx - 0.8, cy + 2.6)
            path.lineTo(cx + 3.3, cy - 2.3)
            painter.drawPath(path)
        elif self._tone == "warning":
            cpen = QPen(QColor("#FFFFFF"), 1.65)
            cpen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(cpen)
            painter.drawLine(QPoint(int(cx), int(cy - 3)), QPoint(int(cx), int(cy + 1)))
            painter.drawPoint(QPoint(int(cx), int(cy + 3)))
        elif self._tone == "error":
            cpen = QPen(QColor("#FFFFFF"), 1.6)
            cpen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(cpen)
            painter.drawLine(QPoint(int(cx - 2.5), int(cy - 2.5)), QPoint(int(cx + 2.5), int(cy + 2.5)))
            painter.drawLine(QPoint(int(cx + 2.5), int(cy - 2.5)), QPoint(int(cx - 2.5), int(cy + 2.5)))
        painter.end()


class ActivityTimelineWidget(QFrame):
    """Continuous vertical event timeline for Publish Live Activity feed."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._ytbs_self_themed = True
        self.setObjectName("LiveActivityFeedHost")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._host = QWidget()
        self._host.setObjectName("QuickScrollHost")
        self._list_lay = QVBoxLayout(self._host)
        self._list_lay.setContentsMargins(2, 4, 4, 4)
        self._list_lay.setSpacing(0)
        self._list_lay.addStretch(1)

        self._empty_lbl = QLabel(tr("Activity events will appear here when upload starts."))
        self._empty_lbl.setObjectName("MetaText")
        self._empty_lbl.setWordWrap(True)
        self._list_lay.insertWidget(0, self._empty_lbl)

        self._scroll.setWidget(self._host)
        outer.addWidget(self._scroll)
        self._rows: list[tuple[_TimelineGutter, QLabel, QLabel, str]] = []

    def _update_rail_links(self) -> None:
        # Layout order: index 0 is newest (top), index n-1 is oldest (bottom) above the stretch.
        total = len(self._rows)
        for i in range(self._list_lay.count() - 1):
            w = self._list_lay.itemAt(i).widget()
            if w is None or w is self._empty_lbl:
                continue
            gutter = w.findChild(_TimelineGutter)
            if gutter is not None:
                gutter.set_links(has_prev=(i > 0), has_next=(i < total - 1))

    def clear_events(self) -> None:
        while self._list_lay.count() > 1:
            it = self._list_lay.takeAt(0)
            w = it.widget()
            if w is not None and w is not self._empty_lbl:
                w.deleteLater()
        self._rows.clear()
        self._empty_lbl.setText(tr("Activity events will appear here when upload starts."))
        self._list_lay.insertWidget(0, self._empty_lbl)
        self._empty_lbl.setVisible(True)

    def add_event(self, timestamp: str, message: str, tone: str = "info") -> None:
        self._empty_lbl.setVisible(False)
        row_w = QWidget()
        row_w._ytbs_self_themed = True
        rlay = QHBoxLayout(row_w)
        rlay.setContentsMargins(2, 0, 2, 0)
        rlay.setSpacing(10)

        gutter = _TimelineGutter(tone)
        ts_lbl = QLabel(timestamp)
        ts_lbl._ytbs_self_themed = True
        ts_lbl.setFixedWidth(56)

        msg_lbl = QLabel(message)
        msg_lbl._ytbs_self_themed = True
        msg_lbl.setWordWrap(True)

        ts_wrap = QVBoxLayout()
        ts_wrap.setContentsMargins(0, 4, 0, 11)
        ts_wrap.addWidget(ts_lbl)
        ts_wrap.addStretch(1)

        msg_wrap = QVBoxLayout()
        msg_wrap.setContentsMargins(0, 4, 0, 11)
        msg_wrap.addWidget(msg_lbl)
        msg_wrap.addStretch(1)

        rlay.addWidget(gutter, 0)
        rlay.addLayout(ts_wrap, 0)
        rlay.addLayout(msg_wrap, 1)

        self._style_row_text(ts_lbl, msg_lbl)
        self._list_lay.insertWidget(0, row_w)
        self._rows.append((gutter, ts_lbl, msg_lbl, tone))

        # Keep bounded history for UI snappiness
        while len(self._rows) > 80:
            self._rows.pop(0)
            idx = self._list_lay.count() - 2
            if idx >= 0:
                it = self._list_lay.takeAt(idx)
                w = it.widget()
                if w is not None and w is not self._empty_lbl:
                    w.deleteLater()
        self._update_rail_links()

    @staticmethod
    def _style_row_text(ts_lbl: QLabel, msg_lbl: QLabel) -> None:
        light = is_light_theme()
        ts_fg = "#64748B" if light else "#8B95A5"
        msg_fg = "#1E293B" if light else "#E2E8F0"
        ts_lbl.setStyleSheet(f"color: {ts_fg}; font-size: 12px;")
        msg_lbl.setStyleSheet(f"color: {msg_fg}; font-size: 12.5px;")

    def refresh_theme(self) -> None:
        for gutter, ts_lbl, msg_lbl, tone in self._rows:
            gutter.set_tone(tone)
            self._style_row_text(ts_lbl, msg_lbl)


class MediaGridCard(QFrame):
    """Frame.io-inspired 16:9 media card for Grid View inside Media Queue."""

    focused = Signal(str)
    toggled = Signal(str, bool)

    def __init__(self, item_key: str, parent=None) -> None:
        super().__init__(parent)
        self.item_key = item_key
        self.setObjectName("MediaGridCard")
        self.setFixedWidth(214)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        thumb_box = QFrame()
        thumb_box.setObjectName("MediaGridThumbBox")
        thumb_box.setFixedSize(196, 110)
        tb_lay = QVBoxLayout(thumb_box)
        tb_lay.setContentsMargins(6, 6, 6, 6)
        tb_lay.setSpacing(0)

        top_overlay = QHBoxLayout()
        self.check_cb = QCheckBox()
        self.check_cb.setObjectName("TableRowCheckBox")
        self.check_cb.stateChanged.connect(
            lambda st: self.toggled.emit(self.item_key, st != 0)
        )
        self.dur_pill = QLabel("—")
        self.dur_pill.setObjectName("GridDurationPill")
        top_overlay.addWidget(self.check_cb)
        top_overlay.addStretch(1)
        top_overlay.addWidget(self.dur_pill)

        self.thumb_lbl = QLabel("")
        self.thumb_lbl.setObjectName("GridThumbLabel")
        self.thumb_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb_lbl.setScaledContents(False)
        self.thumb_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        tb_lay.addLayout(top_overlay)
        tb_lay.addWidget(self.thumb_lbl, 1)
        lay.addWidget(thumb_box)

        self.title_lbl = QLabel("")
        self.title_lbl.setObjectName("GridCardTitle")
        self.title_lbl.setWordWrap(False)
        lay.addWidget(self.title_lbl)

        self.thumb_source_lbl = QLabel("")
        self.thumb_source_lbl.setObjectName("GridThumbSourceLabel")
        self.thumb_source_lbl.setStyleSheet("background: transparent; font-size: 11px; color: #8B95A5;")
        self.thumb_source_lbl.setWordWrap(False)
        lay.addWidget(self.thumb_source_lbl)

        bot_row = QHBoxLayout()
        bot_row.setContentsMargins(0, 0, 0, 0)
        bot_row.setSpacing(6)
        self.meta_lbl = QLabel("")
        self.meta_lbl.setObjectName("MetaText")
        self.status_badge = OverrideBadge("Ready", "ready")
        bot_row.addWidget(self.meta_lbl, 1)
        bot_row.addWidget(self.status_badge, 0)
        lay.addLayout(bot_row)

    def set_focused_state(self, is_focused: bool) -> None:
        self.setProperty("focused", is_focused)
        self.style().unpolish(self)
        self.style().polish(self)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.focused.emit(self.item_key)
        super().mouseReleaseEvent(event)


class AutoSizeStackedWidget(QStackedWidget):
    """QStackedWidget that sizes itself to the current active page instead of the tallest hidden page."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.currentChanged.connect(self._on_page_changed)

    def addWidget(self, widget: QWidget) -> int:  # noqa: N802
        idx = super().addWidget(widget)
        self._sync_policies(self.currentIndex())
        return idx

    def _sync_policies(self, active_idx: int) -> None:
        for i in range(self.count()):
            w = self.widget(i)
            if w is None:
                continue
            pol = w.sizePolicy()
            pol.setVerticalPolicy(
                QSizePolicy.Policy.Preferred if i == active_idx else QSizePolicy.Policy.Ignored
            )
            w.setSizePolicy(pol)
            w.updateGeometry()
        self.updateGeometry()

    def _on_page_changed(self, idx: int) -> None:
        self._sync_policies(idx)
        cur = self.currentWidget()
        if cur is not None and cur.layout() is not None:
            cur.layout().activate()
        p = self.parentWidget()
        while p is not None:
            if p.layout() is not None:
                p.layout().activate()
            p.updateGeometry()
            if p.objectName() in ("BatchSettingsDrawer", "InspectorCard", "QuickSectionCard"):
                break
            p = p.parentWidget()

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        cur = self.currentWidget()
        return bool(cur is not None and cur.hasHeightForWidth())

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        cur = self.currentWidget()
        if cur is not None and cur.hasHeightForWidth():
            return cur.heightForWidth(width)
        return self.sizeHint().height()

    def sizeHint(self) -> QSize:  # noqa: N802
        cur = self.currentWidget()
        if cur is not None:
            sh = cur.sizeHint()
            if cur.hasHeightForWidth() and self.width() > 60:
                h = cur.heightForWidth(self.width())
                if h > 0:
                    return QSize(sh.width(), h)
            return sh
        return super().sizeHint()

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        cur = self.currentWidget()
        if cur is not None:
            sh = cur.minimumSizeHint()
            if cur.hasHeightForWidth() and self.width() > 60:
                h = cur.heightForWidth(self.width())
                if h > 0:
                    return QSize(sh.width(), h)
            return sh
        return super().minimumSizeHint()
