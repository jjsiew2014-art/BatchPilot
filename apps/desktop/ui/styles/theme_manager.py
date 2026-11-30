"""Global Light / Dark / System theme manager for BatchPilot."""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel

_THEME_MODE: str = "dark"  # "system" | "light" | "dark"
_EFFECTIVE_THEME: str = "dark"  # "light" | "dark"
_HAS_APPLIED_THEME: bool = False
_LISTENERS: list[Callable[[str], None]] = []
_OS_SIGNAL_CONNECTED: bool = False
_APPLYING_GUARD: bool = False

_HEX_RE = re.compile(r"#([0-9a-fA-F]{6})\b")

# Palette mapping from BatchPilot's curated Dark QSS tokens -> clean, high-contrast Light Mode palette
_DARK_TO_LIGHT_HEX: dict[str, str] = {
    # App / outer canvas backgrounds
    "#080A0E": "#0F172A",  # Video stage stays crisp dark
    "#0B0E14": "#111827",  # Video preview placeholder stays sleek studio dark
    "#0D0F14": "#F3F5F9",
    "#0F1420": "#F3F5F9",
    "#101319": "#F4F6FA",
    "#10131B": "#FFFFFF",
    # Sidebar
    "#11141C": "#EAEFF6",
    "#11151C": "#EAEFF6",
    "#11151E": "#EAEFF6",
    # Elevated cards, headers & input surfaces
    "#13171F": "#FFFFFF",
    "#131722": "#FFFFFF",
    "#131822": "#FFFFFF",
    "#141720": "#FFFFFF",
    "#141822": "#FFFFFF",
    "#141922": "#FFFFFF",
    "#151923": "#FFFFFF",
    "#151A22": "#FFFFFF",
    "#151B26": "#FFFFFF",
    "#161B23": "#F8FAFC",
    "#191E25": "#FFFFFF",
    # Subtle groups, alternate rows & table headers
    "#121620": "#FFFFFF",
    "#151A25": "#F8FAFC",
    "#171C28": "#F1F5F9",
    "#181D2A": "#F8FAFC",
    "#181E27": "#F8FAFC",
    "#191E2B": "#F1F5F9",
    "#192030": "#F1F5F9",
    "#1A1F2C": "#E2E8F0",
    "#1A1F2D": "#F1F5F9",
    "#1A2029": "#F1F5F9",
    "#1A212D": "#F1F5F9",
    "#1B2030": "#E8EEF7",
    "#1C2130": "#F1F5F9",
    "#1C222D": "#F1F5F9",
    "#1D2230": "#EEF2F7",
    "#1D242E": "#F1F5F9",
    "#1E2530": "#F3F6FB",
    "#1E2533": "#EEF2F7",
    # Hover / secondary control fills
    "#1E2330": "#EAEFF7",
    "#1E2332": "#EAEFF7",
    "#1E242E": "#EAEFF7",
    "#1E2536": "#E8EEF7",
    "#1F2735": "#E8EEF7",
    "#202736": "#E6ECF5",
    "#222936": "#EAEFF7",
    "#222A34": "#E8EEF7",
    "#252D3A": "#E2E8F0",
    "#252E3C": "#E2E8F0",
    "#293341": "#DCE4F0",
    # Indigo active pills / selections
    "#1A2136": "#EEF2FF",
    "#1B2133": "#EEF2FF",
    "#1B2236": "#EEF2FF",
    "#1D243C": "#EEF2FF",
    "#1E2436": "#E0E7FF",
    "#1F2640": "#E8EEFF",
    "#1F2644": "#E8EEFF",
    "#222845": "#E0E7FF",
    "#242A4A": "#E0E7FF",
    "#242B49": "#E0E7FF",
    "#252C42": "#E0E7FF",
    "#252E4A": "#E0E7FF",
    "#252E4D": "#E0E7FF",
    "#2B3358": "#DCE4FF",
    "#313E63": "#D4DEFF",
    "#35406B": "#CFD9FF",
    "#36407A": "#C7D2FE",
    "#38446B": "#C7D2FE",
    "#3E4680": "#C7D2FE",
    # Borders & dividers
    "#222736": "#DDE4EE",
    "#232838": "#DCE3EE",
    "#242C38": "#E2E8F0",
    "#242C3A": "#DCE3EE",
    "#262C3D": "#CBD5E1",
    "#262D40": "#CBD5E1",
    "#283045": "#CBD5E1",
    "#283347": "#CBD5E1",
    "#2A3145": "#CBD5E1",
    "#2A3248": "#CBD5E1",
    "#2A3342": "#DCE3EE",
    "#2A334A": "#CBD5E1",
    "#2C3347": "#CBD5E1",
    "#2C3646": "#CBD5E1",
    "#2D3752": "#C7D2FE",
    "#2E3752": "#C7D2FE",
    "#2E3760": "#C7D2FE",
    "#2E3849": "#CBD5E1",
    "#303A4A": "#CBD5E1",
    "#303B4C": "#CBD5E1",
    "#323B52": "#C7D2FE",
    "#343E4D": "#CBD5E1",
    "#384457": "#CBD5E1",
    "#3A465C": "#B6C2D4",
    "#3B4666": "#A5B4FC",
    "#3D4763": "#A5B4FC",
    "#3F4966": "#A5B4FC",
    "#415068": "#94A3B8",
    "#465469": "#94A3B8",
    "#4E5869": "#94A3B8",
    # Primary & secondary typography
    "#FFFFFF": "#0F172A",
    "#F8FAFC": "#0F172A",
    "#F1F5F9": "#0F172A",
    "#E6ECF5": "#1E293B",
    "#E6E8EF": "#1E293B",
    "#E2E8F0": "#1E293B",
    "#CBD5E1": "#334155",
    "#A3B0C2": "#475569",
    "#9CA5BC": "#475569",
    "#94A0B8": "#475569",
    "#8B95A5": "#64748B",
    "#8A94AC": "#64748B",
    "#7C859C": "#64748B",
    "#758398": "#64748B",
    "#6B778C": "#64748B",
    "#6B748B": "#64748B",
    "#596477": "#94A3B8",
    "#576075": "#94A3B8",
    "#475569": "#94A3B8",
    # Indigo accents & light indigo text
    "#C7D2FE": "#3730A3",
    "#A5AAFF": "#4338CA",
    "#A1A6FF": "#4338CA",
    "#9DA9FF": "#4338CA",
    "#8D93FF": "#4F46E5",
    "#7C83FF": "#4F46E5",
    "#6F7BF0": "#4F46E5",
    "#6D79E3": "#4F46E5",
    "#686FE8": "#4338CA",
    "#5E6AD2": "#4F46E5",
    "#5860B8": "#4F46E5",
    "#4950A8": "#A5B4FC",
    # Semantic Green (Success)
    "#142B22": "#ECFDF5",
    "#162823": "#ECFDF5",
    "#1A3A2D": "#D1FAE5",
    "#1F6248": "#6EE7B7",
    "#235946": "#6EE7B7",
    "#38C998": "#047857",
    "#6EE7B7": "#047857",
    # Semantic Amber / Warning
    "#241E14": "#FFFBEB",
    "#272116": "#FFFBEB",
    "#282014": "#FFFBEB",
    "#2A1D14": "#FFFBEB",
    "#664920": "#FCD34D",
    "#6B4F1D": "#FCD34D",
    "#6E4F22": "#FCD34D",
    "#7C4A1E": "#FCD34D",
    "#F0AD55": "#B45309",
    "#F59E0B": "#B45309",
    "#F5C77E": "#92400E",
    "#FCD34D": "#92400E",
    # Semantic Red / Danger
    "#1E1A20": "#FEF2F2",
    "#2A161A": "#FEF2F2",
    "#2B1A20": "#FEF2F2",
    "#331B21": "#FEE2E2",
    "#33242A": "#FEF2F2",
    "#3D1C22": "#FEE2E2",
    "#3D2128": "#FEE2E2",
    "#45212A": "#FECACA",
    "#6B2632": "#FCA5A5",
    "#6B474D": "#FCA5A5",
    "#6F2E38": "#F87171",
    "#7D2F3A": "#FCA5A5",
    "#993243": "#F87171",
    "#A33D4B": "#F87171",
    "#F16D75": "#DC2626",
    "#FCA5A5": "#B91C1C",
    "#FFA3A9": "#B91C1C",
}

