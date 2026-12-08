"""Reusable Quick Upload V3 UI primitives: tokens, vector icons, flow layout, badges, and empty states."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from ui.i18n import tr
from ui.styles.theme_manager import is_light_theme
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLayoutItem,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)


QU_TOKENS: dict[str, str] = {
    "app_bg": "#101319",
    "header_bg": "#151A22",
    "surface": "#191E25",
    "subtle": "#1E2530",
    "elevated": "#222A34",
    "hover": "#293341",
    "divider": "#343E4D",
    "border": "#2A3342",
    "primary": "#7C83FF",
    "primary_hover": "#8D93FF",
    "primary_pressed": "#686FE8",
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


def make_icon(name: str, color: str = "#CBD5E1", size: int = 15) -> QIcon:
    """Render a crisp HiDPI anti-aliased vector QIcon without external asset files."""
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

    painter.end()
    return QIcon(px)


NAV_ICON_MAP: dict[str, str] = {
    "dashboard": "nav_dashboard",
    "quick_upload": "nav_upload",
    "channels": "nav_channels",
    "descriptions": "nav_template",
    "video_library": "nav_library",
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
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.set_state(text, tone)

    def set_state(self, text: str, tone: str = "inherited") -> None:
        self._raw_text = text
        self._tone = tone
        self.setText(tr(text))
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
        bg, border, fg = palette.get(tone, palette["inherited"])
        self.setStyleSheet(
            f"background-color: {bg}; border: 1px solid {border}; color: {fg}; "
            "border-radius: 9px; padding: 2px 8px; font-size: 11px; font-weight: 600;"
        )

    def refresh_language(self) -> None:
        self.set_state(self._raw_text, self._tone)

    def refresh_theme(self) -> None:
        self.set_state(self._raw_text, self._tone)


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
        icon_box.setPixmap(make_icon(icon_name, "#8B95A5", icon_sz).pixmap(icon_sz, icon_sz))
        icon_box.setStyleSheet(
            f"background-color: #222A34; border: 1px solid #343E4D; border-radius: {box_sz // 2}px;"
        )
        lay.addWidget(icon_box, 0, Qt.AlignmentFlag.AlignCenter)

        title = QLabel(title_text)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet(
            f"font-size: {'13px' if compact else '15px'}; font-weight: 600; color: #F1F5F9;"
        )
        lay.addWidget(title)

        desc = QLabel(description_text)
        desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        desc.setWordWrap(True)
        desc.setMaximumWidth(420)
        desc.setStyleSheet("font-size: 12px; color: #8B95A5;")
        lay.addWidget(desc)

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
