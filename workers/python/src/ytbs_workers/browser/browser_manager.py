"""Playwright persistent browser context lifecycle manager & Native System Browser Login launcher.

- Supports detecting and prioritizing installed official Google Chrome (`channel="chrome"`)
  and Microsoft Edge (`channel="msedge"`) on Windows and macOS, with Playwright Chromium fallback.
- Provides a pure native system browser launcher (`launch_native_browser_for_login`) with ZERO
  Playwright automation flags for smooth Google Account / 2FA / Passkey manual login, plus
  profile lock (`SingletonLock` / `lockfile`) release detection.
"""

from __future__ import annotations

import asyncio
import importlib.metadata
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel

from .profile_manager import BrowserProfileManager, redact_sensitive_text

logger = logging.getLogger(__name__)

_SENSITIVE_SCREENSHOT_HOSTS = (
    "accounts.google.com",
    "signin",
    "challenge",
    "servicelogin",
    "password",
)

_CHANNEL_ID_FROM_URL_RE = re.compile(r"/channel/(UC[a-zA-Z0-9_-]{10,})")
_RAW_UC_ID_RE = re.compile(r"^(UC[a-zA-Z0-9_-]{10,})$")

VALID_WINDOW_MODES: tuple[str, ...] = ("visible_guarded", "background", "visible")
DEFAULT_UPLOAD_WINDOW_MODE = "visible_guarded"
_MINIMIZE_GUARD_DEBOUNCE_SEC = 1.2


def normalize_window_mode(mode: str | None) -> str:
    """Normalize upload browser window mode to one of `visible_guarded | background | visible`."""
    clean = str(mode or "").strip().lower()
    if clean in VALID_WINDOW_MODES:
        return clean
    return DEFAULT_UPLOAD_WINDOW_MODE


def _desktop_user_agent() -> str:
    """Return a standard desktop Chrome User-Agent without `HeadlessChrome`."""
    if sys.platform == "darwin":
        return (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/135.0.0.0 Safari/537.36"
        )
    return (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/135.0.0.0 Safari/537.36"
    )


def _find_minimized_chromium_hwnds(title_hint: str = "") -> list[int]:
    """Find minimized top-level Chromium (`Chrome_WidgetWin_1`) HWNDs matching `title_hint` on Windows."""
    if not sys.platform.startswith("win"):
        return []
    hint = (title_hint or "").strip().lower()
    if len(hint) < 3:
        return []
    try:
        import ctypes

        user32 = ctypes.windll.user32
        matches: list[int] = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def _enum_cb(hwnd: int, _lparam: int) -> bool:
            if not hwnd or not user32.IsIconic(hwnd):
                return True
            cls_buf = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(hwnd, cls_buf, 64)
            if cls_buf.value != "Chrome_WidgetWin_1":
                return True
            title_buf = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, title_buf, 512)
            if hint in (title_buf.value or "").lower():
                matches.append(int(hwnd))
            return True

        user32.EnumWindows(_enum_cb, 0)
        return matches
    except Exception:
        return []


def _restore_hwnd_bottom_no_activate(hwnd: int) -> bool:
    """Restore a minimized Win32 window behind other windows without stealing foreground focus."""
    if not sys.platform.startswith("win") or not hwnd:
        return False
    try:
        import ctypes

        user32 = ctypes.windll.user32
        if not user32.IsIconic(hwnd):
            return False
        sw_show_no_activate = 4
        hwnd_bottom = 1
        swp_no_activate = 0x0010
        swp_no_size = 0x0001
        swp_no_move = 0x0002
        user32.ShowWindow(hwnd, sw_show_no_activate)
        user32.SetWindowPos(
            hwnd,
            hwnd_bottom,
            0,
            0,
            0,
            0,
            swp_no_activate | swp_no_size | swp_no_move,
        )
        return not bool(user32.IsIconic(hwnd))
    except Exception:
        return False


def _restore_minimized_chromium_window_no_activate(title_hint: str = "") -> bool:
    """Restore a matching minimized Chromium HWND silently to the bottom of the Z-order."""
    hwnds = _find_minimized_chromium_hwnds(title_hint)
    if len(hwnds) != 1:
        return False
    return _restore_hwnd_bottom_no_activate(hwnds[0])

# Injected before any page script runs so Chromium & YouTube Studio stay strictly in Light Mode.
_FORCE_LIGHT_MODE_INIT_SCRIPT = r"""
(() => {
  if (window.__ytbsLightModeLocked) return;
  window.__ytbsLightModeLocked = true;

  const origMatchMedia = window.matchMedia ? window.matchMedia.bind(window) : null;
  const makeFixedMql = (media, matches) => ({
    matches: !!matches,
    media: String(media || ''),
    onchange: null,
    addListener: () => {},
    removeListener: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => false,
  });

  if (origMatchMedia) {
    window.matchMedia = function(query) {
      const q = String(query || '');
      if (/prefers-color-scheme\s*:\s*dark/i.test(q)) {
        return makeFixedMql(q, false);
      }
      if (/prefers-color-scheme\s*:\s*light/i.test(q)) {
        return makeFixedMql(q, true);
      }
      return origMatchMedia(query);
    };
  }

  const isYouTubeHost = () => {
    try {
      return /(^|\.)youtube\.com$/i.test(String(window.location && window.location.hostname || ''));
    } catch (_e) {
      return false;
    }
  };

  const stripYouTubeDarkAttrs = () => {
    if (!isYouTubeHost()) return;
    for (const sel of ['html', 'body', 'ytcp-app', 'ytd-app']) {
      const nodes = document.querySelectorAll(sel);
      for (const el of nodes) {
        if (el && el.hasAttribute('dark')) {
          el.removeAttribute('dark');
        }
      }
    }
  };

  const applyLightCss = () => {
    const root = document.documentElement;
    if (!root) return;
    try {
      root.style.colorScheme = 'light';
    } catch (_e) {}
    const targetParent = document.head || root;
    if (targetParent && !document.getElementById('ytbs-force-light-mode')) {
      const style = document.createElement('style');
      style.id = 'ytbs-force-light-mode';
      style.textContent = ':root, html { color-scheme: light only !important; }';
      targetParent.appendChild(style);
    }
    if (document.head && !document.head.querySelector('meta[name="color-scheme"]')) {
      const meta = document.createElement('meta');
      meta.name = 'color-scheme';
      meta.content = 'light only';
      document.head.appendChild(meta);
    }
    stripYouTubeDarkAttrs();
  };

  const installDarkObserver = () => {
    if (!isYouTubeHost() || !document.documentElement || window.__ytbsDarkObserver) return;
    try {
      const obs = new MutationObserver((mutations) => {
        for (const m of mutations) {
          if (m.type === 'attributes' && m.attributeName === 'dark') {
            stripYouTubeDarkAttrs();
          }
        }
      });
      obs.observe(document.documentElement, {
        attributes: true,
        attributeFilter: ['dark'],
      });
      window.__ytbsDarkObserver = obs;
    } catch (_e) {}
  };

  if (document.documentElement) {
    applyLightCss();
    installDarkObserver();
  }
  document.addEventListener('DOMContentLoaded', () => {
    applyLightCss();
    installDarkObserver();
  });
})();
"""