_LIGHT_QSS_OVERRIDES = """
/* ============================================================================
   BatchPilot Curated Light Mode Contrast & Polish Overrides
   ============================================================================ */

QPushButton#PrimaryButton {
    background-color: #4F46E5;
    border: 1px solid #4338CA;
    color: #FFFFFF;
}
QPushButton#PrimaryButton:hover {
    background-color: #4338CA;
    border-color: #3730A3;
    color: #FFFFFF;
}
QPushButton#PrimaryButton:pressed {
    background-color: #3730A3;
    color: #FFFFFF;
}
QPushButton#PrimaryButton:disabled {
    background-color: #E2E8F0;
    border-color: #CBD5E1;
    color: #94A3B8;
}

QPushButton#SecondaryButton,
QWidget#QuickUploadPage QPushButton#SecondaryButton,
QWidget#SettingsPage QPushButton#SecondaryButton {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    color: #1E293B;
}
QPushButton#SecondaryButton:hover,
QWidget#QuickUploadPage QPushButton#SecondaryButton:hover,
QWidget#SettingsPage QPushButton#SecondaryButton:hover {
    background-color: #F1F5F9;
    border-color: #94A3B8;
    color: #0F172A;
}

QPushButton#NavButton {
    color: #475569;
}
QPushButton#NavButton:hover {
    background-color: #E0E7F1;
    color: #0F172A;
}
QPushButton#NavButton[active="true"] {
    background-color: #E0E7FF;
    color: #3730A3;
    border-left: 3px solid #4F46E5;
}

QPushButton#ViewSegBtn[active="true"],
QWidget#QuickUploadPage QRadioButton#SegmentedOption:checked {
    background-color: #E0E7FF;
    border: 1px solid #6366F1;
    color: #312E81;
}

QTableWidget, QTableView {
    selection-background-color: #E0E7FF;
    selection-color: #1E1B4B;
}

QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDateEdit, QTimeEdit, QDateTimeEdit {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    color: #0F172A;
    selection-background-color: #C7D2FE;
    selection-color: #1E1B4B;
}

QComboBox QAbstractItemView {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    selection-background-color: #E0E7FF;
    selection-color: #1E1B4B;
    color: #0F172A;
}

QToolTip {
    background-color: #0F172A;
    color: #F8FAFC;
    border: 1px solid #334155;
}

QWidget#QuickUploadPage QLabel#StepPill {
    background-color: #E0E7FF;
    color: #3730A3;
    border: 1px solid #C7D2FE;
}

QWidget#QuickUploadPage QToolButton#DateStepBtn {
    background-color: #F1F5F9;
}
QWidget#QuickUploadPage QToolButton#DateStepBtn:hover {
    background-color: #E2E8F0;
}
QWidget#QuickUploadPage QToolButton#DateStepBtn:pressed {
    background-color: #C7D2FE;
}
"""


