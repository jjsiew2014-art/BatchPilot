"""Desktop UI internationalization (English & Simplified Chinese)."""

from __future__ import annotations

from .engine import (
    apply_language,
    get_language,
    is_chinese,
    normalize_language,
    register_language_listener,
    retranslate_widget,
    tr,
    unregister_language_listener,
)

__all__ = [
    "apply_language",
    "get_language",
    "is_chinese",
    "normalize_language",
    "register_language_listener",
    "retranslate_widget",
    "tr",
    "unregister_language_listener",
]
