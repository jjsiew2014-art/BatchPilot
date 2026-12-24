"""Semantic selector compatibility layer for YouTube Studio automation.

Prefers accessible locators (role, label, text) with scoped fallbacks.
When no selector matches, raises `SelectorChangedError` so callers capture diagnostics
and halt safely to REQUIRES_ATTENTION rather than clicking blindly.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any


class SelectorChangedError(Exception):
    """Raised when YouTube Studio UI elements cannot be matched reliably."""

    def __init__(self, element_name: str, tried: list[str], stage: str = "") -> None:
        self.element_name = element_name
        self.tried = tried
        self.stage = stage
        super().__init__(
            f"YouTube Studio selector '{element_name}' not found (UI layout may have changed). "
            f"Tried {len(tried)} candidate locator(s) at stage '{stage}'."
        )


@dataclass(frozen=True)
class LocatorSpec:
    kind: str  # "role" | "label" | "text" | "testid" | "css"
    value: str
    name: str | None = None


async def resolve_first_locator(
    page: Any,
    element_name: str,
    specs: list[LocatorSpec],
    *,
    stage: str = "",
    timeout_ms: int = 4000,
    must_be_visible: bool = True,
) -> Any:
    """Try each semantic LocatorSpec in priority order and return the first matching Playwright Locator."""
    tried: list[str] = []
    state = "visible" if must_be_visible else "attached"

    async def _pick_ready(loc: Any) -> Any | None:
        try:
            cnt = await loc.count()
            for idx in range(min(cnt, 8)):
                cand = loc.nth(idx)
                if not must_be_visible or await cand.is_visible():
                    return cand
        except Exception:
            pass
        return None

    # Invoke debounced anti-minimize guard hook if attached by BrowserManager (avoids circular import)
    ensure_active = getattr(page, "_ytbs_ensure_active", None)
    if callable(ensure_active):
        try:
            await ensure_active(force=False)
        except Exception:
            pass

    # Pass 1: fast non-blocking check so a visible element at index >= 1 isn't stalled by hidden index 0
    for spec in specs:
        picked = await _pick_ready(_build_locator(page, spec))
        if picked is not None:
            return picked

    # Pass 2: wait briefly on all CSS/testid selectors combined while animated Polymer dialogs mount
    css_parts = [
        f"[data-testid='{s.value}']" if s.kind == "testid" else s.value
        for s in specs
        if s.kind in ("testid", "css")
    ]
    if css_parts:
        try:
            combined = page.locator(", ".join(css_parts)).first
            await combined.wait_for(state=state, timeout=min(timeout_ms, 3500))
        except Exception:
            pass
        # Short-circuit immediately after Pass 2 wait so a mounted candidate returns without entering Pass 3
        for spec in specs:
            picked = await _pick_ready(_build_locator(page, spec))
            if picked is not None:
                return picked

    # Pass 3: wall-clock-budgeted scan with >=800ms per candidate (avoiding 450ms starvation on long catalogs)
    deadline = time.monotonic() + max(timeout_ms, 1000) / 1000.0
    total_specs = len(specs)
    for idx, spec in enumerate(specs):
        tried.append(f"{spec.kind}:{spec.value}" + (f"[{spec.name}]" if spec.name else ""))
        loc = _build_locator(page, spec)
        picked = await _pick_ready(loc)
        if picked is not None:
            return picked
        remaining_ms = int((deadline - time.monotonic()) * 1000)
        if remaining_ms <= 0:
            continue
        remaining_specs = max(1, total_specs - idx)
        per_try = min(remaining_ms, max(800, remaining_ms // remaining_specs))
        try:
            first = loc.first
            await first.wait_for(state=state, timeout=per_try)
            return first
        except Exception:
            continue
    raise SelectorChangedError(element_name=element_name, tried=tried, stage=stage)


def _build_locator(page: Any, spec: LocatorSpec) -> Any:
    if spec.kind == "role":
        kwargs: dict[str, Any] = {}
        if spec.name is not None:
            kwargs["name"] = spec.name
        return page.get_by_role(spec.value, **kwargs)
    if spec.kind == "label":
        return page.get_by_label(spec.value)
    if spec.kind == "text":
        return page.get_by_text(spec.value)
    if spec.kind == "testid":
        return page.get_by_test_id(spec.value)
    return page.locator(spec.value)


# Centralized YouTube Studio semantic locator catalog (real Studio + mock Studio test parity)
STUDIO_SELECTORS: dict[str, list[LocatorSpec]] = {
    "channel_identity_name": [
        LocatorSpec("testid", "studio-channel-name"),
        LocatorSpec("css", "#entity-name"),
        LocatorSpec("css", "ytcp-navigation-drawer .entity-name"),
        LocatorSpec("css", "[data-ytbs-channel-name]"),
    ],
    "channel_identity_handle": [
        LocatorSpec("testid", "studio-channel-handle"),
        LocatorSpec("css", "[data-ytbs-channel-handle]"),
        LocatorSpec("css", "#channel-handle"),
    ],
    "studio_avatar_button": [
        LocatorSpec("testid", "studio-avatar-btn"),
        LocatorSpec("css", "ytcp-header #account-button"),
        LocatorSpec("css", "ytcp-account-switcher button"),
        LocatorSpec("css", "ytcp-header button#avatar-btn"),
        LocatorSpec("css", "ytd-topbar-menu-button-renderer button#avatar-btn"),
        LocatorSpec("css", "button#avatar-btn"),
        LocatorSpec("css", "ytcp-header img#img"),
        LocatorSpec("role", "button", "Account profile photo that opens list of alternate accounts"),
    ],
    "studio_switch_account_menuitem": [
        LocatorSpec("testid", "studio-switch-account-btn"),
        LocatorSpec("css", "ytd-compact-link-renderer:has-text('Switch account')"),
        LocatorSpec("css", "tp-yt-paper-item:has-text('Switch account')"),
        LocatorSpec("css", "ytd-compact-link-renderer:has-text('切换账号')"),
        LocatorSpec("css", "tp-yt-paper-item:has-text('切换账号')"),
        LocatorSpec("text", "Switch account"),
        LocatorSpec("text", "切换账号"),
    ],
    "studio_switch_channel_items": [
        LocatorSpec("testid", "studio-switch-channel-item"),
        LocatorSpec("css", "ytd-account-item-renderer"),
        LocatorSpec("css", "tp-yt-paper-item[data-channel-id]"),
    ],
    "studio_header_create_button": [
        LocatorSpec("testid", "studio-create-button"),
        LocatorSpec("css", "ytcp-button.ytcpAppHeaderCreateIcon button"),
        LocatorSpec("css", "ytcp-button.ytcpAppHeaderCreateIcon"),
        LocatorSpec("css", "ytcp-header #create-icon button"),
        LocatorSpec("css", "ytcp-header #create-icon"),
        LocatorSpec("css", "ytcp-button#create-icon button"),
        LocatorSpec("css", "ytcp-button#create-icon"),
        LocatorSpec("css", "#create-icon"),
        LocatorSpec("css", "ytcp-header button[aria-label='Create']"),
        LocatorSpec("css", "ytcp-header button[aria-label='创建']"),
        LocatorSpec("css", "ytcp-header button[aria-label='建立']"),
        LocatorSpec("role", "button", "Create"),
        LocatorSpec("css", "ytcp-header ytcp-button:has-text('Create')"),
        LocatorSpec("css", "ytcp-header ytcp-button:has-text('创建')"),
        LocatorSpec("css", "ytcp-header ytcp-button:has-text('建立')"),
    ],
    "create_upload_button": [
        LocatorSpec("testid", "studio-create-button"),
        LocatorSpec("css", "ytcp-button.ytcpAppHeaderCreateIcon button"),
        LocatorSpec("css", "ytcp-button.ytcpAppHeaderCreateIcon ytcp-button-shape button"),
        LocatorSpec("css", "ytcp-button.ytcpAppHeaderCreateIcon"),
        LocatorSpec("css", "ytcp-header #create-icon ytcp-button-shape button"),
        LocatorSpec("css", "ytcp-button#create-icon"),
        LocatorSpec("css", "#create-icon"),
        LocatorSpec("css", "ytcp-icon-button#upload-icon"),
        LocatorSpec("css", "#upload-icon"),
        LocatorSpec("role", "button", "Create"),
        LocatorSpec("role", "button", "创建"),
        LocatorSpec("role", "button", "建立"),
        LocatorSpec("role", "button", "Upload videos"),
        LocatorSpec("css", "button[aria-label*='Create' i]"),
    ],
    "upload_menu_item": [
        LocatorSpec("testid", "upload-videos-menu-item"),
        LocatorSpec("css", "tp-yt-paper-item[test-id='upload']"),
        LocatorSpec("css", "[role='menuitem'][test-id='upload']"),
        LocatorSpec("css", "tp-yt-paper-item#text-item-0:has-text('Upload')"),
        LocatorSpec("css", "tp-yt-paper-item:has-text('Upload videos')"),
        LocatorSpec("css", "tp-yt-paper-item:has-text('上传视频')"),
        LocatorSpec("css", "tp-yt-paper-item:has-text('上傳影片')"),
        LocatorSpec("role", "menuitem", "Upload videos"),
        LocatorSpec("role", "menuitem", "上传视频"),
        LocatorSpec("role", "menuitem", "上傳影片"),
        LocatorSpec("text", "Upload videos"),
        LocatorSpec("text", "上传视频"),
        LocatorSpec("text", "上傳影片"),
    ],
    "video_file_input": [
        LocatorSpec("testid", "video-file-input"),
        LocatorSpec("css", "input[type='file'][name='Filedata']"),
        LocatorSpec("css", "ytcp-uploads-file-picker input[type='file']"),
        LocatorSpec("css", "input[type='file'][accept*='video']"),
    ],
    "upload_progress_label": [
        LocatorSpec("testid", "upload-progress-label"),
        LocatorSpec("css", "span.progress-label"),
        LocatorSpec("css", "ytcp-video-upload-progress .progress-label"),
    ],
    "upload_error_banner": [
        LocatorSpec("testid", "upload-error-banner"),
        LocatorSpec("css", "ytcp-uploads-dialog .error-short"),
    ],
    "video_url_link": [
        LocatorSpec("testid", "studio-video-url"),
        LocatorSpec("css", "a.style-scope.ytcp-video-info[href*='youtu.be']"),
        LocatorSpec("css", "a.style-scope.ytcp-video-info[href*='/shorts/']"),
        LocatorSpec("css", "a[href*='https://youtu.be/']"),
        LocatorSpec("css", "a[href*='youtube.com/shorts/']"),
        LocatorSpec("css", "a[href*='youtube.com/watch?v=']"),
    ],
    "title_input": [
        LocatorSpec("testid", "video-title-input"),
        LocatorSpec("css", "#title-textarea #textbox[contenteditable='true']"),
        LocatorSpec("css", "#title-textarea #textbox"),
        LocatorSpec("css", "ytcp-social-suggestions-textbox#title-textarea [contenteditable='true']"),
        LocatorSpec("css", "input[aria-label='Title'], textarea[aria-label='Title']"),
    ],
    "description_input": [
        LocatorSpec("testid", "video-description-input"),
        LocatorSpec("css", "#description-textarea #textbox[contenteditable='true']"),
        LocatorSpec("css", "#description-textarea #textbox"),
        LocatorSpec("css", "ytcp-social-suggestions-textbox#description-textarea [contenteditable='true']"),
        LocatorSpec("css", "input[aria-label='Description'], textarea[aria-label='Description']"),
    ],
    "thumbnail_file_input": [
        LocatorSpec("testid", "thumbnail-file-input"),
        LocatorSpec("css", "ytcp-thumbnails-compact-editor-uploader input[type='file']"),
        LocatorSpec("css", "ytcp-thumbnail-editor input[type='file']"),
        LocatorSpec("css", "#file-loader[type='file']"),
        LocatorSpec("css", "ytcp-thumbnail-uploader input[type='file']"),
        LocatorSpec("css", "ytcp-uploads-dialog input[type='file'][accept*='image']"),
        LocatorSpec("css", "input[type='file'][accept*='image']"),
    ],
    "thumbnail_upload_file_card": [
        LocatorSpec("testid", "thumbnail-upload-file-card"),
        LocatorSpec("css", "ytcp-thumbnails-compact-editor-uploader button"),
        LocatorSpec("css", "ytcp-thumbnails-compact-editor-uploader"),
        LocatorSpec("css", "ytcp-thumbnail-editor button:has-text('Upload file')"),
        LocatorSpec("css", "ytcp-thumbnail-editor button:has-text('上传文件')"),
        LocatorSpec("css", "ytcp-thumbnail-editor button:has-text('上傳檔案')"),
        LocatorSpec("css", "ytcp-uploads-dialog button:has-text('Upload file')"),
        LocatorSpec("css", "ytcp-uploads-dialog button:has-text('上传文件')"),
        LocatorSpec("css", "ytcp-uploads-dialog button:has-text('上傳檔案')"),
    ],
    "thumbnail_preview_img": [
        LocatorSpec("testid", "thumbnail-preview"),
        LocatorSpec("css", "img[data-thumbnail-uploaded='true']"),
        LocatorSpec("css", "ytcp-thumbnail-editor img[src^='blob:']"),
        LocatorSpec("css", "ytcp-thumbnail-editor img[src^='data:image']"),
        LocatorSpec("css", "ytcp-thumbnails-compact-editor-uploader img[src]"),
        LocatorSpec("css", "ytcp-still-cell img[src^='blob:']"),
        LocatorSpec("css", "ytcp-still-cell img[src^='data:image']"),
        LocatorSpec("css", "ytcp-thumbnail-uploader img#img"),
    ],
    "audience_made_for_kids": [
        LocatorSpec("testid", "audience-made-for-kids"),
        LocatorSpec("css", "tp-yt-paper-radio-button[name='VIDEO_MADE_FOR_KIDS_MFK']"),
        LocatorSpec("css", "[name='VIDEO_MADE_FOR_KIDS_MFK']"),
        LocatorSpec("role", "radio", "Yes, it's made for kids"),
        LocatorSpec("role", "radio", "是，内容面向儿童"),
        LocatorSpec("role", "radio", "是，這部影片是為兒童打造的"),
        LocatorSpec("label", "Yes, it's made for kids"),
    ],
    "audience_not_made_for_kids": [
        LocatorSpec("testid", "audience-not-made-for-kids"),
        LocatorSpec("css", "tp-yt-paper-radio-button[name='VIDEO_MADE_FOR_KIDS_NOT_MFK']"),
        LocatorSpec("css", "[name='VIDEO_MADE_FOR_KIDS_NOT_MFK']"),
        LocatorSpec("role", "radio", "No, it's not made for kids"),
        LocatorSpec("role", "radio", "不，内容不是面向儿童"),
        LocatorSpec("role", "radio", "不，這部影片不是為兒童打造的"),
        LocatorSpec("label", "No, it's not made for kids"),
    ],
    "show_more_button": [
        LocatorSpec("testid", "show-more-button"),
        LocatorSpec("css", "ytcp-uploads-details #toggle-button button"),
        LocatorSpec("css", "ytcp-uploads-details #toggle-button"),
        LocatorSpec("css", "#toggle-button button"),
        LocatorSpec("css", "#toggle-button"),
        LocatorSpec("role", "button", "Show more"),
        LocatorSpec("role", "button", "SHOW MORE"),
        LocatorSpec("role", "button", "展开"),
        LocatorSpec("role", "button", "显示更多"),
        LocatorSpec("role", "button", "顯示更多"),
        LocatorSpec("text", "Show more"),
        LocatorSpec("text", "显示更多"),
        LocatorSpec("text", "顯示更多"),
    ],
    "altered_content_yes": [
        LocatorSpec("testid", "altered-content-yes"),
        LocatorSpec("css", "ytcp-altered-content-select tp-yt-paper-radio-button[name*='YES' i]"),
        LocatorSpec("css", "ytcp-altered-content-select [name*='ALTERED_CONTENT'][name*='YES' i]"),
        LocatorSpec("css", "ytcp-uploads-details [name='VIDEO_HAS_ALTERED_CONTENT']"),
        LocatorSpec("css", "ytcp-uploads-details tp-yt-paper-radio-button[name*='HAS_ALTERED_CONTENT' i]"),
    ],
    "altered_content_no": [
        LocatorSpec("testid", "altered-content-no"),
        LocatorSpec("css", "ytcp-altered-content-select tp-yt-paper-radio-button[name*='NO' i]"),
        LocatorSpec("css", "ytcp-altered-content-select [name*='ALTERED_CONTENT'][name*='NO' i]"),
        LocatorSpec("css", "ytcp-uploads-details [name='VIDEO_NO_ALTERED_CONTENT']"),
        LocatorSpec("css", "ytcp-uploads-details tp-yt-paper-radio-button[name*='NO_ALTERED_CONTENT' i]"),
    ],
    "video_language_dropdown": [
        LocatorSpec("testid", "video-language-dropdown"),
        LocatorSpec("css", "#language-input ytcp-text-dropdown-trigger"),
        LocatorSpec("css", "#language-input ytcp-dropdown-trigger"),
        LocatorSpec("css", "ytcp-form-language-input ytcp-text-dropdown-trigger"),
        LocatorSpec("css", "ytcp-form-language-input ytcp-dropdown-trigger"),
        LocatorSpec("css", "ytcp-uploads-details ytcp-dropdown-trigger[aria-label*='Video language' i]"),
        LocatorSpec("css", "ytcp-uploads-details ytcp-dropdown-trigger[aria-label*='视频语言']"),
        LocatorSpec("css", "ytcp-uploads-details ytcp-dropdown-trigger[aria-label*='影片語言']"),
        LocatorSpec("css", "select[aria-label='Video language']"),
    ],
    "tags_input": [
        LocatorSpec("testid", "video-tags-input"),
        LocatorSpec("css", "ytcp-form-input-container#tags-container input#text-input"),
        LocatorSpec("css", "ytcp-chip-bar input#text-input"),
        LocatorSpec("css", "#tags-container input"),
        LocatorSpec("css", "input[aria-label='Tags']"),
    ],
    "playlist_input": [
        LocatorSpec("testid", "video-playlist-input"),
        LocatorSpec("css", "input[aria-label='Playlist']"),
    ],
    "playlist_dropdown_trigger": [
        LocatorSpec("testid", "video-playlist-trigger"),
        LocatorSpec("css", "ytcp-video-metadata-playlists ytcp-dropdown-trigger[aria-label*='Select' i]"),
        LocatorSpec("css", "ytcp-video-metadata-playlists ytcp-text-dropdown-trigger"),
        LocatorSpec("css", "ytcp-video-metadata-playlists ytcp-dropdown-trigger"),
        LocatorSpec("css", "ytcp-video-metadata-playlists #trigger"),
        LocatorSpec("css", "ytcp-video-metadata-playlists .dropdown-trigger"),
        LocatorSpec("css", "ytcp-video-metadata-playlists [role='button']"),
    ],
    "playlist_dialog": [
        LocatorSpec("css", "ytcp-playlist-dialog tp-yt-paper-dialog#dialog"),
        LocatorSpec("css", "ytcp-playlist-dialog tp-yt-paper-dialog"),
        LocatorSpec("css", "ytcp-playlist-dialog"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('Playlists')"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('播放列表')"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('播放清單')"),
    ],
    "playlist_dialog_new_button": [
        LocatorSpec("css", "ytcp-playlist-dialog ytcp-button.new-playlist-button button"),
        LocatorSpec("css", "ytcp-playlist-dialog ytcp-button.new-playlist-button"),
        LocatorSpec("css", "ytcp-playlist-dialog #new-playlist-button button"),
        LocatorSpec("css", "ytcp-playlist-dialog #new-playlist-button"),
        LocatorSpec("css", "ytcp-playlist-dialog button:has-text('New playlist')"),
        LocatorSpec("css", "ytcp-playlist-dialog ytcp-button:has-text('New playlist')"),
        LocatorSpec("css", "ytcp-playlist-dialog ytcp-button:has-text('新建播放列表')"),
        LocatorSpec("css", "ytcp-playlist-dialog button:has-text('新建播放列表')"),
        LocatorSpec("css", "ytcp-playlist-dialog button:has-text('新增播放清單')"),
    ],
    "playlist_dialog_done_button": [
        LocatorSpec("css", "ytcp-playlist-dialog ytcp-button.done-button button"),
        LocatorSpec("css", "ytcp-playlist-dialog .done-button button"),
        LocatorSpec("css", "ytcp-playlist-dialog ytcp-button.done-button"),
        LocatorSpec("css", "ytcp-playlist-dialog #done-button button"),
        LocatorSpec("css", "ytcp-playlist-dialog #done-button"),
        LocatorSpec("css", "ytcp-playlist-dialog .done-button"),
        LocatorSpec("css", "ytcp-playlist-dialog button:has-text('Done')"),
        LocatorSpec("css", "ytcp-playlist-dialog ytcp-button:has-text('Done')"),
        LocatorSpec("css", "ytcp-playlist-dialog button:has-text('完成')"),
        LocatorSpec("css", "ytcp-playlist-dialog ytcp-button:has-text('完成')"),
        LocatorSpec("css", "ytcp-playlist-dialog ytcp-button.save-button button"),
    ],
    "next_step_button": [
        LocatorSpec("testid", "next-step-button"),
        LocatorSpec("css", "ytcp-uploads-dialog #next-button ytcp-button-shape button"),
        LocatorSpec("css", "ytcp-uploads-dialog #next-button button"),
        LocatorSpec("css", "ytcp-uploads-dialog #next-button"),
        LocatorSpec("css", "#next-button button"),
        LocatorSpec("css", "#next-button"),
        LocatorSpec("css", "ytcp-uploads-dialog ytcp-button-shape button:has-text('Next')"),
        LocatorSpec("css", "ytcp-uploads-dialog ytcp-button-shape button:has-text('继续')"),
        LocatorSpec("css", "ytcp-uploads-dialog ytcp-button-shape button:has-text('繼續')"),
        LocatorSpec("role", "button", "Next"),
        LocatorSpec("role", "button", "继续"),
        LocatorSpec("role", "button", "繼續"),
    ],
    "monetization_dropdown": [
        LocatorSpec("testid", "monetization-dropdown"),
        LocatorSpec("css", "ytcp-video-monetization ytcp-icon-button"),
        LocatorSpec("css", "ytcp-video-monetization ytcp-dropdown-trigger"),
        LocatorSpec("css", "ytcp-video-monetization #trigger"),
        LocatorSpec("css", "ytcp-uploads-monetization ytcp-dropdown-trigger"),
        LocatorSpec("css", "ytcp-uploads-monetization #trigger"),
    ],
    "ad_suitability_none_checkbox": [
        LocatorSpec("testid", "ad-suitability-none-checkbox"),
        LocatorSpec("css", "ytcp-checkbox-lit#all-none-checkbox"),
        LocatorSpec("css", "ytcp-self-certification-questionnaire ytcp-checkbox-lit:has-text('None of the above')"),
        LocatorSpec("css", "tp-yt-paper-checkbox:has-text('None of the above')"),
        LocatorSpec("css", "ytcp-checkbox-lit:has-text('None of the above')"),
        LocatorSpec("css", "ytcp-checkbox-lit:has-text('以上皆无')"),
        LocatorSpec("css", "ytcp-checkbox-lit:has-text('以上皆無')"),
    ],
    "ad_suitability_submit_button": [
        LocatorSpec("testid", "ad-suitability-submit-button"),
        LocatorSpec("css", "#submit-questionnaire-button button"),
        LocatorSpec("css", "#submit-questionnaire-button"),
        LocatorSpec("css", "ytcp-self-certification-questionnaire button:has-text('Submit rating')"),
        LocatorSpec("css", "ytcp-self-certification-questionnaire ytcp-button:has-text('Submit rating')"),
        LocatorSpec("css", "button:has-text('Submit rating')"),
        LocatorSpec("css", "button:has-text('提交分级')"),
        LocatorSpec("css", "button:has-text('提交分級')"),
    ],
    "checks_status_text": [
        LocatorSpec("testid", "checks-status-text"),
        LocatorSpec("css", "ytcp-uploads-checks .results-description"),
        LocatorSpec("css", "ytcp-uploads-checks #results"),
    ],
    "visibility_private": [
        LocatorSpec("testid", "visibility-private"),
        LocatorSpec("css", "tp-yt-paper-radio-button[name='PRIVATE']"),
        LocatorSpec("css", "[name='PRIVATE']"),
        LocatorSpec("role", "radio", "Private"),
        LocatorSpec("role", "radio", "私享"),
        LocatorSpec("role", "radio", "私人"),
        LocatorSpec("label", "Private"),
    ],
    "visibility_unlisted": [
        LocatorSpec("testid", "visibility-unlisted"),
        LocatorSpec("css", "tp-yt-paper-radio-button[name='UNLISTED']"),
        LocatorSpec("css", "[name='UNLISTED']"),
        LocatorSpec("role", "radio", "Unlisted"),
        LocatorSpec("role", "radio", "不公开"),
        LocatorSpec("role", "radio", "不公開"),
        LocatorSpec("label", "Unlisted"),
    ],
    "visibility_public": [
        LocatorSpec("testid", "visibility-public"),
        LocatorSpec("css", "tp-yt-paper-radio-button[name='PUBLIC']"),
        LocatorSpec("css", "[name='PUBLIC']"),
        LocatorSpec("role", "radio", "Public"),
        LocatorSpec("role", "radio", "公开"),
        LocatorSpec("role", "radio", "公開"),
        LocatorSpec("label", "Public"),
    ],
    "visibility_schedule": [
        LocatorSpec("testid", "visibility-schedule"),
        LocatorSpec("css", "#schedule-radio-button"),
        LocatorSpec("css", "tp-yt-paper-radio-button[name='SCHEDULE']"),
        LocatorSpec("css", "[name='SCHEDULE']"),
        LocatorSpec("css", "#second-container-expand-button"),
        LocatorSpec("role", "radio", "Schedule"),
        LocatorSpec("role", "radio", "定时发布"),
        LocatorSpec("role", "radio", "排程"),
        LocatorSpec("label", "Schedule"),
    ],
    "schedule_timezone_button": [
        LocatorSpec("testid", "schedule-timezone-button"),
        LocatorSpec("css", "#timezone-select-button button"),
        LocatorSpec("css", "#timezone-select-button"),
        LocatorSpec("css", "ytcp-timezone-picker ytcp-dropdown-trigger"),
        LocatorSpec("css", "ytcp-timezone-picker button"),
    ],
    "schedule_date_input": [
        LocatorSpec("testid", "schedule-date-input"),
        LocatorSpec("css", "ytcp-date-picker input"),
        LocatorSpec("css", "ytcp-date-picker tp-yt-paper-input input"),
        LocatorSpec("label", "Schedule date"),
    ],
    "schedule_time_input": [
        LocatorSpec("testid", "schedule-time-input"),
        LocatorSpec("css", "#time-of-day-container input"),
        LocatorSpec("css", "ytcp-time-of-day-picker input"),
        LocatorSpec("css", "#time-of-day-container #textbox"),
        LocatorSpec("css", "input[aria-label='Time']"),
        LocatorSpec("label", "Schedule time"),
    ],
    "schedule_premiere_checkbox": [
        LocatorSpec("testid", "schedule-premiere-checkbox"),
        LocatorSpec("css", "#second-container ytcp-checkbox-lit#schedule-type-checkbox"),
        LocatorSpec("css", "ytcp-checkbox-lit#schedule-type-checkbox"),
        LocatorSpec("css", "#schedule-type ytcp-checkbox-lit"),
        LocatorSpec("css", "#second-container ytcp-checkbox-lit:has-text('Set as Premiere')"),
        LocatorSpec("css", "#second-container ytcp-checkbox-lit:has-text('设为首映')"),
        LocatorSpec("css", "#second-container ytcp-checkbox-lit:has-text('設為首映')"),
        LocatorSpec("css", "#second-container [role='checkbox']:has-text('Set as Premiere')"),
        LocatorSpec("css", "#second-container [role='checkbox']:has-text('设为首映')"),
        LocatorSpec("css", "#second-container [role='checkbox']:has-text('設為首映')"),
        LocatorSpec("css", "#second-container input[type='checkbox']"),
        LocatorSpec("css", "ytcp-checkbox-lit:has-text('Set as Premiere')"),
        LocatorSpec("css", "ytcp-checkbox-lit:has-text('设为首映')"),
        LocatorSpec("css", "ytcp-checkbox-lit:has-text('設為首映')"),
        LocatorSpec("role", "checkbox", "Set as Premiere"),
        LocatorSpec("label", "Set as Premiere"),
        LocatorSpec("role", "checkbox", "设为首映"),
        LocatorSpec("role", "checkbox", "設為首映"),
    ],
    "done_publish_button": [
        LocatorSpec("testid", "done-publish-button"),
        LocatorSpec("css", "ytcp-uploads-dialog #done-button button"),
        LocatorSpec("css", "ytcp-uploads-dialog ytcp-button#done-button"),
        LocatorSpec("css", "ytcp-uploads-dialog #done-button"),
        LocatorSpec("css", "#done-button button"),
        LocatorSpec("css", "#done-button"),
        LocatorSpec("css", "ytcp-uploads-dialog ytcp-button[id*='done']"),
        LocatorSpec("css", "ytcp-uploads-dialog ytcp-button[id*='publish']"),
        LocatorSpec("css", "ytcp-uploads-dialog button[aria-label*='Publish' i]"),
        LocatorSpec("css", "ytcp-uploads-dialog button[aria-label*='Schedule' i]"),
        LocatorSpec("css", "ytcp-uploads-dialog button[aria-label*='Save' i]"),
        LocatorSpec("css", "ytcp-uploads-dialog ytcp-button:has-text('Publish')"),
        LocatorSpec("css", "ytcp-uploads-dialog ytcp-button:has-text('Schedule')"),
        LocatorSpec("css", "ytcp-uploads-dialog ytcp-button:has-text('Save')"),
        LocatorSpec("css", "ytcp-uploads-dialog button:has-text('Publish')"),
        LocatorSpec("css", "ytcp-uploads-dialog button:has-text('Schedule')"),
        LocatorSpec("css", "ytcp-uploads-dialog button:has-text('Save')"),
        LocatorSpec("css", "ytcp-uploads-dialog ytcp-button:has-text('发布')"),
        LocatorSpec("css", "ytcp-uploads-dialog ytcp-button:has-text('發布')"),
        LocatorSpec("css", "ytcp-uploads-dialog ytcp-button:has-text('定时发布')"),
        LocatorSpec("css", "ytcp-uploads-dialog ytcp-button:has-text('排程')"),
        LocatorSpec("css", "ytcp-uploads-dialog ytcp-button:has-text('保存')"),
        LocatorSpec("css", "ytcp-uploads-dialog ytcp-button:has-text('儲存')"),
        LocatorSpec("css", "#save-button button"),
        LocatorSpec("css", "#save-button"),
        LocatorSpec("role", "button", "Publish"),
        LocatorSpec("role", "button", "Schedule"),
        LocatorSpec("role", "button", "Save"),
    ],
    "confirmation_dialog": [
        LocatorSpec("testid", "upload-confirmation-dialog"),
        LocatorSpec("css", "ytcp-video-share-dialog tp-yt-paper-dialog"),
        LocatorSpec("css", "ytcp-uploads-post-publish-dialog tp-yt-paper-dialog"),
        LocatorSpec("css", "ytcp-uploads-still-processing-dialog tp-yt-paper-dialog"),
        LocatorSpec("css", "ytcp-video-share-dialog"),
        LocatorSpec("css", "ytcp-uploads-post-publish-dialog"),
        LocatorSpec("css", "ytcp-uploads-still-processing-dialog"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('Video published')"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('Video scheduled')"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('Scheduled')"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('Video saved')"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('Your video is set to')"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('Share a link')"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('Processing will begin shortly')"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('Upload complete')"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('已发布')"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('已發布')"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('已安排')"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('已排程')"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('已设时间')"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('处理即将开始')"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('上传完毕')"),
    ],
    "content_video_rows": [
        LocatorSpec("testid", "content-video-row"),
        LocatorSpec("css", "ytcp-video-row"),
    ],
    # Quick Upload: Video Elements — Subtitles (SRT)
    "add_subtitles_button": [
        LocatorSpec("testid", "add-subtitles-button"),
        LocatorSpec("css", "#subtitles-button button"),
        LocatorSpec("css", "#subtitles-button"),
        LocatorSpec("css", "#subtitles-row button"),
        LocatorSpec("css", "ytcp-video-elements-row:has-text('Subtitles') button"),
        LocatorSpec("css", "ytcp-video-elements-row:has-text('字幕') button"),
    ],
    "subtitle_upload_file_card": [
        LocatorSpec("testid", "subtitle-upload-file-card"),
        LocatorSpec("css", "ytcp-captions-editor button:has-text('Upload file')"),
        LocatorSpec("css", "ytcp-captions-editor :has-text('Upload file')"),
        LocatorSpec("css", "ytcp-captions-editor button:has-text('上传文件')"),
        LocatorSpec("css", "ytcp-captions-editor button:has-text('上傳檔案')"),
        LocatorSpec("css", "ytcp-dialog button:has-text('Upload file')"),
        LocatorSpec("css", "tp-yt-paper-dialog button:has-text('Upload file')"),
    ],
    "subtitle_with_timing_radio": [
        LocatorSpec("testid", "subtitle-with-timing-radio"),
        LocatorSpec("css", "tp-yt-paper-radio-button:has-text('With timing')"),
        LocatorSpec("css", "tp-yt-paper-radio-button:has-text('包含时间信息')"),
        LocatorSpec("css", "tp-yt-paper-radio-button:has-text('包含時間資訊')"),
        LocatorSpec("role", "radio", "With timing"),
    ],
    "subtitle_continue_button": [
        LocatorSpec("testid", "subtitle-continue-button"),
        LocatorSpec("css", "ytcp-captions-editor #continue-button button"),
        LocatorSpec("css", "#continue-button button"),
        LocatorSpec("css", "ytcp-captions-editor button:has-text('Continue')"),
        LocatorSpec("css", "ytcp-captions-editor button:has-text('继续')"),
        LocatorSpec("css", "ytcp-captions-editor button:has-text('繼續')"),
        LocatorSpec("role", "button", "Continue"),
    ],
    "subtitle_file_input": [
        LocatorSpec("testid", "subtitle-file-input"),
        LocatorSpec("css", "input[type='file'][accept*='.srt']"),
        LocatorSpec("css", "ytcp-captions-editor input[type='file']"),
        LocatorSpec("css", "ytcp-uploads-video-elements input[type='file']"),
    ],
    "subtitle_language_select": [
        LocatorSpec("testid", "subtitle-language-select"),
        LocatorSpec("css", "select[aria-label='Subtitle language']"),
        LocatorSpec("label", "Subtitle language"),
    ],
    "subtitle_done_button": [
        LocatorSpec("testid", "subtitle-done-button"),
        LocatorSpec("css", "ytcp-captions-editor #publish-button button"),
        LocatorSpec("css", "ytcp-captions-editor #done-button button"),
        LocatorSpec("css", "ytcp-captions-editor button:has-text('Done')"),
        LocatorSpec("css", "ytcp-captions-editor button:has-text('完成')"),
        LocatorSpec("role", "button", "Done"),
        LocatorSpec("role", "button", "完成"),
    ],
    "subtitle_saved_indicator": [
        LocatorSpec("testid", "subtitle-saved-indicator"),
        LocatorSpec("css", "[data-subtitle-saved='true']"),
        LocatorSpec("css", "#subtitles-button button:has-text('Edit')"),
        LocatorSpec("css", "#subtitles-button:has-text('Edit')"),
        LocatorSpec("css", "#subtitles-button button:has-text('编辑')"),
        LocatorSpec("css", "#subtitles-button button:has-text('編輯')"),
        LocatorSpec("css", "ytcp-video-elements-row:has-text('Subtitles') button:has-text('Edit')"),
        LocatorSpec("css", "ytcp-video-elements-row:has-text('字幕') button:has-text('编辑')"),
        LocatorSpec("css", "ytcp-video-elements-row:has-text('字幕') button:has-text('編輯')"),
    ],
    # Quick Upload: Studio Playlists Page
    "studio_playlists_row": [
        LocatorSpec("testid", "studio-playlist-row"),
        LocatorSpec("css", "ytcp-playlist-row"),
        LocatorSpec("css", "ytcp-table-row"),
    ],
    "studio_new_playlist_button": [
        LocatorSpec("testid", "studio-new-playlist-button"),
        LocatorSpec("role", "button", "New playlist"),
        LocatorSpec("css", "#new-playlist-button"),
        LocatorSpec("css", "ytcp-button:has-text('New playlist')"),
        LocatorSpec("css", "button:has-text('New playlist')"),
        LocatorSpec("css", "button:has-text('新建播放列表')"),
    ],
    "studio_new_playlist_menuitem": [
        LocatorSpec("testid", "studio-new-playlist-menuitem"),
        LocatorSpec("css", "tp-yt-paper-item[test-id='new-playlist']"),
        LocatorSpec("css", "ytcp-text-menu tp-yt-paper-item[test-id='new-playlist']"),
        LocatorSpec("css", "tp-yt-paper-item:has-text('New playlist')"),
        LocatorSpec("css", "tp-yt-paper-item:has-text('新建播放列表')"),
        LocatorSpec("css", "tp-yt-paper-item:has-text('新增播放清單')"),
        LocatorSpec("css", "ytd-compact-link-renderer:has-text('New playlist')"),
        LocatorSpec("css", "yt-formatted-string:has-text('New playlist')"),
        LocatorSpec("role", "menuitem", "New playlist"),
        LocatorSpec("text", "New playlist"),
        LocatorSpec("text", "新建播放列表"),
        LocatorSpec("text", "新增播放清單"),
    ],
    "studio_playlist_title_input": [
        LocatorSpec("testid", "studio-playlist-title-input"),
        LocatorSpec("css", "ytcp-playlist-metadata-editor #title-textarea #textbox"),
        LocatorSpec("css", "ytcp-playlist-creation-dialog #title-textarea #textbox"),
        LocatorSpec("css", "ytcp-playlist-creation-dialog #title-textarea textarea"),
        LocatorSpec("css", "ytcp-playlist-creation-dialog ytcp-social-suggestions-textbox #textbox"),
        LocatorSpec("css", "ytcp-playlist-creation-dialog ytcp-form-input-container#title-textarea textarea"),
        LocatorSpec("css", "ytcp-playlist-creation-dialog [contenteditable='true']"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('Create a new playlist') #title-textarea #textbox"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('Create a new playlist') #textbox"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('Create a new playlist') textarea"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('Create a new playlist') input"),
        LocatorSpec("css", "ytcp-playlist-creation-dialog textarea"),
        LocatorSpec("css", "ytcp-playlist-creation-dialog input"),
        LocatorSpec("css", "#create-playlist-dialog #title-textarea #textbox"),
        LocatorSpec("css", "input[aria-label='Playlist title']"),
        LocatorSpec("css", "#title-input input"),
    ],
    "studio_playlist_visibility_select": [
        LocatorSpec("testid", "studio-playlist-visibility-select"),
        LocatorSpec("css", "select[aria-label='Playlist visibility']"),
        LocatorSpec("css", "ytcp-playlist-metadata-visibility ytcp-text-dropdown-trigger#menu-button"),
        LocatorSpec("css", "ytcp-playlist-metadata-visibility ytcp-dropdown-trigger"),
        LocatorSpec("css", "ytcp-playlist-creation-dialog #vis-trig"),
        LocatorSpec("css", "ytcp-playlist-creation-dialog ytcp-playlist-metadata-visibility ytcp-text-dropdown-trigger"),
        LocatorSpec("css", "ytcp-playlist-creation-dialog ytcp-playlist-visibility-select #dropdown-trigger"),
        LocatorSpec("css", "ytcp-playlist-creation-dialog #visibility-container ytcp-text-dropdown-trigger"),
        LocatorSpec("css", "ytcp-playlist-creation-dialog #visibility-dropdown-trigger"),
    ],
    "studio_playlist_create_confirm": [
        LocatorSpec("testid", "studio-playlist-create-confirm"),
        LocatorSpec("css", "ytcp-playlist-creation-dialog #create-button button"),
        LocatorSpec("css", "ytcp-playlist-creation-dialog #create-playlist-button button"),
        LocatorSpec("css", "ytcp-playlist-creation-dialog #create-button"),
        LocatorSpec("css", "ytcp-playlist-creation-dialog ytcp-button#create-button"),
        LocatorSpec("css", "ytcp-playlist-creation-dialog #create-playlist-button"),
        LocatorSpec("css", "ytcp-playlist-creation-dialog ytcp-button:has-text('Create')"),
        LocatorSpec("css", "ytcp-playlist-creation-dialog button:has-text('Create')"),
        LocatorSpec("css", "ytcp-playlist-creation-dialog button:has-text('创建')"),
        LocatorSpec("css", "ytcp-playlist-creation-dialog button:has-text('建立')"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('Create a new playlist') #create-button button"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('Create a new playlist') #create-button"),
        LocatorSpec("css", "tp-yt-paper-dialog:has-text('Create a new playlist') ytcp-button:has-text('Create')"),
    ],
}
