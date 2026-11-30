"""Stateful deterministic Multi-Channel Mock YouTube Studio HTTP server for E2E & Recovery tests."""

from __future__ import annotations

import http.server
import json
import threading
import urllib.parse
from dataclasses import dataclass, field
from typing import Any


@dataclass
class MockChannelDef:
    uc_id: str
    name: str
    handle: str
    video_id_prefix: str
    counter: int = 0
    playlist_counter: int = 2
    videos: list[dict[str, Any]] = field(default_factory=list)
    playlists: list[dict[str, str]] = field(default_factory=list)


class MultiChannelMockStudioServer:
    """Deterministic multi-channel local mock YouTube Studio supporting upload, draft resume, playlists, subtitles & Content inspection."""

    def __init__(self, *, require_menu_switch: bool = False) -> None:
        self._lock = threading.Lock()
        self.require_menu_switch = require_menu_switch
        self.active_uc_id = "UC_MOCK_CH_A_001"
        self.menu_switch_calls: list[str] = []
        self.channels: dict[str, MockChannelDef] = {
            "UC_MOCK_CH_A_001": MockChannelDef(
                uc_id="UC_MOCK_CH_A_001",
                name="Channel Alpha Mock",
                handle="@mockchannela",
                video_id_prefix="MOCK_YT_CH_A_",
                playlists=[
                    {"playlist_id": "PL_MOCK_A_001", "title": "Ambient Mixes", "visibility": "public"},
                    {"playlist_id": "PL_MOCK_A_002", "title": "Chill Beats", "visibility": "unlisted"},
                ],
            ),
            "UC_MOCK_CH_B_001": MockChannelDef(
                uc_id="UC_MOCK_CH_B_001",
                name="Channel Beta Mock",
                handle="@mockchannelb",
                video_id_prefix="MOCK_YT_CH_B_",
                playlists=[
                    {"playlist_id": "PL_MOCK_B_001", "title": "Lo-Fi Sessions", "visibility": "public"},
                ],
            ),
        }
        self.upload_file_events: list[dict[str, str]] = []
        self._server: http.server.ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.base_url: str = ""

    def __enter__(self) -> "MultiChannelMockStudioServer":
        parent = self

        class _Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, _fmt: str, *_args: object) -> None:
                return

            def do_GET(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                parts = [p for p in parsed.path.split("/") if p]
                uc_id = "UC_MOCK_CH_A_001"
                is_videos = False
                is_playlists = False
                if len(parts) >= 2 and parts[0] == "channel":
                    uc_id = parts[1]
                    if len(parts) >= 3 and parts[2] == "videos":
                        is_videos = True
                    elif len(parts) >= 3 and parts[2] == "playlists":
                        is_playlists = True
                    elif len(parts) >= 4 and parts[2] == "content" and parts[3] == "playlists":
                        is_playlists = True
                if parent.require_menu_switch and uc_id != parent.active_uc_id and not is_videos and not is_playlists:
                    self.send_response(302)
                    self.send_header("Location", f"/channel/{parent.active_uc_id}")
                    self.end_headers()
                    return
                if parent.require_menu_switch:
                    uc_id = parent.active_uc_id

                with parent._lock:
                    ch = parent.channels.get(uc_id)
                    if ch is None:
                        ch = MockChannelDef(
                            uc_id=uc_id,
                            name=f"Unknown {uc_id}",
                            handle="@unknown",
                            video_id_prefix="MOCK_YT_UNK_",
                        )
                    videos_json = json.dumps(ch.videos)
                    playlists_json = json.dumps(ch.playlists)
                    ch_name = ch.name
                    ch_handle = ch.handle
                    ch_uc = ch.uc_id

                html_body = parent._render_html(
                    ch_uc=ch_uc,
                    ch_name=ch_name,
                    ch_handle=ch_handle,
                    videos_json=videos_json,
                    playlists_json=playlists_json,
                    is_videos_page=is_videos,
                    is_playlists_page=is_playlists,
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html_body)))
                self.end_headers()
                self.wfile.write(html_body)

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(length) if length > 0 else b"{}"
                data = json.loads(raw.decode("utf-8") or "{}")
                parsed = urllib.parse.urlparse(self.path)

                if parsed.path == "/__switch_channel":
                    target_uc = str(data.get("uc_id") or "")
                    with parent._lock:
                        if target_uc in parent.channels:
                            parent.active_uc_id = target_uc
                            parent.menu_switch_calls.append(target_uc)
                    resp = json.dumps({"active_uc_id": parent.active_uc_id}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(resp)
                    return

                if parsed.path == "/api/draft_created":
                    uc_id = str(data.get("uc_id") or "UC_MOCK_CH_A_001")
                    filename = str(data.get("filename") or "video.mp4")
                    with parent._lock:
                        ch = parent.channels[uc_id]
                        ch.counter += 1
                        vid_id = f"{ch.video_id_prefix}{ch.counter:03d}"
                        url = f"https://youtu.be/{vid_id}"
                        entry: dict[str, Any] = {
                            "video_id": vid_id,
                            "url": url,
                            "title": filename,
                            "visibility": "draft",
                            "schedule_text": "",
                        }
                        ch.videos.insert(0, entry)
                        parent.upload_file_events.append(
                            {"uc_id": uc_id, "video_id": vid_id, "filename": filename}
                        )
                    resp = json.dumps(entry).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(resp)
                    return

                if parsed.path == "/api/create_playlist":
                    uc_id = str(data.get("uc_id") or "UC_MOCK_CH_A_001")
                    title = str(data.get("title") or "").strip()
                    visibility = str(data.get("visibility") or "public").strip().lower() or "public"
                    with parent._lock:
                        ch = parent.channels[uc_id]
                        ch.playlist_counter += 1
                        suffix = uc_id.split("_")[2] if "_" in uc_id else "CH"
                        pl_id = f"PL_MOCK_{suffix}_{ch.playlist_counter:03d}"
                        entry_pl = {
                            "playlist_id": pl_id,
                            "title": title,
                            "visibility": visibility,
                        }
                        ch.playlists.append(entry_pl)
                    resp = json.dumps(entry_pl).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(resp)
                    return

                if parsed.path == "/api/publish":
                    uc_id = str(data.get("uc_id") or "UC_MOCK_CH_A_001")
                    vid_id = str(data.get("video_id") or "")
                    with parent._lock:
                        ch = parent.channels[uc_id]
                        target = next((v for v in ch.videos if v["video_id"] == vid_id), None)
                        if target is None:
                            ch.counter += 1
                            vid_id = vid_id or f"{ch.video_id_prefix}{ch.counter:03d}"
                            target = {"video_id": vid_id, "url": f"https://youtu.be/{vid_id}"}
                            ch.videos.insert(0, target)
                        target["title"] = str(data.get("title") or target.get("title") or "")
                        target["description"] = str(data.get("description") or "")
                        target["visibility"] = str(data.get("visibility") or "private")
                        target["schedule_text"] = str(data.get("schedule_text") or "")
                        target["thumbnail_uploaded"] = str(bool(data.get("thumbnail_uploaded", False)))
                        target["audience"] = str(data.get("audience") or "")
                        target["tags"] = str(data.get("tags") or "")
                        target["playlist"] = str(data.get("playlist") or "")
                        target["subtitle_filename"] = str(data.get("subtitle_filename") or "")
                        target["subtitle_language"] = str(data.get("subtitle_language") or "")
                        target["subtitle_saved"] = bool(data.get("subtitle_saved", False))
                    resp = json.dumps(target).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(resp)
                    return

                self.send_response(404)
                self.end_headers()

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        port = self._server.server_address[1]
        self.base_url = f"http://127.0.0.1:{port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_args: object) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()

    @staticmethod
    def _render_html(
        *,
        ch_uc: str,
        ch_name: str,
        ch_handle: str,
        videos_json: str,
        playlists_json: str,
        is_videos_page: bool,
        is_playlists_page: bool,
    ) -> str:
        playlists_display = "block" if is_playlists_page else "none"
        return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>YouTube Studio Mock — {ch_name}</title>
</head>
<body>
  <header>
    <div data-testid="studio-channel-name" data-ytbs-channel-id="{ch_uc}">{ch_name}</div>
    <div data-testid="studio-channel-handle">{ch_handle}</div>
    <button type="button" data-testid="studio-create-button" onclick="openUpload()">Create</button>
    <button type="button" data-testid="studio-avatar-btn" id="avatar-btn" onclick="document.getElementById('account-menu').style.display='block'">Avatar</button>
    <div id="account-menu" style="display:none;">
      <button type="button" data-testid="studio-switch-account-btn" onclick="document.getElementById('channel-list').style.display='block'">Switch account</button>
      <div id="channel-list" style="display:none;">
        <button type="button" data-testid="studio-switch-channel-item" data-channel-id="UC_MOCK_CH_A_001" data-channel-name="Channel Alpha Mock" data-channel-handle="@mockchannela" onclick="switchToChannel('UC_MOCK_CH_A_001')">Channel Alpha Mock (@mockchannela)</button>
        <button type="button" data-testid="studio-switch-channel-item" data-channel-id="UC_MOCK_CH_B_001" data-channel-name="Channel Beta Mock" data-channel-handle="@mockchannelb" onclick="switchToChannel('UC_MOCK_CH_B_001')">Channel Beta Mock (@mockchannelb)</button>
      </div>
    </div>
  </header>
  <script>
    async function switchToChannel(ucId) {{
      await fetch('/__switch_channel', {{
        method: 'POST',
        headers: {{ 'Content-Type': 'application/json' }},
        body: JSON.stringify({{ uc_id: ucId }})
      }});
      window.location.href = '/channel/' + ucId;
    }}
  </script>

  <section id="playlists-view" style="display:{playlists_display};">
    <h2>Channel Playlists</h2>
    <button type="button" data-testid="studio-new-playlist-button" onclick="openNewPlaylistModal()">New playlist</button>
    <div id="new-playlist-modal" style="display:none;">
      <label for="new-pl-title">Playlist title</label>
      <input id="new-pl-title" data-testid="studio-playlist-title-input" type="text" />
      <label for="new-pl-vis">Playlist visibility</label>
      <select id="new-pl-vis" data-testid="studio-playlist-visibility-select">
        <option value="public">Public</option>
        <option value="unlisted">Unlisted</option>
        <option value="private">Private</option>
      </select>
      <button type="button" data-testid="studio-playlist-create-confirm" onclick="createNewPlaylist()">Create</button>
    </div>
    <div id="studio-playlists-list"></div>
  </section>

  <section id="upload-modal" style="display:none;">
    <input type="file" data-testid="video-file-input" accept="video/*" onchange="onVideoSelected(this)" />
    <span data-testid="upload-progress-label">Waiting for file...</span>
    <a data-testid="studio-video-url" href="" style="display:none;"></a>

    <div id="step-details" style="display:none;">
      <label for="title-box">Title</label>
      <input id="title-box" data-testid="video-title-input" type="text" />

      <label for="desc-box">Description</label>
      <textarea id="desc-box" data-testid="video-description-input"></textarea>

      <input type="file" data-testid="thumbnail-file-input" accept="image/*" onchange="onThumbSelected(this)" />
      <img data-testid="thumbnail-preview" src="" style="display:none;" />

      <div>
        <label><input type="radio" name="audience" value="made_for_kids" data-testid="audience-made-for-kids" /> Yes, it's made for kids</label>
        <label><input type="radio" name="audience" value="not_made_for_kids" data-testid="audience-not-made-for-kids" /> No, it's not made for kids</label>
      </div>

      <button type="button" data-testid="show-more-button" onclick="toggleMoreOptions()">Show more</button>
      <div id="more-options" style="display:none;">
        <label for="tags-box">Tags</label>
        <input id="tags-box" data-testid="video-tags-input" type="text" />
      </div>

      <label for="pl-box">Playlist</label>
      <input id="pl-box" data-testid="video-playlist-input" type="text" />

      <button type="button" data-testid="next-step-button" onclick="nextStep()">Next</button>
    </div>

    <div id="step-elements" style="display:none;">
      <p>Video Elements Step</p>
      <div>
        <button type="button" data-testid="add-subtitles-button" onclick="openSubtitles()">Add subtitles</button>
        <div id="subtitles-panel" style="display:none;">
          <input type="file" data-testid="subtitle-file-input" accept=".srt" onchange="onSubtitleSelected(this)" />
          <label for="sub-lang">Subtitle language</label>
          <select id="sub-lang" data-testid="subtitle-language-select">
            <option value="">Auto</option>
            <option value="en">English</option>
            <option value="zh">Chinese</option>
            <option value="ms">Malay</option>
            <option value="es">Spanish</option>
            <option value="ja">Japanese</option>
            <option value="ko">Korean</option>
          </select>
          <button type="button" data-testid="subtitle-done-button" onclick="confirmSubtitle()">Done</button>
          <span data-testid="subtitle-saved-indicator" data-subtitle-saved="false" style="display:none;">Subtitles saved</span>
        </div>
      </div>
      <button type="button" data-testid="next-step-button" onclick="nextStep()">Next</button>
    </div>

    <div id="step-checks" style="display:none;">
      <p data-testid="checks-status-text">Checks complete. No issues found.</p>
      <button type="button" data-testid="next-step-button" onclick="nextStep()">Next</button>
    </div>

    <div id="step-visibility" style="display:none;">
      <label><input type="radio" name="vis" value="private" data-testid="visibility-private" onclick="selectVis('private')" /> Private</label>
      <label><input type="radio" name="vis" value="unlisted" data-testid="visibility-unlisted" onclick="selectVis('unlisted')" /> Unlisted</label>
      <label><input type="radio" name="vis" value="public" data-testid="visibility-public" onclick="selectVis('public')" /> Public</label>
      <label><input type="radio" name="vis" value="scheduled" data-testid="visibility-schedule" onclick="selectVis('scheduled')" /> Schedule</label>

      <div id="schedule-fields" style="display:none;">
        <label for="sdate">Schedule date</label>
        <input id="sdate" data-testid="schedule-date-input" type="text" />
        <label for="stime">Schedule time</label>
        <input id="stime" data-testid="schedule-time-input" type="text" />
      </div>

      <button type="button" data-testid="done-publish-button" onclick="finishPublish()">Publish / Save</button>
    </div>
  </section>

  <div data-testid="upload-confirmation-dialog" role="dialog" style="display:none;">
    <p id="confirm-text"></p>
    <a id="confirm-url" href=""></a>
  </div>

  <section id="content-list" data-is-videos="{str(is_videos_page).lower()}"></section>

  <script>
    const UC_ID = {json.dumps(ch_uc)};
    let currentStep = 0;
    let selectedVis = "private";
    let activeVideoId = "";
    let activeVideoUrl = "";
    let thumbUploaded = false;
    let subtitleFilename = "";
    let subtitleSaved = false;
    const serverVideos = {videos_json};
    const serverPlaylists = {playlists_json};

    function renderPlaylists() {{
      const list = document.getElementById("studio-playlists-list");
      list.innerHTML = "";
      for (const pl of serverPlaylists) {{
        const row = document.createElement("div");
        row.setAttribute("data-testid", "studio-playlist-row");
        row.setAttribute("data-playlist-id", pl.playlist_id || "");
        row.setAttribute("data-playlist-title", pl.title || "");
        row.setAttribute("data-playlist-visibility", pl.visibility || "public");
        row.textContent = (pl.title || "") + " (" + (pl.visibility || "public") + ")";
        list.appendChild(row);
      }}
    }}
    renderPlaylists();

    function openNewPlaylistModal() {{
      document.getElementById("new-playlist-modal").style.display = "block";
    }}

    async function createNewPlaylist() {{
      const title = document.getElementById("new-pl-title").value.trim();
      const visibility = document.getElementById("new-pl-vis").value;
      if (!title) return;
      const resp = await fetch("/api/create_playlist", {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify({{ uc_id: UC_ID, title: title, visibility: visibility }})
      }});
      const pl = await resp.json();
      serverPlaylists.push(pl);
      renderPlaylists();
      document.getElementById("new-playlist-modal").style.display = "none";
    }}

    function renderContentRows() {{
      const list = document.getElementById("content-list");
      list.innerHTML = "";
      for (const v of serverVideos) {{
        const row = document.createElement("div");
        row.setAttribute("data-testid", "content-video-row");
        row.setAttribute("data-video-id", v.video_id || "");
        row.setAttribute("data-video-title", v.title || "");
        row.setAttribute("data-video-visibility", v.visibility || "");
        row.setAttribute("data-video-schedule", v.schedule_text || "");

        const link = document.createElement("a");
        link.href = v.url || ("https://youtu.be/" + (v.video_id || ""));
        link.textContent = (v.title || v.video_id) + " (" + (v.visibility || "draft") + ")";
        row.appendChild(link);

        const editBtn = document.createElement("button");
        editBtn.type = "button";
        editBtn.setAttribute("data-testid", "edit-draft-button");
        editBtn.textContent = "Edit draft";
        editBtn.onclick = () => editExistingDraft(v);
        row.appendChild(editBtn);

        list.appendChild(row);
      }}
    }}
    renderContentRows();

    function editExistingDraft(v) {{
      activeVideoId = v.video_id || "";
      activeVideoUrl = v.url || ("https://youtu.be/" + activeVideoId);
      document.getElementById("upload-modal").style.display = "block";
      document.getElementById("step-details").style.display = "block";
      document.getElementById("step-elements").style.display = "none";
      document.getElementById("step-checks").style.display = "none";
      document.getElementById("step-visibility").style.display = "none";
      const urlEl = document.querySelector("[data-testid='studio-video-url']");
      urlEl.href = activeVideoUrl;
      urlEl.textContent = activeVideoUrl;
      urlEl.style.display = "inline";
      document.getElementById("title-box").value = v.title || "";
      currentStep = 1;
    }}

    function openUpload() {{
      thumbUploaded = false;
      subtitleFilename = "";
      subtitleSaved = false;
      document.getElementById("more-options").style.display = "none";
      document.getElementById("upload-modal").style.display = "block";
    }}

    function toggleMoreOptions() {{
      const el = document.getElementById("more-options");
      el.style.display = (el.style.display === "none") ? "block" : "none";
    }}

    async function onVideoSelected(input) {{
      if (!input.files || !input.files.length) return;
      const fname = input.files[0].name;
      const lbl = document.querySelector("[data-testid='upload-progress-label']");
      lbl.textContent = "Uploading 45%...";
      const resp = await fetch("/api/draft_created", {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify({{ uc_id: UC_ID, filename: fname }})
      }});
      const draft = await resp.json();
      activeVideoId = draft.video_id;
      activeVideoUrl = draft.url;
      serverVideos.unshift(draft);
      setTimeout(() => {{
        lbl.textContent = "Upload complete · Finished processing";
        const urlEl = document.querySelector("[data-testid='studio-video-url']");
        urlEl.href = activeVideoUrl;
        urlEl.textContent = activeVideoUrl;
        urlEl.style.display = "inline";
        document.getElementById("step-details").style.display = "block";
        currentStep = 1;
      }}, 150);
    }}

    function onThumbSelected(input) {{
      if (!input.files || !input.files.length) return;
      thumbUploaded = true;
      const img = document.querySelector("[data-testid='thumbnail-preview']");
      img.src = "data:image/png;base64,iVBORw0KGgo=";
      img.setAttribute("data-thumbnail-uploaded", "true");
      img.style.display = "block";
    }}

    function openSubtitles() {{
      document.getElementById("subtitles-panel").style.display = "block";
    }}

    function onSubtitleSelected(input) {{
      if (!input.files || !input.files.length) return;
      subtitleFilename = input.files[0].name;
      subtitleSaved = false;
    }}

    function confirmSubtitle() {{
      if (!subtitleFilename) return;
      subtitleSaved = true;
      const ind = document.querySelector("[data-testid='subtitle-saved-indicator']");
      ind.setAttribute("data-subtitle-saved", "true");
      ind.textContent = "Subtitles saved: " + subtitleFilename;
      ind.style.display = "inline";
    }}

    function nextStep() {{
      if (currentStep === 1) {{
        document.getElementById("step-details").style.display = "none";
        document.getElementById("step-elements").style.display = "block";
        currentStep = 2;
      }} else if (currentStep === 2) {{
        document.getElementById("step-elements").style.display = "none";
        document.getElementById("step-checks").style.display = "block";
        currentStep = 3;
      }} else if (currentStep === 3) {{
        document.getElementById("step-checks").style.display = "none";
        document.getElementById("step-visibility").style.display = "block";
        currentStep = 4;
      }}
    }}

    function selectVis(v) {{
      selectedVis = v;
      document.getElementById("schedule-fields").style.display = (v === "scheduled") ? "block" : "none";
    }}

    async function finishPublish() {{
      const title = document.getElementById("title-box").value;
      const description = document.getElementById("desc-box").value;
      const tags = document.getElementById("tags-box").value;
      const playlist = document.getElementById("pl-box").value;
      const audEl = document.querySelector("input[name='audience']:checked");
      const audience = audEl ? audEl.value : "";
      const subLang = document.getElementById("sub-lang").value;
      const sdate = document.getElementById("sdate").value;
      const stime = document.getElementById("stime").value;
      const schedText = sdate ? (sdate + " " + stime) : "";
      const resp = await fetch("/api/publish", {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify({{
          uc_id: UC_ID,
          video_id: activeVideoId,
          title: title,
          description: description,
          visibility: selectedVis,
          schedule_text: schedText,
          thumbnail_uploaded: thumbUploaded,
          audience: audience,
          tags: tags,
          playlist: playlist,
          subtitle_filename: subtitleFilename,
          subtitle_language: subLang,
          subtitle_saved: subtitleSaved
        }})
      }});
      const saved = await resp.json();
      activeVideoId = saved.video_id;
      activeVideoUrl = saved.url;
      const idx = serverVideos.findIndex(v => v.video_id === saved.video_id);
      if (idx >= 0) serverVideos[idx] = saved;
      else serverVideos.unshift(saved);
      renderContentRows();

      const dlg = document.querySelector("[data-testid='upload-confirmation-dialog']");
      document.getElementById("confirm-text").textContent =
        "Video saved (" + selectedVis + ")" + (schedText ? " for " + schedText : "");
      const link = document.getElementById("confirm-url");
      link.href = activeVideoUrl;
      link.textContent = activeVideoUrl;
      dlg.style.display = "block";
    }}
  </script>
</body>
</html>"""
