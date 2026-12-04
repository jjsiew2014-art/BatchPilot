"""Streamlined sidebar navigation with 8 core workflow pages and Settings."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ui.styles.theme_manager import is_light_theme

from .app_icon import load_app_pixmap
from .quick_upload_widgets import NAV_ICON_MAP, make_icon

PRIMARY_NAV_ITEMS = [
    ("dashboard", "Dashboard"),
    ("quick_upload", "Quick Upload"),
    ("channels", "Channel Management"),
    ("descriptions", "Description Template"),
    ("video_library", "Video Library"),
    ("upload_queue", "Upload Queue"),
    ("publishing_calendar", "Publishing Calendar"),
    ("history", "Upload History"),
]

ADVANCED_NAV_ITEMS: list[tuple[str, str]] = []

SETTINGS_NAV_ITEM = ("settings", "Settings")

NAV_ITEMS = PRIMARY_NAV_ITEMS + [SETTINGS_NAV_ITEM]


class Sidebar(QFrame):
    page_selected = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setFixedWidth(232)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 16, 12, 12)
        layout.setSpacing(6)

        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(0, 0, 0, 0)
        brand_row.setSpacing(10)

        self._brand_icon_label = QLabel()
        self._brand_icon_label.setObjectName("BrandIcon")
        self._brand_icon_label.setFixedSize(34, 34)
        self._brand_icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_pm = load_app_pixmap(34)
        if not brand_pm.isNull():
            self._brand_icon_label.setPixmap(brand_pm)

        brand_text_col = QVBoxLayout()
        brand_text_col.setContentsMargins(0, 0, 0, 0)
        brand_text_col.setSpacing(1)
        brand_title = QLabel("BatchPilot")
        brand_title.setObjectName("BrandTitle")
        brand_sub = QLabel("v1.0.2")
        brand_sub.setObjectName("BrandSubtitle")
        brand_text_col.addWidget(brand_title)
        brand_text_col.addWidget(brand_sub)

        brand_row.addWidget(self._brand_icon_label, 0, Qt.AlignmentFlag.AlignVCenter)
        brand_row.addLayout(brand_text_col, 1)

        layout.addLayout(brand_row)
        layout.addSpacing(8)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")

        nav_host = QWidget()
        nav_lay = QVBoxLayout(nav_host)
        nav_lay.setContentsMargins(0, 0, 2, 0)
        nav_lay.setSpacing(4)

        self._buttons: dict[str, QPushButton] = {}
        self._nav_icons: dict[tuple[str, bool, bool], QIcon] = {}
        for key, label in PRIMARY_NAV_ITEMS:
            btn = self._make_nav_button(key, label)
            nav_lay.addWidget(btn)
            self._buttons[key] = btn

        nav_lay.addStretch(1)
        scroll.setWidget(nav_host)
        layout.addWidget(scroll, 1)

        settings_key, settings_label = SETTINGS_NAV_ITEM
        settings_btn = self._make_nav_button(settings_key, settings_label)
        layout.addWidget(settings_btn)
        self._buttons[settings_key] = settings_btn

        self._current_key = "dashboard"
        self.select_page("dashboard", emit=False)

    def _make_nav_button(self, key: str, label: str) -> QPushButton:
        btn = QPushButton(label)
        btn.setObjectName("NavButton")
        btn.setProperty("active", False)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setIconSize(QSize(16, 16))
        icon_name = NAV_ICON_MAP.get(key)
        if icon_name:
            self._nav_icons[(key, False, False)] = make_icon(icon_name, "#8B95A5", 16)
            self._nav_icons[(key, True, False)] = make_icon(icon_name, "#A5AAFF", 16)
            self._nav_icons[(key, False, True)] = make_icon(icon_name, "#64748B", 16)
            self._nav_icons[(key, True, True)] = make_icon(icon_name, "#4F46E5", 16)
            btn.setIcon(self._nav_icons[(key, False, is_light_theme())])
        btn.clicked.connect(lambda _checked=False, k=key: self.select_page(k))
        return btn

    def refresh_theme(self) -> None:
        light = is_light_theme()
        for k, btn in self._buttons.items():
            is_active = bool(btn.property("active"))
            icon = self._nav_icons.get((k, is_active, light))
            if icon is not None:
                btn.setIcon(icon)

    def select_page(self, key: str, *, emit: bool = True) -> None:
        resolved = "publishing_calendar" if key == "scheduler" else key
        self._current_key = resolved
        light = is_light_theme()
        for k, btn in self._buttons.items():
            is_active = k == resolved
            btn.setProperty("active", is_active)
            icon = self._nav_icons.get((k, is_active, light))
            if icon is not None:
                btn.setIcon(icon)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if emit:
            self.page_selected.emit(resolved)
