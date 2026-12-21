"""Tests for Multi-Playlist selection in Quick Upload UI and Playwright VideoDetailsPage."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QLabel, QLineEdit, QListWidget, QWidget

REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (REPO_ROOT, REPO_ROOT / "apps" / "desktop", REPO_ROOT / "workers" / "python" / "src"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from ui.components import FlowLayout
from ui.pages.quick_upload import QuickUploadPage
from ytbs_workers.youtube_studio.pages.video_details_page import VideoDetailsPage


class _MiniMultiPlaylistHarness:
    _normalize_playlist_names = staticmethod(QuickUploadPage._normalize_playlist_names)
    _read_saved_channel_playlists = QuickUploadPage._read_saved_channel_playlists
    _update_playlist_preview_chip = QuickUploadPage._update_playlist_preview_chip
    _rebuild_selected_playlist_chips = QuickUploadPage._rebuild_selected_playlist_chips
    _sync_playlist_combo_from_selection = QuickUploadPage._sync_playlist_combo_from_selection
    _populate_playlists_combo = QuickUploadPage._populate_playlists_combo
    _filter_playlists_combo = QuickUploadPage._filter_playlists_combo
    _on_playlist_item_changed = QuickUploadPage._on_playlist_item_changed
    _on_playlist_combo_compat_changed = QuickUploadPage._on_playlist_combo_compat_changed
    _remove_selected_playlist = QuickUploadPage._remove_selected_playlist
    _clear_selected_playlists = QuickUploadPage._clear_selected_playlists
    _on_playlist_changed = QuickUploadPage._on_playlist_changed

    def __init__(self, qtbot: Any) -> None:
        self._updating_ui = False
        self._playlists = [
            {"title": "Zebra Piano, Vol. 1", "visibility": "public"},
            {"title": "Alpha Chill", "visibility": "unlisted"},
            {"title": "Midnight Piano", "visibility": "private"},
        ]
        self._selected_playlists: list[str] = []
        self.saved_settings: dict[str, Any] = {}

        self.channel_combo = QComboBox()
        self.channel_combo.addItem("Alpha", "ch_1")
        self._playlist_preview_chip = QLabel("None")
        self._playlist_search_edit = QLineEdit()
        self._selected_playlists_host = QWidget()
        self._selected_playlists_flow = FlowLayout(self._selected_playlists_host, margin=0)
        self.playlist_list = QListWidget()
        self.playlist_list.itemChanged.connect(self._on_playlist_item_changed)
        self.playlist_combo = QComboBox()
        self.playlist_combo.currentIndexChanged.connect(self._on_playlist_combo_compat_changed)

        for w in (
            self.channel_combo,
            self._playlist_preview_chip,
            self._playlist_search_edit,
            self._selected_playlists_host,
            self.playlist_list,
            self.playlist_combo,
        ):
            qtbot.addWidget(w)

    def _save_ui_setting(self, key: str, value: Any) -> None:
        self.saved_settings[key] = value

    def _recompute_and_refresh_tables(self) -> None:
        return None


def test_quick_upload_multi_playlist_select_search_remove_and_clear(qtbot: Any) -> None:
    h = _MiniMultiPlaylistHarness(qtbot)
    h._populate_playlists_combo()
    assert h.playlist_list.count() == 3
    assert h._selected_playlists == []
    assert h._playlist_preview_chip.text() == "None"

    # Check 1st and 3rd playlists (including a comma in title)
    h.playlist_list.item(0).setCheckState(Qt.CheckState.Checked)
    h.playlist_list.item(2).setCheckState(Qt.CheckState.Checked)
    assert h._selected_playlists == ["Zebra Piano, Vol. 1", "Midnight Piano"]
    assert h._playlist_preview_chip.text() == "2 selected"
    assert h.playlist_combo.currentData() == "Zebra Piano, Vol. 1"

    # Filtering by search preserves both selections and shows checked state
    h._filter_playlists_combo("alpha")
    assert h.playlist_list.count() == 1
    assert h._selected_playlists == ["Zebra Piano, Vol. 1", "Midnight Piano"]

    # Checking the filtered item adds a 3rd playlist without losing previous two
    h.playlist_list.item(0).setCheckState(Qt.CheckState.Checked)
    assert h._selected_playlists == ["Zebra Piano, Vol. 1", "Midnight Piano", "Alpha Chill"]
    assert h._playlist_preview_chip.text() == "3 selected"

    # Remove single playlist via chip helper
    h._remove_selected_playlist("Midnight Piano")
    assert h._selected_playlists == ["Zebra Piano, Vol. 1", "Alpha Chill"]

    # Saved channel setting restores full multi-playlist list
    restored = h._read_saved_channel_playlists(h.saved_settings, "ch_1")
    assert restored == ["Zebra Piano, Vol. 1", "Alpha Chill"]

    # Clear all
    h._clear_selected_playlists()
    assert h._selected_playlists == []
    assert h._playlist_preview_chip.text() == "None"


@pytest.mark.asyncio
async def test_video_details_set_playlists_opens_dialog_once_and_selects_all(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _FakeLoc:
        def __init__(self, *, visible: bool = False) -> None:
            self._visible = visible
            self.first = self
            self.clicks = 0

        async def count(self) -> int:
            return 1 if self._visible else 0

        async def is_visible(self) -> bool:
            return self._visible

        async def click(self, **_kwargs: Any) -> None:
            self.clicks += 1

        async def wait_for(self, **_kwargs: Any) -> None:
            return None

    class _FakePage:
        def locator(self, _sel: str) -> _FakeLoc:
            return _FakeLoc(visible=False)

        async def wait_for_timeout(self, _ms: int) -> None:
            return None

    details = VideoDetailsPage(_FakePage(), "ch_1")  # type: ignore[arg-type]
    trigger_loc = _FakeLoc(visible=True)
    dialog_loc = _FakeLoc(visible=True)
    done_loc = _FakeLoc(visible=True)

    find_calls: list[str] = []
    selected_calls: list[tuple[str, str | None]] = []
    reset_calls = 0

    async def _fake_find(key: str, **_kwargs: Any) -> _FakeLoc:
        find_calls.append(key)
        if key == "playlist_dropdown_trigger":
            return trigger_loc
        if key == "playlist_dialog":
            return dialog_loc
        if key == "playlist_dialog_done_button":
            return done_loc
        raise AssertionError(f"Unexpected selector key: {key}")

    async def _fake_safe_click(loc: _FakeLoc, **_kwargs: Any) -> None:
        loc.clicks += 1

    async def _fake_reset(_dlg: Any) -> None:
        nonlocal reset_calls
        reset_calls += 1

    async def _fake_find_and_select(_dlg: Any, name: str, *, playlist_id: str | None = None) -> bool:
        selected_calls.append((name, playlist_id))
        return True

    monkeypatch.setattr(details, "find", _fake_find)
    monkeypatch.setattr(details, "safe_click", _fake_safe_click)
    monkeypatch.setattr(details, "_reset_playlist_dialog_search_and_scroll", _fake_reset)
    monkeypatch.setattr(details, "_find_and_select_playlist_in_open_dialog", _fake_find_and_select)

    await details.set_playlists(
        [
            ("Playlist A", "PL_A"),
            ("Playlist B, Vol. 2", "PL_B"),
            ("playlist a", "PL_A"),  # duplicate should be skipped
            ("Playlist C", None),
        ]
    )

    # Opened dialog ONCE, reset search/scroll before 2nd & 3rd items, clicked Done ONCE
    assert trigger_loc.clicks == 1
    assert done_loc.clicks == 1
    assert reset_calls == 2
    assert selected_calls == [
        ("Playlist A", "PL_A"),
        ("Playlist B, Vol. 2", "PL_B"),
        ("Playlist C", None),
    ]
