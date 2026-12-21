"""Comprehensive tests for 2026 YouTube Studio upload flow compatibility (Plan B).

Covers:
1. 6-step YPP Monetized upload wizard (Details -> Monetization -> Ad Suitability ->
   Video Elements -> Checks -> Visibility) + 2026 3-card Thumbnail Editor +
   Altered Content + Video Language unlocking real-Studio Subtitles + Timezone drift correction.
2. Details validation blocking (137/100 title over-limit + disabled Next button).
3. YouTube Shorts custom thumbnail capability detection (upload when enabled, skip when disabled).
4. Simplified/Traditional Chinese upload progress & Content visibility text parsing.
5. Desktop Batch Upload 'More Settings -> Altered Content' UI + Draft + Rust Core persistence.
"""

from __future__ import annotations

import json
import struct
import threading
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from playwright.async_api import async_playwright

from services import CoreClient
from ytbs_workers.browser import BrowserError, BrowserManager, BrowserProfileManager, BrowserResourceManager
from ytbs_workers.youtube_studio.components import ThumbnailUploaderComponent, UploadProgressComponent
from ytbs_workers.youtube_studio.pages import ContentPage, VideoDetailsPage
from ytbs_workers.youtube_studio.services import StudioUploadConfig, YouTubeStudioUploadService


def _make_valid_png(path: Path, width: int = 1280, height: int = 720) -> Path:
    def _chunk(ctype: bytes, data: bytes) -> bytes:
        c = ctype + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw_scanline = b"\x00" + b"\x00\x00\x00" * min(width, 4)
    idat = zlib.compress(raw_scanline)
    png = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")
    path.write_bytes(png)
    return path


