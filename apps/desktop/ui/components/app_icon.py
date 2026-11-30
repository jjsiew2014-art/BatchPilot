"""Centralized multi-resolution application icon and brand pixmap loader for BatchPilot."""

from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap

_ICON_SIZES = (16, 20, 24, 32, 48, 64, 128, 256)


def _resolve_asset_file(filename: str, fallback_root_name: str | None = None) -> Path | None:
    """Locate an icon asset across source tree and frozen PyInstaller bundles."""
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "ui" / "assets" / filename)
        candidates.append(
            Path(sys.executable).resolve().parent / "ui" / "assets" / filename
        )
    here = Path(__file__).resolve()
    candidates.append(here.parent.parent / "assets" / filename)
    if fallback_root_name and len(here.parents) > 3:
        candidates.append(here.parents[3] / fallback_root_name)
    for path in candidates:
        if path.is_file():
            return path
    return None


def resolve_app_icon_path() -> Path | None:
    """Locate `batchpilot_icon.png` across source tree and frozen PyInstaller bundles."""
    return _resolve_asset_file("batchpilot_icon.png", "BatchPilot icon.png")


def resolve_app_ico_path() -> Path | None:
    """Locate `batchpilot_icon.ico` across source tree and frozen PyInstaller bundles."""
    return _resolve_asset_file("batchpilot_icon.ico")


_WIN_HICONS: tuple[int, int] | None = None


def apply_windows_taskbar_icon(widget: object) -> None:
    """Explicitly bind native Win32 BIG/SMALL HICONs to a window's HWND for the taskbar."""
    if not sys.platform.startswith("win"):
        return
    ico_path = resolve_app_ico_path()
    if ico_path is None:
        return
    try:
        import ctypes

        win_id = getattr(widget, "winId", None)
        if win_id is None:
            return
        hwnd = int(win_id())
        if not hwnd:
            return

        global _WIN_HICONS
        user32 = ctypes.windll.user32
        if _WIN_HICONS is None:
            IMAGE_ICON = 1
            LR_LOADFROMFILE = 0x0010
            SM_CXICON = 11
            SM_CYICON = 12
            SM_CXSMICON = 49
            SM_CYSMICON = 50
            big_w = int(user32.GetSystemMetrics(SM_CXICON) or 32)
            big_h = int(user32.GetSystemMetrics(SM_CYICON) or 32)
            small_w = int(user32.GetSystemMetrics(SM_CXSMICON) or 16)
            small_h = int(user32.GetSystemMetrics(SM_CYSMICON) or 16)
            h_big = int(
                user32.LoadImageW(None, str(ico_path), IMAGE_ICON, big_w, big_h, LR_LOADFROMFILE)
                or 0
            )
            h_small = int(
                user32.LoadImageW(None, str(ico_path), IMAGE_ICON, small_w, small_h, LR_LOADFROMFILE)
                or 0
            )
            _WIN_HICONS = (h_big, h_small)

        WM_SETICON = 0x0080
        ICON_SMALL = 0
        ICON_BIG = 1
        h_big, h_small = _WIN_HICONS
        if h_big:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, h_big)
        if h_small:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, h_small)
    except Exception:
        pass


@lru_cache(maxsize=1)
def _load_source_pixmap() -> QPixmap:
    path = resolve_app_icon_path()
    if path is None:
        return QPixmap()
    return QPixmap(str(path))


def load_app_icon() -> QIcon:
    """Build a crisp multi-resolution QIcon for windows, taskbar, and dialogs."""
    if sys.platform.startswith("win"):
        ico_path = resolve_app_ico_path()
        if ico_path is not None:
            ico = QIcon(str(ico_path))
            if not ico.isNull():
                return ico
    src = _load_source_pixmap()
    if src.isNull():
        return QIcon()
    icon = QIcon()
    for sz in _ICON_SIZES:
        icon.addPixmap(
            src.scaled(
                sz,
                sz,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
    return icon


def load_app_pixmap(size: int = 34, dpr: float = 2.0) -> QPixmap:
    """Return a HiDPI-scaled QPixmap of the BatchPilot icon for in-app branding."""
    src = _load_source_pixmap()
    if src.isNull():
        return QPixmap()
    pixel_size = max(1, int(round(size * dpr)))
    pm = src.scaled(
        pixel_size,
        pixel_size,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    pm.setDevicePixelRatio(dpr)
    return pm