def _replace_hex_tokens(text: str) -> str:
    def _sub(match: re.Match[str]) -> str:
        hex_code = "#" + match.group(1).upper()
        return _DARK_TO_LIGHT_HEX.get(hex_code, hex_code)

    return _HEX_RE.sub(_sub, text)


@lru_cache(maxsize=1)
def load_dark_stylesheet() -> str:
    """Load the base dark QSS stylesheet from disk."""
    candidates = [Path(__file__).resolve().parent / "theme.qss"]
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "ui" / "styles" / "theme.qss")
        candidates.append(Path(sys.executable).resolve().parent / "ui" / "styles" / "theme.qss")
    for qss_path in candidates:
        if qss_path.is_file():
            return qss_path.read_text(encoding="utf-8")
    return ""


@lru_cache(maxsize=1)
def build_light_stylesheet() -> str:
    """Generate and cache the curated Light Mode stylesheet from the Dark QSS."""
    dark_qss = load_dark_stylesheet()
    if not dark_qss:
        return _LIGHT_QSS_OVERRIDES
    return _replace_hex_tokens(dark_qss) + "\n" + _LIGHT_QSS_OVERRIDES


@lru_cache(maxsize=256)
def transform_inline_qss_for_light(qss: str) -> str:
    """Translate inline widget dark stylesheet hex values to crisp light-mode colors."""
    if not qss:
        return qss
    return _replace_hex_tokens(qss)