_YPP_2026_STUDIO_HTML = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8" /><title>YouTube Studio 2026 YPP Mock</title></head>
<body>
  <header>
    <div data-testid="studio-channel-name" data-ytbs-channel-id="UC_YPP_2026_001">YPP Creator Channel</div>
    <div data-testid="studio-channel-handle">@ypp2026</div>
    <ytcp-button class="ytcpAppHeaderCreateIcon"><button type="button" onclick="openUpload()">Create</button></ytcp-button>
  </header>

  <ytcp-uploads-dialog style="display:none;">
    <tp-yt-paper-dialog id="dialog" style="display:block;">
      <ytcp-stepper>
        <div class="step" test-id="DETAILS" state="active">Details</div>
        <div class="step" test-id="MONETIZATION" state="inactive">Monetisation</div>
        <div class="step" test-id="AD_SUITABILITY" state="inactive">Ad suitability</div>
        <div class="step" test-id="VIDEO_ELEMENTS" state="inactive">Video elements</div>
        <div class="step" test-id="CHECKS" state="inactive">Checks</div>
        <div class="step" test-id="REVIEW" state="inactive">Visibility</div>
      </ytcp-stepper>

      <ytcp-uploads-file-picker style="display:block;">
        <input type="file" name="Filedata" accept="video/*" onchange="onVideoChosen(this)" />
      </ytcp-uploads-file-picker>

      <ytcp-video-upload-progress>
        <span class="progress-label">Waiting...</span>
      </ytcp-video-upload-progress>
      <a class="style-scope ytcp-video-info" href="" style="display:none;"></a>

      <ytcp-uploads-details style="display:none;">
        <div id="title-textarea">
          <div id="textbox" contenteditable="true" oninput="validateDetails()"></div>
          <span class="char-counter">0/100</span>
        </div>
        <div id="description-textarea">
          <div id="textbox" contenteditable="true"></div>
        </div>

        <!-- 2026 3-card Thumbnail Editor -->
        <ytcp-thumbnail-editor>
          <ytcp-thumbnails-compact-editor-uploader>
            <button type="button" onclick="document.getElementById('thumb-file-2026').click()">Upload file</button>
            <input id="thumb-file-2026" type="file" accept="image/*" style="display:none;" onchange="onThumb2026(this)" />
          </ytcp-thumbnails-compact-editor-uploader>
          <button type="button">Select from video</button>
          <button type="button">A/B testing</button>
          <img id="thumb-preview-2026" src="" style="display:none; width:160px; height:90px;" />
        </ytcp-thumbnail-editor>

        <div id="audience">
          <tp-yt-paper-radio-button name="VIDEO_MADE_FOR_KIDS_MFK" aria-checked="false" onclick="pickRadio(this, 'aud')">Yes, it's made for kids</tp-yt-paper-radio-button>
          <tp-yt-paper-radio-button name="VIDEO_MADE_FOR_KIDS_NOT_MFK" aria-checked="false" onclick="pickRadio(this, 'aud')">No, it's not made for kids</tp-yt-paper-radio-button>
        </div>

        <button id="toggle-button" type="button" onclick="document.getElementById('more-details').style.display='block'">Show more</button>
        <div id="more-details" style="display:none;">
          <ytcp-altered-content-select>
            <tp-yt-paper-radio-button name="VIDEO_HAS_ALTERED_CONTENT" aria-checked="false" onclick="pickRadio(this, 'altered')">Yes</tp-yt-paper-radio-button>
            <tp-yt-paper-radio-button name="VIDEO_NO_ALTERED_CONTENT" aria-checked="false" onclick="pickRadio(this, 'altered')">No</tp-yt-paper-radio-button>
          </ytcp-altered-content-select>

          <ytcp-form-input-container id="tags-container">
            <input id="text-input" aria-label="Tags" type="text" />
          </ytcp-form-input-container>

          <div id="language-input">
            <ytcp-dropdown-trigger aria-label="Video language" onclick="document.getElementById('vlang-menu').style.display='block'">Select</ytcp-dropdown-trigger>
            <tp-yt-iron-dropdown id="vlang-menu" style="display:none;">
              <tp-yt-paper-item onclick="pickVlang('English')">English</tp-yt-paper-item>
              <tp-yt-paper-item onclick="pickVlang('Chinese (Simplified)')">Chinese (Simplified)</tp-yt-paper-item>
            </tp-yt-iron-dropdown>
          </div>
        </div>
      </ytcp-uploads-details>

      <ytcp-uploads-monetization style="display:none;">
        <ytcp-video-monetization>
          <ytcp-dropdown-trigger id="trigger" onclick="document.getElementById('mon-dlg').style.display='block'">Select</ytcp-dropdown-trigger>
        </ytcp-video-monetization>
        <ytcp-video-monetization-edit-dialog id="mon-dlg" style="display:none;">
          <tp-yt-paper-radio-button name="ON" onclick="window.__monPicked='On'">On</tp-yt-paper-radio-button>
          <tp-yt-paper-radio-button name="OFF" onclick="window.__monPicked='Off'">Off</tp-yt-paper-radio-button>
          <button id="save-button" type="button" onclick="confirmMonetization()">Done</button>
        </ytcp-video-monetization-edit-dialog>
      </ytcp-uploads-monetization>

      <ytcp-uploads-ad-suitability style="display:none;">
        <ytcp-self-certification-questionnaire>
          <ytcp-checkbox-lit id="all-none-checkbox" aria-checked="false" onclick="toggleNoneSuitability()">None of the above</ytcp-checkbox-lit>
          <button id="submit-questionnaire-button" type="button" onclick="submitSuitability()">Submit rating</button>
        </ytcp-self-certification-questionnaire>
      </ytcp-uploads-ad-suitability>

      <ytcp-uploads-video-elements style="display:none;">
        <ytcp-video-elements-row id="subtitles-row">
          <span>Subtitles</span>
          <span id="subtitles-button">
            <button type="button" disabled onclick="openCaptionsEditor()">Add</button>
          </span>
        </ytcp-video-elements-row>
        <ytcp-video-elements-row id="endscreen-row">
          <span>End screen</span>
          <button type="button" onclick="window.__wrongEndScreenClicked=true">Add</button>
        </ytcp-video-elements-row>
        <ytcp-captions-editor style="display:none;">
          <button type="button" onclick="document.getElementById('cap-step-timing').style.display='block'">Upload file</button>
          <div id="cap-step-timing" style="display:none;">
            <tp-yt-paper-radio-button onclick="this.setAttribute('aria-checked','true')">With timing</tp-yt-paper-radio-button>
            <button id="continue-button" type="button" onclick="document.getElementById('cap-srt-input').click()">Continue</button>
            <input id="cap-srt-input" type="file" accept=".srt,.vtt" style="display:none;" onchange="onSrtChosen(this)" />
          </div>
          <button id="publish-button" type="button" onclick="finishSubtitles()">Done</button>
        </ytcp-captions-editor>
      </ytcp-uploads-video-elements>

      <ytcp-uploads-checks style="display:none;">
        <span class="results-description">Checks complete. No copyright or ad suitability issues found.</span>
      </ytcp-uploads-checks>

      <ytcp-uploads-review style="display:none;">
        <div id="privacy-radios">
          <tp-yt-paper-radio-button name="PRIVATE" onclick="setVis('private')">Private</tp-yt-paper-radio-button>
          <tp-yt-paper-radio-button name="SCHEDULE" id="schedule-radio-button" onclick="setVis('scheduled')">Schedule</tp-yt-paper-radio-button>
        </div>
        <div id="second-container" style="display:none;">
          <ytcp-date-picker>
            <div id="datepicker-trigger" onclick="this.nextElementSibling.style.display='block'">2028-05-01</div>
            <input type="text" style="display:none;" onchange="updateDateTrigger(this)" />
          </ytcp-date-picker>
          <ytcp-time-of-day-picker id="time-of-day-container">
            <input type="text" value="10:00" />
          </ytcp-time-of-day-picker>
          <ytcp-timezone-picker>
            <button id="timezone-select-button" type="button" onclick="document.getElementById('tz-menu').style.display='block'">GMT-07:00</button>
            <tp-yt-iron-dropdown id="tz-menu" style="display:none;">
              <tp-yt-paper-item onclick="pickTz('Kuala Lumpur (GMT+08:00)')">Kuala Lumpur (GMT+08:00)</tp-yt-paper-item>
            </tp-yt-iron-dropdown>
          </ytcp-timezone-picker>
        </div>
      </ytcp-uploads-review>

      <div class="footer-btns">
        <ytcp-button id="next-button"><button type="button" onclick="advanceStep()">Next</button></ytcp-button>
        <ytcp-button id="done-button" style="display:none;"><button type="button" onclick="publishVideo()">Schedule</button></ytcp-button>
      </div>
    </tp-yt-paper-dialog>
  </ytcp-uploads-dialog>

  <ytcp-uploads-post-publish-dialog style="display:none;">
    <tp-yt-paper-dialog style="display:block;">
      <p id="post-msg">Video scheduled</p>
      <a id="post-link" href="https://youtu.be/YPP2026VID1">https://youtu.be/YPP2026VID1</a>
      <ytcp-button id="close-button"><button type="button">Close</button></ytcp-button>
    </tp-yt-paper-dialog>
  </ytcp-uploads-post-publish-dialog>

  <section id="content-list"></section>

  <script>
    window.__stepIndex = 0;
    window.__monetizedDone = false;
    window.__suitabilityDone = false;
    window.__wrongEndScreenClicked = false;
    window.__selectedAltered = "";
    window.__selectedVlang = "";
    window.__selectedVis = "private";
    const STEP_ORDER = ["DETAILS", "MONETIZATION", "AD_SUITABILITY", "VIDEO_ELEMENTS", "CHECKS", "REVIEW"];
    const PANEL_SELS = [
      "ytcp-uploads-details",
      "ytcp-uploads-monetization",
      "ytcp-uploads-ad-suitability",
      "ytcp-uploads-video-elements",
      "ytcp-uploads-checks",
      "ytcp-uploads-review"
    ];

    function openUpload() {
      document.querySelector("ytcp-uploads-dialog").style.display = "block";
    }
    function onVideoChosen(inp) {
      if (!inp.files || !inp.files.length) return;
      document.querySelector(".progress-label").textContent = "Processing up to HD ... 2 minutes left";
      const lnk = document.querySelector("a.ytcp-video-info");
      lnk.href = "https://youtu.be/YPP2026VID1";
      lnk.textContent = "https://youtu.be/YPP2026VID1";
      lnk.style.display = "inline";
      document.querySelector("ytcp-uploads-details").style.display = "block";
    }
    function validateDetails() {
      const box = document.querySelector("#title-textarea #textbox");
      const len = (box.innerText || "").trim().length;
      const counter = document.querySelector("#title-textarea .char-counter");
      counter.textContent = len + "/100";
      const wrap = document.getElementById("title-textarea");
      const nxt = document.querySelector("#next-button button");
      if (len > 100) {
        wrap.setAttribute("invalid", "");
        nxt.disabled = true;
      } else {
        wrap.removeAttribute("invalid");
        nxt.disabled = false;
      }
    }
    function onThumb2026(inp) {
      if (!inp.files || !inp.files.length) return;
      const img = document.getElementById("thumb-preview-2026");
      img.src = "blob:http://127.0.0.1/mock-thumb-2026";
      img.style.display = "block";
    }
    function pickRadio(el, group) {
      el.parentElement.querySelectorAll("tp-yt-paper-radio-button").forEach(r => r.setAttribute("aria-checked", "false"));
      el.setAttribute("aria-checked", "true");
      if (group === "altered") window.__selectedAltered = el.getAttribute("name");
    }
    function pickVlang(lang) {
      window.__selectedVlang = lang;
      document.querySelector("#language-input ytcp-dropdown-trigger").textContent = lang;
      document.getElementById("vlang-menu").style.display = "none";
      document.querySelector("#subtitles-button button").disabled = false;
    }
    function syncSteps() {
      document.querySelectorAll("ytcp-stepper .step").forEach((s, i) => {
        s.setAttribute("state", i === window.__stepIndex ? "active" : "inactive");
      });
      PANEL_SELS.forEach((sel, i) => {
        document.querySelector(sel).style.display = (i === window.__stepIndex) ? "block" : "none";
      });
      const nxt = document.querySelector("#next-button button");
      const done = document.getElementById("done-button");
      if (window.__stepIndex === 1) {
        nxt.disabled = !window.__monetizedDone;
      } else if (window.__stepIndex === 2) {
        nxt.disabled = !window.__suitabilityDone;
      } else {
        nxt.disabled = false;
      }
      document.getElementById("next-button").style.display = (window.__stepIndex < 5) ? "inline-block" : "none";
      done.style.display = (window.__stepIndex === 5) ? "inline-block" : "none";
    }
    function advanceStep() {
      const nxt = document.querySelector("#next-button button");
      if (nxt.disabled) return;
      if (window.__stepIndex < 5) {
        window.__stepIndex += 1;
        syncSteps();
      }
    }
    function confirmMonetization() {
      document.getElementById("mon-dlg").style.display = "none";
      window.__monetizedDone = true;
      syncSteps();
    }
    function toggleNoneSuitability() {
      const cb = document.getElementById("all-none-checkbox");
      cb.setAttribute("aria-checked", "true");
    }
    function submitSuitability() {
      if (document.getElementById("all-none-checkbox").getAttribute("aria-checked") === "true") {
        window.__suitabilityDone = true;
        syncSteps();
      }
    }
    function openCaptionsEditor() {
      document.querySelector("ytcp-captions-editor").style.display = "block";
    }
    function onSrtChosen(inp) {
      if (inp.files && inp.files.length) window.__srtFile = inp.files[0].name;
    }
    function finishSubtitles() {
      document.querySelector("ytcp-captions-editor").style.display = "none";
      document.querySelector("#subtitles-button button").textContent = "Edit";
    }
    function setVis(v) {
      window.__selectedVis = v;
      document.getElementById("second-container").style.display = (v === "scheduled") ? "block" : "none";
    }
    function updateDateTrigger(inp) {
      document.getElementById("datepicker-trigger").textContent = inp.value;
    }
    function pickTz(label) {
      document.getElementById("timezone-select-button").textContent = label;
      document.getElementById("tz-menu").style.display = "none";
    }
    function publishVideo() {
      document.querySelector("ytcp-uploads-dialog").style.display = "none";
      document.querySelector("ytcp-uploads-post-publish-dialog").style.display = "block";
      const list = document.getElementById("content-list");
      const row = document.createElement("div");
      row.setAttribute("data-testid", "content-video-row");
      row.setAttribute("data-video-id", "YPP2026VID1");
      row.setAttribute("data-video-title", document.querySelector("#title-textarea #textbox").innerText.trim());
      row.setAttribute("data-video-visibility", window.__selectedVis);
      row.setAttribute("data-video-schedule", document.getElementById("datepicker-trigger").textContent + " " + document.querySelector("#time-of-day-container input").value);
      list.appendChild(row);
    }
  </script>
