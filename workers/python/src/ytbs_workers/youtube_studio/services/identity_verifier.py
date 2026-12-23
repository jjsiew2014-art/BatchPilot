"""Module D — Live Channel Identity Verification Service."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from ytbs_workers.browser import (
    BrowserAuthStatus,
    SecurityChallengeDetectedError,
    build_target_studio_url,
    extract_expected_channel_id,
)

from ..pages import StudioHomePage
from ..pages.studio_home_page import (
    build_public_channel_about_url,
    merge_channel_metadata,
)


class ChannelIdentityResult(BaseModel):
    verified: bool
    auth_status: BrowserAuthStatus
    observed_channel_id: str | None = None
    observed_channel_name: str | None = None
    observed_channel_handle: str | None = None
    observed_avatar_url: str | None = None
    observed_subscriber_count: int | None = None
    observed_video_count: int | None = None
    observed_total_views: int | None = None
    observed_channel_description: str | None = None
    message: str


class ChannelIdentityVerifier:
    """Verifies observable YouTube Studio channel identity before ANY upload or file selection.

    - Supports automatic switching between channels under the same Google account:
      first via direct `/channel/UC...` URL, and falling back to Studio top-right
      Avatar -> Switch account menu when needed.
    - Never assumes profile folder name == signed-in YouTube channel.
    - Stops immediately on login wall, 2FA/CAPTCHA, missing identity, or unresolvable mismatch.
    """

    @staticmethod
    def _evaluate_match(
        info: dict[str, str | None],
        *,
        expected_channel_name: str,
        resolved_expected_id: str | None,
        expected_youtube_handle: str | None,
    ) -> ChannelIdentityResult | None:
        obs_id = (info.get("channel_id") or "").strip() or None
        obs_name = (info.get("channel_name") or "").strip() or None
        obs_handle = (info.get("channel_handle") or "").strip() or None

        if not obs_id and not obs_name:
            return ChannelIdentityResult(
                verified=False,
                auth_status=BrowserAuthStatus.LOGIN_UNKNOWN,
                message=(
                    "YouTube Studio loaded without observable channel identity. "
                    "Sign in manually and verify the active channel before uploading."
                ),
            )

        # 1. Strongest check: expected YouTube channel ID (UC...)
        if resolved_expected_id and resolved_expected_id.strip():
            if not obs_id or obs_id.lower() != resolved_expected_id.strip().lower():
                return ChannelIdentityResult(
                    verified=False,
                    auth_status=BrowserAuthStatus.CHANNEL_MISMATCH,
                    observed_channel_id=obs_id,
                    observed_channel_name=obs_name,
                    observed_channel_handle=obs_handle,
                    message=(
                        f"Channel ID mismatch: expected '{resolved_expected_id}', "
                        f"but browser profile is signed into '{obs_id or obs_name}'."
                    ),
                )

        # 2. Handle check if configured
        if expected_youtube_handle and expected_youtube_handle.strip() and obs_handle:
            exp_h = expected_youtube_handle.strip().lstrip("@").lower()
            cur_h = obs_handle.strip().lstrip("@").lower()
            if exp_h != cur_h:
                return ChannelIdentityResult(
                    verified=False,
                    auth_status=BrowserAuthStatus.CHANNEL_MISMATCH,
                    observed_channel_id=obs_id,
                    observed_channel_name=obs_name,
                    observed_channel_handle=obs_handle,
                    message=(
                        f"Channel handle mismatch: expected '@{exp_h}', "
                        f"but browser profile is signed into '@{cur_h}'."
                    ),
                )

        # 3. Fallback name match when no external ID/handle was bound yet
        if (
            not resolved_expected_id
            and not expected_youtube_handle
            and obs_name
            and expected_channel_name.strip()
            and obs_name.strip().lower() != expected_channel_name.strip().lower()
        ):
            return ChannelIdentityResult(
                verified=False,
                auth_status=BrowserAuthStatus.CHANNEL_MISMATCH,
                observed_channel_id=obs_id,
                observed_channel_name=obs_name,
                observed_channel_handle=obs_handle,
                message=(
                    f"Observed Studio channel '{obs_name}' does not match configured channel "
                    f"'{expected_channel_name}'. Confirm channel identity or switch channel manually."
                ),
            )

        return None

    async def verify_channel(
        self,
        page: Any,
        *,
        internal_channel_id: str,
        expected_channel_name: str,
        expected_youtube_channel_id: str | None = None,
        expected_youtube_handle: str | None = None,
        channel_url: str | None = None,
        studio_url: str = "https://studio.youtube.com",
        navigate: bool = True,
    ) -> ChannelIdentityResult:
        resolved_expected_id = extract_expected_channel_id(
            expected_youtube_channel_id, channel_url
        )
        target_studio_url = build_target_studio_url(
            studio_url, resolved_expected_id, channel_url
        )
        home = StudioHomePage(page, internal_channel_id)
        try:
            if navigate:
                await home.goto(target_studio_url)
            info = await home.read_observable_channel_identity()

            mismatch = self._evaluate_match(
                info,
                expected_channel_name=expected_channel_name,
                resolved_expected_id=resolved_expected_id,
                expected_youtube_handle=expected_youtube_handle,
            )
            if mismatch is not None and mismatch.auth_status == BrowserAuthStatus.CHANNEL_MISMATCH:
                # Attempt 1: direct /channel/UC... URL switch if not already on that URL
                if (
                    resolved_expected_id
                    and not str(getattr(page, "url", "") or "").lower().endswith(
                        f"/channel/{resolved_expected_id.lower()}"
                    )
                    and "/channel/" in target_studio_url
                ):
                    await home.goto(target_studio_url)
                    info = await home.read_observable_channel_identity()
                    mismatch = self._evaluate_match(
                        info,
                        expected_channel_name=expected_channel_name,
                        resolved_expected_id=resolved_expected_id,
                        expected_youtube_handle=expected_youtube_handle,
                    )

            if mismatch is not None and mismatch.auth_status == BrowserAuthStatus.CHANNEL_MISMATCH:
                # Attempt 2: click YouTube Studio top-right Avatar -> Switch account -> target channel
                switched = await home.switch_channel_via_menu(
                    expected_channel_id=resolved_expected_id,
                    expected_channel_name=expected_channel_name,
                    expected_channel_handle=expected_youtube_handle,
                )
                if switched:
                    info = await home.read_observable_channel_identity()
                    mismatch = self._evaluate_match(
                        info,
                        expected_channel_name=expected_channel_name,
                        resolved_expected_id=resolved_expected_id,
                        expected_youtube_handle=expected_youtube_handle,
                    )
        except SecurityChallengeDetectedError as exc:
            return ChannelIdentityResult(
                verified=False,
                auth_status=BrowserAuthStatus.SESSION_EXPIRED,
                message=f"Authentication or security verification required: {exc.message}",
            )
        except Exception as exc:
            return ChannelIdentityResult(
                verified=False,
                auth_status=BrowserAuthStatus.REQUIRES_USER_ATTENTION,
                message=f"Could not inspect YouTube Studio identity: {exc}",
            )

        if mismatch is not None:
            return mismatch

        obs_id = (info.get("channel_id") or "").strip() or None
        obs_name = (info.get("channel_name") or "").strip() or None
        obs_handle = (info.get("channel_handle") or "").strip() or None
        meta: dict[str, Any] = {}
        try:
            meta = await home.read_observable_channel_metadata()
        except Exception:
            meta = {}
        if any(
            meta.get(k) is None
            for k in ("subscriber_count", "video_count", "total_views", "avatar_url", "channel_description")
        ):
            about_url = build_public_channel_about_url(
                channel_id=obs_id or resolved_expected_id,
                channel_handle=obs_handle or expected_youtube_handle,
                channel_url=channel_url,
            )
            if about_url:
                try:
                    about_meta = await home.read_public_channel_about_metadata(about_url)
                    meta = merge_channel_metadata(meta, about_meta)
                except Exception:
                    pass
        return ChannelIdentityResult(
            verified=True,
            auth_status=BrowserAuthStatus.AUTHENTICATED,
            observed_channel_id=obs_id,
            observed_channel_name=obs_name,
            observed_channel_handle=obs_handle,
            observed_avatar_url=meta.get("avatar_url"),
            observed_subscriber_count=meta.get("subscriber_count"),
            observed_video_count=meta.get("video_count"),
            observed_total_views=meta.get("total_views"),
            observed_channel_description=meta.get("channel_description"),
            message=f"Verified YouTube Studio channel: {obs_name or obs_id}",
        )