def resolve_effective_theme(mode: str | None = None) -> str:
    """Resolve `"system" | "light" | "dark"` to effective `"light" | "dark"`."""
    clean = str(mode or _THEME_MODE or "dark").strip().lower()
    if clean == "light":
        return "light"
    if clean == "system":
        try:
            scheme = QGuiApplication.styleHints().colorScheme()
            if scheme == Qt.ColorScheme.Light:
                return "light"
        except Exception:
            pass
        return "dark"
    return "dark"


def get_theme_mode() -> str:
    return _THEME_MODE


def get_effective_theme() -> str:
    return _EFFECTIVE_THEME


def is_light_theme() -> bool:
    return _EFFECTIVE_THEME == "light"


def register_theme_listener(callback: Callable[[str], None]) -> None:
    if callback not in _LISTENERS:
        _LISTENERS.append(callback)


def _tint_pixmap(src: QPixmap, color_hex: str) -> QPixmap:
    if src.isNull():
        return src
    tinted = QPixmap(src.size())
    tinted.setDevicePixelRatio(src.devicePixelRatio())
    tinted.fill(Qt.GlobalColor.transparent)
    painter = QPainter(tinted)
    painter.drawPixmap(0, 0, src)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(tinted.rect(), QColor(color_hex))
    painter.end()
    return tinted


def _tint_icon(icon: QIcon, color_hex: str) -> QIcon:
    out = QIcon()
    avail = icon.availableSizes() or [QIcon().actualSize]
    sizes = [s for s in icon.availableSizes() if not s.isEmpty()]
    if not sizes:
        pm = icon.pixmap(16, 16)
        if not pm.isNull():
            out.addPixmap(_tint_pixmap(pm, color_hex))
        return out
    for sz in sizes:
        pm = icon.pixmap(sz)
        if not pm.isNull():
            out.addPixmap(_tint_pixmap(pm, color_hex))
    return out


