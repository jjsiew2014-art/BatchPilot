"""Reusable Premium Dark/Light widgets for the Description Template page."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui.components.channel_widgets import render_channel_avatar_pixmap
from ui.components.quick_upload_widgets import make_icon
from ui.components.status_badge import StatusBadge
from ui.i18n import tr
from ui.styles.theme_manager import is_light_theme


class TemplateElidedLabel(QLabel):
    """Single-line label that cleanly elides overflowing text with an ellipsis."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._full_text = text
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)

    def fullText(self) -> str:  # noqa: N802
        return self._full_text

    def setText(self, text: str) -> None:  # noqa: N802
        self._full_text = text
        self._update_elided()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._update_elided()

    def _update_elided(self) -> None:
        avail = max(8, self.contentsRect().width())
        elided = self.fontMetrics().elidedText(
            self._full_text,
            Qt.TextElideMode.ElideRight,
            avail,
        )
        super().setText(elided)


# (icon_name, bg_dark, bg_dark_end, fg_dark, bg_light, fg_light)
_CATEGORY_STYLES: dict[str, tuple[str, str, str, str, str, str]] = {
    "music": ("waveform", "#242756", "#312E81", "#A5B4FC", "#EEF2FF", "#4F46E5"),
    "classic mv": ("video", "#3B1D3B", "#581C87", "#F0ABFC", "#FDF4FF", "#A21CAF"),
    "lyrics": ("subtitles", "#13323B", "#155E75", "#67E8F9", "#ECFEFF", "#0E7490"),
    "retro": ("clock", "#3B2814", "#713F12", "#FCD34D", "#FFFBEB", "#B45309"),
    "podcast": ("playlist", "#143528", "#065F46", "#6EE7B7", "#ECFDF5", "#047857"),
    "general": ("nav_template", "#1E293B", "#334155", "#CBD5E1", "#F1F5F9", "#475569"),
}


def resolve_category_visual(category: str) -> tuple[str, str, str, str, str, str]:
    key = str(category or "General").strip().lower()
    if key in _CATEGORY_STYLES:
        return _CATEGORY_STYLES[key]
    for known, spec in _CATEGORY_STYLES.items():
        if known in key:
            return spec
    return _CATEGORY_STYLES["general"]


