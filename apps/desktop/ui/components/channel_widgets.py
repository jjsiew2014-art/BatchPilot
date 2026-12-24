"""Reusable Premium Dark UI widgets for the redesigned Channel Management page."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QIcon,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui.components.quick_upload_widgets import make_icon
from ui.components.status_badge import StatusBadge
from ui.i18n import tr
from ui.styles.theme_manager import is_light_theme

_HANDLE_IN_URL_RE = re.compile(r"youtube\.com/(@[A-Za-z0-9._-]+)", re.IGNORECASE)
_UC_ID_IN_URL_RE = re.compile(r"(UC[a-zA-Z0-9_-]{10,})")

_AVATAR_GRADIENTS: tuple[tuple[str, str], ...] = (
    ("#6366F1", "#8B5CF6"),  # Indigo -> Violet
    ("#0EA5E9", "#6366F1"),  # Sky -> Indigo
    ("#10B981", "#0D9488"),  # Emerald -> Teal
    ("#F59E0B", "#EA580C"),  # Amber -> Orange
    ("#EC4899", "#8B5CF6"),  # Pink -> Violet
    ("#3B82F6", "#06B6D4"),  # Blue -> Cyan
)


def format_compact_number(value: int | float | None) -> str:
    """Format large counters cleanly as 956, 2.3K, 1.2M, etc."""
    if value is None:
        return "—"
    try:
        n = float(value)
    except (TypeError, ValueError):
        return "—"
    if n < 0:
        return "0"
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.1f}".rstrip("0").rstrip(".") + "B"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}".rstrip("0").rstrip(".") + "M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}".rstrip("0").rstrip(".") + "K"
    return str(int(round(n)))


def resolve_channel_handle(
    ch: dict[str, Any],
    ov: dict[str, Any],
    pv4: dict[str, Any],
) -> str:
    """Return @handle from verified identity or channel URL, else empty string."""
    raw = str(
        ov.get("verified_channel_handle")
        or pv4.get("verified_channel_handle")
        or ""
    ).strip()
    if raw:
        return raw if raw.startswith("@") else f"@{raw}"
    url = str(ch.get("url") or "").strip()
    if url.startswith("@"):
        return url
    m = _HANDLE_IN_URL_RE.search(url)
    if m:
        return m.group(1)
    return ""


def resolve_verified_channel_id(
    ch: dict[str, Any],
    ov: dict[str, Any],
    pv4: dict[str, Any],
) -> str:
    """Return verified YouTube UC... channel ID when available, else empty string."""
    raw = str(
        ov.get("verified_channel_id")
        or pv4.get("verified_channel_id")
        or ""
    ).strip()
    if raw:
        return raw
    url = str(ch.get("url") or "").strip()
    m = _UC_ID_IN_URL_RE.search(url)
    return m.group(1) if m else ""


def resolve_youtube_url(
    ch: dict[str, Any],
    ov: dict[str, Any],
    pv4: dict[str, Any],
) -> str:
    """Build the best openable YouTube URL for a channel."""
    raw_url = str(ch.get("url") or "").strip()
    if raw_url.startswith(("http://", "https://")):
        return raw_url
    if raw_url.startswith("@"):
        return f"https://www.youtube.com/{raw_url}"
    handle = resolve_channel_handle(ch, ov, pv4)
    if handle:
        return f"https://www.youtube.com/{handle}"
    ver_id = resolve_verified_channel_id(ch, ov, pv4)
    if ver_id:
        return f"https://www.youtube.com/channel/{ver_id}"
    return "https://studio.youtube.com"


def channel_connection_state(
    ch: dict[str, Any],
    ov: dict[str, Any],
    pv4: dict[str, Any],
) -> tuple[str, str, str]:
    """Return (auth_status, display_label, badge_status_key) for human-friendly display."""
    auth_st = str(ov.get("auth_status") or pv4.get("auth_status") or "not_configured").strip().lower()
    if not bool(ch.get("is_enabled", True)):
        return auth_st, "Disabled", "disabled"
    if auth_st == "authenticated":
        return auth_st, "Connected", "connected"
    if auth_st == "session_expired":
        return auth_st, "Session Expired", "session_expired"
    if auth_st == "channel_mismatch":
        return auth_st, "Mismatch", "channel_mismatch"
    if auth_st in ("requires_user_attention", "requires_attention"):
        return auth_st, "Needs Attention", "warning"
    if auth_st in ("login_unknown", "pending"):
        return auth_st, "Unverified", "warning"
    return auth_st, "Disconnected", "idle"


def _channel_initials(name: str) -> str:
    text = str(name or "").strip()
    if not text:
        return "?"
    parts = [p for p in re.split(r"\s+", text) if p]
    if len(parts) >= 2 and parts[0][0].isascii() and parts[1][0].isascii():
        return (parts[0][0] + parts[1][0]).upper()
    return text[0].upper()


def _channel_gradient_pair(seed: str) -> tuple[str, str]:
    digest = hashlib.sha256(str(seed or "channel").encode("utf-8", errors="ignore")).digest()
    return _AVATAR_GRADIENTS[digest[0] % len(_AVATAR_GRADIENTS)]


_AVATAR_PIXMAP_CACHE: dict[tuple[str, str, int, str, int, float, bool], QPixmap] = {}


def render_channel_avatar_pixmap(
    name: str,
    seed: str = "",
    size: int = 34,
    avatar_path: str | None = None,
    *,
    device_pixel_ratio: float = 2.0,
) -> QPixmap:
    """Render a HiDPI anti-aliased circular channel avatar (cached image or deterministic monogram)."""
    scale = max(1.0, float(device_pixel_ratio))
    light = is_light_theme()
    ap_str = str(avatar_path or "").strip()
    mtime_ns = 0
    if ap_str:
        try:
            st = Path(ap_str).stat()
            mtime_ns = int(st.st_mtime_ns)
        except OSError:
            ap_str = ""
    cache_key = (str(name or ""), str(seed or ""), int(size), ap_str, mtime_ns, round(scale, 2), light)
    cached = _AVATAR_PIXMAP_CACHE.get(cache_key)
    if cached is not None and not cached.isNull():
        return cached
    px_size = max(16, int(round(size * scale)))
    out = QPixmap(px_size, px_size)
    out.fill(Qt.GlobalColor.transparent)
    out.setDevicePixelRatio(scale)

    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    d = float(size)
    rect = QRectF(0.75, 0.75, d - 1.5, d - 1.5)
    clip = QPainterPath()
    clip.addEllipse(rect)
    painter.setClipPath(clip)

    loaded: QPixmap | None = None
    if avatar_path:
        p = Path(avatar_path)
        if p.is_file():
            pm = QPixmap(str(p))
            if not pm.isNull():
                loaded = pm

    if loaded is not None:
        scaled = loaded.scaled(
            px_size,
            px_size,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        sx = max(0, (scaled.width() - px_size) // 2)
        sy = max(0, (scaled.height() - px_size) // 2)
        cropped = scaled.copy(sx, sy, px_size, px_size)
        cropped.setDevicePixelRatio(scale)
        painter.drawPixmap(QRectF(0.0, 0.0, d, d), cropped, QRectF(0.0, 0.0, float(px_size), float(px_size)))
    else:
        c1, c2 = _channel_gradient_pair(seed or name or "channel")
        grad = QLinearGradient(0.0, 0.0, d, d)
        grad.setColorAt(0.0, QColor(c1))
        grad.setColorAt(1.0, QColor(c2))
        painter.fillRect(rect, grad)

        initials = _channel_initials(name)
        font = QFont()
        font.setBold(True)
        font.setPixelSize(max(9, int(d * (0.38 if len(initials) == 2 else 0.44))))
        painter.setFont(font)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, initials)

    painter.setClipping(False)
    ring_color = QColor("#CBD5E1") if light else QColor(255, 255, 255, 38)
    painter.setPen(QPen(ring_color, 1.0))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(rect)
    painter.end()
    if len(_AVATAR_PIXMAP_CACHE) > 256:
        _AVATAR_PIXMAP_CACHE.clear()
    _AVATAR_PIXMAP_CACHE[cache_key] = out
    return out


def make_channel_avatar_icon(
    name: str,
    seed: str = "",
    size: int = 20,
    avatar_path: str | None = None,
) -> QIcon:
    """Build a crisp HiDPI circular QIcon matching Channel Management's recognized channel avatar."""
    return QIcon(render_channel_avatar_pixmap(name, seed=seed, size=size, avatar_path=avatar_path))


