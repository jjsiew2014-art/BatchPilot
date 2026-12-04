"""Regression tests for YouTube Studio schedule date/time sync and browser timezone enforcement."""

from __future__ import annotations

from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
from pathlib import Path

import pytest
from playwright.async_api import async_playwright

from ytbs_workers.browser import BrowserError, BrowserManager, BrowserProfileManager
from ytbs_workers.youtube_studio.pages.studio_home_page import StudioHomePage
from ytbs_workers.youtube_studio.pages.video_details_page import (
    VisibilityPage,
    _candidate_studio_date_strings,
    _candidate_studio_time_strings,
    _parse_studio_date_text,
    _parse_studio_time_text,
)
from ytbs_workers.youtube_studio.services.upload_service import convert_utc_to_studio_local_parts


def test_parse_and_candidate_studio_date_formats() -> None:
    # English D Mon YYYY
    assert _parse_studio_date_text("5 Dec 2026") == date(2026, 12, 5)
    assert _parse_studio_date_text("24 Nov 2026\narrow_drop_down") == date(2026, 11, 24)
    cands_dmy = _candidate_studio_date_strings("2026-12-05", "24 Nov 2026")
    assert cands_dmy[0] == "5 Dec 2026"

    # English Mon D, YYYY
    assert _parse_studio_date_text("Dec 5, 2026") == date(2026, 12, 5)
    assert _parse_studio_date_text("December 5, 2026") == date(2026, 12, 5)
    cands_mdy = _candidate_studio_date_strings("2026-12-05", "Nov 24, 2026")
    assert cands_mdy[0] == "Dec 5, 2026"

    # Chinese YYYY年M月D日
    assert _parse_studio_date_text("2026年12月5日") == date(2026, 12, 5)
    assert _parse_studio_date_text("2026年12月05日") == date(2026, 12, 5)
    cands_zh = _candidate_studio_date_strings("2026-12-05", "2026年11月24日", "zh-CN")
    assert cands_zh[0] == "2026年12月5日"

    # Slash YYYY/M/D vs DD/MM/YYYY vs MM/DD/YYYY
    assert _parse_studio_date_text("2026/12/5") == date(2026, 12, 5)
    cands_ymds = _candidate_studio_date_strings("2026-12-05", "2026/11/24")
    assert cands_ymds[0] == "2026/12/5"

    assert _parse_studio_date_text("24/11/2026") == date(2026, 11, 24)
    assert _parse_studio_date_text("11/24/2026") == date(2026, 11, 24)
    assert _parse_studio_date_text("05/12/2026", sample_hint="24/11/2026") == date(2026, 12, 5)
    assert _parse_studio_date_text("12/05/2026", locale_hint="en-US") == date(2026, 12, 5)
    assert _parse_studio_date_text("05.12.2026") == date(2026, 12, 5)


def test_parse_and_candidate_studio_time_formats() -> None:
    assert _parse_studio_time_text("14:30") == (14, 30)
    assert _parse_studio_time_text("2:30 PM") == (14, 30)
    assert _parse_studio_time_text("12:00 AM") == (0, 0)
    assert _parse_studio_time_text("12:00 PM") == (12, 0)
    assert _parse_studio_time_text("下午 2:30") == (14, 30)
    assert _parse_studio_time_text("下午2:30") == (14, 30)
    assert _parse_studio_time_text("上午12:00") == (0, 0)
    assert _parse_studio_time_text("午前 9:15") == (9, 15)
    assert _parse_studio_time_text("오후 5:45") == (17, 45)

    c_zh = _candidate_studio_time_strings("14:30", "上午 12:00", "zh-CN")
    assert c_zh[0] == "下午 2:30"
    assert "下午2:30" in c_zh
    c_en = _candidate_studio_time_strings("14:30", "12:00 AM", "en-US")
    assert c_en[0] == "2:30 PM"


def test_convert_utc_to_studio_local_parts_fallback_offset() -> None:
    assert convert_utc_to_studio_local_parts("2026-12-05T06:30:00Z", "Asia/Shanghai") == (
        "2026-12-05",
        "14:30",
    )
    assert convert_utc_to_studio_local_parts(
        "2026-12-05T06:30:00Z",
        "Custom/Offset",
        fallback_offset_minutes=480,
    ) == ("2026-12-05", "14:30")


def _serve_html(html_doc: str):
    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            body = html_doc.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


