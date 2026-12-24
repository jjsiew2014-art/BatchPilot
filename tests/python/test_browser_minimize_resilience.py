"""Tests for browser minimize resilience, CDP keep-alive, `--headless=new`, and frame-aware automation."""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from ui.pages.settings import SettingsPage
from ytbs_workers.browser import (
    DEFAULT_UPLOAD_WINDOW_MODE,
    BrowserManager,
    BrowserProfileManager,
    BrowserResourceManager,
    normalize_window_mode,
)
from ytbs_workers.youtube_studio.pages.base_page import ensure_page_active, wait_for_render_frame
from ytbs_workers.youtube_studio.selectors import LocatorSpec, resolve_first_locator
from ytbs_workers.youtube_studio.services import StudioUploadConfig, YouTubeStudioUploadService


class _FakeCdpSession:
    def __init__(self, initial_state: str = "normal") -> None:
        self.window_state = initial_state
        self.calls: list[tuple[str, dict[str, Any] | None]] = []
        self.detached = False

    async def send(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self.calls.append((method, params))
        if method == "Browser.getWindowForTarget":
            return {"windowId": 42}
        if method == "Browser.getWindowBounds":
            return {"bounds": {"windowState": self.window_state, "width": 1366, "height": 860}}
        if method == "Browser.setWindowBounds" and params:
            self.window_state = str(params.get("bounds", {}).get("windowState", self.window_state))
            return {}
        return {}

    async def detach(self) -> None:
        self.detached = True


class _FakePage:
    def __init__(self, title_text: str = "YouTube Studio") -> None:
        self._title = title_text
        self.url = "https://studio.youtube.com/channel/UC123456789012"
        self.emulated: list[dict[str, Any]] = []
        self.close_cbs: list[Any] = []
        self.gotos: list[str] = []

    async def title(self) -> str:
        return self._title

    async def emulate_media(self, **kwargs: Any) -> None:
        self.emulated.append(kwargs)

    async def goto(self, url: str, **_kwargs: Any) -> None:
        self.url = url
        self.gotos.append(url)

    def on(self, event: str, cb: Any) -> None:
        if event == "close":
            self.close_cbs.append(cb)

    async def evaluate(self, _expr: str, arg: Any = None) -> Any:
        return True if arg is not None else {"tz": "UTC", "offsetMin": 0}

    async def wait_for_timeout(self, _ms: int) -> None:
        return None


class _FakeContext:
    def __init__(self, cdp: _FakeCdpSession | None = None, page: _FakePage | None = None) -> None:
        self._cdp = cdp or _FakeCdpSession()
        self.pages = [page or _FakePage()]
        self.browser = type("B", (), {"version": "159.0.0.0"})()

    async def new_cdp_session(self, _page: Any) -> _FakeCdpSession:
        return self._cdp

    async def add_init_script(self, _script: str) -> None:
        return None

    async def cookies(self, _urls: list[str]) -> list[dict[str, Any]]:
        return []

    async def add_cookies(self, _cookies: list[dict[str, Any]]) -> None:
        return None

    async def new_page(self) -> _FakePage:
        p = _FakePage()
        self.pages.append(p)
        return p

    def on(self, _event: str, _cb: Any) -> None:
        return None

    async def close(self) -> None:
        return None


class _FakePlaywrightLauncher:
    def __init__(self) -> None:
        self.launch_calls: list[dict[str, Any]] = []
        self.last_cdp: _FakeCdpSession | None = None
        self.chromium = self

    async def start(self) -> _FakePlaywrightLauncher:
        return self

    async def stop(self) -> None:
        return None

    async def launch_persistent_context(self, **kwargs: Any) -> _FakeContext:
        self.launch_calls.append(dict(kwargs))
        self.last_cdp = _FakeCdpSession()
        return _FakeContext(self.last_cdp)


def test_normalize_window_mode() -> None:
    assert DEFAULT_UPLOAD_WINDOW_MODE == "visible_guarded"
    assert normalize_window_mode(None) == "visible_guarded"
    assert normalize_window_mode("") == "visible_guarded"
    assert normalize_window_mode("invalid") == "visible_guarded"
    assert normalize_window_mode("VISIBLE_GUARDED") == "visible_guarded"
    assert normalize_window_mode("background") == "background"
    assert normalize_window_mode("visible") == "visible"


def test_open_channel_context_preserves_playwright_disable_features_and_uses_headless_new(
    tmp_path: Path,
) -> None:
    async def _run() -> None:
        launcher = _FakePlaywrightLauncher()
        pm = BrowserProfileManager(tmp_path / "profiles")
        bm = BrowserManager(pm, preferred_channel="chrome")
        bm._playwright = launcher

        with patch(
            "ytbs_workers.browser.browser_manager.resolve_browser_engine",
            return_value=("chrome", r"C:\Chrome\chrome.exe"),
        ):
            # 1. Default visible_guarded mode: no --disable-features override
            sess = await bm.open_channel_context("ch1", tmp_path / "p1")
            assert sess.headless is False
            call1 = launcher.launch_calls[-1]
            assert call1["headless"] is False
            assert all(not a.startswith("--disable-features=") for a in call1["args"])
            assert "--blink-settings=forceDarkModeEnabled=false" in call1["args"]
            assert "--headless=new" not in call1["args"]

            page = await bm.get_or_create_page("ch1")
            assert callable(getattr(page, "_ytbs_ensure_active", None))
            cdp_methods = [m for m, _ in (launcher.last_cdp.calls if launcher.last_cdp else [])]
            assert "Emulation.setFocusEmulationEnabled" in cdp_methods
            assert "Page.setWebLifecycleState" in cdp_methods

            # 2. Background mode on system Chrome uses --headless=new + desktop UA
            sess_bg = await bm.open_channel_context(
                "ch2", tmp_path / "p2", window_mode="background"
            )
            assert sess_bg.headless is True
            call2 = launcher.launch_calls[-1]
            assert call2["headless"] is False
            assert "--headless=new" in call2["args"]
            assert all(not a.startswith("--disable-features=") for a in call2["args"])
            assert "HeadlessChrome" not in call2["user_agent"]
            assert "Chrome/" in call2["user_agent"]

            # 3. Switching same channel from background -> visible reopens context
            sess_vis = await bm.open_channel_context(
                "ch2", tmp_path / "p2", headless=False, window_mode="visible_guarded"
            )
            assert sess_vis.headless is False
            assert len(launcher.launch_calls) == 3

        # 4. Background mode on msedge also uses --headless=new + desktop UA
        with patch(
            "ytbs_workers.browser.browser_manager.resolve_browser_engine",
            return_value=("msedge", r"C:\Edge\msedge.exe"),
        ):
            await bm.open_channel_context("ch3", tmp_path / "p3", window_mode="background")
            call3 = launcher.launch_calls[-1]
            assert call3["headless"] is False
            assert "--headless=new" in call3["args"]
            assert "HeadlessChrome" not in call3["user_agent"]

        # 5. Background mode on bundled chromium uses headless=True
        with patch(
            "ytbs_workers.browser.browser_manager.resolve_browser_engine",
            return_value=("chromium", None),
        ):
            await bm.open_channel_context("ch4", tmp_path / "p4", window_mode="background")
            call4 = launcher.launch_calls[-1]
            assert call4["headless"] is True
            assert "--headless=new" not in call4["args"]
            assert "HeadlessChrome" not in call4["user_agent"]

        await bm.close_all()

    asyncio.run(_run())


def test_ensure_window_not_minimized_modes_debounce_and_fallback(tmp_path: Path) -> None:
    async def _run() -> None:
        launcher = _FakePlaywrightLauncher()
        pm = BrowserProfileManager(tmp_path / "profiles")
        bm = BrowserManager(pm, preferred_channel="chromium")
        bm._playwright = launcher

        with patch(
            "ytbs_workers.browser.browser_manager.resolve_browser_engine",
            return_value=("chromium", None),
        ):
            # In 'visible' mode (no guard), minimized window is NOT restored
            await bm.open_channel_context("c_vis", tmp_path / "pv", window_mode="visible")
            page_vis = await bm.get_or_create_page("c_vis")
            cdp_vis = launcher.last_cdp
            assert cdp_vis is not None
            cdp_vis.window_state = "minimized"
            assert await bm.ensure_window_not_minimized("c_vis", page_vis, force=True) is False
            assert cdp_vis.window_state == "minimized"

            # In 'visible_guarded' mode, minimized window IS restored and debounced
            await bm.open_channel_context("c_grd", tmp_path / "pg", window_mode="visible_guarded")
            page_grd = await bm.get_or_create_page("c_grd")
            cdp_grd = launcher.last_cdp
            assert cdp_grd is not None
            cdp_grd.window_state = "minimized"

            with patch(
                "ytbs_workers.browser.browser_manager._restore_minimized_chromium_window_no_activate",
                return_value=False,
            ) as mock_win_restore:
                restored = await bm.ensure_window_not_minimized("c_grd", page_grd, force=True)
                assert restored is True
                # Falls back to CDP Browser.setWindowBounds(normal)
                assert cdp_grd.window_state == "normal"
                if sys.platform.startswith("win"):
                    assert mock_win_restore.called

            # Subsequent non-forced call within 1.2s is debounced
            cdp_grd.window_state = "minimized"
            assert await bm.ensure_window_not_minimized("c_grd", page_grd, force=False) is False
            assert cdp_grd.window_state == "minimized"

            # Forced call bypasses debounce
            with patch(
                "ytbs_workers.browser.browser_manager._restore_minimized_chromium_window_no_activate",
                return_value=False,
            ):
                assert await bm.ensure_window_not_minimized("c_grd", page_grd, force=True) is True
                assert cdp_grd.window_state == "normal"

        await bm.close_all()

    asyncio.run(_run())


def test_resolve_first_locator_pass2_short_circuit_and_budget() -> None:
    class _StubLoc:
        def __init__(self, key: str, ready_ref: dict[str, bool], wait_log: list[int]) -> None:
            self._key = key
            self._ready_ref = ready_ref
            self._wait_log = wait_log
            self.first = self

        def nth(self, _idx: int) -> _StubLoc:
            return self

        async def count(self) -> int:
            return 1 if self._ready_ref.get(self._key, False) else 0

        async def is_visible(self) -> bool:
            return bool(self._ready_ref.get(self._key, False))

        async def wait_for(self, *, state: str, timeout: int) -> None:
            self._wait_log.append(timeout)
            if self._key == "COMBINED":
                # Simulate element mounting during Pass 2 wait
                self._ready_ref["spec_12"] = True
                return
            raise TimeoutError(f"{self._key} timed out after {timeout}ms")

    class _StubPage:
        def __init__(self) -> None:
            self.ready: dict[str, bool] = {}
            self.wait_log: list[int] = []
            self.ensure_calls = 0

        async def _ytbs_ensure_active(self, *, force: bool = False) -> bool:
            self.ensure_calls += 1
            return False

        def locator(self, selector: str) -> _StubLoc:
            if "," in selector:
                return _StubLoc("COMBINED", self.ready, self.wait_log)
            return _StubLoc(selector.lstrip("#"), self.ready, self.wait_log)

    async def _run() -> None:
        page = _StubPage()
        specs = [LocatorSpec("css", f"#spec_{i}") for i in range(20)]
        loc = await resolve_first_locator(page, "test_btn", specs, timeout_ms=4000)
        assert loc._key == "spec_12"
        assert page.ensure_calls == 1
        # Only Pass 2 combined wait should have run — short-circuited before Pass 3!
        assert page.wait_log == [3500]

    asyncio.run(_run())


def test_wait_for_render_frame_and_ensure_page_active_handle_mocks() -> None:
    async def _run() -> None:
        class _MinimalPage:
            pass

        mp = _MinimalPage()
        assert await ensure_page_active(mp) is False
        await wait_for_render_frame(mp, frames=2, min_ms=10, timeout_ms=300)

        class _SlowPage:
            async def evaluate(self, _expr: str, _arg: Any = None) -> Any:
                await asyncio.sleep(5.0)
                return True

        t0 = time.monotonic()
        await wait_for_render_frame(_SlowPage(), frames=2, timeout_ms=250)
        assert (time.monotonic() - t0) < 1.5

    asyncio.run(_run())


def test_upload_service_manual_confirmation_overrides_background_mode(tmp_path: Path) -> None:
    class _FakeCore:
        def __init__(self, vid_path: Path) -> None:
            self._vid_path = vid_path

        def call(self, cmd: str, _payload: dict[str, Any]) -> dict[str, Any]:
            if cmd == "GET_UPLOAD_STATUS":
                return {
                    "task": {
                        "id": "task-1",
                        "channel_id": "ch-1",
                        "channel_name": "Demo",
                        "channel_url": "",
                        "account_group": "",
                        "profile_dir": str(tmp_path / "prof"),
                        "video_file_path": str(self._vid_path),
                        "title": "Demo Title",
                        "description": "Demo Desc",
                        "visibility": "private",
                        "confirmation_mode": "manual_confirmation",
                    }
                }
            if cmd == "GET_CHANNEL_UPLOAD_SETTINGS":
                return {}
            if cmd == "GET_BROWSER_PROFILE_INFO":
                return {}
            if cmd == "START_UPLOAD_TASK":
                return {"session": {"id": "sess-1"}}
            return {}

    async def _run() -> None:
        vid = tmp_path / "demo.mp4"
        vid.write_bytes(b"video")
        launcher = _FakePlaywrightLauncher()
        pm = BrowserProfileManager(tmp_path / "profiles")
        bm = BrowserManager(pm, preferred_channel="chrome", window_mode="background")
        bm._playwright = launcher
        rm = BrowserResourceManager(bm)
        svc = YouTubeStudioUploadService(
            _FakeCore(vid),
            rm,
            config=StudioUploadConfig(window_mode="background", headless=False),
        )

        # Fail fast at identity verification so we only assert how browser was launched
        with patch.object(
            svc._identity,
            "verify_channel",
            side_effect=RuntimeError("STOP_AFTER_LAUNCH"),
        ), patch(
            "ytbs_workers.browser.browser_manager.resolve_browser_engine",
            return_value=("chrome", r"C:\Chrome\chrome.exe"),
        ):
            outcome = await svc.execute_task("task-1")
            assert outcome.final_stage == "failed"

        assert len(launcher.launch_calls) == 1
        call = launcher.launch_calls[0]
        assert call["headless"] is False
        assert "--headless=new" not in call["args"]

    asyncio.run(_run())


def test_settings_page_persists_upload_window_mode(qtbot, tmp_path: Path) -> None:
    class _DummyCore:
        def __init__(self) -> None:
            self.saved: dict[str, Any] = {}

        def call_async(self, cmd: str, payload: dict[str, Any], *, on_success=None, on_error=None) -> None:
            if cmd == "SET_SETTING":
                self.saved[payload["key"]] = payload["value"]
            elif cmd == "GET_SETTINGS" and on_success:
                on_success(
                    {
                        "settings": {
                            "ui.appearance": "dark",
                            "ui.language": "en",
                            "browser.channel": "auto",
                            "browser.upload_window_mode": "background",
                        }
                    }
                )
            elif cmd == "GET_SYSTEM_INFO" and on_success:
                on_success({"paths": {"logs_dir": str(tmp_path)}})
            elif cmd == "GET_NOTIFICATION_PREFERENCES" and on_success:
                on_success({"enabled": True})
            elif cmd in ("LIST_BACKUPS", "LIST_RECOVERY_EVENTS", "LIST_NOTIFICATION_HISTORY") and on_success:
                on_success({})

    core = _DummyCore()
    page = SettingsPage(core, lambda _m, _e=False: None, lambda: None)
    qtbot.addWidget(page)
    # Default selection before load is visible_guarded
    assert page._browser_window_mode.currentData() == "visible_guarded"

    page._render_settings({"settings": {"browser.upload_window_mode": "background"}})
    assert page._browser_window_mode.currentData() == "background"

    page._save_settings()
    assert core.saved.get("browser.upload_window_mode") == "background"


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="Windows Win32 minimize test")
def test_real_windows_minimized_chrome_restores_without_stealing_focus(tmp_path: Path) -> None:
    """Real Windows smoke test: minimize Chrome via SC_MINIMIZE, then verify silent restore & 60FPS rAF."""
    import ctypes
    from ytbs_workers.browser import detect_system_browsers

    if "chrome" not in detect_system_browsers():
        pytest.skip("Google Chrome not installed")

    user32 = ctypes.windll.user32
    WM_SYSCOMMAND = 0x0112
    SC_MINIMIZE = 0xF020

    async def _run() -> None:
        pm = BrowserProfileManager(tmp_path / "profiles")
        bm = BrowserManager(pm, preferred_channel="chrome", window_mode="visible_guarded")
        try:
            await bm.open_channel_context(
                "win_smoke",
                tmp_path / "win_prof",
                headless=False,
                window_mode="visible_guarded",
            )
            page = await bm.get_or_create_page("win_smoke")
            marker = "YTBS_MIN_GUARD_SMOKE"
            await page.set_content(
                f"<title>{marker}</title>"
                "<script>function t(){requestAnimationFrame(t);}requestAnimationFrame(t);</script>"
                "<button id='btn'>OK</button>"
            )
            await asyncio.sleep(0.4)

            hwnds: list[int] = []

            @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            def _enum_cb(h: int, _lp: int) -> bool:
                buf = ctypes.create_unicode_buffer(256)
                user32.GetWindowTextW(h, buf, 256)
                if marker in (buf.value or ""):
                    hwnds.append(int(h))
                return True

            user32.EnumWindows(_enum_cb, 0)
            if not hwnds:
                pytest.skip("Could not locate Chrome HWND")
            hwnd = hwnds[0]

            user32.PostMessageW(hwnd, WM_SYSCOMMAND, SC_MINIMIZE, 0)
            await asyncio.sleep(0.8)
            assert bool(user32.IsIconic(hwnd)) is True

            restored = await bm.ensure_window_not_minimized("win_smoke", page, force=True)
            assert restored is True
            await asyncio.sleep(0.4)
            assert bool(user32.IsIconic(hwnd)) is False
            assert int(user32.GetForegroundWindow()) != hwnd

            t0 = time.monotonic()
            await page.evaluate(
                "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"
            )
            raf2_ms = (time.monotonic() - t0) * 1000.0
            assert raf2_ms < 500.0, f"Expected fast 2x rAF after silent restore, got {raf2_ms:.1f}ms"
        finally:
            await bm.close_all()

    asyncio.run(_run())