</body>
</html>
"""


class _SinglePageServer:
    def __init__(self, html: str) -> None:
        self._html = html.encode("utf-8")

        class Handler(BaseHTTPRequestHandler):
            def do_GET(handler_self):  # noqa: N802
                handler_self.send_response(200)
                handler_self.send_header("Content-Type", "text/html; charset=utf-8")
                handler_self.send_header("Content-Length", str(len(self._html)))
                handler_self.end_headers()
                handler_self.wfile.write(self._html)

            def log_message(handler_self, fmt: str, *args: Any) -> None:
                return

        self._srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._srv.server_address[1]
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)

    def __enter__(self) -> str:
        self._thread.start()
        return f"http://127.0.0.1:{self.port}/studio.html"

    def __exit__(self, *_args: Any) -> None:
        self._srv.shutdown()
        self._srv.server_close()


def _setup_core_task(
    tmp_path: Path,
    *,
    title: str,
    visibility: str = "scheduled",
    altered_content: str = "no",
    subtitle_enabled: bool = True,
) -> tuple[CoreClient, str, str, Path]:
    data_dir = tmp_path / "appdata"
    core = CoreClient(data_dir=data_dir)
    core.start()
    ch = core.call(
        "CREATE_CHANNEL",
        {
            "name": "YPP Creator Channel",
            "url": "https://youtube.com/@ypp2026",
        },
    )
    core.call(
        "UPDATE_BROWSER_PROFILE_AUTH",
        {
            "channel_id": ch["id"],
            "auth_status": "authenticated",
            "verified_channel_id": "UC_YPP_2026_001",
            "verified_channel_name": "YPP Creator Channel",
            "verified_channel_handle": "@ypp2026",
        },
    )
    core.call(
        "UPSERT_CHANNEL_UPLOAD_SETTINGS",
        {
            "channel_id": ch["id"],
            "confirmation_mode": "automated_after_explicit_opt_in",
            "confirm_unattended_opt_in": True,
            "thumbnail_policy": "required",
            "expected_youtube_channel_id": "UC_YPP_2026_001",
        },
    )

    vid_file = tmp_path / "demo_2026.mp4"
    vid_file.write_bytes(b"MOCK_MP4_STREAM_DATA_2026")
    thumb_file = _make_valid_png(tmp_path / "thumb_2026.png", 1280, 720)
    srt_file = tmp_path / "demo_2026.srt"
    srt_file.write_text("1\n00:00:00,000 --> 00:00:02,000\nHello 2026 Studio\n", encoding="utf-8")

    batch = core.call(
        "SUBMIT_QUICK_UPLOAD_BATCH",
        {
            "quick_batch_id": f"batch-2026-{abs(hash(title)) % 10000}",
            "channel_id": ch["id"],
            "items": [
                {
                    "item_key": str(vid_file),
                    "video_path": str(vid_file),
                    "title": title,
                    "description": "Automated 2026 YPP compatibility test description",
                    "description_source": "custom",
                    "thumbnail_path": str(thumb_file),
                    "audience_setting": "not_made_for_kids",
                    "tags": ["2026", "studio"],
                    "subtitle_enabled": subtitle_enabled,
                    "subtitle_path": str(srt_file) if subtitle_enabled else None,
                    "subtitle_language": "en",
                    "visibility": visibility,
                    "scheduled_publish_utc": "2028-05-01T02:00:00Z" if visibility == "scheduled" else None,
                    "scheduled_timezone": "Asia/Kuala_Lumpur",
                    "scheduled_local_datetime": "2028-05-01 10:00" if visibility == "scheduled" else None,
                    "altered_content": altered_content,
                    "is_simulated": False,
                    "allow_reupload": True,
                }
            ],
        },
    )
    task_id = batch["tasks"][0]["id"]
    return core, ch["id"], task_id, data_dir


@pytest.mark.asyncio
async def test_ypp_6_step_wizard_thumb_2026_subtitles_altered_and_timezone(tmp_path: Path) -> None:
    core, ch_id, task_id, data_dir = _setup_core_task(
        tmp_path,
        title="YPP 6 Step Flow Test",
        visibility="scheduled",
        altered_content="no",
        subtitle_enabled=True,
    )
    pm = BrowserProfileManager(data_dir / "profiles")
    bm = BrowserManager(pm)
    rm = BrowserResourceManager(bm, max_concurrent_uploads=1, max_active_browsers=1)
    try:
        with _SinglePageServer(_YPP_2026_STUDIO_HTML) as url:
            svc = YouTubeStudioUploadService(
                core,
                rm,
                config=StudioUploadConfig(
                    studio_base_url=url,
                    headless=True,
                    close_browser_on_complete=False,
                    diagnostics_dir=str(data_dir / "diagnostics"),
                ),
            )
            outcome = await svc.execute_task(task_id)
            assert outcome.final_stage == "completed", outcome.error_message
            assert outcome.verification is not None
            assert outcome.verification.overall_status == "verified"
            assert outcome.verification.thumbnail_verified is True
            assert outcome.verification.schedule_verified is True
            assert outcome.verification.details["monetization_step"] == "enabled"
            assert outcome.verification.details["ad_suitability_step"] == "submitted_none_of_above"
            assert outcome.verification.details["video_language_set"] is True
            assert outcome.verification.details["subtitle_verified"] is True
            assert outcome.verification.details["altered_content"] == "no"
            assert outcome.verification.details["checks_summary"] == "Checks complete. No copyright or ad suitability issues found."
            tz_audit = outcome.verification.details["schedule_timezone_audit"]
            assert tz_audit["studio_timezone_corrected"] is True
            assert "GMT+08:00" in (tz_audit["studio_observed_timezone"] or "")

            page = await bm.get_or_create_page(ch_id)
            wrong_es = await page.evaluate("() => window.__wrongEndScreenClicked")
            assert wrong_es is False
            sel_alt = await page.evaluate("() => window.__selectedAltered")
            assert sel_alt == "VIDEO_NO_ALTERED_CONTENT"
    finally:
        await bm.close_all()
        core.stop()


@pytest.mark.asyncio
async def test_details_validation_error_blocks_disabled_next_immediately(tmp_path: Path) -> None:
    overlong_title = "A" * 137
    core, _ch_id, task_id, data_dir = _setup_core_task(
        tmp_path,
        title=overlong_title,
        visibility="private",
        altered_content="unset",
        subtitle_enabled=False,
    )
    pm = BrowserProfileManager(data_dir / "profiles")
    bm = BrowserManager(pm)
    rm = BrowserResourceManager(bm, max_concurrent_uploads=1, max_active_browsers=1)
    try:
        with _SinglePageServer(_YPP_2026_STUDIO_HTML) as url:
            svc = YouTubeStudioUploadService(
                core,
                rm,
                config=StudioUploadConfig(
                    studio_base_url=url,
                    headless=True,
                    close_browser_on_complete=True,
                    diagnostics_dir=str(data_dir / "diagnostics"),
                ),
            )
            outcome = await svc.execute_task(task_id)
            assert outcome.final_stage == "failed"
            assert outcome.error_code == "STUDIO_FORM_VALIDATION_ERROR"
            assert "137/100" in (outcome.error_message or "")
    finally:
        await bm.close_all()
        core.stop()


@pytest.mark.asyncio
async def test_zh_progress_content_parsing_and_shorts_thumb_capability(tmp_path: Path) -> None:
    png = _make_valid_png(tmp_path / "short_thumb.png", 1280, 720)
    html = """<!DOCTYPE html>
    <html lang="zh-CN"><body>
      <ytcp-uploads-dialog style="display:block;">
        <a href="https://youtube.com/shorts/SHORT2026A">Short Link</a>
        <ytcp-video-upload-progress>
          <span class="progress-label">上传完毕 · 正在处理高清版</span>
        </ytcp-video-upload-progress>
        <ytcp-thumbnail-editor id="enabled-short-thumb">
          <ytcp-thumbnails-compact-editor-uploader>
            <button type="button" onclick="document.getElementById('sf').click()">上传文件</button>
            <input id="sf" type="file" accept="image/*" style="display:none;" onchange="document.getElementById('sp').src='data:image/png;base64,iVBORw0KGgo='; document.getElementById('sp').style.display='block';" />
          </ytcp-thumbnails-compact-editor-uploader>
          <img id="sp" src="" style="display:none; width:90px; height:160px;" />
        </ytcp-thumbnail-editor>
      </ytcp-uploads-dialog>
      <div id="rows">
        <div data-testid="content-video-row" data-video-id="VID_TW_1" data-video-title="繁體排程影片" data-video-schedule="2028-01-01 10:00">
          <span class="tablecell-visibility">已排程</span>
        </div>
        <div data-testid="content-video-row" data-video-id="VID_TW_2" data-video-title="不公開測試">
          <span class="tablecell-visibility">不公開</span>
        </div>
      </div>
    </body></html>"""

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(html)

        prog = await UploadProgressComponent(page, "ch-zh").read_progress()
        assert prog.upload_complete is True
        assert "上传完毕" in prog.raw_text

        thumb = ThumbnailUploaderComponent(page, "ch-zh")
        assert await thumb.is_shorts_thumbnail_disabled() is False
        assert await thumb.upload_and_verify(png) is True

        # Now inject Studio Shorts restriction notice and confirm skip triggers cleanly
        await page.evaluate(
            """() => {
                const p = document.createElement('p');
                p.textContent = "You can't change the thumbnail on your Short";
                document.querySelector('ytcp-uploads-dialog').appendChild(p);
            }"""
        )
        assert await thumb.is_shorts_thumbnail_disabled() is True

        rows = await ContentPage(page, "ch-zh").list_recent_videos()
        by_id = {r["video_id"]: r for r in rows}
        assert by_id["VID_TW_1"]["visibility"] == "scheduled"
        assert by_id["VID_TW_2"]["visibility"] == "unlisted"
        await browser.close()


def test_desktop_more_settings_altered_content_ui_and_draft_roundtrip(qtbot, tmp_path: Path) -> None:
    from ui.pages.quick_upload import QuickUploadPage

    data_dir = tmp_path / "ui_appdata"
    core = CoreClient(data_dir=data_dir)
    core.start()
    try:
        from apps.desktop.services import WorkerManager

        workers = WorkerManager(core, tmp_path / "reports")
        page = QuickUploadPage(core, workers, lambda *_args: None)
        qtbot.addWidget(page)

        idx_yes = page.altered_content_combo.findData("yes")
        assert idx_yes >= 0
        page.altered_content_combo.setCurrentIndex(idx_yes)
        cfg = page.current_config()
        assert cfg.altered_content == "yes"
        assert "AI: Yes" in page._setting_tiles["more"]._summary_lbl.text()

        # Draft roundtrip via Rust Core & QuickUploadPage.load_draft_by_id
        ch = core.call("CREATE_CHANNEL", {"name": "UI Test Ch", "url": "https://youtube.com/@uitest"})
        draft = core.call(
            "SAVE_QUICK_UPLOAD_DRAFT",
            {
                "channel_id": ch["id"],
                "folder_path": str(tmp_path),
                "name": "AI Disclosure Draft",
                "config_json": {"altered_content": "yes", "visibility": "private"},
                "items_json": [],
            },
        )
        loaded_cfg = draft["config_json"] if isinstance(draft["config_json"], dict) else json.loads(draft["config_json"])
        assert loaded_cfg["altered_content"] == "yes"
        page.altered_content_combo.setCurrentIndex(page.altered_content_combo.findData("unset"))
        page.load_draft_by_id(draft["id"])
        assert page.altered_content_combo.currentData() == "yes"
    finally:
        core.stop()