def _ensure_light_mode_profile_preferences(profile_dir: Path | str) -> None:
    """Persist Chromium Light Mode preference (`browser.color_scheme2 = 1`) in `Default/Preferences`."""
    try:
        prefs_path = Path(profile_dir) / "Default" / "Preferences"
        prefs_path.parent.mkdir(parents=True, exist_ok=True)
        prefs: dict[str, Any] = {}
        if prefs_path.is_file():
            raw = prefs_path.read_text(encoding="utf-8")
            if raw.strip():
                loaded = json.loads(raw)
                if not isinstance(loaded, dict):
                    return
                prefs = loaded
        browser_cfg = prefs.get("browser")
        if not isinstance(browser_cfg, dict):
            browser_cfg = {}
            prefs["browser"] = browser_cfg
        browser_cfg["color_scheme2"] = 1

        webkit_cfg = prefs.get("webkit")
        if not isinstance(webkit_cfg, dict):
            webkit_cfg = {}
            prefs["webkit"] = webkit_cfg
        webprefs_cfg = webkit_cfg.get("webprefs")
        if not isinstance(webprefs_cfg, dict):
            webprefs_cfg = {}
            webkit_cfg["webprefs"] = webprefs_cfg
        webprefs_cfg["force_dark_mode_enabled"] = False

        tmp_path = prefs_path.with_suffix(".ytbs_tmp")
        tmp_path.write_text(json.dumps(prefs, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp_path, prefs_path)
    except Exception as exc:
        logger.debug("Skipping Chromium light-mode profile preference update: %s", exc)


def _sanitize_youtube_pref_cookie_value(raw_value: str) -> str:
    """Clear YouTube dark-theme bit (0x400) inside PREF cookie's hex `f6` bitmask."""
    if not raw_value:
        return raw_value
    parts = raw_value.split("&")
    updated: list[str] = []
    changed = False
    for part in parts:
        if "=" in part:
            k, v = part.split("=", 1)
            if k == "f6" and v:
                try:
                    val = int(v, 16)
                except ValueError:
                    updated.append(part)
                    continue
                if val & 0x400:
                    new_val = val & ~0x400
                    v_out = "8" if new_val == 0 else format(new_val, "x")
                    updated.append(f"f6={v_out}")
                    changed = True
                    continue
        updated.append(part)
    return "&".join(updated) if changed else raw_value


class BrowserError(Exception):
    """Structured browser lifecycle error."""

    def __init__(self, code: str, message: str, channel_id: str = "") -> None:
        super().__init__(redact_sensitive_text(message))
        self.code = code
        self.message = redact_sensitive_text(message)
        self.channel_id = channel_id


class BrowserCrashedError(BrowserError):
    """Raised when a Chromium browser context closes unexpectedly during an operation."""

    def __init__(self, channel_id: str, detail: str = "") -> None:
        super().__init__(
            code="BROWSER_CRASHED",
            message=f"Browser context closed unexpectedly ({detail or 'crash or manual close'}).",
            channel_id=channel_id,
        )


class SecurityChallengeDetectedError(BrowserError):
    """Raised whenever a login wall, CAPTCHA, 2FA, or security verification is encountered.

    BatchPilot NEVER attempts to bypass authentication, CAPTCHA, or 2FA controls.
    Operations must halt immediately and request user attention.
    """

    def __init__(self, channel_id: str, reason: str) -> None:
        super().__init__(
            code="SECURITY_CHALLENGE_REQUIRES_USER_ATTENTION",
            message=f"Security or verification challenge detected ({reason}); user attention required.",
            channel_id=channel_id,
        )


class BrowserSessionInfo(BaseModel):
    channel_id: str
    profile_dir: str
    headless: bool
    started_at: str
    is_open: bool
    browser_version: str = ""
    playwright_version: str = ""
    browser_channel: str = "chromium"
    timezone_id: str | None = None


class NativeLoginResult(BaseModel):
    channel_id: str
    profile_dir: str
    target_url: str
    browser_channel: str
    executable_path: str
    used_native_subprocess: bool
    lock_released: bool


def get_playwright_version() -> str:
    try:
        return importlib.metadata.version("playwright")
    except Exception:
        return "unknown"


_DETECTED_BROWSERS_CACHE: tuple[float, dict[str, str]] | None = None
_DETECTED_BROWSERS_TTL_SEC = 60.0


def detect_system_browsers(*, force_refresh: bool = False) -> dict[str, str]:
    """Detect installed official Google Chrome and Microsoft Edge executables on Windows, macOS, and Linux."""
    global _DETECTED_BROWSERS_CACHE
    now = time.monotonic()
    if (
        not force_refresh
        and _DETECTED_BROWSERS_CACHE is not None
        and (now - _DETECTED_BROWSERS_CACHE[0]) < _DETECTED_BROWSERS_TTL_SEC
    ):
        return dict(_DETECTED_BROWSERS_CACHE[1])
    found: dict[str, str] = {}

    if sys.platform.startswith("win"):
        chrome_candidates = [
            os.path.expandvars(r"%PROGRAMFILES%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%PROGRAMFILES(X86)%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
            shutil.which("chrome") or "",
        ]
        edge_candidates = [
            os.path.expandvars(r"%PROGRAMFILES(X86)%\Microsoft\Edge\Application\msedge.exe"),
            os.path.expandvars(r"%PROGRAMFILES%\Microsoft\Edge\Application\msedge.exe"),
            os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
            shutil.which("msedge") or "",
        ]
    elif sys.platform == "darwin":
        chrome_candidates = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            str(Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            shutil.which("google-chrome") or "",
        ]
        edge_candidates = [
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            str(Path.home() / "Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
            shutil.which("microsoft-edge") or "",
        ]
    else:
        chrome_candidates = [
            shutil.which("google-chrome") or "",
            shutil.which("google-chrome-stable") or "",
            shutil.which("chrome") or "",
        ]
        edge_candidates = [
            shutil.which("microsoft-edge") or "",
            shutil.which("microsoft-edge-stable") or "",
            shutil.which("msedge") or "",
        ]

    for c in chrome_candidates:
        if c and Path(c).is_file():
            found["chrome"] = str(Path(c).resolve())
            break

    for e in edge_candidates:
        if e and Path(e).is_file():
            found["msedge"] = str(Path(e).resolve())
            break

    _DETECTED_BROWSERS_CACHE = (now, dict(found))
    return found


def resolve_browser_engine(
    preferred_channel: str = "auto",
    custom_executable_path: str | None = None,
) -> tuple[str, str | None]:
    """Resolve `(playwright_channel, executable_path)` according to user preference & system availability.

    Returns:
      - `("custom", "/path/to/browser")` if `custom_executable_path` is a valid file
      - `("chrome", "/path/to/chrome")` if Google Chrome is selected/auto-detected
      - `("msedge", "/path/to/msedge")` if Microsoft Edge is selected/auto-detected
      - `("chromium", None)` for Playwright bundled Chromium fallback
    """
    if custom_executable_path and custom_executable_path.strip():
        custom = Path(custom_executable_path.strip())
        if custom.is_file():
            return ("custom", str(custom.resolve()))

    detected = detect_system_browsers()
    pref = (preferred_channel or "auto").strip().lower()

    if pref == "chrome":
        if "chrome" in detected:
            return ("chrome", detected["chrome"])
        return ("chromium", None)
    if pref == "msedge":
        if "msedge" in detected:
            return ("msedge", detected["msedge"])
        return ("chromium", None)
    if pref == "chromium":
        return ("chromium", None)

    # Default "auto": prefer official Google Chrome -> Microsoft Edge -> Playwright Chromium
    if "chrome" in detected:
        return ("chrome", detected["chrome"])
    if "msedge" in detected:
        return ("msedge", detected["msedge"])
    return ("chromium", None)


def extract_expected_channel_id(
    expected_youtube_channel_id: str | None = None,
    channel_url: str | None = None,
) -> str | None:
    """Resolve an expected YouTube Channel ID (`UC...`) from explicit setting or channel URL."""
    if expected_youtube_channel_id and expected_youtube_channel_id.strip():
        candidate = expected_youtube_channel_id.strip()
        m_raw = _RAW_UC_ID_RE.match(candidate)
        if m_raw:
            return m_raw.group(1)
        m_url = _CHANNEL_ID_FROM_URL_RE.search(candidate)
        if m_url:
            return m_url.group(1)
        return candidate

    if channel_url and channel_url.strip():
        m = _CHANNEL_ID_FROM_URL_RE.search(channel_url.strip())
        if m:
            return m.group(1)
    return None


def build_target_studio_url(
    studio_base_url: str = "https://studio.youtube.com",
    expected_youtube_channel_id: str | None = None,
    channel_url: str | None = None,
) -> str:
    """Build the direct YouTube Studio URL for the target channel (`https://studio.youtube.com/channel/UC...`).

    - Preserves local `.html` mock test URLs unchanged.
    - Enables both 1:1 isolated Google accounts AND single Google account managing multiple Brand channels.
    """
    base = (studio_base_url or "https://studio.youtube.com").strip()
    if base.endswith(".html") or "/channel/" in base:
        return base
    uc_id = extract_expected_channel_id(expected_youtube_channel_id, channel_url)
    if uc_id and uc_id.startswith("UC"):
        return f"{base.rstrip('/')}/channel/{uc_id}"
    return base


def is_profile_locked(profile_dir: Path | str) -> bool:
    """Check whether Chromium/Chrome lock files (`SingletonLock`, `lockfile`, `Default/LOCK`, `Cookies`) are still held."""
    p = Path(profile_dir)
    if not p.exists():
        return False
    for lock_name in ("SingletonLock", "SingletonCookie", "lockfile"):
        lp = p / lock_name
        if lp.exists() or lp.is_symlink():
            if sys.platform.startswith("win"):
                try:
                    lp.unlink()
                except OSError:
                    return True
            else:
                return True
    if sys.platform.startswith("win"):
        for rel in (Path("Default") / "LOCK", Path("Default") / "Network" / "Cookies"):
            target = p / rel
            if target.exists():
                try:
                    with target.open("r+b"):
                        pass
                except OSError:
                    return True
    return False


def close_profile_browser_processes(
    profile_dir: Path | str,
    tracked_proc: subprocess.Popen[Any] | None = None,
    grace_timeout_sec: float = 4.0,
) -> bool:
    """Gracefully close any native Chrome/Edge process still holding `profile_dir` so Playwright can open it.

    1. First requests graceful window close (`taskkill /PID` without `/F` on Windows, `terminate()` on POSIX)
       so Chrome flushes Cookies and Local State cleanly to disk.
    2. If any background process for that `--user-data-dir` remains after `grace_timeout_sec`, force-terminates it.
    """
    p = Path(profile_dir).resolve()
    closed_any = False

    # 1. Handle directly tracked native login subprocess if still alive
    if tracked_proc is not None and tracked_proc.poll() is None:
        closed_any = True
        pid = getattr(tracked_proc, "pid", None)
        if sys.platform.startswith("win") and pid:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        else:
            try:
                tracked_proc.terminate()
            except Exception:
                pass
        try:
            tracked_proc.wait(timeout=grace_timeout_sec)
        except Exception:
            if sys.platform.startswith("win") and pid:
                subprocess.run(
                    ["taskkill", "/F", "/PID", str(pid), "/T"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
            else:
                try:
                    tracked_proc.kill()
                except Exception:
                    pass

    # 2. Scan OS processes for any lingering Chrome/Edge processes referencing this exact `--user-data-dir`
    # Pass the target path via environment variable (never string-interpolated into PowerShell source)
    if sys.platform.startswith("win"):
        ps_find_and_close = (
            "$target = $env:YTBS_TARGET_PROFILE_DIR; "
            "if (-not $target) { exit 0 }; "
            "$procs = Get-CimInstance Win32_Process | Where-Object { "
            "($_.Name -in @('chrome.exe','msedge.exe')) -and "
            "$_.CommandLine -and "
            "($_.CommandLine.IndexOf($target, [System.StringComparison]::OrdinalIgnoreCase) -ge 0) }; "
            "if ($procs) { "
            "  foreach ($pr in $procs) { taskkill /PID $pr.ProcessId /T 2>$null | Out-Null }; "
            "  Start-Sleep -Milliseconds 1500; "
            "  $rem = Get-CimInstance Win32_Process | Where-Object { "
            "  ($_.Name -in @('chrome.exe','msedge.exe')) -and "
            "  $_.CommandLine -and "
            "  ($_.CommandLine.IndexOf($target, [System.StringComparison]::OrdinalIgnoreCase) -ge 0) }; "
            "  foreach ($pr in $rem) { taskkill /F /PID $pr.ProcessId /T 2>$null | Out-Null }; "
            "  Write-Output 'CLOSED' "
            "}"
        )
        try:
            env = os.environ.copy()
            env["YTBS_TARGET_PROFILE_DIR"] = str(p)
            out = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_find_and_close],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if "CLOSED" in (out.stdout or ""):
                closed_any = True
        except Exception:
            pass
    else:
        try:
            subprocess.run(
                ["pkill", "-TERM", "-f", str(p)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            time.sleep(1.0)
        except Exception:
            pass

    return closed_any


def wait_for_profile_lock_release(
    profile_dir: Path | str,
    timeout_sec: float = 15.0,
    poll_interval_sec: float = 0.25,
) -> bool:
    """Wait until the browser profile directory lock is released after browser exit."""
    deadline = time.monotonic() + max(0.5, timeout_sec)
    while time.monotonic() < deadline:
        if not is_profile_locked(profile_dir):
            return True
        time.sleep(poll_interval_sec)
    return not is_profile_locked(profile_dir)


class BrowserManager:
    """Manages isolated Playwright persistent contexts keyed by `channel_id` + Native Login launching.

    - Prioritizes installed official Google Chrome (`channel="chrome"`) or Edge (`channel="msedge"`)
      so profile cookies and App-Bound Encryption remain 100% compatible between manual login and upload.
    - Provides `launch_native_browser_for_login` to open clean, non-automated system Chrome/Edge
      for Google login & 2FA without triggering Playwright automation blocks.
    """

    def __init__(
        self,
        profile_manager: BrowserProfileManager,
        *,
        preferred_channel: str = "auto",
        custom_executable_path: str | None = None,
        window_mode: str = DEFAULT_UPLOAD_WINDOW_MODE,
        on_crash: Callable[[str], None] | None = None,
    ) -> None:
        self._profile_manager = profile_manager
        self._preferred_channel = preferred_channel
        self._custom_executable_path = custom_executable_path
        self._window_mode = normalize_window_mode(window_mode)
        self._on_crash = on_crash
        self._playwright: Any = None
        self._contexts: dict[str, Any] = {}
        self._sessions: dict[str, BrowserSessionInfo] = {}
        self._context_window_modes: dict[str, str] = {}
        self._closing: set[str] = set()
        self._channel_locks: dict[str, asyncio.Lock] = {}
        self._native_login_procs: dict[str, subprocess.Popen[Any]] = {}
        self._page_cdp_sessions: dict[str, dict[int, Any]] = {}
        self._tz_cdp_sessions = self._page_cdp_sessions
        self._tz_page_close_hooked: set[int] = set()
        self._minimize_guard_last_check: dict[int, float] = {}

    def configure_engine(
        self,
        *,
        preferred_channel: str | None = None,
        custom_executable_path: str | None = None,
        window_mode: str | None = None,
    ) -> None:
        if preferred_channel is not None:
            self._preferred_channel = preferred_channel
        if custom_executable_path is not None:
            self._custom_executable_path = custom_executable_path or None
        if window_mode is not None:
            self._window_mode = normalize_window_mode(window_mode)

    def active_sessions(self) -> list[BrowserSessionInfo]:
        return list(self._sessions.values())

    def is_channel_open(self, channel_id: str) -> bool:
        return channel_id in self._contexts

    def get_context(self, channel_id: str) -> Any | None:
        return self._contexts.get(channel_id)

    def _lock_for_channel(self, channel_id: str) -> asyncio.Lock:
        lock = self._channel_locks.get(channel_id)
        if lock is None:
            lock = asyncio.Lock()
            self._channel_locks[channel_id] = lock
        return lock

    async def launch_native_browser_for_login(
        self,
        channel_id: str,
        profile_dir: Path | str,
        target_url: str = "https://studio.youtube.com",
        *,
        preferred_channel: str | None = None,
        custom_executable_path: str | None = None,
        account_group: str = "",
    ) -> NativeLoginResult:
        """Launch a 100% clean, non-automated native system Chrome/Edge process for manual user sign-in & 2FA.

        - Does NOT use Playwright or `--enable-automation` during login, preventing Google login blocks.
        - Uses the exact same `--user-data-dir` assigned to `channel_id` (or its shared Google account group).
        - Waits for the user to close the browser window and verifies profile lock release.
        """
        resolved = self._profile_manager.register_channel_profile(
            channel_id, profile_dir, account_group=account_group
        )
        resolved.mkdir(parents=True, exist_ok=True)
        _ensure_light_mode_profile_preferences(resolved)

        # Ensure any open Playwright context for this channel is closed before launching native browser
        if self.is_channel_open(channel_id):
            await self.close_channel_context(channel_id)

        engine_channel, exe_path = resolve_browser_engine(
            preferred_channel or self._preferred_channel,
            custom_executable_path or self._custom_executable_path,
        )

        if exe_path and Path(exe_path).is_file():
            args = [
                exe_path,
                f"--user-data-dir={resolved}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-background-mode",
                "--new-window",
                target_url,
            ]
            logger.info(
                "Launching native system browser (%s) for manual login on channel %s -> %s",
                engine_channel,
                channel_id,
                target_url,
            )

            def _run_native_and_wait() -> bool:
                proc = subprocess.Popen(args, close_fds=(os.name == "posix"))
                self._native_login_procs[channel_id] = proc
                try:
                    proc.wait()
                finally:
                    if self._native_login_procs.get(channel_id) is proc:
                        self._native_login_procs.pop(channel_id, None)
                # Ensure any background child processes holding SingletonLock/Cookies are released
                if is_profile_locked(resolved):
                    close_profile_browser_processes(resolved, None, grace_timeout_sec=2.5)
                return wait_for_profile_lock_release(resolved, timeout_sec=15.0)

            lock_ok = await asyncio.to_thread(_run_native_and_wait)
            return NativeLoginResult(
                channel_id=channel_id,
                profile_dir=str(resolved),
                target_url=target_url,
                browser_channel=engine_channel,
                executable_path=exe_path,
                used_native_subprocess=True,
                lock_released=lock_ok,
            )

        # Fallback if no system Chrome/Edge is installed: open visible Playwright persistent context
        sess = await self.open_channel_context(
            channel_id,
            resolved,
            headless=False,
            browser_channel="chromium",
            account_group=account_group,
        )
        page = await self.get_or_create_page(channel_id)
        await page.goto(target_url, wait_until="domcontentloaded", timeout=45000)
        closed_ev = asyncio.Event()
        ctx = self.get_context(channel_id)
        if ctx is not None:
            ctx.on("close", lambda *_a: closed_ev.set())
            await closed_ev.wait()
        await self.close_channel_context(channel_id)
        lock_ok = await asyncio.to_thread(wait_for_profile_lock_release, resolved, 10.0)
        return NativeLoginResult(
            channel_id=channel_id,
            profile_dir=str(resolved),
            target_url=target_url,
            browser_channel=sess.browser_channel,
            executable_path="",
            used_native_subprocess=False,
            lock_released=lock_ok,
        )

    async def open_channel_context(
        self,
        channel_id: str,
        profile_dir: Path | str,
        *,
        headless: bool = False,
        window_mode: str | None = None,
        locale: str | None = None,
        timezone_id: str | None = None,
        viewport: dict[str, int] | None = None,
        browser_channel: str | None = None,
        executable_path: str | None = None,
        account_group: str = "",
    ) -> BrowserSessionInfo:
        """Launch (or reuse for shared account group) a Playwright persistent context."""
        resolved = self._profile_manager.register_channel_profile(
            channel_id, profile_dir, account_group=account_group
        )
        resolved.mkdir(parents=True, exist_ok=True)

        resolved_window_mode = normalize_window_mode(window_mode or self._window_mode)
        effective_headless = bool(headless) or (resolved_window_mode == "background")
        if effective_headless:
            resolved_window_mode = "background"

        req_tz = (timezone_id or "").strip()
        async with self._lock_for_channel(channel_id):
            if channel_id in self._contexts:
                existing_sess = self._sessions.get(channel_id)
                tz_changed = bool(
                    req_tz
                    and existing_sess is not None
                    and (existing_sess.timezone_id or "").strip() != req_tz
                )
                vis_changed = bool(
                    existing_sess is not None
                    and bool(existing_sess.headless) != effective_headless
                )
                if tz_changed or vis_changed:
                    logger.info(
                        "Reopening browser context for channel %s (tz_change=%s, headless=%s->%s)",
                        channel_id,
                        tz_changed,
                        existing_sess.headless if existing_sess else None,
                        effective_headless,
                    )
                    ctx_to_close = self._contexts[channel_id]
                    shared_cids = [
                        cid for cid, c in list(self._contexts.items()) if c is ctx_to_close
                    ]
                    for cid in shared_cids:
                        await self.close_channel_context(cid)
                else:
                    self._context_window_modes[channel_id] = resolved_window_mode
                    return self._sessions[channel_id]

            # If another channel in the same shared Google account group already has this exact profile open,
            # reuse that live persistent Chromium context directly instead of hitting SingletonLock!
            for other_cid, other_sess in list(self._sessions.items()):
                if (
                    other_cid != channel_id
                    and other_cid in self._contexts
                    and Path(other_sess.profile_dir).resolve() == resolved
                    and (account_group or "").strip()
                ):
                    shared_ctx = self._contexts[other_cid]
                    shared_tz_changed = bool(
                        req_tz and (other_sess.timezone_id or "").strip() != req_tz
                    )
                    shared_vis_changed = bool(other_sess.headless) != effective_headless
                    if shared_tz_changed or shared_vis_changed:
                        logger.info(
                            "Reopening shared browser context for channel %s (tz_change=%s, headless=%s->%s)",
                            channel_id,
                            shared_tz_changed,
                            other_sess.headless,
                            effective_headless,
                        )
                        shared_cids = [
                            cid for cid, c in list(self._contexts.items()) if c is shared_ctx
                        ]
                        for cid in shared_cids:
                            await self.close_channel_context(cid)
                        break
                    info = BrowserSessionInfo(
                        channel_id=channel_id,
                        profile_dir=str(resolved),
                        headless=other_sess.headless,
                        started_at=datetime.now(timezone.utc).isoformat(),
                        is_open=True,
                        browser_version=other_sess.browser_version,
                        playwright_version=other_sess.playwright_version,
                        browser_channel=other_sess.browser_channel,
                        timezone_id=other_sess.timezone_id,
                    )
                    self._contexts[channel_id] = shared_ctx
                    self._sessions[channel_id] = info
                    self._context_window_modes[channel_id] = resolved_window_mode
                    logger.info(
                        "Reusing shared Google account browser context for channel %s (group=%s)",
                        channel_id,
                        account_group,
                    )
                    return info

            # If a native login browser window or lingering background process is still open for this channel,
            # close it gracefully so Chrome flushes cookies to disk and releases the profile lock.
            active_native_proc = self._native_login_procs.pop(channel_id, None)
            if active_native_proc is not None or is_profile_locked(resolved):
                await asyncio.to_thread(
                    close_profile_browser_processes,
                    resolved,
                    active_native_proc,
                )
            await asyncio.to_thread(wait_for_profile_lock_release, resolved, 8.0)

            try:
                from playwright.async_api import async_playwright
            except ImportError as exc:
                raise BrowserError(
                    code="PLAYWRIGHT_NOT_INSTALLED",
                    message="Playwright is not installed in the Python environment.",
                    channel_id=channel_id,
                ) from exc

            engine_channel, resolved_exe = resolve_browser_engine(
                browser_channel or self._preferred_channel,
                executable_path or self._custom_executable_path,
            )
            _ensure_light_mode_profile_preferences(resolved)

            # Do NOT pass `--disable-features=...` here: Chromium only honors the last
            # `--disable-features` switch, which would overwrite Playwright's built-in
            # stability flags (PaintHolding, AvoidUnnecessaryBeforeUnloadCheckSync, etc.).
            base_args = [
                "--blink-settings=forceDarkModeEnabled=false",
            ]
            use_new_headless_flag = False
            if effective_headless and engine_channel in ("chrome", "msedge", "custom"):
                # Keep real system chrome.exe/msedge.exe for Windows App-Bound Encryption cookie compatibility.
                base_args.append("--headless=new")
                use_new_headless_flag = True

            launch_kwargs: dict[str, Any] = {
                "user_data_dir": str(resolved),
                "headless": False if use_new_headless_flag else effective_headless,
                "viewport": viewport or {"width": 1366, "height": 860},
                # Lock a single consistent appearance so YouTube Studio ('Use device theme')
                # never flashes or flips between Light and Dark mode across navigations.
                "color_scheme": "light",
                "args": base_args,
            }
            if effective_headless:
                # Standard desktop Chrome User-Agent prevents YouTube Studio from blocking 'HeadlessChrome'
                # (including Edge `--headless=new`, which still emits `HeadlessChrome` by default).
                launch_kwargs["user_agent"] = _desktop_user_agent()
            if locale:
                launch_kwargs["locale"] = locale
            if timezone_id:
                launch_kwargs["timezone_id"] = timezone_id

            if engine_channel == "custom" and resolved_exe:
                launch_kwargs["executable_path"] = resolved_exe
            elif engine_channel in ("chrome", "msedge"):
                launch_kwargs["channel"] = engine_channel

            try:
                if self._playwright is None:
                    self._playwright = await async_playwright().start()
                try:
                    context = await self._playwright.chromium.launch_persistent_context(
                        **launch_kwargs
                    )
                except Exception as first_err:
                    err_text = str(first_err)
                    # If the profile was still held by an open/lingering native Chrome session,
                    # close the lingering process on that profile_dir and retry with the SAME system browser!
                    if (
                        "Opening in existing browser session" in err_text
                        or "already in use" in err_text
                    ):
                        logger.info(
                            "Profile %s still held by an active browser process; closing it gracefully and retrying '%s'...",
                            resolved,
                            engine_channel,
                        )
                        await asyncio.to_thread(
                            close_profile_browser_processes,
                            resolved,
                            self._native_login_procs.pop(channel_id, None),
                        )
                        await asyncio.to_thread(wait_for_profile_lock_release, resolved, 8.0)
                        context = await self._playwright.chromium.launch_persistent_context(
                            **launch_kwargs
                        )
                    elif use_new_headless_flag:
                        logger.warning(
                            "System browser '%s' failed with --headless=new (%s); retrying with headless=True",
                            engine_channel,
                            first_err,
                        )
                        launch_kwargs["headless"] = True
                        launch_kwargs["args"] = [
                            a for a in launch_kwargs.get("args", []) if a != "--headless=new"
                        ]
                        try:
                            context = await self._playwright.chromium.launch_persistent_context(
                                **launch_kwargs
                            )
                        except Exception as second_err:
                            if "channel" in launch_kwargs or "executable_path" in launch_kwargs:
                                logger.warning(
                                    "System browser channel '%s' launch failed (%s); falling back to bundled Chromium",
                                    engine_channel,
                                    second_err,
                                )
                                launch_kwargs.pop("channel", None)
                                launch_kwargs.pop("executable_path", None)
                                engine_channel = "chromium"
                                context = await self._playwright.chromium.launch_persistent_context(
                                    **launch_kwargs
                                )
                            else:
                                raise
                    elif "channel" in launch_kwargs or "executable_path" in launch_kwargs:
                        logger.warning(
                            "System browser channel '%s' launch failed (%s); falling back to bundled Chromium",
                            engine_channel,
                            first_err,
                        )
                        launch_kwargs.pop("channel", None)
                        launch_kwargs.pop("executable_path", None)
                        engine_channel = "chromium"
                        context = await self._playwright.chromium.launch_persistent_context(
                            **launch_kwargs
                        )
                    else:
                        raise
            except Exception as exc:
                raise BrowserError(
                    code="BROWSER_LAUNCH_FAILED",
                    message=f"Failed to launch persistent browser context: {exc}",
                    channel_id=channel_id,
                ) from exc

            browser_ver = ""
            try:
                if getattr(context, "browser", None) is not None:
                    browser_ver = str(context.browser.version)
            except Exception:
                browser_ver = ""

            def _handle_unexpected_close(*_args: Any) -> None:
                if channel_id in self._closing:
                    return
                self._contexts.pop(channel_id, None)
                self._context_window_modes.pop(channel_id, None)
                sess = self._sessions.pop(channel_id, None)
                if sess is not None:
                    sess.is_open = False
                logger.warning("Browser context closed unexpectedly for channel %s", channel_id)
                if self._on_crash is not None:
                    try:
                        self._on_crash(channel_id)
                    except Exception:
                        pass

            try:
                context.on("close", _handle_unexpected_close)
            except Exception:
                pass

            await self._enforce_context_light_mode(context)

            info = BrowserSessionInfo(
                channel_id=channel_id,
                profile_dir=str(resolved),
                headless=effective_headless,
                started_at=datetime.now(timezone.utc).isoformat(),
                is_open=True,
                browser_version=browser_ver or engine_channel,
                playwright_version=get_playwright_version(),
                browser_channel=engine_channel,
                timezone_id=timezone_id,
            )
            self._contexts[channel_id] = context
            self._sessions[channel_id] = info
            self._context_window_modes[channel_id] = resolved_window_mode
            logger.info(
                "Opened isolated browser context for channel %s (channel=%s, window_mode=%s, headless=%s, Playwright=%s, version=%s)",
                channel_id,
                info.browser_channel,
                resolved_window_mode,
                effective_headless,
                info.playwright_version,
                info.browser_version,
            )
            return info

    @staticmethod
    async def _enforce_page_light_mode(context: Any, page: Any) -> None:
        """Enforce Light color-scheme at Playwright & CDP level for a single page."""
        try:
            await page.emulate_media(color_scheme="light", forced_colors="none")
        except Exception:
            pass
        if hasattr(context, "new_cdp_session"):
            cdp = None
            try:
                cdp = await context.new_cdp_session(page)
                await cdp.send(
                    "Emulation.setEmulatedMedia",
                    {
                        "media": "",
                        "features": [
                            {"name": "prefers-color-scheme", "value": "light"},
                            {"name": "forced-colors", "value": "none"},
                        ],
                    },
                )
                try:
                    await cdp.send("Emulation.setAutoDarkModeOverride", {"enabled": False})
                except Exception:
                    pass
            except Exception:
                pass
            finally:
                if cdp is not None:
                    try:
                        await cdp.detach()
                    except Exception:
                        pass

    async def _enforce_context_light_mode(self, context: Any) -> None:
        """Install Light-Mode init script, sanitize YouTube PREF cookie, and lock existing/future pages."""
        try:
            await context.add_init_script(_FORCE_LIGHT_MODE_INIT_SCRIPT)
        except Exception as exc:
            logger.debug("Failed adding light-mode init script: %s", exc)

        try:
            cookies = await context.cookies(
                ["https://studio.youtube.com", "https://www.youtube.com"]
            )
            rewritten: list[dict[str, Any]] = []
            for c in cookies:
                if c.get("name") == "PREF":
                    raw_val = str(c.get("value") or "")
                    sanitized = _sanitize_youtube_pref_cookie_value(raw_val)
                    if sanitized != raw_val:
                        entry: dict[str, Any] = {
                            "name": "PREF",
                            "value": sanitized,
                            "domain": str(c.get("domain") or ".youtube.com"),
                            "path": str(c.get("path") or "/"),
                            "httpOnly": bool(c.get("httpOnly", False)),
                            "secure": bool(c.get("secure", True)),
                        }
                        if isinstance(c.get("expires"), (int, float)) and c["expires"] > 0:
                            entry["expires"] = c["expires"]
                        if c.get("sameSite") in ("Strict", "Lax", "None"):
                            entry["sameSite"] = c["sameSite"]
                        rewritten.append(entry)
            if rewritten:
                await context.add_cookies(rewritten)
        except Exception as exc:
            logger.debug("Skipping PREF cookie dark-mode sanitization: %s", exc)

        for p in list(getattr(context, "pages", []) or []):
            await self._enforce_page_light_mode(context, p)

        def _on_new_page(new_page: Any) -> None:
            try:
                asyncio.create_task(self._enforce_page_light_mode(context, new_page))
            except Exception:
                pass

        try:
            context.on("page", _on_new_page)
        except Exception:
            pass

    async def _get_or_create_page_cdp(self, channel_id: str, page: Any) -> Any | None:
        """Return a persistent CDP session keyed by `(channel_id, id(page))`, recreating if detached."""
        context = self._contexts.get(channel_id)
        if context is None or not hasattr(context, "new_cdp_session"):
            return None
        chan_cdp = self._page_cdp_sessions.setdefault(channel_id, {})
        page_key = id(page)
        cdp = chan_cdp.get(page_key)
        if cdp is not None:
            return cdp
        try:
            cdp = await context.new_cdp_session(page)
            chan_cdp[page_key] = cdp
            if page_key not in self._tz_page_close_hooked and hasattr(page, "on"):
                self._tz_page_close_hooked.add(page_key)

                def _cleanup_page_cdp(
                    *_args: Any, cid: str = channel_id, pk: int = page_key
                ) -> None:
                    self._tz_page_close_hooked.discard(pk)
                    self._minimize_guard_last_check.pop(pk, None)
                    cmap = self._page_cdp_sessions.get(cid)
                    if cmap is not None:
                        cmap.pop(pk, None)

                try:
                    page.on("close", _cleanup_page_cdp)
                except Exception:
                    pass
            return cdp
        except Exception as exc:
            logger.debug(
                "Could not create persistent CDP session for channel %s: %s",
                channel_id,
                exc,
            )
            return None

    async def _apply_page_keep_alive(self, channel_id: str, page: Any) -> None:
        """Enable persistent CDP focus emulation + active lifecycle state and attach minimize guard."""
        cdp = await self._get_or_create_page_cdp(channel_id, page)
        if cdp is not None:
            for method, params in (
                ("Emulation.setFocusEmulationEnabled", {"enabled": True}),
                ("Page.setWebLifecycleState", {"state": "active"}),
            ):
                try:
                    await cdp.send(method, params)
                except Exception as exc:
                    logger.debug(
                        "Skipping CDP keep-alive command %s for channel %s: %s",
                        method,
                        channel_id,
                        exc,
                    )

        async def _ensure_active(*, force: bool = False) -> bool:
            return await self.ensure_window_not_minimized(channel_id, page, force=force)

        try:
            setattr(page, "_ytbs_ensure_active", _ensure_active)
        except Exception:
            pass

    async def ensure_window_not_minimized(
        self,
        channel_id: str,
        page: Any,
        *,
        force: bool = False,
    ) -> bool:
        """Silently restore a minimized upload browser window in `visible_guarded` mode without stealing focus.

        Returns True when a minimized window was detected and restored, False otherwise.
        """
        sess = self._sessions.get(channel_id)
        if sess is None or sess.headless:
            return False
        if self._context_window_modes.get(channel_id) != "visible_guarded":
            return False

        page_key = id(page)
        now = time.monotonic()
        if not force:
            last = self._minimize_guard_last_check.get(page_key)
            if last is not None and (now - last) < _MINIMIZE_GUARD_DEBOUNCE_SEC:
                return False
        self._minimize_guard_last_check[page_key] = now

        cdp = await self._get_or_create_page_cdp(channel_id, page)
        if cdp is None:
            return False

        try:
            win_info = await cdp.send("Browser.getWindowForTarget")
            wid = win_info.get("windowId") if isinstance(win_info, dict) else None
            if wid is None:
                return False
            bounds_res = await cdp.send("Browser.getWindowBounds", {"windowId": wid})
            bounds = bounds_res.get("bounds") if isinstance(bounds_res, dict) else None
            if not isinstance(bounds, dict) or bounds.get("windowState") != "minimized":
                return False

            restored = False
            if sys.platform.startswith("win"):
                title_hint = ""
                if hasattr(page, "title"):
                    try:
                        title_hint = str(await page.title() or "").strip()
                    except Exception:
                        title_hint = ""
                restored = _restore_minimized_chromium_window_no_activate(title_hint)
                if restored:
                    try:
                        verify_res = await cdp.send("Browser.getWindowBounds", {"windowId": wid})
                        v_bounds = verify_res.get("bounds") if isinstance(verify_res, dict) else None
                        if isinstance(v_bounds, dict) and v_bounds.get("windowState") == "minimized":
                            restored = False
                    except Exception:
                        pass

            if not restored:
                await cdp.send(
                    "Browser.setWindowBounds",
                    {"windowId": wid, "bounds": {"windowState": "normal"}},
                )

            logger.info(
                "Detected minimized upload browser for channel %s; restored silently in background to prevent Chromium 1Hz throttling.",
                channel_id,
            )
            return True
        except Exception as exc:
            logger.debug("Minimize guard skipped for channel %s: %s", channel_id, exc)
            return False

    async def get_or_create_page(self, channel_id: str) -> Any:
        context = self._contexts.get(channel_id)
        if context is None:
            raise BrowserCrashedError(channel_id, "No active browser context for channel")
        pages = list(context.pages)
        page = pages[0] if pages else await context.new_page()
        await self._enforce_page_light_mode(context, page)
        await self._apply_page_keep_alive(channel_id, page)
        return page

    @staticmethod
    def _timezone_matches(
        observed_tz: str,
        target_tz: str,
        observed_offset_min: int | None,
    ) -> bool:
        obs = (observed_tz or "").strip()
        tgt = (target_tz or "").strip()
        if not tgt:
            return True
        expected_offset_min: int | None = None
        try:
            off = datetime.now(timezone.utc).astimezone(ZoneInfo(tgt)).utcoffset()
            if off is not None:
                expected_offset_min = int(round(off.total_seconds() / 60))
        except (ZoneInfoNotFoundError, KeyError, ValueError):
            expected_offset_min = None

        if obs == tgt:
            if observed_offset_min is not None and expected_offset_min is not None:
                return observed_offset_min == expected_offset_min
            return True

        utc_aliases = {"utc", "etc/utc", "gmt", "etc/gmt"}
        if obs.lower() in utc_aliases and tgt.lower() in utc_aliases:
            return observed_offset_min is None or observed_offset_min == 0
        return False

    async def ensure_page_timezone(
        self,
        channel_id: str,
        page: Any,
        timezone_id: str,
    ) -> str:
        """Verify and, if needed, override the live page's IANA timezone via a persistent CDP session.

        Note: The CDP session holding `Emulation.setTimezoneOverride` MUST remain attached for the
        lifetime of the page/context; detaching it causes Chromium to revert to the host OS timezone.
        """
        target_tz = (timezone_id or "").strip()

        async def _probe_page_tz() -> tuple[str, int | None]:
            if not hasattr(page, "evaluate"):
                return ("", None)
            try:
                res = await page.evaluate(
                    """() => ({
                        tz: (Intl.DateTimeFormat().resolvedOptions().timeZone || '').trim(),
                        offsetMin: -new Date().getTimezoneOffset(),
                    })"""
                )
                if isinstance(res, dict):
                    tz_val = str(res.get("tz") or "").strip()
                    raw_off = res.get("offsetMin")
                    off_val = int(raw_off) if isinstance(raw_off, (int, float)) else None
                    return (tz_val, off_val)
            except Exception:
                pass
            return ("", None)

        observed_tz, observed_off = await _probe_page_tz()

        if not target_tz:
            return observed_tz

        if not self._timezone_matches(observed_tz, target_tz, observed_off):
            context = self._contexts.get(channel_id)
            if context is not None and hasattr(context, "new_cdp_session"):
                chan_cdp = self._page_cdp_sessions.setdefault(channel_id, {})
                page_key = id(page)
                cdp = await self._get_or_create_page_cdp(channel_id, page)

                if cdp is not None:
                    try:
                        await cdp.send(
                            "Emulation.setTimezoneOverride",
                            {"timezoneId": target_tz},
                        )
                    except Exception as exc:
                        err_low = str(exc).lower()
                        if "already in effect" in err_low:
                            logger.debug(
                                "Timezone override already active on page for channel %s (%s): %s",
                                channel_id,
                                target_tz,
                                exc,
                            )
                        elif "closed" in err_low or "detached" in err_low or "target" in err_low:
                            chan_cdp.pop(page_key, None)
                            try:
                                cdp = await context.new_cdp_session(page)
                                chan_cdp[page_key] = cdp
                                await cdp.send(
                                    "Emulation.setTimezoneOverride",
                                    {"timezoneId": target_tz},
                                )
                            except Exception as retry_exc:
                                logger.warning(
                                    "Could not override browser timezone to '%s' for channel %s: %s",
                                    target_tz,
                                    channel_id,
                                    retry_exc,
                                )
                        else:
                            logger.warning(
                                "Could not override browser timezone to '%s' for channel %s: %s",
                                target_tz,
                                channel_id,
                                exc,
                            )

            observed_tz, observed_off = await _probe_page_tz()
            if not self._timezone_matches(observed_tz, target_tz, observed_off):
                logger.warning(
                    "Browser page timezone after Emulation.setTimezoneOverride('%s') is '%s' (offset=%s min) for channel %s.",
                    target_tz,
                    observed_tz,
                    observed_off,
                    channel_id,
                )

        sess = self._sessions.get(channel_id)
        if sess is not None and observed_tz:
            sess.timezone_id = observed_tz
        return observed_tz or target_tz

    async def capture_diagnostic_screenshot(
        self,
        channel_id: str,
        page: Any,
        output_dir: Path | str,
        stage: str,
    ) -> Path | None:
        """Capture a sanitized diagnostic screenshot, skipping login/security pages to protect secrets."""
        try:
            url = str(getattr(page, "url", "") or "").lower()
        except Exception:
            url = ""
        if any(marker in url for marker in _SENSITIVE_SCREENSHOT_HOSTS):
            logger.info(
                "Skipping diagnostic screenshot on sensitive auth page for channel %s",
                channel_id,
            )
            return None

        out_root = Path(output_dir)
        out_root.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        safe_stage = "".join(c if c.isalnum() or c in ("_", "-") else "_" for c in stage) or "diag"
        target = out_root / f"diag_{channel_id[:8]}_{safe_stage}_{stamp}.png"
        try:
            await page.screenshot(path=str(target), full_page=False)
            return target.resolve()
        except Exception as exc:
            logger.warning("Failed capturing diagnostic screenshot: %s", redact_sensitive_text(str(exc)))
            return None

    async def close_channel_context(self, channel_id: str) -> None:
        self._closing.add(channel_id)
        try:
            cdp_map = self._page_cdp_sessions.pop(channel_id, {})
            for pk, cdp in cdp_map.items():
                self._tz_page_close_hooked.discard(pk)
                self._minimize_guard_last_check.pop(pk, None)
                try:
                    await cdp.detach()
                except Exception:
                    pass
            self._context_window_modes.pop(channel_id, None)
            context = self._contexts.pop(channel_id, None)
            still_shared = context is not None and any(
                c is context for c in self._contexts.values()
            )
            if context is not None and not still_shared:
                try:
                    await context.close()
                except Exception as exc:  # pragma: no cover
                    logger.warning("Error closing context for channel %s: %s", channel_id, exc)
            if channel_id in self._sessions:
                self._sessions[channel_id].is_open = False
                self._sessions.pop(channel_id, None)
        finally:
            self._closing.discard(channel_id)

    async def close_all(self) -> None:
        for channel_id in list(self._contexts.keys()):
            await self.close_channel_context(channel_id)
        if self._playwright is not None:
            try:
                await self._playwright.stop()
            finally:
                self._playwright = None

    @staticmethod
    def assert_no_security_challenge(
        channel_id: str,
        page_url: str,
        page_title: str = "",
        body_snippet: str = "",
    ) -> None:
        """Detect common authentication/CAPTCHA/2FA states and halt cleanly for user intervention."""
        url_low = (page_url or "").lower()
        title_low = (page_title or "").lower()
        body_low = (body_snippet or "").lower()[:1200]

        for marker in ("accounts.google.com", "challenge", "captcha", "signin", "servicelogin"):
            if marker in url_low or marker in title_low:
                raise SecurityChallengeDetectedError(channel_id=channel_id, reason=marker)

        for phrase in (
            "verify it's you",
            "verify it’s you",
            "2-step verification",
            "confirm you're not a robot",
            "unusual traffic",
            "enter the code",
            "captcha",
            "recaptcha",
            "hcaptcha",
            "security check",
        ):
            if phrase in body_low:
                raise SecurityChallengeDetectedError(channel_id=channel_id, reason=phrase)