def _apply_app_palette(app: QApplication, effective: str) -> None:
    light = effective == "light"
    pal = app.palette()
    if light:
        pal.setColor(QPalette.ColorRole.Window, QColor("#F4F6FA"))
        pal.setColor(QPalette.ColorRole.WindowText, QColor("#0F172A"))
        pal.setColor(QPalette.ColorRole.Base, QColor("#FFFFFF"))
        pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#F8FAFC"))
        pal.setColor(QPalette.ColorRole.Text, QColor("#0F172A"))
        pal.setColor(QPalette.ColorRole.Button, QColor("#FFFFFF"))
        pal.setColor(QPalette.ColorRole.ButtonText, QColor("#1E293B"))
        pal.setColor(QPalette.ColorRole.Light, QColor("#FFFFFF"))
        pal.setColor(QPalette.ColorRole.Midlight, QColor("#F1F5F9"))
        pal.setColor(QPalette.ColorRole.Mid, QColor("#CBD5E1"))
        pal.setColor(QPalette.ColorRole.Dark, QColor("#94A3B8"))
        pal.setColor(QPalette.ColorRole.Highlight, QColor("#E0E7FF"))
        pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#1E1B4B"))
        if hasattr(QPalette.ColorRole, "Accent"):
            pal.setColor(QPalette.ColorRole.Accent, QColor("#4F46E5"))
    else:
        pal.setColor(QPalette.ColorRole.Window, QColor("#0D0F14"))
        pal.setColor(QPalette.ColorRole.WindowText, QColor("#E6E8EF"))
        pal.setColor(QPalette.ColorRole.Base, QColor("#10131B"))
        pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#151A25"))
        pal.setColor(QPalette.ColorRole.Text, QColor("#E6E8EF"))
        pal.setColor(QPalette.ColorRole.Button, QColor("#1E2330"))
        pal.setColor(QPalette.ColorRole.ButtonText, QColor("#E6E8EF"))
        pal.setColor(QPalette.ColorRole.Light, QColor("#2A3342"))
        pal.setColor(QPalette.ColorRole.Midlight, QColor("#1E2530"))
        pal.setColor(QPalette.ColorRole.Mid, QColor("#343E4D"))
        pal.setColor(QPalette.ColorRole.Dark, QColor("#0B0E14"))
        pal.setColor(QPalette.ColorRole.Highlight, QColor("#252E4A"))
        pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
        if hasattr(QPalette.ColorRole, "Accent"):
            pal.setColor(QPalette.ColorRole.Accent, QColor("#7C83FF"))
    app.setPalette(pal)


def _sync_widgets_for_theme(app: QApplication, effective: str) -> None:
    light = effective == "light"

    for w in list(app.allWidgets()):
        try:
            if hasattr(w, "refresh_theme"):
                try:
                    w.refresh_theme()
                    continue
                except Exception:
                    pass

            inline = w.styleSheet()
            orig_prop = w.property("_ytbs_dark_qss")
            if inline and orig_prop is None:
                w.setProperty("_ytbs_dark_qss", inline)
                orig_prop = inline
            if isinstance(orig_prop, str) and orig_prop:
                if light:
                    target_qss = w.property("_ytbs_light_qss")
                    if not isinstance(target_qss, str) or not target_qss:
                        target_qss = transform_inline_qss_for_light(orig_prop)
                        w.setProperty("_ytbs_light_qss", target_qss)
                else:
                    target_qss = orig_prop
                if inline != target_qss:
                    w.setStyleSheet(target_qss)

            if isinstance(w, QAbstractButton):
                obj = w.objectName()
                if obj not in ("PrimaryButton", "NavButton"):
                    ic = w.icon()
                    if not ic.isNull():
                        orig_ic = w.property("_ytbs_dark_icon")
                        if orig_ic is None:
                            w.setProperty("_ytbs_dark_icon", ic)
                            orig_ic = ic
                        if isinstance(orig_ic, QIcon) and not orig_ic.isNull():
                            if light:
                                light_ic = w.property("_ytbs_light_icon")
                                if not isinstance(light_ic, QIcon) or light_ic.isNull():
                                    tint = "#475569"
                                    if obj == "AccentButton":
                                        tint = "#4F46E5"
                                    elif obj in ("DangerButton", "DangerGhostButton"):
                                        tint = "#DC2626"
                                    light_ic = _tint_icon(orig_ic, tint)
                                    w.setProperty("_ytbs_light_icon", light_ic)
                                w.setIcon(light_ic)
                            else:
                                w.setIcon(orig_ic)

            if isinstance(w, QLabel) and w.objectName() == "PageTitleIcon":
                pm = w.pixmap()
                if pm is not None and not pm.isNull():
                    orig_pm = w.property("_ytbs_dark_pm")
                    if orig_pm is None:
                        w.setProperty("_ytbs_dark_pm", pm)
                        orig_pm = pm
                    if isinstance(orig_pm, QPixmap) and not orig_pm.isNull():
                        if light:
                            light_pm = w.property("_ytbs_light_pm")
                            if not isinstance(light_pm, QPixmap) or light_pm.isNull():
                                light_pm = _tint_pixmap(orig_pm, "#4F46E5")
                                w.setProperty("_ytbs_light_pm", light_pm)
                            w.setPixmap(light_pm)
                        else:
                            w.setPixmap(orig_pm)
        except RuntimeError:
            continue