class TemplateIconBadge(QWidget):
    """Anti-aliased circular category badge matching Channel Management's visual polish."""

    def __init__(self, category: str = "General", size: int = 36, parent=None) -> None:
        super().__init__(parent)
        self._category = category
        self._size = size
        self.setFixedSize(size, size)
        self.setProperty("_ytbs_self_themed", True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_category(self, category: str) -> None:
        self._category = category
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        icon_name, bg1, bg2, fg_dark, bg_light, fg_light = resolve_category_visual(self._category)
        light = is_light_theme()

        d = float(min(self.width(), self.height()))
        inset = 1.0
        rect = QRectF(inset, inset, d - inset * 2.0, d - inset * 2.0)

        if light:
            painter.setBrush(QColor(bg_light))
            border = QColor(fg_light)
            border.setAlpha(72)
            painter.setPen(QPen(border, 1.1))
            fg = fg_light
        else:
            grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
            grad.setColorAt(0.0, QColor(bg1))
            grad.setColorAt(1.0, QColor(bg2))
            painter.setBrush(grad)
            border = QColor(fg_dark)
            border.setAlpha(78)
            painter.setPen(QPen(border, 1.1))
            fg = fg_dark

        painter.drawEllipse(rect)

        ic_size = max(12, int(round(d * 0.44)))
        pm = make_icon(icon_name, fg, ic_size).pixmap(ic_size, ic_size)
        if not pm.isNull():
            ix = (d - ic_size) / 2.0
            iy = (d - ic_size) / 2.0
            painter.drawPixmap(
                QRectF(ix, iy, float(ic_size), float(ic_size)),
                pm,
                QRectF(0.0, 0.0, float(pm.width()), float(pm.height())),
            )
        painter.end()


class TemplateListCard(QFrame):
    """Compact visual card for a description template inside QListWidget."""

    menu_requested = Signal(str, object)  # (template_id, QWidget anchor)

    def __init__(
        self,
        tpl: dict[str, Any],
        *,
        channel_name: str = "",
        channel_avatar_path: str | None = None,
        selected: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.template_id = str(tpl.get("id") or "")
        self.setObjectName("TemplateListCard")
        self.setProperty("selected", selected)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 8, 0)
        outer.setSpacing(10)

        self._sel_bar = QFrame()
        self._sel_bar.setObjectName("TplListSelDot")
        self._sel_bar.setFixedWidth(4)
        self._sel_bar.setProperty("selected", selected)
        outer.addWidget(self._sel_bar)

        content = QHBoxLayout()
        content.setContentsMargins(0, 10, 0, 10)
        content.setSpacing(10)

        cat = str(tpl.get("category") or "General")
        self._badge = TemplateIconBadge(cat, size=36)
        content.addWidget(self._badge, 0, Qt.AlignmentFlag.AlignVCenter)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(4)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(6)

        t_name = str(tpl.get("name") or "")
        self._name_lbl = TemplateElidedLabel(t_name)
        self._name_lbl.setObjectName("TplCardName")
        self._name_lbl.setToolTip(t_name)
        top_row.addWidget(self._name_lbl, 1)

        if tpl.get("is_default"):
            def_pill = StatusBadge("Default", "warning")
            def_pill.setFixedHeight(19)
            top_row.addWidget(def_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        text_col.addLayout(top_row)

        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 0, 0, 0)
        meta_row.setSpacing(6)

        cat_lbl = QLabel(tr(cat))
        cat_lbl.setObjectName("TplCardMeta")
        meta_row.addWidget(cat_lbl)

        ver_lbl = QLabel(f"v{int(tpl.get('current_version') or 1)}")
        ver_lbl.setObjectName("TplMiniPill")
        meta_row.addWidget(ver_lbl)

        ch_id = tpl.get("channel_id")
        if ch_id:
            av_lbl = QLabel()
            av_lbl.setFixedSize(16, 16)
            av_lbl.setStyleSheet("background: transparent; border: none;")
            av_pm = render_channel_avatar_pixmap(
                channel_name or "C",
                seed=str(ch_id),
                size=16,
                avatar_path=channel_avatar_path,
            )
            av_lbl.setPixmap(av_pm)
            meta_row.addWidget(av_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

            sc_lbl = TemplateElidedLabel(channel_name or tr("Channel"))
            sc_lbl.setObjectName("TplCardMeta")
            sc_lbl.setToolTip(channel_name or tr("Channel"))
            meta_row.addWidget(sc_lbl, 1)
        else:
            gl_ic = QLabel()
            gl_ic.setFixedSize(13, 13)
            gl_ic.setStyleSheet("background: transparent; border: none;")
            gl_ic.setPixmap(make_icon("globe", "#60A5FA" if not is_light_theme() else "#2563EB", 12).pixmap(12, 12))
            meta_row.addWidget(gl_ic, 0, Qt.AlignmentFlag.AlignVCenter)

            sc_lbl = QLabel(tr("Global"))
            sc_lbl.setObjectName("TplCardMeta")
            meta_row.addWidget(sc_lbl)
            meta_row.addStretch(1)

        text_col.addLayout(meta_row)
        content.addLayout(text_col, 1)

        self._menu_btn = QToolButton()
        self._menu_btn.setObjectName("TplCardMenuBtn")
        self._menu_btn.setIcon(make_icon("more_vert", "#64748B" if is_light_theme() else "#8B95A5", 13))
        self._menu_btn.setFixedSize(24, 24)
        self._menu_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._menu_btn.setToolTip(tr("More actions"))
        self._menu_btn.clicked.connect(
            lambda: self.menu_requested.emit(self.template_id, self._menu_btn)
        )
        content.addWidget(self._menu_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        outer.addLayout(content, 1)

    def set_selected(self, selected: bool) -> None:
        self.setProperty("selected", selected)
        self._sel_bar.setProperty("selected", selected)
        self.style().unpolish(self)
        self.style().polish(self)
        self._sel_bar.style().unpolish(self._sel_bar)
        self._sel_bar.style().polish(self._sel_bar)

    def refresh_theme(self) -> None:
        self._badge.update()
        self._menu_btn.setIcon(make_icon("more_vert", "#64748B" if is_light_theme() else "#8B95A5", 13))


class VersionTimelineCard(QFrame):
    """Compact timeline card for a saved template version in Version History."""

    def __init__(
        self,
        version: dict[str, Any],
        *,
        is_current: bool = False,
        is_loaded: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("VersionTimelineCard")
        self.setProperty("loaded", is_loaded)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(6)

        v_num = int(version.get("version_number") or 1)
        v_pill = QLabel(f"v{v_num}")
        v_pill.setObjectName("TplMiniPill")
        top.addWidget(v_pill)

        if is_current:
            cur_badge = StatusBadge("Current", "ready")
            cur_badge.setFixedHeight(19)
            top.addWidget(cur_badge)
        elif is_loaded:
            ld_badge = StatusBadge("Loaded", "warning")
            ld_badge.setFixedHeight(19)
            top.addWidget(ld_badge)

        top.addStretch(1)

        raw_ts = str(version.get("created_at") or "").replace("T", " ").replace("Z", "")
        ts_short = raw_ts[:16] if len(raw_ts) >= 16 else raw_ts
        ts_lbl = QLabel(ts_short)
        ts_lbl.setObjectName("TplCardMeta")
        top.addWidget(ts_lbl)
        lay.addLayout(top)

        body = str(version.get("content") or "")
        first_line = next((ln.strip() for ln in body.splitlines() if ln.strip()), tr("(empty)"))
        snip = TemplateElidedLabel(first_line)
        snip.setObjectName("TplVersionSnippet")
        snip.setToolTip(body[:400])
        lay.addWidget(snip)

        chars_lbl = QLabel(tr(f"{len(body):,} chars"))
        chars_lbl.setObjectName("TplCardMeta")
        lay.addWidget(chars_lbl)

    def set_loaded(self, loaded: bool) -> None:
        self.setProperty("loaded", loaded)
        self.style().unpolish(self)
        self.style().polish(self)


class CharQuotaBar(QWidget):
    """Slim rounded progress bar showing rendered preview length against YouTube's 5,000-char limit."""

    def __init__(self, max_chars: int = 5000, parent=None) -> None:
        super().__init__(parent)
        self._max_chars = max(1, int(max_chars))
        self._value = 0
        self.setFixedHeight(6)
        self.setProperty("_ytbs_self_themed", True)

    def set_value(self, char_count: int) -> None:
        self._value = max(0, int(char_count))
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        r = h / 2.0

        track = QColor("#E2E8F0") if is_light_theme() else QColor("#1E263B")
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0.0, 0.0, w, h), r, r)
        painter.setClipPath(clip)
        painter.fillRect(QRectF(0.0, 0.0, w, h), track)

        ratio = min(1.0, self._value / float(self._max_chars))
        if ratio > 0.0:
            if self._value > self._max_chars:
                fill = QColor("#F16D75")
            elif self._value > int(self._max_chars * 0.9):
                fill = QColor("#F0AD55")
            else:
                fill = QColor("#38C998")
            fill_w = max(h, w * ratio)
            fill_path = QPainterPath()
            fill_path.addRoundedRect(QRectF(0.0, 0.0, fill_w, h), r, r)
            painter.fillPath(fill_path, fill)
        painter.end()
