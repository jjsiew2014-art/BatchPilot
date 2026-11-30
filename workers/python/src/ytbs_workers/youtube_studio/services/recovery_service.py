"""Module K & Phase 5 — Pre-retry Remote Studio Inspection & Recovery Service."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from ..pages import ContentPage


class RemoteRecoveryCheckResult(BaseModel):
    found_existing_video: bool
    reliable_match: bool = False
    uncertain_remote_match: bool = False
    requires_manual_attention: bool = False
    matched_video_id: str | None = None
    matched_video_url: str | None = None
    matched_title: str | None = None
    matched_visibility: str | None = None
    safe_to_fresh_upload: bool = False
    message: str


class UploadRecoveryService:
    """Inspects recent YouTube Studio Content before retrying an uncertain interrupted upload.

    Safety policy:
    - Never identifies a remote upload using filename alone.
    - Treats only an exact known YouTube Video ID match as reliable.
    - Flags non-ID matches (e.g., matching title without confirmed Video ID) as uncertain,
      blocking automatic fresh uploads and requesting manual operator intervention.
    """

    async def inspect_remote_content(
        self,
        page: Any,
        *,
        channel_id: str,
        expected_title: str,
        known_video_id: str | None = None,
    ) -> RemoteRecoveryCheckResult:
        rows = await ContentPage(page, channel_id).list_recent_videos()
        if known_video_id:
            by_id = next((r for r in rows if r.get("video_id") == known_video_id), None)
            if by_id:
                return RemoteRecoveryCheckResult(
                    found_existing_video=True,
                    reliable_match=True,
                    uncertain_remote_match=False,
                    requires_manual_attention=False,
                    matched_video_id=by_id.get("video_id"),
                    matched_video_url=by_id.get("url"),
                    matched_title=by_id.get("title"),
                    matched_visibility=by_id.get("visibility"),
                    safe_to_fresh_upload=False,
                    message=(
                        f"Confirmed existing remote video '{known_video_id}' in Studio Content; "
                        "safe to resume metadata/visibility/verification without re-uploading."
                    ),
                )

        # Never rely on filename alone; only warn on exact expected video title match as UNCERTAIN
        norm_title = expected_title.strip().lower()
        if norm_title:
            by_title = next(
                (r for r in rows if r.get("title", "").strip().lower() == norm_title),
                None,
            )
            if by_title:
                mvid = (by_title.get("video_id") or "").strip() or None
                return RemoteRecoveryCheckResult(
                    found_existing_video=True,
                    reliable_match=False,
                    uncertain_remote_match=True,
                    requires_manual_attention=True,
                    matched_video_id=mvid,
                    matched_video_url=by_title.get("url") or None,
                    matched_title=by_title.get("title"),
                    matched_visibility=by_title.get("visibility"),
                    safe_to_fresh_upload=False,
                    message=(
                        f"Found unconfirmed title match '{by_title.get('title')}' in Studio Content "
                        f"(ID: {mvid or 'unconfirmed'}). Manual verification required before resuming or retrying."
                    ),
                )

        return RemoteRecoveryCheckResult(
            found_existing_video=False,
            reliable_match=False,
            uncertain_remote_match=False,
            requires_manual_attention=False,
            safe_to_fresh_upload=True,
            message="No matching remote draft or video observed in recent Studio Content.",
        )
