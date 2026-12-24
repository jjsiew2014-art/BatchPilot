"""Modules E, F, G, H, K, L — Complete Single Video Upload Orchestration Service."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel

from ytbs_workers.browser import (
    DEFAULT_UPLOAD_WINDOW_MODE,
    BrowserCrashedError,
    BrowserError,
    BrowserResourceManager,
    SecurityChallengeDetectedError,
    build_target_studio_url,
    normalize_window_mode,
    redact_sensitive_text,
)

from ..components import ThumbnailUploaderComponent, UploadProgressComponent
from ..pages import (
    AdSuitabilityPage,
    ChecksPage,
    ContentPage,
    MonetizationPage,
    StudioHomePage,
    UploadPage,
    VideoDetailsPage,
    VideoElementsPage,
    VisibilityPage,
)
from ..pages.base_page import ensure_page_active, wait_for_render_frame
from ..selectors import SelectorChangedError
from .identity_verifier import ChannelIdentityVerifier
from .subtitle_validator import validate_subtitle_file
from .thumbnail_validator import validate_thumbnail_file
from .verification_service import UploadVerificationResult, UploadVerificationService

logger = logging.getLogger(__name__)


class StudioUploadConfig(BaseModel):
    studio_base_url: str = "https://studio.youtube.com"
    headless: bool = False
    window_mode: str = DEFAULT_UPLOAD_WINDOW_MODE
    browser_channel: str = "auto"
    executable_path: str | None = None
    keep_browser_open_on_attention: bool = True
    close_browser_on_complete: bool = True
    progress_poll_interval_sec: float = 0.5
    upload_timeout_sec: float = 600.0
    diagnostics_dir: str = ""


class StudioUploadOutcome(BaseModel):
    task_id: str
    session_id: str
    final_stage: str
    verification: UploadVerificationResult | None = None
    youtube_video_id: str | None = None
    youtube_video_url: str | None = None
    summary: str
    error_code: str | None = None
    error_message: str | None = None


def convert_utc_to_studio_local_parts(
    utc_rfc3339: str,
    tz_name: str,
    *,
    fallback_offset_minutes: int | None = None,
) -> tuple[str, str]:
    """Convert UTC timestamp once into (YYYY-MM-DD, HH:MM) in target IANA timezone without double conversion."""
    dt = datetime.fromisoformat(utc_rfc3339.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    target_tz: Any
    try:
        target_tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        if fallback_offset_minutes is not None:
            target_tz = timezone(timedelta(minutes=fallback_offset_minutes))
        else:
            raise
    local_dt = dt.astimezone(target_tz)
    return (local_dt.strftime("%Y-%m-%d"), local_dt.strftime("%H:%M"))


class YouTubeStudioUploadService:
    """Executes one YouTube Studio upload task end-to-end while persisting every step in Rust Core."""

    def __init__(
        self,
        core_client: Any,
        resource_manager: BrowserResourceManager,
        *,
        config: StudioUploadConfig | None = None,
    ) -> None:
        self._core = core_client
        self._resources = resource_manager
        self._config = config or StudioUploadConfig()
        self._identity = ChannelIdentityVerifier()
        self._verifier = UploadVerificationService()

    async def execute_task(
        self,
        task_id: str,
        *,
        cancel_event: asyncio.Event | None = None,
        confirm_event: asyncio.Event | None = None,
        on_stage: Callable[[str, str, int | None], None] | None = None,
    ) -> StudioUploadOutcome:
        status_bundle = self._core.call("GET_UPLOAD_STATUS", {"task_id": task_id})
        task: dict[str, Any] = status_bundle["task"]
        channel_id = str(task["channel_id"])
        channel_name = str(task.get("channel_name") or "")
        channel_url = str(task.get("channel_url") or "")
        account_group = str(task.get("account_group") or "")
        profile_dir = str(task.get("profile_dir") or "")
        if not profile_dir:
            raise BrowserError(
                "PROFILE_NOT_CONFIGURED",
                f"Channel '{channel_name}' has no isolated browser profile configured.",
                channel_id=channel_id,
            )

        ch_settings = self._core.call("GET_CHANNEL_UPLOAD_SETTINGS", {"channel_id": channel_id})
        profile_info = self._core.call("GET_BROWSER_PROFILE_INFO", {"channel_id": channel_id})
        tz_name = str(task.get("scheduled_timezone") or "UTC")

        worker_owner = f"playwright-worker-{task_id[:8]}"
        start_res = self._core.call(
            "START_UPLOAD_TASK",
            {
                "task_id": task_id,
                "worker_owner": worker_owner,
                "adapter_name": "playwright_youtube_studio",
                "playwright_version": None,
            },
        )
        session_id = str(start_res["session"]["id"])
        known_video_id: str | None = task.get("youtube_video_id")
        known_video_url: str | None = task.get("youtube_video_url")

        def _stage(
            stage: str,
            msg: str,
            *,
            pct: int | None = None,
            indeterminate: bool = False,
            vid: str | None = None,
            vurl: str | None = None,
            err_code: str | None = None,
            err_msg: str | None = None,
            event_name: str | None = None,
        ) -> None:
            payload: dict[str, Any] = {
                "task_id": task_id,
                "stage": stage,
                "session_id": session_id,
                "progress_indeterminate": indeterminate,
                "message": redact_sensitive_text(msg),
            }
            if pct is not None:
                payload["progress_percent"] = pct
            if vid:
                payload["youtube_video_id"] = vid
            if vurl:
                payload["youtube_video_url"] = vurl
            if err_code:
                payload["error_code"] = err_code
            if err_msg:
                payload["error_message"] = redact_sensitive_text(err_msg)
            if event_name:
                payload["event_name"] = event_name
            self._core.call("UPDATE_UPLOAD_STAGE", payload)
            if on_stage is not None:
                on_stage(stage, msg, pct)

        def _check_cancel() -> None:
            if cancel_event is not None and cancel_event.is_set():
                raise asyncio.CancelledError("Upload task cancelled by user")

        page: Any = None
        close_after = self._config.close_browser_on_complete
        conf_mode = str(task.get("confirmation_mode") or "manual_confirmation")
        req_window_mode = normalize_window_mode(self._config.window_mode)
        if self._config.headless:
            effective_headless = True
            effective_window_mode = "background"
        elif req_window_mode == "background":
            if conf_mode == "manual_confirmation":
                logger.info(
                    "Task %s uses manual_confirmation; overriding background mode to visible_guarded so user can review before publishing.",
                    task_id,
                )
                effective_headless = False
                effective_window_mode = "visible_guarded"
            else:
                effective_headless = True
                effective_window_mode = "background"
        else:
            effective_headless = False
            effective_window_mode = req_window_mode

        target_studio_url = build_target_studio_url(
            self._config.studio_base_url,
            ch_settings.get("expected_youtube_channel_id")
            or profile_info.get("expected_youtube_channel_id")
            or profile_info.get("verified_channel_id"),
            channel_url,
        )

        async def _surface_visible_browser_for_attention() -> None:
            """If running silently in background mode, reopen visibly so the user can handle auth/2FA."""
            nonlocal page, close_after
            if (
                not effective_headless
                or self._config.headless
                or not self._config.keep_browser_open_on_attention
            ):
                return
            close_after = False
            try:
                bm_vis = self._resources.browser_manager
                await bm_vis.open_channel_context(
                    channel_id,
                    profile_dir,
                    headless=False,
                    window_mode="visible_guarded",
                    timezone_id=tz_name,
                    browser_channel=self._config.browser_channel,
                    executable_path=self._config.executable_path,
                    account_group=account_group,
                )
                page = await bm_vis.get_or_create_page(channel_id)
                if hasattr(bm_vis, "ensure_page_timezone"):
                    await bm_vis.ensure_page_timezone(channel_id, page, tz_name)
                await page.goto(target_studio_url, wait_until="domcontentloaded", timeout=30000)
                logger.info(
                    "Reopened browser visibly for channel %s so user can complete authentication or verification.",
                    channel_id,
                )
            except Exception as exc:
                logger.warning(
                    "Could not reopen visible browser for user attention on channel %s: %s",
                    channel_id,
                    redact_sensitive_text(str(exc)),
                )

        try:
            async with self._resources.acquire_upload_slot(
                channel_id, profile_dir=profile_dir, cancel_event=cancel_event
            ):
                _check_cancel()

                # 1. Pre-flight local file & thumbnail validation
                video_path = Path(str(task["video_file_path"]))
                if not video_path.is_file():
                    raise FileNotFoundError(f"Video file missing on disk: {video_path}")

                thumb_path_raw = task.get("thumbnail_file_path")
                thumb_required = ch_settings.get("thumbnail_policy") == "required"
                if thumb_path_raw:
                    tval = validate_thumbnail_file(thumb_path_raw)
                    if not tval.is_valid:
                        raise ValueError(
                            "Invalid thumbnail file: " + "; ".join(tval.issues)
                        )
                elif thumb_required:
                    raise ValueError(
                        f"Channel '{channel_name}' requires a custom thumbnail before uploading."
                    )

                # 2. Launch isolated persistent Chromium context with explicit timezone_id & system browser channel
                _stage("browser_starting", f"Launching isolated browser profile for '{channel_name}'")
                bm = self._resources.browser_manager
                sess_info = await bm.open_channel_context(
                    channel_id,
                    profile_dir,
                    headless=effective_headless,
                    window_mode=effective_window_mode,
                    timezone_id=tz_name,
                    browser_channel=self._config.browser_channel,
                    executable_path=self._config.executable_path,
                    account_group=account_group,
                )
                page = await bm.get_or_create_page(channel_id)
                if hasattr(bm, "ensure_page_timezone"):
                    await bm.ensure_page_timezone(channel_id, page, tz_name)
                _check_cancel()

                # 3. Live Channel Identity Verification (navigating directly to /channel/UC... or switching via Studio menu)
                _stage("authenticating", f"Verifying live YouTube Studio channel identity for '{channel_name}'")
                expected_uc_id = (
                    ch_settings.get("expected_youtube_channel_id")
                    or profile_info.get("expected_youtube_channel_id")
                    or profile_info.get("verified_channel_id")
                )
                target_studio_url = build_target_studio_url(
                    self._config.studio_base_url,
                    expected_uc_id,
                    channel_url,
                )
                id_res = await self._identity.verify_channel(
                    page,
                    internal_channel_id=channel_id,
                    expected_channel_name=channel_name,
                    expected_youtube_channel_id=expected_uc_id,
                    expected_youtube_handle=(
                        ch_settings.get("expected_youtube_channel_handle")
                        or profile_info.get("verified_channel_handle")
                    ),
                    channel_url=channel_url,
                    studio_url=target_studio_url,
                    navigate=True,
                )
                self._core.call(
                    "UPDATE_BROWSER_PROFILE_AUTH",
                    {
                        "channel_id": channel_id,
                        "auth_status": id_res.auth_status.value,
                        "verified_channel_id": id_res.observed_channel_id,
                        "verified_channel_name": id_res.observed_channel_name,
                        "verified_channel_handle": id_res.observed_channel_handle,
                        "auth_message": id_res.message,
                        "browser_version": sess_info.browser_version or None,
                        "playwright_version": sess_info.playwright_version or None,
                    },
                )
                if not id_res.verified:
                    close_after = not self._config.keep_browser_open_on_attention
                    await _surface_visible_browser_for_attention()
                    _stage(
                        "requires_attention",
                        id_res.message,
                        err_code=id_res.auth_status.value.upper(),
                        err_msg=id_res.message,
                        event_name="AUTHENTICATION_REQUIRED",
                    )
                    return StudioUploadOutcome(
                        task_id=task_id,
                        session_id=session_id,
                        final_stage="requires_attention",
                        summary=id_res.message,
                        error_code=id_res.auth_status.value.upper(),
                        error_message=id_res.message,
                    )

                _check_cancel()

                # 4. Upload local video file (skipped if resuming an already-captured YouTube Video ID draft)
                expected_title = str(task.get("title") or video_path.stem)
                expected_desc = str(task.get("description") or "")
                file_upload_done = False

                if known_video_id:
                    _stage(
                        "uploading",
                        f"Resuming existing YouTube Studio draft '{known_video_id}'",
                        indeterminate=True,
                        vid=known_video_id,
                        vurl=known_video_url,
                    )
                    draft_opened = await ContentPage(page, channel_id).open_draft_for_video(
                        target_studio_url,
                        video_id=known_video_id,
                        expected_title=expected_title,
                    )
                    if draft_opened:
                        file_upload_done = True
                    else:
                        # Draft was deleted or not found in Studio; navigate back and upload fresh
                        known_video_id = None
                        known_video_url = None
                        await StudioHomePage(page, channel_id).goto(target_studio_url)

                if not known_video_id:
                    home = StudioHomePage(page, channel_id)
                    await home.dismiss_post_publish_dialogs()
                    # Ensure clean Studio surface before opening next upload modal in a multi-video batch
                    try:
                        if await home.is_uploads_dialog_open():
                            await home.goto(target_studio_url)
                    except Exception:
                        pass
                    await home.open_upload_dialog()
                    _stage("uploading", f"Selecting local video file '{video_path.name}'", indeterminate=True)
                    up_page = UploadPage(page, channel_id)
                    await up_page.select_video_file(video_path)

                    # Monitor real observable upload progress
                    prog_comp = UploadProgressComponent(page, channel_id)
                    deadline = asyncio.get_running_loop().time() + self._config.upload_timeout_sec
                    while True:
                        _check_cancel()
                        obs = await prog_comp.read_progress()
                        if obs.error_text:
                            raise BrowserError(
                                "UPLOAD_ERROR_BANNER",
                                f"YouTube Studio reported an upload error: {obs.error_text}",
                                channel_id=channel_id,
                            )
                        vid_now, url_now = await up_page.read_video_url_and_id()
                        if vid_now:
                            known_video_id = vid_now
                            known_video_url = url_now or f"https://youtu.be/{vid_now}"
                        _stage(
                            "uploading",
                            obs.raw_text or "Uploading video file to YouTube Studio",
                            pct=obs.percent,
                            indeterminate=obs.indeterminate,
                            vid=known_video_id,
                            vurl=known_video_url,
                        )
                        if obs.upload_complete:
                            file_upload_done = True
                            break
                        if asyncio.get_running_loop().time() >= deadline:
                            raise TimeoutError("Timed out waiting for YouTube Studio upload completion")
                        await asyncio.sleep(self._config.progress_poll_interval_sec)

                # 5. Processing observation
                _check_cancel()
                _stage(
                    "processing",
                    "Observing YouTube processing status",
                    indeterminate=True,
                    vid=known_video_id,
                    vurl=known_video_url,
                )

                # 6. Populate Video Metadata (Title, approved Description, Audience, Tags, Playlist)
                _check_cancel()
                # If the user minimized the browser during a long video upload, silently restore it before DOM edits.
                await ensure_page_active(page, force=True)
                _stage(
                    "details_saving",
                    "Populating title, approved channel description, and video metadata",
                    vid=known_video_id,
                    vurl=known_video_url,
                    event_name="METADATA_SAVED",
                )
                details = VideoDetailsPage(page, channel_id)
                await details.set_title(expected_title)
                _check_cancel()
                await details.set_description(expected_desc)

                audience = str(
                    task.get("audience_setting")
                    or ch_settings.get("default_audience")
                    or "not_made_for_kids"
                ).strip()
                if audience not in ("made_for_kids", "not_made_for_kids"):
                    audience = "not_made_for_kids"
                await details.set_audience(audience)

                try:
                    tags = json.loads(str(task.get("tags_json") or "[]"))
                except Exception:
                    tags = []
                if isinstance(tags, list) and tags:
                    _check_cancel()
                    await details.set_tags([str(t) for t in tags])
                target_playlists: list[str] = []
                try:
                    raw_pls = json.loads(str(task.get("playlist_names_json") or "[]"))
                    if isinstance(raw_pls, list):
                        for p in raw_pls:
                            s = str(p or "").strip()
                            if s and s.lower() not in {x.lower() for x in target_playlists}:
                                target_playlists.append(s)
                except Exception:
                    target_playlists = []
                if not target_playlists and task.get("playlist_name"):
                    s = str(task["playlist_name"]).strip()
                    if s:
                        target_playlists.append(s)

                if target_playlists:
                    _check_cancel()
                    pl_id_by_title: dict[str, str] = {}
                    try:
                        ctx_pls = (
                            self._core.call("GET_CHANNEL_QUICK_CONTEXT", {"channel_id": channel_id}) or {}
                        ).get("playlists") or []
                        for p in ctx_pls:
                            t_low = str(p.get("title") or "").strip().lower()
                            pid = str(p.get("youtube_playlist_id") or "").strip()
                            if t_low and pid and t_low not in pl_id_by_title:
                                pl_id_by_title[t_low] = pid
                    except Exception:
                        pl_id_by_title = {}

                    resolved_pairs = [
                        (name, pl_id_by_title.get(name.lower()))
                        for name in target_playlists
                    ]
                    await details.set_playlists(resolved_pairs)
                    try:
                        self._core.call(
                            "UPSERT_CHANNEL_PLAYLISTS",
                            {
                                "channel_id": channel_id,
                                "playlists": [
                                    {
                                        "youtube_playlist_id": pid,
                                        "title": name,
                                        "visibility": "public",
                                        "source": "studio_created",
                                    }
                                    for name, pid in resolved_pairs
                                ],
                                "replace_synced": False,
                            },
                        )
                    except Exception:
                        pass

                _check_cancel()
                read_back_title = await details.read_title()
                read_back_desc = await details.read_description()
                metadata_confirmed = (
                    read_back_title.strip() == expected_title.strip()
                    and (not expected_desc.strip() or expected_desc.strip() in read_back_desc)
                )

                # 6b. Altered Content disclosure & Video Language (required by real Studio before adding SRT subtitles)
                altered_content_setting = str(task.get("altered_content") or "unset").strip().lower()
                altered_content_outcome = "unset"
                if altered_content_setting in ("yes", "no"):
                    _check_cancel()
                    altered_content_outcome = await details.set_altered_content(altered_content_setting)

                subtitle_enabled = bool(task.get("subtitle_enabled"))
                subtitle_path_raw = str(task.get("subtitle_file_path") or "").strip()
                subtitle_lang = str(task.get("subtitle_language") or "").strip()
                video_language_set = False
                if subtitle_enabled and subtitle_path_raw:
                    _check_cancel()
                    video_language_set = await details.set_video_language(subtitle_lang or "en")

                # 7. Upload Custom Thumbnail if configured (check actual Shorts control availability first)
                thumb_uploaded = False
                if thumb_path_raw:
                    _check_cancel()
                    thumb_comp = ThumbnailUploaderComponent(page, channel_id)
                    if await thumb_comp.is_shorts_thumbnail_disabled():
                        logger.info(
                            "YouTube Short thumbnail upload disabled for task %s — skipping custom thumbnail upload.",
                            task_id,
                        )
                        thumb_required = False
                        thumb_uploaded = False
                    else:
                        _stage(
                            "thumbnail_saving",
                            f"Uploading custom thumbnail '{Path(thumb_path_raw).name}'",
                            event_name="THUMBNAIL_SAVED",
                        )
                        try:
                            thumb_uploaded = await thumb_comp.upload_and_verify(thumb_path_raw)
                        except BrowserError:
                            if await thumb_comp.is_shorts_thumbnail_disabled():
                                logger.info(
                                    "YouTube Short thumbnail restriction detected for task %s — skipping custom thumbnail.",
                                    task_id,
                                )
                                thumb_required = False
                                thumb_uploaded = False
                            else:
                                raise
                        if thumb_required and not thumb_uploaded:
                            raise BrowserError(
                                "THUMBNAIL_UPLOAD_UNVERIFIED",
                                "Custom thumbnail upload could not be verified in YouTube Studio.",
                                channel_id=channel_id,
                            )

                # 8. State-driven wizard progression: Details -> (Monetization / Ad Suitability) -> Video Elements -> Checks -> Visibility
                _check_cancel()
                details_errs = await details.read_details_validation_errors()
                if details_errs:
                    try:
                        nxt_probe = await details.find("next_step_button", stage="details_saving", timeout_ms=1500)
                        if await details.is_locator_disabled(nxt_probe):
                            raise BrowserError(
                                "STUDIO_FORM_VALIDATION_ERROR",
                                "YouTube Studio Details validation error: " + "; ".join(details_errs),
                                channel_id=channel_id,
                            )
                    except BrowserError:
                        raise
                    except Exception:
                        pass

                async def _wait_step_transition(prev_step: str) -> None:
                    """Wait for Polymer wizard transition after clicking Next to avoid double-clicking."""
                    await wait_for_render_frame(page, frames=2, min_ms=150, timeout_ms=1200)
                    if not prev_step or prev_step == "unknown":
                        return
                    for _ in range(4):
                        try:
                            cur = await details.read_active_wizard_step()
                            if cur != prev_step:
                                return
                        except Exception:
                            return
                        await wait_for_render_frame(page, frames=1, min_ms=120, timeout_ms=600)

                prev_before_first_next = await details.read_active_wizard_step()
                await details.click_next()
                await _wait_step_transition(prev_before_first_next)

                elements_page = VideoElementsPage(page, channel_id)
                checks_page = ChecksPage(page, channel_id)
                monetization_page = MonetizationPage(page, channel_id)
                ad_suitability_page = AdSuitabilityPage(page, channel_id)

                subtitle_verified = False
                subtitle_attempted = False
                subtitle_note: str | None = None
                monetization_outcome: str | None = None
                ad_suitability_outcome: str | None = None
                checks_summary: str | None = None

                if subtitle_enabled and subtitle_path_raw:
                    sub_val = validate_subtitle_file(subtitle_path_raw)
                    if not sub_val.is_valid:
                        raise BrowserError(
                            "SUBTITLE_INVALID",
                            sub_val.error_message or f"Invalid subtitle file: {subtitle_path_raw}",
                            channel_id=channel_id,
                        )

                for _wizard_iter in range(8):
                    _check_cancel()
                    step_now = await details.read_active_wizard_step()
                    if step_now == "visibility":
                        break
                    if step_now == "details":
                        post_errs = await details.read_details_validation_errors()
                        if post_errs:
                            raise BrowserError(
                                "STUDIO_FORM_VALIDATION_ERROR",
                                "YouTube Studio Details validation error: " + "; ".join(post_errs),
                                channel_id=channel_id,
                            )
                        await details.click_next()
                        await _wait_step_transition("details")
                        continue
                    if step_now == "monetization":
                        monetization_outcome = await monetization_page.handle_monetization()
                        await details.click_next()
                        await _wait_step_transition("monetization")
                        continue
                    if step_now == "ad_suitability":
                        ad_suitability_outcome = await ad_suitability_page.handle_ad_suitability()
                        await details.click_next()
                        await _wait_step_transition("ad_suitability")
                        continue
                    if step_now == "video_elements":
                        if subtitle_enabled and subtitle_path_raw and not subtitle_attempted:
                            subtitle_attempted = True
                            if on_stage is not None:
                                on_stage(
                                    "thumbnail_saving" if thumb_path_raw else "details_saving",
                                    f"Uploading SRT subtitles '{Path(subtitle_path_raw).name}'",
                                    None,
                                )
                            subtitle_verified = await elements_page.upload_subtitle(
                                subtitle_path_raw, subtitle_lang
                            )
                            if not subtitle_verified:
                                subtitle_note = (
                                    "SRT subtitle upload did not produce DOM confirmation in YouTube Studio."
                                )
                        await elements_page.click_next()
                        await _wait_step_transition("video_elements")
                        continue
                    if step_now == "checks":
                        checks_summary = await checks_page.read_checks_summary()
                        await checks_page.click_next()
                        await _wait_step_transition("checks")
                        continue
                    # Unknown step fallback: stop if Visibility/done is visible, else click Next if enabled
                    vis_probe = page.locator(
                        "[data-testid='visibility-private'], [name='PRIVATE'], #schedule-radio-button, #done-button"
                    ).first
                    try:
                        if await vis_probe.count() > 0 and await vis_probe.is_visible():
                            break
                        nxt_unk = await details.find("next_step_button", stage="visibility_configuring", timeout_ms=1500)
                        if await details.is_locator_disabled(nxt_unk):
                            break
                        await details.safe_click(nxt_unk, timeout_ms=5000)
                        await _wait_step_transition("unknown")
                        continue
                    except Exception:
                        break

                # 9. Configure Visibility & Publishing Schedule
                _check_cancel()
                visibility = str(task.get("visibility") or "private").lower()
                _stage(
                    "visibility_configuring",
                    f"Configuring YouTube visibility '{visibility}'",
                    event_name="VISIBILITY_CONFIGURED",
                )
                vis_page = VisibilityPage(page, channel_id)
                sched_date_local: str | None = None
                sched_time_local: str | None = None
                effective_tz = tz_name
                page_tz_observed = ""
                fallback_offset_min: int | None = None
                studio_tz_hint = ""
                if visibility == "scheduled" and task.get("scheduled_publish_utc"):
                    sched_utc_raw = str(task["scheduled_publish_utc"])

                    async def _probe_page_tz(utc_ms_val: int) -> tuple[str, int | None]:
                        if not hasattr(page, "evaluate"):
                            return ("", None)
                        try:
                            tz_probe = await page.evaluate(
                                """(ms) => {
                                    const tz = (Intl.DateTimeFormat().resolvedOptions().timeZone || '').trim();
                                    const offsetMin = -new Date(ms).getTimezoneOffset();
                                    return { tz, offsetMin };
                                }""",
                                utc_ms_val,
                            )
                            if isinstance(tz_probe, dict):
                                p_tz = str(tz_probe.get("tz") or "").strip()
                                raw_off = tz_probe.get("offsetMin")
                                p_off = int(raw_off) if isinstance(raw_off, (int, float)) else None
                                return (p_tz, p_off)
                        except Exception:
                            pass
                        return ("", None)

                    try:
                        dt_utc = datetime.fromisoformat(sched_utc_raw.replace("Z", "+00:00"))
                        if dt_utc.tzinfo is None:
                            dt_utc = dt_utc.replace(tzinfo=timezone.utc)
                        utc_ms = int(dt_utc.timestamp() * 1000)

                        expected_offset_min: int | None = None
                        try:
                            exp_off = dt_utc.astimezone(ZoneInfo(tz_name)).utcoffset()
                            if exp_off is not None:
                                expected_offset_min = int(round(exp_off.total_seconds() / 60))
                        except (ZoneInfoNotFoundError, KeyError, ValueError):
                            expected_offset_min = None

                        page_tz_observed, fallback_offset_min = await _probe_page_tz(utc_ms)

                        def _tz_mismatch(obs_tz: str, obs_off: int | None) -> bool:
                            if expected_offset_min is not None and obs_off is not None:
                                return obs_off != expected_offset_min
                            return bool(obs_tz and obs_tz != tz_name)

                        if _tz_mismatch(page_tz_observed, fallback_offset_min) and hasattr(
                            bm, "ensure_page_timezone"
                        ):
                            await bm.ensure_page_timezone(channel_id, page, tz_name)
                            page_tz_observed, fallback_offset_min = await _probe_page_tz(utc_ms)

                        if _tz_mismatch(page_tz_observed, fallback_offset_min):
                            if page_tz_observed:
                                try:
                                    ZoneInfo(page_tz_observed)
                                    logger.warning(
                                        "Browser page timezone '%s' (offset=%s min) still differs from task scheduled_timezone '%s'; "
                                        "converting UTC schedule '%s' to browser timezone '%s' so YouTube Studio publishes at the exact intended instant.",
                                        page_tz_observed,
                                        fallback_offset_min,
                                        tz_name,
                                        sched_utc_raw,
                                        page_tz_observed,
                                    )
                                    effective_tz = page_tz_observed
                                except (ZoneInfoNotFoundError, KeyError, ValueError):
                                    if fallback_offset_min is not None:
                                        logger.warning(
                                            "Browser page timezone '%s' is not a valid ZoneInfo; falling back to observed UTC offset %+d min.",
                                            page_tz_observed,
                                            fallback_offset_min,
                                        )
                                        effective_tz = "__offset__"
                            elif fallback_offset_min is not None:
                                logger.warning(
                                    "Browser page timezone name empty; falling back to observed UTC offset %+d min.",
                                    fallback_offset_min,
                                )
                                effective_tz = "__offset__"
                    except Exception:
                        pass

                    sched_date_local, sched_time_local = convert_utc_to_studio_local_parts(
                        sched_utc_raw,
                        effective_tz,
                        fallback_offset_minutes=fallback_offset_min,
                    )
                    logger.info(
                        "Schedule resolution for task %s: utc='%s' task_tz='%s' page_tz='%s' offset_min=%s -> effective_tz='%s' studio_local='%s %s'",
                        task_id,
                        sched_utc_raw,
                        tz_name,
                        page_tz_observed or "unknown",
                        fallback_offset_min,
                        effective_tz,
                        sched_date_local,
                        sched_time_local,
                    )

                async def _apply_visibility_and_schedule() -> None:
                    await vis_page.select_visibility(visibility)
                    if visibility == "scheduled" and sched_date_local and sched_time_local:
                        await vis_page.set_schedule_local(sched_date_local, sched_time_local)
                        if bool(task.get("set_as_premiere")):
                            premiere_ok = await vis_page.set_schedule_premiere(True)
                            logger.info(
                                "Set as Premiere for task %s: checked=%s",
                                task_id,
                                premiere_ok,
                            )

                await _apply_visibility_and_schedule()
                studio_tz_corrected = False
                studio_tz_warning: str | None = None
                if visibility == "scheduled":
                    tz_target_off: int | None = None
                    try:
                        ref_dt = datetime.fromisoformat(
                            str(task.get("scheduled_publish_utc") or "").replace("Z", "+00:00")
                        )
                        if effective_tz == "__offset__":
                            tz_target_off = fallback_offset_min
                        else:
                            off_td = ref_dt.astimezone(ZoneInfo(effective_tz)).utcoffset()
                            if off_td is not None:
                                tz_target_off = int(round(off_td.total_seconds() / 60))
                    except Exception:
                        tz_target_off = fallback_offset_min
                    studio_tz_corrected, studio_tz_hint, studio_tz_warning = (
                        await vis_page.ensure_schedule_timezone(effective_tz, tz_target_off)
                    )
                _check_cancel()

                # 10. Honor Confirmation Mode (`manual_confirmation` vs `automated_after_explicit_opt_in`)
                conf_mode = str(task.get("confirmation_mode") or "manual_confirmation")
                if conf_mode == "manual_confirmation":
                    _stage(
                        "awaiting_confirmation",
                        "Paused before final Save/Publish for user confirmation (MANUAL_CONFIRMATION mode).",
                    )
                    if confirm_event is None:
                        close_after = False
                        return StudioUploadOutcome(
                            task_id=task_id,
                            session_id=session_id,
                            final_stage="awaiting_confirmation",
                            youtube_video_id=known_video_id,
                            youtube_video_url=known_video_url,
                            summary="Upload ready and paused at AWAITING_CONFIRMATION for manual user review.",
                        )
                    while not confirm_event.is_set():
                        _check_cancel()
                        await asyncio.sleep(0.1)

                # Click Save / Publish / Schedule (with one automatic draft recovery if modal closed early)
                publish_closed = False
                try:
                    publish_closed = await vis_page.click_done_or_publish(expected_visibility=visibility)
                except BrowserError as pub_exc:
                    if pub_exc.code == "PUBLISH_DIALOG_CLOSED_EARLY" and known_video_id:
                        reopened = await ContentPage(page, channel_id).open_draft_for_video(
                            target_studio_url,
                            video_id=known_video_id,
                            expected_title=expected_title,
                        )
                        if reopened:
                            await vis_page.advance_to_visibility_step()
                            await _apply_visibility_and_schedule()
                            publish_closed = await vis_page.click_done_or_publish(expected_visibility=visibility)
                        else:
                            raise
                    else:
                        raise

                # 11. Independent 5-Axis Upload Verification Engine
                _stage(
                    "verifying",
                    "Running 5-axis YouTube Studio upload verification",
                    event_name="UPLOAD_VERIFICATION_STARTED",
                )
                ver = await self._verifier.verify_upload(
                    page,
                    channel_id=channel_id,
                    expected_title=expected_title,
                    expected_visibility=visibility,
                    expected_schedule_date=sched_date_local,
                    expected_schedule_time=sched_time_local,
                    expected_schedule_timezone=effective_tz if visibility == "scheduled" else None,
                    file_upload_completed=file_upload_done,
                    metadata_confirmed=metadata_confirmed,
                    thumbnail_required=thumb_required,
                    thumbnail_uploaded=thumb_uploaded,
                    known_video_id=known_video_id,
                    known_video_url=known_video_url,
                    studio_url=target_studio_url,
                    publish_submitted_and_closed=publish_closed,
                )

                # If Studio still left the video as 'draft', re-open the draft once and complete Schedule/Publish
                if ver.observed_visibility == "draft" and (ver.observed_video_id or known_video_id):
                    draft_vid = ver.observed_video_id or known_video_id
                    reopened = await ContentPage(page, channel_id).open_draft_for_video(
                        target_studio_url,
                        video_id=draft_vid,
                        expected_title=expected_title,
                    )
                    if reopened:
                        await vis_page.advance_to_visibility_step()
                        await _apply_visibility_and_schedule()
                        if visibility == "scheduled":
                            studio_tz_hint = await vis_page.read_schedule_timezone_hint() or studio_tz_hint
                        publish_closed = await vis_page.click_done_or_publish(expected_visibility=visibility)
                        ver = await self._verifier.verify_upload(
                            page,
                            channel_id=channel_id,
                            expected_title=expected_title,
                            expected_visibility=visibility,
                            expected_schedule_date=sched_date_local,
                            expected_schedule_time=sched_time_local,
                            expected_schedule_timezone=effective_tz if visibility == "scheduled" else None,
                            file_upload_completed=file_upload_done,
                            metadata_confirmed=metadata_confirmed,
                            thumbnail_required=thumb_required,
                            thumbnail_uploaded=thumb_uploaded,
                            known_video_id=draft_vid,
                            known_video_url=ver.observed_video_url or known_video_url,
                            studio_url=target_studio_url,
                            publish_submitted_and_closed=publish_closed,
                        )

                await StudioHomePage(page, channel_id).dismiss_post_publish_dialogs()

                if subtitle_note:
                    ver.limitations.append(subtitle_note)
                if studio_tz_warning:
                    ver.limitations.append(studio_tz_warning)
                ver.details["subtitle_enabled"] = subtitle_enabled
                ver.details["subtitle_verified"] = subtitle_verified
                ver.details["subtitle_language"] = subtitle_lang
                ver.details["subtitle_file_path"] = subtitle_path_raw if subtitle_enabled else ""
                ver.details["video_language_set"] = video_language_set
                ver.details["altered_content"] = altered_content_outcome
                ver.details["monetization_step"] = monetization_outcome
                ver.details["ad_suitability_step"] = ad_suitability_outcome
                ver.details["checks_summary"] = checks_summary
                if visibility == "scheduled":
                    ver.details["schedule_timezone_audit"] = {
                        "task_scheduled_publish_utc": task.get("scheduled_publish_utc"),
                        "task_scheduled_timezone": tz_name,
                        "browser_page_timezone": page_tz_observed or None,
                        "browser_offset_minutes": fallback_offset_min,
                        "effective_timezone": effective_tz,
                        "studio_entered_date": sched_date_local,
                        "studio_entered_time": sched_time_local,
                        "studio_observed_timezone": studio_tz_hint or None,
                        "studio_timezone_corrected": studio_tz_corrected,
                    }

                rec_res = self._core.call(
                    "RECORD_UPLOAD_VERIFICATION",
                    {
                        "task_id": task_id,
                        "session_id": session_id,
                        "overall_status": ver.overall_status,
                        "file_upload_verified": ver.file_upload_verified,
                        "video_record_verified": ver.video_record_verified,
                        "metadata_verified": ver.metadata_verified,
                        "thumbnail_verified": ver.thumbnail_verified,
                        "visibility_verified": ver.visibility_verified,
                        "schedule_verified": ver.schedule_verified,
                        "subtitle_verified": subtitle_verified,
                        "observed_video_id": ver.observed_video_id,
                        "observed_video_url": ver.observed_video_url,
                        "observed_title": ver.observed_title,
                        "observed_visibility": ver.observed_visibility,
                        "observed_schedule_text": ver.observed_schedule_text,
                        "limitations": ver.limitations,
                        "details_json": json.dumps(ver.details),
                    },
                )
                final_task = rec_res["task"]
                return StudioUploadOutcome(
                    task_id=task_id,
                    session_id=session_id,
                    final_stage=str(final_task["upload_stage"]),
                    verification=ver,
                    youtube_video_id=ver.observed_video_id,
                    youtube_video_url=ver.observed_video_url,
                    summary=f"Upload finished with verification '{ver.overall_status}' (Video ID: {ver.observed_video_id or 'N/A'}).",
                )

        except asyncio.CancelledError:
            _stage(
                "cancelled",
                "Upload cancelled safely by user",
                err_code="USER_CANCELLED",
                err_msg="Cancelled by user",
            )
            return StudioUploadOutcome(
                task_id=task_id,
                session_id=session_id,
                final_stage="cancelled",
                youtube_video_id=known_video_id,
                youtube_video_url=known_video_url,
                summary="Upload task cancelled safely.",
                error_code="USER_CANCELLED",
                error_message="Cancelled by user",
            )
        except (SecurityChallengeDetectedError, SelectorChangedError) as exc:
            close_after = not self._config.keep_browser_open_on_attention
            await self._save_diagnostic(task_id, session_id, channel_id, page, "requires_attention", str(exc))
            if isinstance(exc, SecurityChallengeDetectedError):
                await _surface_visible_browser_for_attention()
            code = (
                exc.code
                if isinstance(exc, SecurityChallengeDetectedError)
                else "STUDIO_SELECTOR_CHANGED"
            )
            ev = (
                "AUTHENTICATION_REQUIRED"
                if isinstance(exc, SecurityChallengeDetectedError)
                else "UPLOAD_REQUIRES_ATTENTION"
            )
            _stage(
                "requires_attention",
                str(exc),
                err_code=code,
                err_msg=str(exc),
                vid=known_video_id,
                vurl=known_video_url,
                event_name=ev,
            )
            return StudioUploadOutcome(
                task_id=task_id,
                session_id=session_id,
                final_stage="requires_attention",
                youtube_video_id=known_video_id,
                youtube_video_url=known_video_url,
                summary=str(exc),
                error_code=code,
                error_message=str(exc),
            )
        except BrowserCrashedError as exc:
            _stage(
                "requires_attention",
                exc.message,
                err_code=exc.code,
                err_msg=exc.message,
                vid=known_video_id,
                vurl=known_video_url,
                event_name="BROWSER_CRASHED",
            )
            return StudioUploadOutcome(
                task_id=task_id,
                session_id=session_id,
                final_stage="requires_attention",
                youtube_video_id=known_video_id,
                youtube_video_url=known_video_url,
                summary=exc.message,
                error_code=exc.code,
                error_message=exc.message,
            )
        except BrowserError as exc:
            if cancel_event is not None and cancel_event.is_set():
                _stage(
                    "cancelled",
                    "Upload cancelled safely by user",
                    err_code="USER_CANCELLED",
                    err_msg="Cancelled by user",
                )
                return StudioUploadOutcome(
                    task_id=task_id,
                    session_id=session_id,
                    final_stage="cancelled",
                    youtube_video_id=known_video_id,
                    youtube_video_url=known_video_url,
                    summary="Upload task cancelled safely.",
                    error_code="USER_CANCELLED",
                    error_message="Cancelled by user",
                )
            if exc.code.endswith("_REQUIRES_ATTENTION"):
                close_after = not self._config.keep_browser_open_on_attention
                await self._save_diagnostic(task_id, session_id, channel_id, page, "requires_attention", str(exc))
                _stage(
                    "requires_attention",
                    str(exc),
                    err_code=exc.code,
                    err_msg=str(exc),
                    vid=known_video_id,
                    vurl=known_video_url,
                    event_name="UPLOAD_REQUIRES_ATTENTION",
                )
                return StudioUploadOutcome(
                    task_id=task_id,
                    session_id=session_id,
                    final_stage="requires_attention",
                    youtube_video_id=known_video_id,
                    youtube_video_url=known_video_url,
                    summary=str(exc),
                    error_code=exc.code,
                    error_message=str(exc),
                )
            await self._save_diagnostic(task_id, session_id, channel_id, page, "failed", str(exc))
            err_msg = redact_sensitive_text(str(exc))
            _stage(
                "failed",
                f"Upload failed: {err_msg}",
                err_code=exc.code,
                err_msg=err_msg,
                vid=known_video_id,
                vurl=known_video_url,
                event_name="UPLOAD_FAILED",
            )
            return StudioUploadOutcome(
                task_id=task_id,
                session_id=session_id,
                final_stage="failed",
                youtube_video_id=known_video_id,
                youtube_video_url=known_video_url,
                summary=f"Upload failed: {err_msg}",
                error_code=exc.code,
                error_message=err_msg,
            )
        except Exception as exc:
            if cancel_event is not None and cancel_event.is_set():
                _stage(
                    "cancelled",
                    "Upload cancelled safely by user",
                    err_code="USER_CANCELLED",
                    err_msg="Cancelled by user",
                )
                return StudioUploadOutcome(
                    task_id=task_id,
                    session_id=session_id,
                    final_stage="cancelled",
                    youtube_video_id=known_video_id,
                    youtube_video_url=known_video_url,
                    summary="Upload task cancelled safely.",
                    error_code="USER_CANCELLED",
                    error_message="Cancelled by user",
                )
            await self._save_diagnostic(task_id, session_id, channel_id, page, "failed", str(exc))
            err_code = getattr(exc, "code", type(exc).__name__.upper())
            err_msg = redact_sensitive_text(str(exc))
            _stage(
                "failed",
                f"Upload failed: {err_msg}",
                err_code=err_code,
                err_msg=err_msg,
                vid=known_video_id,
                vurl=known_video_url,
                event_name="UPLOAD_FAILED",
            )
            return StudioUploadOutcome(
                task_id=task_id,
                session_id=session_id,
                final_stage="failed",
                youtube_video_id=known_video_id,
                youtube_video_url=known_video_url,
                summary=f"Upload failed: {err_msg}",
                error_code=err_code,
                error_message=err_msg,
            )
        finally:
            try:
                self._core.call(
                    "RELEASE_UPLOAD_LOCK",
                    {"task_id": task_id, "worker_owner": worker_owner},
                )
            except Exception:
                pass
            if close_after:
                try:
                    await self._resources.browser_manager.close_channel_context(channel_id)
                except Exception:
                    pass

    async def _save_diagnostic(
        self,
        task_id: str,
        session_id: str,
        channel_id: str,
        page: Any,
        stage: str,
        note: str,
    ) -> None:
        if page is None or not self._config.diagnostics_dir:
            return
        try:
            shot = await self._resources.browser_manager.capture_diagnostic_screenshot(
                channel_id, page, self._config.diagnostics_dir, stage
            )
            if shot is not None:
                self._core.call(
                    "RECORD_UPLOAD_ARTIFACT",
                    {
                        "task_id": task_id,
                        "session_id": session_id,
                        "artifact_type": "screenshot",
                        "file_path": str(shot),
                        "stage": stage,
                        "note": redact_sensitive_text(note)[:400],
                    },
                )
        except Exception:
            pass