@pytest.mark.asyncio
async def test_playwright_delayed_datepicker_and_dropdown_time_selection() -> None:
    """Reproduces the two real YouTube Studio bugs:
    1) Delayed ytcp-date-picker open must wait for ytcp-date-picker input instead of targeting #datepicker-trigger.
    2) Pressing Enter on #time-of-day-container input selects the highlighted 12:00 AM item in the dropdown;
       VisibilityPage must pick the matching 15-min dropdown option directly (or close dropdown before commit).
    """
    html_doc = """<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>YouTube Studio Mock</title></head>
<body>
  <ytcp-uploads-dialog>
    <button id="datepicker-trigger" type="button" onclick="openDatePicker()">2026年12月4日</button>
    <ytcp-date-picker style="display:none;">
      <tp-yt-paper-dialog id="dp-dialog">
        <input id="dp-input" value="2026年12月4日" onkeydown="if(event.key==='Enter'){applyDate(this.value);}" />
        <div id="dp-err" class="error-message" style="display:none;">Invalid date</div>
      </tp-yt-paper-dialog>
    </ytcp-date-picker>

    <div id="time-of-day-container">
      <ytcp-time-of-day-picker>
        <input id="time-input" value="上午 12:00" onclick="openTimeMenu()" onkeydown="if(event.key==='Enter' && window.timeMenuOpen){this.value='上午 12:00'; closeTimeMenu();}" />
        <tp-yt-iron-dropdown id="time-dd" style="display:none;">
          <tp-yt-paper-listbox>
            <tp-yt-paper-item onclick="pickTime('上午 12:00')">上午 12:00</tp-yt-paper-item>
            <tp-yt-paper-item onclick="pickTime('下午 2:30')">下午 2:30</tp-yt-paper-item>
            <tp-yt-paper-item onclick="pickTime('下午 8:00')">下午 8:00</tp-yt-paper-item>
          </tp-yt-paper-listbox>
        </tp-yt-iron-dropdown>
      </ytcp-time-of-day-picker>
    </div>
  </ytcp-uploads-dialog>

  <script>
    window.timeMenuOpen = false;
    function openDatePicker() {
      // Simulate Polymer animation / mount delay (120ms) before ytcp-date-picker input becomes visible
      setTimeout(() => {
        document.querySelector('ytcp-date-picker').style.display = 'block';
        document.getElementById('dp-dialog').style.display = 'block';
      }, 120);
    }
    function applyDate(v) {
      const ok = /^\\d{4}年\\d{1,2}月\\d{1,2}日$/.test((v || '').trim());
      document.getElementById('dp-err').style.display = ok ? 'none' : 'block';
      if (ok) {
        document.getElementById('datepicker-trigger').textContent = v.trim();
        document.querySelector('ytcp-date-picker').style.display = 'none';
      }
    }
    function openTimeMenu() {
      window.timeMenuOpen = true;
      document.getElementById('time-dd').style.display = 'block';
    }
    function closeTimeMenu() {
      window.timeMenuOpen = false;
      document.getElementById('time-dd').style.display = 'none';
    }
    document.getElementById('time-dd').close = closeTimeMenu;
    function pickTime(val) {
      document.getElementById('time-input').value = val;
      closeTimeMenu();
    }
  </script>
</body>
</html>"""

    srv, base_url = _serve_html(html_doc)
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page()
            await page.goto(base_url, wait_until="domcontentloaded")

            vis = VisibilityPage(page, "ch_test")
            await vis.set_schedule_local("2026-12-09", "14:30")

            assert await page.locator("#datepicker-trigger").inner_text() == "2026年12月9日"
            assert await page.locator("#time-input").input_value() == "下午 2:30"
            assert await page.locator("#time-dd").is_visible() is False
            await browser.close()
    finally:
        srv.shutdown()


@pytest.mark.asyncio
async def test_playwright_silent_revert_raises_error() -> None:
    """If Studio silently ignores or reverts the date/time without showing an error banner,
    set_schedule_local must raise SCHEDULE_INVALID_DATETIME instead of succeeding with wrong time.
    """
    html_doc = """<!doctype html>
<html lang="en-US">
<body>
  <button id="datepicker-trigger" type="button" onclick="document.querySelector('ytcp-date-picker').style.display='block'">Dec 4, 2026</button>
  <ytcp-date-picker style="display:none;">
    <input id="dp-input" value="Dec 4, 2026" onkeydown="if(event.key==='Enter'){this.value='Dec 4, 2026';}" />
  </ytcp-date-picker>
  <div id="time-of-day-container">
    <input id="time-input" value="12:00 AM" />
  </div>
</body>
</html>"""

    srv, base_url = _serve_html(html_doc)
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page()
            await page.goto(base_url, wait_until="domcontentloaded")

            vis = VisibilityPage(page, "ch_test")
            with pytest.raises(BrowserError) as exc_info:
                await vis.set_schedule_local("2026-12-10", "15:00")
            assert exc_info.value.code == "SCHEDULE_INVALID_DATETIME"
            await browser.close()
    finally:
        srv.shutdown()


