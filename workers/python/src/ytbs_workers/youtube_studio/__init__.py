"""Modular Playwright Page Object Model & Services for YouTube Studio automation (Phase 4)."""

from .selectors import STUDIO_SELECTORS, LocatorSpec, SelectorChangedError, resolve_first_locator

__all__ = [
    "LocatorSpec",
    "STUDIO_SELECTORS",
    "SelectorChangedError",
    "resolve_first_locator",
]
