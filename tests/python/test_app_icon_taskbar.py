"""Tests for multi-resolution app icon loading and Windows 64-bit taskbar HICON binding."""

from __future__ import annotations

import os
import sys

from PySide6.QtWidgets import QMainWindow

from ui.components.app_icon import (
    apply_windows_taskbar_icon,
    load_app_icon,
    resolve_app_ico_path,
    resolve_app_icon_path,
)


def test_app_icon_assets_and_taskbar_binding(qtbot) -> None:
    png = resolve_app_icon_path()
    ico = resolve_app_ico_path()
    assert png is not None and png.is_file()
    assert ico is not None and ico.is_file()

    icon = load_app_icon()
    assert not icon.isNull()
    assert len(icon.availableSizes()) >= 1

    win = QMainWindow()
    qtbot.addWidget(win)
    win.setWindowIcon(icon)
    win.show()
    apply_windows_taskbar_icon(win)

    if sys.platform.startswith("win") and os.environ.get("QT_QPA_PLATFORM", "").strip().lower() != "offscreen":
        import ctypes
        from ctypes import wintypes

        hwnd = int(win.winId())
        assert hwnd != 0
        user32 = ctypes.windll.user32
        user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.SendMessageW.restype = wintypes.LPARAM
        WM_GETICON = 0x007F
        ICON_SMALL = 0
        ICON_BIG = 1
        assert int(user32.SendMessageW(hwnd, WM_GETICON, ICON_BIG, 0)) != 0
        assert int(user32.SendMessageW(hwnd, WM_GETICON, ICON_SMALL, 0)) != 0