@pytest.mark.asyncio
async def test_reused_browser_context_updates_timezone_via_cdp(tmp_path: Path) -> None:
    """When BrowserManager reuses an already-open context across tasks with different timezones,
    ensure_page_timezone must switch the live page's timezone via CDP Emulation.setTimezoneOverride.
    """
    prof = tmp_path / "prof"
    prof.mkdir(parents=True, exist_ok=True)
    bm = BrowserManager(BrowserProfileManager(tmp_path / "profiles"), preferred_channel="chromium")
    try:
        await bm.open_channel_context(
            "ch_tz",
            prof,
            headless=True,
            timezone_id="UTC",
            browser_channel="chromium",
        )
        page = await bm.get_or_create_page("ch_tz")
        await page.set_content("<html><body>TZ test</body></html>")

        tz1 = await bm.ensure_page_timezone("ch_tz", page, "UTC")
        assert tz1 == "UTC"
        assert await page.evaluate("() => Intl.DateTimeFormat().resolvedOptions().timeZone") == "UTC"

        # Simulate task 2 reusing the same channel context with Asia/Shanghai
        await bm.open_channel_context(
            "ch_tz",
            prof,
            headless=True,
            timezone_id="Asia/Shanghai",
            browser_channel="chromium",
        )
        page2 = await bm.get_or_create_page("ch_tz")
        tz2 = await bm.ensure_page_timezone("ch_tz", page2, "Asia/Shanghai")
        assert tz2 == "Asia/Shanghai"
        assert (
            await page2.evaluate("() => Intl.DateTimeFormat().resolvedOptions().timeZone")
            == "Asia/Shanghai"
        )
    finally:
        await bm.close_all()


@pytest.mark.asyncio
async def test_playwright_still_checking_got_it_modal_overlay_after_schedule() -> None:
    """Reproduces the exact screenshot scenario:
    Clicking Schedule pops up "We're still checking your content" with a <ytcp-button-shape><button>Got it</button>
    on top of the still-open ytcp-uploads-dialog. click_done_or_publish must click Got it (never Escape)
    and return True cleanly once the modal and upload wizard close.
    """
    html_doc = """<!doctype html>
<html lang="en-US">
<head><meta charset="utf-8"><title>YouTube Studio Mock Got It</title></head>
<body>
  <ytcp-uploads-dialog id="uploads-dlg" style="display:inline; width:0; height:0;">
    <tp-yt-paper-dialog id="wizard-dlg" style="display:block; width:720px; height:480px;">
      <div id="title-textarea"><div id="textbox" contenteditable="true">大聯歡 1986-P4</div></div>
      <tp-yt-paper-radio-button id="schedule-radio-button" name="SCHEDULE" aria-checked="true">Schedule</tp-yt-paper-radio-button>
      <ytcp-button id="done-button"><button type="button" onclick="onScheduleClick()">Schedule</button></ytcp-button>
    </tp-yt-paper-dialog>
  </ytcp-uploads-dialog>

  <ytcp-dialog id="still-checking-overlay" style="display:none; position:fixed; inset:0; z-index:999;">
    <tp-yt-paper-dialog id="still-checking-paper" style="display:block; width:440px; height:240px;">
      <h2>We're still checking your content</h2>
      <p>We recommend taking another look. If you don't fix the issues before publishing, you may get a strike or have your visibility and monetisation restricted.</p>
      <p>Come back before your video is published on 1 Oct 2027 to make sure that there are no issues.</p>
      <ytcp-button-shape>
        <button type="button" aria-label="Got it" onclick="onGotItClick()"><span>Got it</span></button>
      </ytcp-button-shape>
    </tp-yt-paper-dialog>
  </ytcp-dialog>

  <script>
    window.gotItClicked = false;
    window.escapePressed = false;
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') window.escapePressed = true;
    });
    function onScheduleClick() {
      setTimeout(() => {
        document.getElementById('still-checking-overlay').style.display = 'block';
      }, 100);
    }
    function onGotItClick() {
      window.gotItClicked = true;
      document.getElementById('still-checking-overlay').style.display = 'none';
      document.getElementById('wizard-dlg').style.display = 'none';
    }
  </script>
</body>
</html>"""

    srv, base_url = _serve_html(html_doc)
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page()
            await page.goto(base_url, wait_until="domcontentloaded")

            vis = VisibilityPage(page, "ch_gotit")
            ok = await vis.click_done_or_publish(expected_visibility="scheduled")
            assert ok is True
            assert await page.evaluate("() => window.gotItClicked") is True
            assert await page.evaluate("() => window.escapePressed") is False
            assert await vis.is_uploads_dialog_open() is False
            await browser.close()
    finally:
        srv.shutdown()