class ChannelAvatarWidget(QWidget):
    """Anti-aliased circular channel avatar with optional image file or deterministic gradient monogram."""

    def __init__(
        self,
        name: str = "",
        seed: str = "",
        size: int = 46,
        avatar_path: str | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._name = name
        self._seed = seed or name or "channel"
        self._size = size
        self._pixmap: QPixmap | None = None
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.set_channel(name, seed, avatar_path)

    def set_channel(
        self,
        name: str,
        seed: str = "",
        avatar_path: str | None = None,
    ) -> None:
        self._name = str(name or "").strip()
        self._seed = str(seed or self._name or "channel")
        self._pixmap = None
        if avatar_path:
            p = Path(avatar_path)
            if p.is_file():
                pm = QPixmap(str(p))
                if not pm.isNull():
                    self._pixmap = pm
        self.update()

    def _initials(self) -> str:
        text = self._name.strip()
        if not text:
            return "?"
        parts = [p for p in re.split(r"\s+", text) if p]
        if len(parts) >= 2 and parts[0][0].isascii() and parts[1][0].isascii():
            return (parts[0][0] + parts[1][0]).upper()
        return text[0].upper()

    def _gradient_pair(self) -> tuple[str, str]:
        digest = hashlib.sha256(self._seed.encode("utf-8", errors="ignore")).digest()
        return _AVATAR_GRADIENTS[digest[0] % len(_AVATAR_GRADIENTS)]

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        d = float(min(self.width(), self.height()))
        rect = QRectF(1.0, 1.0, d - 2.0, d - 2.0)

        clip = QPainterPath()
        clip.addEllipse(rect)
        painter.setClipPath(clip)

        if self._pixmap is not None and not self._pixmap.isNull():
            scaled = self._pixmap.scaled(
                int(d),
                int(d),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            sx = max(0, (scaled.width() - int(d)) // 2)
            sy = max(0, (scaled.height() - int(d)) // 2)
            painter.drawPixmap(0, 0, scaled.copy(sx, sy, int(d), int(d)))
        else:
            c1, c2 = self._gradient_pair()
            grad = QLinearGradient(0.0, 0.0, d, d)
            grad.setColorAt(0.0, QColor(c1))
            grad.setColorAt(1.0, QColor(c2))
            painter.fillRect(rect, grad)

            font = QFont(self.font())
            font.setBold(True)
            font.setPixelSize(max(13, int(d * (0.38 if len(self._initials()) == 2 else 0.44))))
            painter.setFont(font)
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._initials())

        painter.setClipping(False)
        ring_color = QColor("#CBD5E1") if is_light_theme() else QColor(255, 255, 255, 38)
        painter.setPen(QPen(ring_color, 1.2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(rect)
        painter.end()


class _KpiIconBadge(QWidget):
    """Mathematically smooth HiDPI anti-aliased circular icon badge (avoids QSS border-radius artifacts)."""

    def __init__(self, icon_name: str, size: int = 42, icon_size: int = 20, parent=None) -> None:
        super().__init__(parent)
        self._icon_name = icon_name
        self._size = size
        self._icon_size = icon_size
        self._bg_color = QColor("#22264B")
        self._border_color = QColor("#8B93FF")
        self._fg_color = "#8B93FF"
        self.setFixedSize(size, size)
        self.setProperty("_ytbs_self_themed", True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_colors(self, bg_hex: str, fg_hex: str, border_alpha: int = 85) -> None:
        self._bg_color = QColor(bg_hex)
        border = QColor(fg_hex)
        border.setAlpha(border_alpha)
        self._border_color = border
        self._fg_color = fg_hex
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        d = float(min(self.width(), self.height()))
        inset = 1.0
        rect = QRectF(inset, inset, d - inset * 2.0, d - inset * 2.0)

        painter.setBrush(self._bg_color)
        painter.setPen(QPen(self._border_color, 1.15))
        painter.drawEllipse(rect)

        pm = make_icon(self._icon_name, self._fg_color, self._icon_size).pixmap(
            self._icon_size, self._icon_size
        )
        if not pm.isNull():
            ix = (d - self._icon_size) / 2.0
            iy = (d - self._icon_size) / 2.0
            painter.drawPixmap(QRectF(ix, iy, float(self._icon_size), float(self._icon_size)), pm, QRectF(0.0, 0.0, float(pm.width()), float(pm.height())))
        painter.end()


class ChannelKpiCard(QFrame):
    """Compact Premium Dark KPI summary card with circular icon badge and optional filter click."""

    clicked = Signal(str)

    _TONE_COLORS: dict[str, tuple[str, str, str]] = {
        # (icon_bg_dark, icon_fg_dark, icon_fg_light)
        "primary": ("#22264B", "#8B93FF", "#4F46E5"),
        "connected": ("#153028", "#38C998", "#059669"),
        "disconnected": ("#252B3B", "#94A3B8", "#475569"),
        "info": ("#1C2A4A", "#60A5FA", "#2563EB"),
        "warning": ("#332613", "#F0AD55", "#D97706"),
    }

    def __init__(
        self,
        filter_key: str,
        icon_name: str,
        label_text: str,
        value: str | int = "0",
        tone: str = "primary",
        tooltip: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._filter_key = filter_key
        self._icon_name = icon_name
        self._raw_label = label_text
        self._tone = tone
        self._active = False

        self.setObjectName("ChKpiCard")
        self.setProperty("tone", tone)
        self.setProperty("active", "false")
        self.setMinimumHeight(76)
        self.setMaximumHeight(88)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        if tooltip:
            self.setToolTip(tr(tooltip))

        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(14)

        self._icon_badge = _KpiIconBadge(icon_name, size=42, icon_size=20)
        lay.addWidget(self._icon_badge, 0, Qt.AlignmentFlag.AlignVCenter)

        txt_col = QVBoxLayout()
        txt_col.setContentsMargins(0, 0, 0, 0)
        txt_col.setSpacing(1)

        self._value_lbl = QLabel(str(value))
        self._value_lbl.setObjectName("ChKpiValue")
        self._label_lbl = QLabel(tr(label_text))
        self._label_lbl.setObjectName("ChKpiLabel")
        self._sub_lbl = QLabel("")
        self._sub_lbl.setObjectName("ChKpiSub")
        self._sub_lbl.setVisible(False)

        txt_col.addWidget(self._value_lbl)
        txt_col.addWidget(self._label_lbl)
        txt_col.addWidget(self._sub_lbl)
        lay.addLayout(txt_col, 1)

        self._apply_icon_style()

    def _apply_icon_style(self) -> None:
        light = is_light_theme()
        bg_dark, fg_dark, fg_light = self._TONE_COLORS.get(self._tone, self._TONE_COLORS["primary"])
        light_bg_map = {
            "primary": "#EEF2FF",
            "connected": "#ECFDF5",
            "disconnected": "#F1F5F9",
            "info": "#EFF6FF",
            "warning": "#FFFBEB",
        }
        bg = light_bg_map.get(self._tone, "#EEF2FF") if light else bg_dark
        fg = fg_light if light else fg_dark
        self._icon_badge.set_colors(bg, fg, border_alpha=72)

    def set_value(self, value: str | int, subtitle: str | None = None) -> None:
        self._value_lbl.setText(str(value))
        if subtitle is not None:
            self._sub_lbl.setText(tr(subtitle))
            self._sub_lbl.setVisible(bool(subtitle))

    def set_active(self, active: bool) -> None:
        if self._active == active:
            return
        self._active = active
        self.setProperty("active", "true" if active else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def refresh_language(self) -> None:
        self._label_lbl.setText(tr(self._raw_label))

    def refresh_theme(self) -> None:
        self._apply_icon_style()
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._filter_key)
        super().mousePressEvent(event)


class ChannelListCard(QFrame):
    """Compact visual channel list item emphasizing Avatar, Name, @handle, and Connection Status."""

    selected = Signal(str)
    menu_requested = Signal(str, object)

    def __init__(
        self,
        channel: dict[str, Any],
        overview: dict[str, Any],
        profile_v4: dict[str, Any],
        *,
        is_selected: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.channel_id = str(channel["id"])
        self._channel = channel
        self._overview = overview
        self._profile_v4 = profile_v4
        self._is_selected = is_selected

        self.setObjectName("ChannelListCard")
        self.setProperty("selected", "true" if is_selected else "false")
        enabled = bool(channel.get("is_enabled", True))
        self.setProperty("disabled_ch", "false" if enabled else "true")
        self.setMinimumHeight(76)
        self.setMaximumHeight(88)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))

        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 12, 10)
        lay.setSpacing(14)

        # Selection indicator dot
        self._sel_dot = QFrame()
        self._sel_dot.setObjectName("ChListSelDot")
        self._sel_dot.setFixedSize(4, 34)
        self._sel_dot.setProperty("selected", "true" if is_selected else "false")
        lay.addWidget(self._sel_dot, 0, Qt.AlignmentFlag.AlignVCenter)

        # Avatar (real cached image when synced, deterministic monogram fallback)
        ch_name = str(channel.get("name") or "Untitled Channel")
        avatar_path = str(
            overview.get("avatar_cache_path")
            or profile_v4.get("avatar_cache_path")
            or ""
        ).strip() or None
        self._avatar = ChannelAvatarWidget(ch_name, seed=self.channel_id, size=46, avatar_path=avatar_path)
        lay.addWidget(self._avatar, 0, Qt.AlignmentFlag.AlignVCenter)

        # Name + @handle + optional short note
        info_col = QVBoxLayout()
        info_col.setContentsMargins(0, 0, 0, 0)
        info_col.setSpacing(2)

        name_row = QHBoxLayout()
        name_row.setContentsMargins(0, 0, 0, 0)
        name_row.setSpacing(6)
        self._name_lbl = QLabel(ch_name)
        self._name_lbl.setObjectName("ChCardName")
        self._name_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        name_row.addWidget(self._name_lbl, 1)
        info_col.addLayout(name_row)

        handle = resolve_channel_handle(channel, overview, profile_v4)
        handle_text = handle if handle else tr("Not verified yet")
        self._handle_lbl = QLabel(handle_text)
        self._handle_lbl.setObjectName("ChCardHandle")
        self._handle_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        info_col.addWidget(self._handle_lbl)

        note = " ".join(
            str(
                channel.get("notes")
                or overview.get("channel_description")
                or profile_v4.get("channel_description")
                or ""
            ).split()
        )
        if note:
            self._note_lbl = QLabel(note)
            self._note_lbl.setObjectName("ChCardNote")
            self._note_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            info_col.addWidget(self._note_lbl)
        else:
            self._note_lbl = None

        lay.addLayout(info_col, 1)

        # Connection status pill
        _auth_st, status_lbl, status_key = channel_connection_state(channel, overview, profile_v4)
        self._status_badge = StatusBadge(status_lbl, status_key)
        self._status_badge.setMinimumWidth(98)
        lay.addWidget(self._status_badge, 0, Qt.AlignmentFlag.AlignVCenter)

        # Compact right-aligned metrics: YouTube Subscribers / Videos when synced, else local Completed / Queued
        sub_cnt = overview.get("subscriber_count")
        if sub_cnt is None:
            sub_cnt = profile_v4.get("subscriber_count")
        vid_cnt = overview.get("video_count")
        if vid_cnt is None:
            vid_cnt = profile_v4.get("video_count")

        if sub_cnt is not None or vid_cnt is not None:
            m1 = self._make_metric_col(format_compact_number(sub_cnt), "Subscribers")
            m2 = self._make_metric_col(format_compact_number(vid_cnt), "Videos")
        else:
            comp_n = int(overview.get("completed_uploads", 0) or 0)
            pend_n = int(overview.get("pending_uploads", 0) or 0) + int(overview.get("scheduled_tasks", 0) or 0)
            m1 = self._make_metric_col(format_compact_number(comp_n), "Completed")
            m2 = self._make_metric_col(format_compact_number(pend_n), "Queued")
        lay.addWidget(m1, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(m2, 0, Qt.AlignmentFlag.AlignVCenter)

        # Quick action menu button
        self._menu_btn = QToolButton()
        self._menu_btn.setObjectName("ChCardMenuBtn")
        self._menu_btn.setFixedSize(28, 28)
        self._menu_btn.setIcon(make_icon("more_horiz", "#94A3B8", 16))
        self._menu_btn.setIconSize(QSize(16, 16))
        self._menu_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._menu_btn.setToolTip(tr("More actions"))
        self._menu_btn.clicked.connect(lambda: self.menu_requested.emit(self.channel_id, self._menu_btn))
        lay.addWidget(self._menu_btn, 0, Qt.AlignmentFlag.AlignVCenter)

    @staticmethod
    def _make_metric_col(value_text: str, label_text: str) -> QWidget:
        box = QWidget()
        box.setFixedWidth(68)
        col = QVBoxLayout(box)
        col.setContentsMargins(2, 0, 2, 0)
        col.setSpacing(1)
        val = QLabel(value_text)
        val.setObjectName("ChCardMetricVal")
        val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lbl = QLabel(tr(label_text))
        lbl.setObjectName("ChCardMetricLbl")
        lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        col.addWidget(val)
        col.addWidget(lbl)
        return box

    def set_selected(self, selected: bool) -> None:
        if self._is_selected == selected:
            return
        self._is_selected = selected
        self.setProperty("selected", "true" if selected else "false")
        self._sel_dot.setProperty("selected", "true" if selected else "false")
        for w in (self, self._sel_dot):
            w.style().unpolish(w)
            w.style().polish(w)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.selected.emit(self.channel_id)
        super().mousePressEvent(event)

    def refresh_theme(self) -> None:
        self._status_badge.refresh_theme()
        self._avatar.update()
        ic_color = "#64748B" if is_light_theme() else "#94A3B8"
        self._menu_btn.setIcon(make_icon("more_horiz", ic_color, 16))
        self.style().unpolish(self)
        self.style().polish(self)


class UploadBreakdownBar(QWidget):
    """Slim rounded horizontal stacked bar visualizing Completed / Scheduled / Pending / Failed shares."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._counts = (0, 0, 0, 0)  # completed, scheduled, pending, failed
        self.setFixedHeight(10)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_counts(self, completed: int, scheduled: int, pending: int, failed: int) -> None:
        self._counts = (max(0, completed), max(0, scheduled), max(0, pending), max(0, failed))
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        r = h / 2.0

        track_color = QColor("#E2E8F0") if is_light_theme() else QColor("#1E263B")
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0.0, 0.0, w, h), r, r)
        painter.setClipPath(clip)
        painter.fillRect(QRectF(0.0, 0.0, w, h), track_color)

        total = sum(self._counts)
        if total > 0:
            colors = (
                QColor("#38C998"),  # completed
                QColor("#60A5FA"),  # scheduled
                QColor("#F0AD55"),  # pending
                QColor("#F16D75"),  # failed
            )
            x = 0.0
            for idx, cnt in enumerate(self._counts):
                if cnt <= 0:
                    continue
                seg_w = w * (cnt / total)
                if idx == 3 or x + seg_w >= w - 0.5:
                    seg_w = max(0.0, w - x)
                painter.fillRect(QRectF(x, 0.0, seg_w, h), colors[idx])
                x += seg_w
        painter.end()


class DangerConfirmDialog(QDialog):
    """Premium Dark high-risk action confirmation dialog with optional typed-name guard."""

    def __init__(
        self,
        *,
        title: str,
        heading: str,
        message: str,
        confirm_button_text: str,
        require_exact_text: str | None = None,
        require_label: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("DangerConfirmDialog")
        self.setWindowTitle(tr(title))
        self.setMinimumWidth(440)
        self._require_text = require_exact_text

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        ic = QLabel()
        ic.setFixedSize(36, 36)
        ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ic.setStyleSheet(
            "background-color: #3A1D24; border: 1px solid #7D2F3A; border-radius: 18px;"
        )
        ic.setPixmap(make_icon("shield_alert", "#F16D75", 18).pixmap(18, 18))
        ttl = QLabel(tr(heading))
        ttl.setStyleSheet("font-size: 15px; font-weight: 700;")
        ttl.setWordWrap(True)
        hdr.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
        hdr.addWidget(ttl, 1, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(hdr)

        body_box = QFrame()
        body_box.setObjectName("DangerZoneCard")
        bl = QVBoxLayout(body_box)
        bl.setContentsMargins(12, 10, 12, 10)
        msg_lbl = QLabel(message)
        msg_lbl.setWordWrap(True)
        msg_lbl.setStyleSheet("font-size: 12px; line-height: 1.45;")
        bl.addWidget(msg_lbl)
        root.addWidget(body_box)

        self._confirm_input: QLineEdit | None = None
        if require_exact_text is not None:
            hint_lbl = QLabel(require_label or tr(f"Type '{require_exact_text}' to confirm:"))
            hint_lbl.setWordWrap(True)
            hint_lbl.setStyleSheet("font-size: 12px;")
            self._confirm_input = QLineEdit()
            self._confirm_input.setPlaceholderText(require_exact_text)
            self._confirm_input.textChanged.connect(self._sync_confirm_enabled)
            root.addWidget(hint_lbl)
            root.addWidget(self._confirm_input)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        btns.addStretch(1)
        cancel_btn = QPushButton(tr("Cancel"))
        cancel_btn.setObjectName("SecondaryButton")
        cancel_btn.setDefault(True)
        cancel_btn.clicked.connect(self.reject)

        self._confirm_btn = QPushButton(tr(confirm_button_text))
        self._confirm_btn.setObjectName("DangerButton")
        self._confirm_btn.setEnabled(require_exact_text is None)
        self._confirm_btn.clicked.connect(self.accept)

        btns.addWidget(cancel_btn)
        btns.addWidget(self._confirm_btn)
        root.addLayout(btns)

    def _sync_confirm_enabled(self, text: str) -> None:
        if self._require_text is None:
            self._confirm_btn.setEnabled(True)
            return
        self._confirm_btn.setEnabled(text.strip() == self._require_text.strip())
