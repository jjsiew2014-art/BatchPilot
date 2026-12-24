"""Runtime PySide6 widget translation & live language switching engine."""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache

from PySide6.QtCore import QEvent, QLocale, QObject
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QCalendarWidget,
    QComboBox,
    QDialog,
    QGroupBox,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QTabWidget,
    QTableWidget,
    QTextEdit,
    QWidget,
)

from .zh_cn import ZH_CN_EXACT, ZH_CN_PATTERNS

_LANGUAGE: str = "en"  # "en" | "zh_CN"
_LISTENERS: list[Callable[[str], None]] = []
_EVENT_FILTER: _QAppLanguageFilter | None = None
_REENTRANT_GUARD: bool = False
_EV_SHOW = QEvent.Type.Show
_EV_POLISH = QEvent.Type.Polish


def normalize_language(lang: str | None) -> str:
    raw = str(lang or "en").strip().lower().replace("-", "_")
    if raw in ("zh", "zh_cn", "zh_hans", "简体中文", "chinese"):
        return "zh_CN"
    return "en"


def get_language() -> str:
    return _LANGUAGE


def is_chinese() -> bool:
    return _LANGUAGE == "zh_CN"


def register_language_listener(callback: Callable[[str], None]) -> None:
    if callback not in _LISTENERS:
        _LISTENERS.append(callback)


def unregister_language_listener(callback: Callable[[str], None]) -> None:
    if callback in _LISTENERS:
        _LISTENERS.remove(callback)


@lru_cache(maxsize=8192)
def _translate_to_zh(text: str) -> str:
    if not text:
        return text
    hit = ZH_CN_EXACT.get(text)
    if hit is not None:
        return hit
    if "&&" in text:
        unescaped = text.replace("&&", "&")
        hit_u = ZH_CN_EXACT.get(unescaped)
        if hit_u is not None:
            return hit_u
    # Skip scanning ~110 English regex patterns for strings with no ASCII letters
    # (numbers, timestamps, placeholders, or already-localized pure CJK text).
    if not any(("A" <= ch <= "Z") or ("a" <= ch <= "z") for ch in text):
        return text
    for pattern, formatter in ZH_CN_PATTERNS:
        m = pattern.match(text)
        if m is not None:
            try:
                return formatter(m)
            except Exception:
                return text
    return text


def tr(text: str) -> str:
    """Translate `text` into the currently active UI language."""
    if not isinstance(text, str) or not text:
        return text
    if _LANGUAGE != "zh_CN":
        return text
    return _translate_to_zh(text)


def _apply_text_pair(
    obj: QObject,
    getter: Callable[[], str],
    setter: Callable[[str], None],
    prop_prefix: str,
    lang: str,
) -> None:
    cur = getter()
    en_prop = f"_bp_en_{prop_prefix}"
    zh_prop = f"_bp_zh_{prop_prefix}"
    saved_en = obj.property(en_prop)
    saved_zh = obj.property(zh_prop)

    if lang == "zh_CN":
        if not cur:
            return
        if isinstance(saved_zh, str) and saved_zh and cur == saved_zh:
            return
        translated = _translate_to_zh(cur)
        if translated != cur:
            obj.setProperty(en_prop, cur)
            obj.setProperty(zh_prop, translated)
            setter(translated)
    else:
        if isinstance(saved_en, str) and saved_en and isinstance(saved_zh, str) and cur == saved_zh:
            setter(saved_en)


