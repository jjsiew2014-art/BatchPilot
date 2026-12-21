"""Unit & UI tests for PlaylistStudioService Oops recovery, exact Studio ordering, and Quick Upload search."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (REPO_ROOT, REPO_ROOT / "apps" / "desktop", REPO_ROOT / "workers" / "python" / "src"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from ytbs_workers.browser import BrowserError
from ytbs_workers.youtube_studio.services.playlist_service import (
    PlaylistStudioService,
    _extract_created_playlist_id,
)


class _FakeResponse:
    def __init__(self, url: str, status: int, payload: Any) -> None:
        self.url = url
        self.status = status
        self._payload = payload

    async def json(self) -> Any:
        return self._payload


class _FakeLocator:
    def __init__(self, visible: bool = False) -> None:
        self._visible = visible
        self.first = self

    async def count(self) -> int:
        return 1 if self._visible else 0

    async def is_visible(self) -> bool:
        return self._visible

    async def wait_for(self, **_kwargs: Any) -> None:
        return None


class _FakePage:
    def __init__(self, *, url: str = "https://studio.youtube.com/channel/UC1234567890") -> None:
        self.url = url
        self._listeners: dict[str, list[Any]] = {}
        self.goto_calls: list[str] = []

    def on(self, event: str, cb: Any) -> None:
        self._listeners.setdefault(event, []).append(cb)

    def remove_listener(self, event: str, cb: Any) -> None:
        if event in self._listeners and cb in self._listeners[event]:
            self._listeners[event].remove(cb)

    def emit_response(self, resp: _FakeResponse) -> None:
        for cb in list(self._listeners.get("response", [])):
            cb(resp)

    async def goto(self, url: str, **_kwargs: Any) -> None:
        self.url = url
        self.goto_calls.append(url)

    async def wait_for_timeout(self, _ms: int) -> None:
        return None

    async def title(self) -> str:
        return "Channel content - YouTube Studio"

    def locator(self, _sel: str) -> _FakeLocator:
        return _FakeLocator(visible=False)


class _FakeCoreClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.stored: list[dict[str, Any]] = [
            {
                "id": "p1",
                "channel_id": "ch_1",
                "youtube_playlist_id": "PL_OLD_1",
                "title": "Existing First",
                "visibility": "public",
                "source": "studio_synced",
                "sort_order": 0,
            }
        ]

    def call(self, cmd: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((cmd, payload))
        if cmd == "UPSERT_CHANNEL_PLAYLISTS":
            incoming = list(payload.get("playlists") or [])
            if payload.get("replace_synced"):
                self.stored = incoming
            elif payload.get("prepend"):
                self.stored = incoming + self.stored
            else:
                self.stored = incoming
            return {"playlists": list(self.stored)}
        return {}


def test_extract_created_playlist_id_handles_top_level_and_nested() -> None:
    assert _extract_created_playlist_id({"playlistId": "PL_TOP_1234"}) == "PL_TOP_1234"
    assert (
        _extract_created_playlist_id({"response": {"created": {"playlistId": "PL_NESTED_99"}}})
        == "PL_NESTED_99"
    )
    assert _extract_created_playlist_id({"playlistId": "playlists"}) is None


@pytest.mark.asyncio
async def test_create_playlist_succeeds_and_prepends_when_post_create_refresh_hits_oops(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    svc = PlaylistStudioService()
    page = _FakePage()
    core = _FakeCoreClient()
    submit_count = 0

    async def _fake_open(*_args: Any, **_kwargs: Any):
        return (
            page,
            "ch_1",
            "https://studio.youtube.com/channel/UC1234567890",
            {
                "expected_uc_id": "UC1234567890",
                "expected_name": "Alpha",
                "expected_handle": "@alpha",
            },
        )

    async def _fake_submit(_page: Any, _title: str, _vis: str) -> None:
        nonlocal submit_count
        submit_count += 1
        # Simulate YouTube backend succeeding with HTTP 200 + playlistId,
        # while the Studio UI subsequently refreshes into "Oops, something went wrong".
        page.emit_response(
            _FakeResponse(
                "https://studio.youtube.com/youtubei/v1/playlist/create?alt=json",
                200,
                {"playlistId": "PL_NEW_8888"},
            )
        )

    async def _always_oops(_page: Any) -> bool:
        return True

    async def _fail_if_navigated(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("Should not navigate to playlists view after API-confirmed creation on Oops page")

    monkeypatch.setattr(svc, "_open_verified_studio_home", _fake_open)
    monkeypatch.setattr(svc, "_submit_create_playlist_dialog", _fake_submit)
    monkeypatch.setattr(svc, "_has_studio_oops_error", _always_oops)
    monkeypatch.setattr(svc, "_navigate_to_playlists_view", _fail_if_navigated)

    res = await svc.create_playlist(
        core,
        None,  # type: ignore[arg-type]
        {"id": "ch_1", "name": "Alpha"},
        title="Brand New Playlist",
        visibility="unlisted",
    )

    # Must NOT retry creation (no duplicate!) and must save immediately with prepend=True
    assert submit_count == 1
    assert res.created_playlist is not None
    assert res.created_playlist["youtube_playlist_id"] == "PL_NEW_8888"
    assert res.created_playlist["title"] == "Brand New Playlist"
    assert [p["title"] for p in res.playlists] == ["Brand New Playlist", "Existing First"]

    upsert_calls = [p for cmd, p in core.calls if cmd == "UPSERT_CHANNEL_PLAYLISTS"]
    assert len(upsert_calls) == 1
    assert upsert_calls[0]["prepend"] is True
    assert upsert_calls[0]["replace_synced"] is False


@pytest.mark.asyncio
async def test_navigate_to_playlists_view_fails_fast_on_persistent_oops(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    svc = PlaylistStudioService()
    page = _FakePage()

    async def _always_oops(_page: Any) -> bool:
        return True

    async def _no_surface(_page: Any) -> bool:
        return False

    monkeypatch.setattr(svc, "_has_studio_oops_error", _always_oops)
    monkeypatch.setattr(svc, "_has_visible_playlists_surface", _no_surface)

    with pytest.raises(BrowserError) as exc_info:
        await svc._navigate_to_playlists_view(
            page, "https://studio.youtube.com/channel/UC1234567890", "ch_1"
        )
    assert exc_info.value.code == "STUDIO_OOPS_ERROR"


@pytest.mark.asyncio
async def test_refresh_playlists_preserves_dom_order_and_backfills_ids_without_scrambling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    svc = PlaylistStudioService()
    page = _FakePage()
    core = _FakeCoreClient()

    async def _fake_open(*_args: Any, **_kwargs: Any):
        return (
            page,
            "ch_1",
            "https://studio.youtube.com/channel/UC1234567890",
            {},
        )

    async def _fake_nav(_page: Any, _home: str, _cid: str) -> None:
        # Simulate background youtubei response arriving in jumbled order
        page.emit_response(
            _FakeResponse(
                "https://studio.youtube.com/youtubei/v1/creator/list_creator_playlists",
                200,
                {
                    "items": [
                        {"playlistId": "PL_C", "title": "Alpha Oldest", "privacy": "PUBLIC"},
                        {"playlistId": "PL_A", "title": "Zebra Newest", "privacy": "PUBLIC"},
                        {"playlistId": "PL_B", "title": "Middle One", "privacy": "UNLISTED"},
                    ]
                },
            )
        )

    async def _fake_visible_dom(_page: Any) -> list[dict[str, Any]]:
        # Exact top-to-bottom visual order in YouTube Studio (note: missing playlist ID on first row)
        return [
            {"youtube_playlist_id": None, "title": "Zebra Newest", "visibility": "public", "source": "studio_synced"},
            {"youtube_playlist_id": "PL_B", "title": "Middle One", "visibility": "unlisted", "source": "studio_synced"},
            {"youtube_playlist_id": "PL_C", "title": "Alpha Oldest", "visibility": "public", "source": "studio_synced"},
        ]

    async def _no_oops(_page: Any) -> bool:
        return False

    async def _no_expand(_page: Any) -> bool:
        return False

    async def _no_reset(_page: Any) -> None:
        return None

    async def _not_empty(_page: Any) -> bool:
        return False

    async def _fake_scroll_harvest(
        _page: Any,
        collected: list[dict[str, Any]],
        seen_ids: set[str],
        seen_titles: set[str],
    ) -> int:
        return svc._merge_playlist_items(collected, seen_ids, seen_titles, await _fake_visible_dom(_page))

    monkeypatch.setattr(svc, "_open_verified_studio_home", _fake_open)
    monkeypatch.setattr(svc, "_navigate_to_playlists_view", _fake_nav)
    monkeypatch.setattr(PlaylistStudioService, "_scroll_and_harvest_page", staticmethod(_fake_scroll_harvest))
    monkeypatch.setattr(PlaylistStudioService, "_try_expand_page_size_to_50", staticmethod(_no_expand))
    monkeypatch.setattr(PlaylistStudioService, "_reset_scroll_to_top", staticmethod(_no_reset))
    monkeypatch.setattr(PlaylistStudioService, "_has_studio_oops_error", staticmethod(_no_oops))
    monkeypatch.setattr(PlaylistStudioService, "_is_confirmed_empty_playlists", staticmethod(_not_empty))

    res = await svc.refresh_playlists(
        core,
        None,  # type: ignore[arg-type]
        {"id": "ch_1", "name": "Alpha"},
    )

    assert [p["title"] for p in res.playlists] == ["Zebra Newest", "Middle One", "Alpha Oldest"]
    assert [p["sort_order"] for p in res.playlists] == [0, 1, 2]
    # Backfilled missing ID from api_captured without disturbing DOM order
    assert res.playlists[0]["youtube_playlist_id"] == "PL_A"


def test_quick_upload_playlist_search_preserves_studio_order(qtbot: Any) -> None:
    from PySide6.QtWidgets import QComboBox, QLineEdit
    from ui.pages.quick_upload import QuickUploadPage

    # Lightweight harness testing the real _populate_playlists_combo / _filter_playlists_combo methods
    class _MiniWidget:
        _normalize_playlist_names = staticmethod(QuickUploadPage._normalize_playlist_names)
        _sync_playlist_combo_from_selection = QuickUploadPage._sync_playlist_combo_from_selection
        _rebuild_selected_playlist_chips = QuickUploadPage._rebuild_selected_playlist_chips
        _update_playlist_preview_chip = QuickUploadPage._update_playlist_preview_chip
        _populate_playlists_combo = QuickUploadPage._populate_playlists_combo
        _filter_playlists_combo = QuickUploadPage._filter_playlists_combo

        def __init__(self) -> None:
            from PySide6.QtWidgets import QLabel
            self._updating_ui = False
            self._playlists = [
                {"title": "Zebra Piano", "visibility": "public"},
                {"title": "Alpha Chill", "visibility": "unlisted"},
                {"title": "Midnight Piano", "visibility": "private"},
            ]
            self._selected_playlists: list[str] = []
            self._playlist_preview_chip = QLabel("None")
            self._playlist_search_edit = QLineEdit()
            self.playlist_combo = QComboBox()
            qtbot.addWidget(self._playlist_preview_chip)
            qtbot.addWidget(self._playlist_search_edit)
            qtbot.addWidget(self.playlist_combo)

    w = _MiniWidget()
    w._populate_playlists_combo()
    assert [w.playlist_combo.itemData(i) for i in range(w.playlist_combo.count())] == [
        "",
        "Zebra Piano",
        "Alpha Chill",
        "Midnight Piano",
    ]

    # Case-insensitive search preserves exact Studio order
    w._filter_playlists_combo("piano")
    assert [w.playlist_combo.itemData(i) for i in range(w.playlist_combo.count())] == [
        "Zebra Piano",
        "Midnight Piano",
    ]

    # Non-matching query displays empty placeholder
    w._filter_playlists_combo("nonexistent_xyz")
    assert w.playlist_combo.count() == 1
    assert w.playlist_combo.itemData(0) == ""

    # Clearing query restores full Studio order with (None) at top
    w._filter_playlists_combo("")
    assert [w.playlist_combo.itemData(i) for i in range(w.playlist_combo.count())] == [
        "",
        "Zebra Piano",
        "Alpha Chill",
        "Midnight Piano",
    ]
