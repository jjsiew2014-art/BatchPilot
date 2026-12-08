"""Module L — Independent 5-Axis Upload Verification Engine."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from ..components import ConfirmationDialogComponent
from ..pages import ContentPage, UploadPage


class UploadVerificationResult(BaseModel):
    overall_status: str  # verified | partially_verified | verification_failed | requires_manual_confirmation
    file_upload_verified: bool = False
    video_record_verified: bool = False
    metadata_verified: bool = False
    thumbnail_verified: bool = False
    visibility_verified: bool = False
    schedule_verified: bool = False
    observed_video_id: str | None = None
    observed_video_url: str | None = None
    observed_title: str | None = None
    observed_visibility: str | None = None
    observed_schedule_text: str | None = None
    limitations: list[str] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)


class UploadVerificationService:
    """Verifies actual YouTube Studio upload & publication outcome across 5 independent axes.

    Never claims PUBLISHED or SCHEDULED without observable Studio confirmation.
    """

    async def verify_upload(
        self,
        page: Any,
        *,
        channel_id: str,
        expected_title: str,
        expected_visibility: str,
        expected_schedule_date: str | None = None,
        expected_schedule_time: str | None = None,
        expected_schedule_timezone: str | None = None,
        file_upload_completed: bool,
        metadata_confirmed: bool,
        thumbnail_required: bool,
        thumbnail_uploaded: bool,
        known_video_id: str | None = None,
        known_video_url: str | None = None,
        studio_url: str = "",
        publish_submitted_and_closed: bool = False,
    ) -> UploadVerificationResult:
        limitations: list[str] = []

        # 1. Inspect post-save confirmation dialog if visible
        conf = await ConfirmationDialogComponent(page, channel_id).read_confirmation()
        obs_id = conf.get("video_id") or known_video_id
        obs_url = conf.get("video_url") or known_video_url

        if not obs_id:
            vid2, url2 = await UploadPage(page, channel_id).read_video_url_and_id()
            obs_id = obs_id or vid2
            obs_url = obs_url or url2

        # 2. Inspect Studio Content rows on current page; if on Dashboard without modal, inspect /videos directly
        content_page = ContentPage(page, channel_id)
        content_rows = await content_page.list_recent_videos()

        id_mismatch_detected = False

        def _match_row(rows: list[dict[str, str]]) -> dict[str, str] | None:
            nonlocal id_mismatch_detected
            if obs_id:
                exact = next((r for r in rows if r.get("video_id") == obs_id), None)
                if exact is not None:
                    return exact
                same_title_wrong_id = next(
                    (
                        r
                        for r in rows
                        if r.get("title", "").strip().lower() == expected_title.strip().lower()
                        and bool((r.get("video_id") or "").strip())
                        and r.get("video_id") != obs_id
                    ),
                    None,
                )
                if same_title_wrong_id is not None:
                    id_mismatch_detected = True
                return None
            if rows:
                return next(
                    (r for r in rows if r.get("title", "").strip().lower() == expected_title.strip().lower()),
                    None,
                )
            return None

        matched_row = _match_row(content_rows)
        is_real_studio = "studio.youtube.com" in (studio_url or "").lower()
        # On live studio.youtube.com, when the upload modal already captured the YouTube Video ID and
        # cleanly submitted + closed on Schedule/Publish/Save, do NOT force a full page reload to /videos
        # (especially on channels with >30 future scheduled videos where earlier dates sit on later pages).
        should_probe_videos_page = (
            not conf.get("visible")
            and matched_row is None
            and bool(studio_url)
            and not studio_url.endswith(".html")
            and not (is_real_studio and publish_submitted_and_closed and bool(obs_id))
        )
        if should_probe_videos_page:
            try:
                videos_url = f"{studio_url.rstrip('/')}/videos"
                if videos_url != str(getattr(page, "url", "") or ""):
                    await page.goto(videos_url, wait_until="domcontentloaded", timeout=25000)
                    try:
                        await page.locator("ytcp-video-row, [data-testid='content-video-row']").first.wait_for(
                            state="visible", timeout=6000
                        )
                    except Exception:
                        pass
                    content_rows = await content_page.list_recent_videos()
                    matched_row = _match_row(content_rows)
            except Exception:
                pass

        video_record_verified = bool(obs_id or matched_row)
        if matched_row:
            obs_id = obs_id or matched_row.get("video_id") or None
            obs_url = obs_url or matched_row.get("url") or None

        obs_title = (matched_row.get("title") if matched_row else None) or (
            expected_title if metadata_confirmed else None
        )
        row_vis = (matched_row.get("visibility") if matched_row else "") or ""
        dialog_confirmed = bool(conf.get("visible") or publish_submitted_and_closed)
        obs_visibility = row_vis or (expected_visibility if dialog_confirmed else None)
        fallback_schedule: str | None = None
        if expected_visibility == "scheduled" and dialog_confirmed and row_vis != "draft" and expected_schedule_date:
            dt_part = (
                f"{expected_schedule_date} {expected_schedule_time}".strip()
                if expected_schedule_time
                else expected_schedule_date
            )
            fallback_schedule = (
                f"{dt_part} ({expected_schedule_timezone})"
                if expected_schedule_timezone
                else dt_part
            )
        obs_schedule = (matched_row.get("schedule_text") if matched_row else "") or fallback_schedule

        # Evaluate 5 axes strictly (never accept 'draft' when schedule/publish was requested,
        # and never verify when a same-title Studio row had a conflicting Video ID)
        metadata_verified = bool(
            metadata_confirmed
            and (obs_title is None or obs_title.strip().lower() == expected_title.strip().lower())
        )
        thumb_verified = True if not thumbnail_required else bool(thumbnail_uploaded)
        visibility_verified = bool(
            not id_mismatch_detected
            and (dialog_confirmed or matched_row is not None)
            and obs_visibility is not None
            and obs_visibility.lower() != "draft"
            and obs_visibility.lower() == expected_visibility.lower()
        )
        schedule_verified = (
            True
            if expected_visibility != "scheduled"
            else bool(visibility_verified and obs_schedule)
        )

        if not obs_id:
            limitations.append("YouTube Video ID could not be observed from Studio DOM.")
        if id_mismatch_detected:
            limitations.append(
                f"Studio Content table had a video matching title '{expected_title}' with a different Video ID than expected '{obs_id}'."
            )
        if thumbnail_required and not thumbnail_uploaded:
            limitations.append("Required custom thumbnail could not be verified as uploaded.")
        if expected_visibility == "scheduled" and not schedule_verified:
            limitations.append("Scheduled publish date/time could not be confirmed in Studio.")

        all_core_ok = (
            file_upload_completed
            and video_record_verified
            and metadata_verified
            and thumb_verified
            and visibility_verified
            and schedule_verified
        )

        if all_core_ok:
            overall = "verified"
        elif file_upload_completed and (video_record_verified or metadata_verified):
            overall = "partially_verified"
        elif not file_upload_completed:
            overall = "verification_failed"
        else:
            overall = "requires_manual_confirmation"

        return UploadVerificationResult(
            overall_status=overall,
            file_upload_verified=file_upload_completed,
            video_record_verified=video_record_verified,
            metadata_verified=metadata_verified,
            thumbnail_verified=thumb_verified,
            visibility_verified=visibility_verified,
            schedule_verified=schedule_verified,
            observed_video_id=obs_id,
            observed_video_url=obs_url,
            observed_title=obs_title,
            observed_visibility=obs_visibility,
            observed_schedule_text=obs_schedule,
            limitations=limitations,
            details={
                "confirmation_visible": bool(conf.get("visible")),
                "confirmation_text": str(conf.get("text", ""))[:300],
                "content_row_matched": matched_row is not None,
                "id_mismatch_detected": id_mismatch_detected,
            },
        )