def _on_system_color_scheme_changed(*_args: object) -> None:
    if not _APPLYING_GUARD and _THEME_MODE == "system":
        apply_theme("system")


def apply_theme(mode: str | None = None, app: QApplication | None = None) -> str:
    """Apply `"system" | "light" | "dark"` across the entire QApplication."""
    global _THEME_MODE, _EFFECTIVE_THEME, _HAS_APPLIED_THEME, _OS_SIGNAL_CONNECTED, _APPLYING_GUARD

    clean_mode = str(mode or _THEME_MODE or "dark").strip().lower()
    if clean_mode not in ("system", "light", "dark"):
        clean_mode = "dark"

    qt_app = app or QApplication.instance()
    _APPLYING_GUARD = True
    frozen_windows: list[object] = []
    try:
        if qt_app is not None:
            try:
                hints = qt_app.styleHints()
                if not _OS_SIGNAL_CONNECTED:
                    hints.colorSchemeChanged.connect(_on_system_color_scheme_changed)
                    _OS_SIGNAL_CONNECTED = True
                if clean_mode == "system" and hasattr(hints, "unsetColorScheme"):
                    hints.unsetColorScheme()
            except Exception:
                pass

        next_effective = resolve_effective_theme(clean_mode)
        if _HAS_APPLIED_THEME and next_effective == _EFFECTIVE_THEME:
            _THEME_MODE = clean_mode
            if qt_app is not None:
                try:
                    hints = qt_app.styleHints()
                    if clean_mode != "system" and hasattr(hints, "setColorScheme"):
                        hints.setColorScheme(
                            Qt.ColorScheme.Light if next_effective == "light" else Qt.ColorScheme.Dark
                        )
                except Exception:
                    pass
            return _EFFECTIVE_THEME

        _THEME_MODE = clean_mode
        _EFFECTIVE_THEME = next_effective

        if qt_app is not None:
            for tw in list(qt_app.topLevelWidgets()):
                try:
                    if tw.updatesEnabled():
                        tw.setUpdatesEnabled(False)
                        frozen_windows.append(tw)
                except RuntimeError:
                    pass

            try:
                hints = qt_app.styleHints()
                if clean_mode != "system" and hasattr(hints, "setColorScheme"):
                    hints.setColorScheme(
                        Qt.ColorScheme.Light if _EFFECTIVE_THEME == "light" else Qt.ColorScheme.Dark
                    )
            except Exception:
                pass

            _apply_app_palette(qt_app, _EFFECTIVE_THEME)
            qss = build_light_stylesheet() if _EFFECTIVE_THEME == "light" else load_dark_stylesheet()
            if qss and qt_app.styleSheet() != qss:
                qt_app.setStyleSheet(qss)
            _sync_widgets_for_theme(qt_app, _EFFECTIVE_THEME)
            _HAS_APPLIED_THEME = True
    finally:
        for tw in frozen_windows:
            try:
                tw.setUpdatesEnabled(True)
                tw.update()
            except RuntimeError:
                pass
        _APPLYING_GUARD = False

    for cb in list(_LISTENERS):
        try:
            cb(_EFFECTIVE_THEME)
        except Exception:
            pass

    return _EFFECTIVE_THEME