def _translate_widget(w: QWidget, lang: str) -> None:
    if bool(w.property("_bp_i18n_skip")):
        return

    # 1. Generic widget tooltip
    if w.toolTip():
        _apply_text_pair(w, w.toolTip, w.setToolTip, "tooltip", lang)

    # 2. Custom components that manage their own localized display text
    if hasattr(w, "refresh_language") and callable(w.refresh_language):
        try:
            w.refresh_language()
        except Exception:
            pass
        # StatusBadge / OverrideBadge / _TimezoneComboBox handle their own primary text
        if w.__class__.__name__ in ("StatusBadge", "OverrideBadge", "_TimezoneComboBox"):
            return

    # 3. Standard Qt widgets (never translate QLineEdit / QTextEdit / QPlainTextEdit user content)
    if isinstance(w, QMessageBox):
        _apply_text_pair(w, w.windowTitle, w.setWindowTitle, "title", lang)
        _apply_text_pair(w, w.text, w.setText, "msg_text", lang)
        _apply_text_pair(w, w.informativeText, w.setInformativeText, "msg_info", lang)
        _apply_text_pair(w, w.detailedText, w.setDetailedText, "msg_detail", lang)
    elif isinstance(w, (QDialog, QMainWindow)):
        if w.windowTitle():
            _apply_text_pair(w, w.windowTitle, w.setWindowTitle, "title", lang)
    elif isinstance(w, QLabel):
        if w.text():
            _apply_text_pair(w, w.text, w.setText, "text", lang)
    elif isinstance(w, QAbstractButton):
        if w.text():
            _apply_text_pair(w, w.text, w.setText, "text", lang)
    elif isinstance(w, QGroupBox):
        if w.title():
            _apply_text_pair(w, w.title, w.setTitle, "title", lang)
    elif isinstance(w, (QLineEdit, QPlainTextEdit, QTextEdit)):
        if w.placeholderText():
            _apply_text_pair(w, w.placeholderText, w.setPlaceholderText, "placeholder", lang)
    elif isinstance(w, QComboBox):
        if not w.isEditable() and not bool(w.property("_bp_i18n_skip_combo_items")):
            was_blocked = w.blockSignals(True)
            try:
                for idx in range(w.count()):
                    cur_txt = w.itemText(idx)
                    if not cur_txt:
                        continue
                    en_prop = f"_bp_en_cb_{idx}"
                    zh_prop = f"_bp_zh_cb_{idx}"
                    saved_en = w.property(en_prop)
                    saved_zh = w.property(zh_prop)
                    if lang == "zh_CN":
                        if isinstance(saved_zh, str) and saved_zh and cur_txt == saved_zh:
                            continue
                        zh_txt = _translate_to_zh(cur_txt)
                        if zh_txt != cur_txt:
                            w.setProperty(en_prop, cur_txt)
                            w.setProperty(zh_prop, zh_txt)
                            w.setItemText(idx, zh_txt)
                    else:
                        if isinstance(saved_en, str) and saved_en and isinstance(saved_zh, str) and cur_txt == saved_zh:
                            w.setItemText(idx, saved_en)
            finally:
                w.blockSignals(was_blocked)
    elif isinstance(w, QTabWidget):
        for idx in range(w.count()):
            cur_txt = w.tabText(idx)
            if not cur_txt:
                continue
            en_prop = f"_bp_en_tab_{idx}"
            zh_prop = f"_bp_zh_tab_{idx}"
            saved_en = w.property(en_prop)
            saved_zh = w.property(zh_prop)
            if lang == "zh_CN":
                if isinstance(saved_zh, str) and saved_zh and cur_txt == saved_zh:
                    continue
                zh_txt = _translate_to_zh(cur_txt)
                if zh_txt != cur_txt:
                    w.setProperty(en_prop, cur_txt)
                    w.setProperty(zh_prop, zh_txt)
                    w.setTabText(idx, zh_txt)
            else:
                if isinstance(saved_en, str) and saved_en and isinstance(saved_zh, str) and cur_txt == saved_zh:
                    w.setTabText(idx, saved_en)
    elif isinstance(w, QTableWidget):
        for col in range(w.columnCount()):
            item = w.horizontalHeaderItem(col)
            if item is None:
                continue
            cur_txt = item.text()
            if not cur_txt:
                continue
            en_prop = f"_bp_en_col_{col}"
            zh_prop = f"_bp_zh_col_{col}"
            saved_en = w.property(en_prop)
            saved_zh = w.property(zh_prop)
            if lang == "zh_CN":
                if isinstance(saved_zh, str) and saved_zh and cur_txt == saved_zh:
                    continue
                zh_txt = _translate_to_zh(cur_txt)
                if zh_txt != cur_txt:
                    w.setProperty(en_prop, cur_txt)
                    w.setProperty(zh_prop, zh_txt)
                    item.setText(zh_txt)
            else:
                if isinstance(saved_en, str) and saved_en and isinstance(saved_zh, str) and cur_txt == saved_zh:
                    item.setText(saved_en)
    elif isinstance(w, QCalendarWidget):
        w.setLocale(
            QLocale(QLocale.Language.Chinese, QLocale.Country.China)
            if lang == "zh_CN"
            else QLocale(QLocale.Language.English, QLocale.Country.UnitedStates)
        )

    for act in w.actions():
        if isinstance(act, QAction) and act.text():
            _apply_text_pair(act, act.text, act.setText, "action", lang)
    w.setProperty("_bp_i18n_applied_lang", lang)