@pytest.mark.asyncio
async def test_playwright_still_checking_got_it_inside_still_processing_dialog_not_short_circuited() -> None:
    """When Got it sits inside ytcp-uploads-still-processing-dialog and leads to a Video scheduled share modal,
    _is_confirm_visible() must NOT short-circuit before clicking Got it.
    """
    html_doc = """<!doctype html>
<html lang="en-US">
<head><meta charset="utf-8"><title>YouTube Studio Mock Chain</title></head>
<body>
  <ytcp-uploads-dialog id="uploads-dlg" style="display:inline; width:0; height:0;">
    <tp-yt-paper-dialog id="wizard-dlg" style="display:block; width:720px; height:480px;">
      <div id="title-textarea"><div id="textbox" contenteditable="true">Scheduled Video</div></div>
      <ytcp-button id="done-button"><button type="button" onclick="onScheduleClick()">Schedule</button></ytcp-button>
    </tp-yt-paper-dialog>
  </ytcp-uploads-dialog>

  <ytcp-uploads-still-processing-dialog id="still-proc-dlg" style="display:none;">
    <tp-yt-paper-dialog style="display:block; width:440px; height:240px;">
      <h2>We're still checking your content</h2>
      <p>Come back before your video is published on 1 Oct 2027 to make sure that there are no issues.</p>
      <ytcp-button-shape>
        <button type="button" aria-label="Got it" onclick="onGotItClick()"><span>Got it</span></button>
      </ytcp-button-shape>
    </tp-yt-paper-dialog>
  </ytcp-uploads-still-processing-dialog>

  <ytcp-video-share-dialog id="share-dlg" style="display:none;">
    <tp-yt-paper-dialog id="share-paper" style="display:block; width:440px; height:240px;">
      <h3>Video scheduled</h3>
      <a href="https://youtu.be/GOTIT12345">https://youtu.be/GOTIT12345</a>
      <ytcp-button id="close-button"><button type="button" onclick="onCloseShare()">Close</button></ytcp-button>
    </tp-yt-paper-dialog>
  </ytcp-video-share-dialog>

  <script>
    window.gotItClicked = false;
    window.shareClosed = false;
    function onScheduleClick() {
      document.getElementById('still-proc-dlg').style.display = 'block';
    }
    function onGotItClick() {
      window.gotItClicked = true;
      document.getElementById('still-proc-dlg').style.display = 'none';
      document.getElementById('wizard-dlg').style.display = 'none';
      document.getElementById('share-dlg').style.display = 'block';
    }
    function onCloseShare() {
      window.shareClosed = true;
      document.getElementById('share-dlg').style.display = 'none';
    }
  </script>
</body>
</html>"""

    srv, base_url = _serve_html(html_doc)
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page()
            await page.goto(base_url, wait_until="domcontentloaded")

            vis = VisibilityPage(page, "ch_chain")
            ok = await vis.click_done_or_publish(expected_visibility="scheduled")
            assert ok is True
            assert await page.evaluate("() => window.gotItClicked") is True

            await StudioHomePage(page, "ch_chain").dismiss_post_publish_dialogs()
            assert await page.evaluate("() => window.shareClosed") is True
            await browser.close()
    finally:
        srv.shutdown()


@pytest.mark.asyncio
async def test_playwright_dismiss_post_publish_clears_leftover_got_it_dialog_zh() -> None:
    """Leftover Chinese '我们仍在检查您的内容' + '知道了' dialog must be dismissed cleanly between batch uploads."""
    html_doc = """<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>YouTube Studio ZH Leftover</title></head>
<body>
  <tp-yt-paper-dialog id="zh-gotit-dlg" style="display:block; width:420px; height:220px;">
    <h2>我们仍在检查您的内容</h2>
    <p>我们建议您再查看一下。如果您在发布前未修复这些问题，可能会收到警示。</p>
    <ytcp-button-shape>
      <button type="button" onclick="window.zhDismissed = true; document.getElementById('zh-gotit-dlg').style.display='none';">知道了</button>
    </ytcp-button-shape>
  </tp-yt-paper-dialog>
  <script>
    window.zhDismissed = false;
  </script>
</body>
</html>"""

    srv, base_url = _serve_html(html_doc)
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page()
            await page.goto(base_url, wait_until="domcontentloaded")

            await StudioHomePage(page, "ch_zh").dismiss_post_publish_dialogs()
            assert await page.evaluate("() => window.zhDismissed") is True
            assert await page.locator("#zh-gotit-dlg").is_visible() is False
            await browser.close()
    finally:
        srv.shutdown()