class _QAppLanguageFilter(QObject):
    """Automatically localizes freshly constructed/shown widgets and dialogs when zh_CN is active."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if _LANGUAGE != "zh_CN" or _REENTRANT_GUARD:
            return False
        etype = event.type()
        if etype != _EV_SHOW and etype != _EV_POLISH:
            return False
        if not isinstance(watched, QWidget):
            return False
        try:
            if etype == _EV_SHOW:
                if isinstance(watched, (QDialog, QMessageBox)):
                    if watched.property("_bp_i18n_dialog_lang") == "zh_CN":
                        return False
                    _translate_widget(watched, "zh_CN")
                    for child in watched.findChildren(QWidget):
                        _translate_widget(child, "zh_CN")
                    watched.setProperty("_bp_i18n_dialog_lang", "zh_CN")
                    return False
                if watched.property("_bp_i18n_applied_lang") == "zh_CN":
                    return False
            elif watched.property("_bp_i18n_applied_lang") == "zh_CN":
                return False
            _translate_widget(watched, "zh_CN")
        except RuntimeError:
            pass
        return False


def _ensure_event_filter(app: QApplication | None) -> None:
    global _EVENT_FILTER
    qt_app = app or QApplication.instance()
    if qt_app is None:
        return
    if _EVENT_FILTER is None:
        _EVENT_FILTER = _QAppLanguageFilter(qt_app)
    qt_app.removeEventFilter(_EVENT_FILTER)
    qt_app.installEventFilter(_EVENT_FILTER)


def retranslate_widget(root: QWidget, lang: str | None = None) -> None:
    """Translate `root` and all its descendant QWidgets into `lang` (defaults to current language)."""
    target_lang = normalize_language(lang) if lang is not None else _LANGUAGE
    global _REENTRANT_GUARD
    prev_guard = _REENTRANT_GUARD
    _REENTRANT_GUARD = True
    try:
        _translate_widget(root, target_lang)
        for child in root.findChildren(QWidget):
            try:
                _translate_widget(child, target_lang)
            except RuntimeError:
                continue
    finally:
        _REENTRANT_GUARD = prev_guard


def apply_language(lang: str | None = None, app: QApplication | None = None) -> str:
    """Set the active UI language (`"en"` or `"zh_CN"`) and refresh all live Qt widgets."""
    global _LANGUAGE, _REENTRANT_GUARD
    target_lang = normalize_language(lang)
    _LANGUAGE = target_lang

    qt_app = app or QApplication.instance()
    _ensure_event_filter(qt_app)

    if qt_app is not None:
        frozen_windows: list[QWidget] = []
        _REENTRANT_GUARD = True
        try:
            for tw in list(qt_app.topLevelWidgets()):
                try:
                    if tw.updatesEnabled():
                        tw.setUpdatesEnabled(False)
                        frozen_windows.append(tw)
                except RuntimeError:
                    pass

            for w in list(qt_app.allWidgets()):
                try:
                    _translate_widget(w, target_lang)
                except RuntimeError:
                    continue
        finally:
            for tw in frozen_windows:
                try:
                    tw.setUpdatesEnabled(True)
                    tw.update()
                except RuntimeError:
                    pass
            _REENTRANT_GUARD = False

    for cb in list(_LISTENERS):
        try:
            cb(target_lang)
        except Exception:
            pass

    return _LANGUAGE
