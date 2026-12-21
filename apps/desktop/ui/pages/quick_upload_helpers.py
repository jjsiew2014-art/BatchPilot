"""Pure validation, template rendering, tag metrics, and item state helpers for Quick Upload."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import ctypes
import re
import sys
from typing import Any

from ytbs_workers.description.template_engine import (
    DescriptionTemplateEngine,
    TemplateContext,
    compute_clean_title,
    extract_srt_plain_text,
)


MAX_YOUTUBE_TITLE_CHARS = 100
MAX_YOUTUBE_TAGS_CHARS = 500
SAFE_BATCH_SOFT_LIMIT = 10

_LCMAP_SIMPLIFIED_CHINESE = 0x02000000
_LCMAP_TRADITIONAL_CHINESE = 0x04000000
_LC_MAP_FN = None


def _get_win_lcmap_fn():
    global _LC_MAP_FN
    if _LC_MAP_FN is not None:
        return _LC_MAP_FN
    if sys.platform != "win32":
        return None
    try:
        fn = ctypes.windll.kernel32.LCMapStringEx
        fn.argtypes = [
            ctypes.c_wchar_p,
            ctypes.c_uint32,
            ctypes.c_wchar_p,
            ctypes.c_int,
            ctypes.c_wchar_p,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_ssize_t,
        ]
        fn.restype = ctypes.c_int
        _LC_MAP_FN = fn
        return fn
    except Exception:
        return None


def convert_chinese_script(text: str, target: str) -> str:
    """Convert text between Simplified ('simplified') and Traditional ('traditional') Chinese."""
    src = str(text or "")
    if not src:
        return src
    if target not in ("simplified", "traditional"):
        raise ValueError(f"Unsupported Chinese script target: {target}")
    fn = _get_win_lcmap_fn()
    if fn is None:
        return src
    flags = _LCMAP_TRADITIONAL_CHINESE if target == "traditional" else _LCMAP_SIMPLIFIED_CHINESE
    needed = fn("zh-CN", flags, src, len(src), None, 0, None, None, 0)
    if needed <= 0:
        return src
    buf = ctypes.create_unicode_buffer(needed)
    written = fn("zh-CN", flags, src, len(src), buf, needed, None, None, 0)
    if written <= 0:
        return src
    return buf[:written]


@dataclass
class QuickBatchConfig:
    folder_path: str = ""
    channel_id: str = ""
    channel_name: str = ""
    description_mode: str = "none"  # "none" | "template" | "txt"
    template_id: str | None = None
    template_content: str = ""
    template_name: str = ""
    playlist_name: str = ""
    playlist_names: list[str] = field(default_factory=list)
    audience: str = "not_made_for_kids"  # "not_made_for_kids" | "made_for_kids"
    tags: list[str] = field(default_factory=list)
    subtitle_enabled: bool = False
    subtitle_required: bool = False
    default_subtitle_language: str = ""
    visibility: str = "private"  # "private" | "unlisted" | "public" | "scheduled"
    schedule_mode: str = "multi_day"  # "same_day" | "multi_day" | "specific_dates"
    start_date: str = ""
    end_date: str = ""
    specific_dates: list[str] = field(default_factory=list)
    first_time: str = "10:00"
    interval_minutes: int = 120
    max_per_day: int = 4
    window_start: str = "08:00"
    window_end: str = "22:00"
    timezone: str = "UTC"
    set_as_premiere: bool = False
    altered_content: str = "unset"  # "unset" | "no" | "yes"
    cooldown_min_sec: int = 5
    cooldown_max_sec: int = 10


def parse_tags_text(raw: str) -> list[str]:
    """Split comma/newline tags without duplicates (case-insensitive) while preserving order."""
    out: list[str] = []
    seen: set[str] = set()
    for part in str(raw or "").replace("\n", ",").split(","):
        tag = part.strip()
        if not tag:
            continue
        low = tag.lower()
        if low in seen:
            continue
        seen.add(low)
        out.append(tag)
    return out


def compute_tags_char_count(tags: list[str]) -> int:
    """Calculate comma-joined YouTube Studio tags character count."""
    cleaned = [t.strip() for t in tags if t and t.strip()]
    if not cleaned:
        return 0
    return len(",".join(cleaned))


_LEADING_TRACK_NUM_RE = re.compile(r"^\s*\d+[\s._-]+")


def apply_batch_rename_rule(
    base_title: str,
    *,
    fixed_prefix_01: str = "",
    fixed_prefix_02: str = "",
    prefix: str = "",
    suffix: str = "",
    remove_text: str = "",
    replace_with: str = "",
    strip_leading_numbers: bool = False,
    use_regex: bool = False,
) -> str:
    """Compute a renamed video title using Fixed Prefix 01 + Fixed Prefix 02 + core title + Fixed Suffix."""
    core = str(base_title or "")
    if strip_leading_numbers:
        core = _LEADING_TRACK_NUM_RE.sub("", core)
    if remove_text:
        if use_regex:
            core = re.sub(remove_text, replace_with, core)
        else:
            core = core.replace(remove_text, replace_with)
    core = core.strip()
    combined_prefix = f"{fixed_prefix_01}{fixed_prefix_02}" if (fixed_prefix_01 or fixed_prefix_02) else prefix
    return f"{combined_prefix}{core}{suffix}"


def render_quick_template(
    engine: DescriptionTemplateEngine,
    template_content: str,
    *,
    title: str,
    filename: str,
    channel_name: str,
    caption: str,
    srt: str = "",
    fixed_prefix_01: str = "",
    fixed_prefix_02: str = "",
    fixed_prefix: str = "",
    fixed_suffix: str = "",
) -> tuple[str, str | None]:
    """Render a template using DescriptionTemplateEngine without silently mutating source files."""
    src = str(template_content or "")
    if not src.strip():
        return ("", "Selected template has empty content.")
    eff_prefix = fixed_prefix if fixed_prefix else f"{fixed_prefix_01}{fixed_prefix_02}"
    ctx = TemplateContext(
        title=title,
        clean_title=compute_clean_title(
            title, fixed_prefix=eff_prefix, fixed_suffix=fixed_suffix
        ),
        fixed_prefix=eff_prefix,
        fixed_prefix_01=fixed_prefix_01,
        fixed_prefix_02=fixed_prefix_02,
        fixed_suffix=fixed_suffix,
        filename=filename,
        channel_name=channel_name,
        lyrics=caption,
        srt=srt,
        custom_text=caption,
    )
    try:
        rendered = engine.render(src, ctx)
        return (rendered, None)
    except Exception as exc:
        return ("", f"Template render error: {exc}")


def compute_selected_duplicate_keys(items: list[dict[str, Any]]) -> set[str]:
    """Return item_keys of selected items that duplicate an earlier selected item's SHA-256."""
    seen: set[str] = set()
    dup_keys: set[str] = set()
    for it in items:
        if not bool(it.get("selected", True)):
            continue
        sha = str(it.get("sha256") or "").strip()
        if not sha:
            continue
        if sha in seen:
            dup_keys.add(str(it["item_key"]))
        else:
            seen.add(sha)
    return dup_keys


def resolve_item_effective(
    item: dict[str, Any],
    cfg: QuickBatchConfig,
    approved_by_video: dict[str, dict[str, Any]],
    engine: DescriptionTemplateEngine,
    *,
    duplicate_in_selection_keys: set[str] | None = None,
) -> dict[str, Any]:
    """Compute effective per-video fields, ambiguity flags, errors, warnings, and badge status."""
    errors: list[str] = []
    warnings: list[str] = [
        w
        for w in (item.get("scan_warnings") or [])
        if w != "Duplicate video SHA-256 content within selected folder."
    ]
    scan_errors: list[str] = list(item.get("scan_errors") or [])
    errors.extend(scan_errors)

    video_path = str(item.get("video_path") or "")
    if not video_path or not Path(video_path).is_file():
        errors.append("Video file is missing on disk.")

    title = str(item.get("title") or "").strip()
    if not title:
        errors.append("Video title cannot be empty.")
    elif len(title) > MAX_YOUTUBE_TITLE_CHARS:
        errors.append(
            f"YouTube title exceeds {MAX_YOUTUBE_TITLE_CHARS}-character limit ({len(title)}/{MAX_YOUTUBE_TITLE_CHARS} chars)."
        )

    # Thumbnail resolution (never silently pick when >1 ambiguous unless resolved)
    thumb_override = (item.get("thumbnail_override") or "").strip() or None
    thumb_candidates = list(item.get("thumbnail_candidates") or [])
    matched_thumb = item.get("matched_thumbnail")
    thumb_ambiguous = bool(item.get("thumbnail_ambiguous")) and not thumb_override and not matched_thumb
    effective_thumb = thumb_override or matched_thumb
    if thumb_override and not Path(thumb_override).is_file():
        errors.append(f"Override thumbnail is missing: {Path(thumb_override).name}")
        effective_thumb = None
    if thumb_ambiguous or (not thumb_override and len(thumb_candidates) > 1 and not matched_thumb):
        errors.append(f"Multiple thumbnail matches ({len(thumb_candidates)}); select one in Inspector.")
        thumb_status = "Ambiguous"
    elif effective_thumb:
        thumb_status = "Override" if thumb_override else "Matched"
    else:
        thumb_status = "None"

    # Description resolution (never silently substitute empty text)
    desc_override = item.get("description_override")
    txt_candidates = list(item.get("txt_candidates") or [])
    matched_txt = item.get("matched_txt")
    txt_ambiguous = bool(item.get("txt_ambiguous")) and not matched_txt and desc_override is None
    effective_desc = ""
    desc_source = cfg.description_mode
    desc_version_id: str | None = None
    template_id: str | None = None
    desc_label = "Missing"

    if desc_override is not None and str(desc_override).strip():
        effective_desc = str(desc_override)
        desc_source = "custom"
        desc_label = "Custom Override"
    elif cfg.description_mode == "none":
        effective_desc = ""
        desc_source = "none"
        desc_label = "None"
    elif cfg.description_mode == "txt":
        if txt_ambiguous or (len(txt_candidates) > 1 and not matched_txt):
            errors.append(f"Multiple TXT matches ({len(txt_candidates)}); choose one in Inspector.")
            desc_label = "Ambiguous"
        elif matched_txt:
            raw_txt = str(item.get("txt_full_content") or "")
            if raw_txt.strip():
                effective_desc = raw_txt
                desc_label = "Matched TXT"
            else:
                errors.append("Matched TXT file is empty.")
                desc_label = "Empty TXT"
        else:
            errors.append("Missing matching .txt description (add custom text, switch to Template or None, or exclude this video).")
            desc_label = "Missing"
    elif cfg.description_mode == "template":
        if not cfg.template_content.strip():
            errors.append("No Description Template selected.")
            desc_label = "No Template"
        else:
            srt_override_raw = (item.get("srt_override") or "").strip() or None
            effective_srt_path = srt_override_raw or item.get("matched_srt")
            srt_text = str(item.get("srt_text") or "")
            cached_srt_src = item.get("_srt_text_source")
            if (not srt_text or cached_srt_src != effective_srt_path) and effective_srt_path and Path(effective_srt_path).is_file():
                try:
                    srt_text = extract_srt_plain_text(
                        Path(effective_srt_path).read_text(encoding="utf-8", errors="replace")
                    )
                    item["srt_text"] = srt_text
                    item["_srt_text_source"] = effective_srt_path
                except Exception:
                    srt_text = ""
            rendered, err = render_quick_template(
                engine,
                cfg.template_content,
                title=title or Path(video_path).stem,
                filename=str(item.get("filename") or ""),
                channel_name=cfg.channel_name,
                caption=str(item.get("txt_full_content") or ""),
                srt=srt_text,
                fixed_prefix_01=str(item.get("fixed_prefix_01") or ""),
                fixed_prefix_02=str(item.get("fixed_prefix_02") or ""),
                fixed_prefix=str(item.get("fixed_prefix") or ""),
                fixed_suffix=str(item.get("fixed_suffix") or ""),
            )
            if err:
                errors.append(err)
                desc_label = "Template Error"
            elif not rendered.strip():
                errors.append("Rendered template produced empty description.")
                desc_label = "Empty Template"
            else:
                effective_desc = rendered
                template_id = cfg.template_id
                desc_label = "Template"
    elif cfg.description_mode == "approved":
        vid_id = str(item.get("existing_video_id") or "")
        ap = approved_by_video.get(vid_id) if vid_id else None
        if ap and str(ap.get("approved_content") or "").strip():
            effective_desc = str(ap["approved_content"])
            desc_version_id = ap.get("approved_version_id")
            desc_label = "Approved"
        else:
            errors.append("No approved Description Studio entry found for this video and channel.")
            desc_label = "Unapproved"

    # SRT Subtitle resolution (optional by default, required only if toggle checked)
    srt_override = (item.get("srt_override") or "").strip() or None
    srt_candidates = list(item.get("srt_candidates") or [])
    matched_srt = item.get("matched_srt")
    srt_ambiguous = bool(item.get("srt_ambiguous")) and not srt_override and not matched_srt
    effective_srt = srt_override or matched_srt
    if srt_override and not Path(srt_override).is_file():
        errors.append(f"Assigned SRT file is missing: {Path(srt_override).name}")
        effective_srt = None

    effective_lang = (
        str(item.get("subtitle_language_override") or "").strip()
        or str(cfg.default_subtitle_language or "").strip()
        or str(item.get("srt_language_hint") or "").strip()
    )
    item_srt_enabled = (
        bool(item["subtitle_enabled_override"])
        if item.get("subtitle_enabled_override") is not None
        else bool(cfg.subtitle_enabled)
    )

    if not item_srt_enabled:
        srt_label = "Skipped" if effective_srt else "Off"
    elif srt_ambiguous or (not srt_override and len(srt_candidates) > 1 and not matched_srt):
        errors.append(f"Multiple SRT matches ({len(srt_candidates)}); choose one in Inspector.")
        srt_label = "Ambiguous"
    elif effective_srt:
        if item.get("srt_error"):
            errors.append(f"Invalid SRT: {item['srt_error']}")
            srt_label = "Invalid SRT"
        else:
            srt_label = "Override" if srt_override else "Matched"
            if effective_lang:
                srt_label = f"{srt_label} ({effective_lang})"
    else:
        srt_label = "Missing"
        if cfg.subtitle_required:
            errors.append("An SRT subtitle is required by the Video Elements setting.")

    # Tags & Audience
    effective_tags = (
        list(item["tags_override"])
        if item.get("tags_override") is not None
        else list(cfg.tags)
    )
    tags_chars = compute_tags_char_count(effective_tags)
    if tags_chars > MAX_YOUTUBE_TAGS_CHARS:
        errors.append(
            f"Tags exceed YouTube 500-character limit ({tags_chars}/500 chars; never silently truncated)."
        )

    effective_audience = (item.get("audience_override") or cfg.audience or "not_made_for_kids").strip()
    if effective_audience not in ("not_made_for_kids", "made_for_kids"):
        effective_audience = "not_made_for_kids"

    # Duplicate handling (strictly per-channel upload/queue state + active selection duplicates;
    # mere presence in local Video Library never blocks upload!)
    uploaded_on_channel = bool(item.get("uploaded_on_channel", False))
    queued_on_channel = bool(item.get("queued_on_channel", False))
    channel_upload_status = str(item.get("channel_upload_status") or "none")
    uploaded_channel_names = list(item.get("uploaded_channel_names") or [])
    if duplicate_in_selection_keys is not None:
        dup_in_batch = str(item.get("item_key") or "") in duplicate_in_selection_keys
    else:
        dup_in_batch = bool(item.get("duplicate_in_folder", False))

    is_dup = uploaded_on_channel or queued_on_channel or dup_in_batch
    allow_reupload = bool(item.get("allow_reupload", False))
    if is_dup and not allow_reupload:
        if uploaded_on_channel:
            warnings.append(
                "Already uploaded to this channel; enable 'Allow Re-upload' or keep excluded."
            )
        elif queued_on_channel:
            warnings.append(
                "Already queued or scheduled on this channel; enable 'Allow Re-upload' or keep excluded."
            )
        elif dup_in_batch:
            warnings.append(
                "Duplicate video content selected in this batch; deselect one copy or enable 'Allow Re-upload'."
            )

    selected = bool(item.get("selected", True))
    if not selected:
        computed_status = "EXCLUDED"
    elif errors:
        computed_status = "INVALID"
    elif is_dup and not allow_reupload:
        computed_status = "DUPLICATE"
    elif warnings:
        computed_status = "WARNING"
    else:
        computed_status = "READY"

    return {
        "item_key": item["item_key"],
        "selected": selected,
        "title": title,
        "video_path": video_path,
        "thumbnail_path": effective_thumb,
        "thumb_status": thumb_status,
        "description": effective_desc,
        "description_source": desc_source,
        "description_version_id": desc_version_id,
        "template_id": template_id,
        "desc_label": desc_label,
        "subtitle_enabled": bool(item_srt_enabled and effective_srt),
        "subtitle_path": effective_srt if item_srt_enabled else None,
        "subtitle_language": effective_lang,
        "srt_label": srt_label,
        "audience_setting": effective_audience,
        "tags": effective_tags,
        "tags_chars": tags_chars,
        "is_duplicate": is_dup,
        "uploaded_on_channel": uploaded_on_channel,
        "queued_on_channel": queued_on_channel,
        "channel_upload_status": channel_upload_status,
        "uploaded_channel_names": uploaded_channel_names,
        "allow_reupload": allow_reupload,
        "computed_status": computed_status,
        "errors": errors,
        "warnings": warnings,
    }


def analyze_batch_safety_warnings(
    selected_items: list[dict[str, Any]],
    cfg: QuickBatchConfig,
    schedule_preview: dict[str, Any] | None,
) -> tuple[list[str], list[str]]:
    """Return (threshold_warnings, all_safety_warnings) for batch pacing and soft limits."""
    threshold_warnings: list[str] = []
    other_warnings: list[str] = []
    n_selected = len(selected_items)

    if n_selected > SAFE_BATCH_SOFT_LIMIT:
        threshold_warnings.append(
            f"Batch size ({n_selected} videos) exceeds the recommended safe limit of "
            f"{SAFE_BATCH_SOFT_LIMIT} videos per batch/day. Consider splitting into smaller "
            f"batches or spreading uploads across multiple days with Schedule mode."
        )

    if cfg.visibility == "scheduled" and schedule_preview:
        per_day: dict[str, int] = {}
        for row in schedule_preview.get("rows") or []:
            ymd = str(row.get("local_datetime") or "")[:10]
            if ymd:
                per_day[ymd] = per_day.get(ymd, 0) + 1
        overloaded = [(d, c) for d, c in sorted(per_day.items()) if c > SAFE_BATCH_SOFT_LIMIT]
        if overloaded:
            details = ", ".join(f"{d} ({c} videos)" for d, c in overloaded)
            threshold_warnings.append(
                f"Schedule places more than {SAFE_BATCH_SOFT_LIMIT} videos on a single day "
                f"({details}). Consider lowering 'Max Videos / Day' or using Multi-Day Schedule."
            )
    elif cfg.visibility != "scheduled" and n_selected > SAFE_BATCH_SOFT_LIMIT:
        # Also advise multi-day Schedule explicitly when not already scheduled
        threshold_warnings.append(
            f"All {n_selected} videos will upload immediately in one session as '{cfg.visibility}'. "
            f"Using Multi-Day Schedule (<= {SAFE_BATCH_SOFT_LIMIT}/day) is safer for channel reputation."
        )

    if n_selected > 1 and max(int(cfg.cooldown_min_sec), int(cfg.cooldown_max_sec)) <= 0:
        other_warnings.append(
            "Inter-video safety cooldown is disabled (0s). Adding an 8–20s random delay reduces automation burst signals."
        )
    elif int(cfg.cooldown_min_sec) > int(cfg.cooldown_max_sec):
        other_warnings.append(
            f"Cooldown Min ({cfg.cooldown_min_sec}s) > Max ({cfg.cooldown_max_sec}s); "
            f"effective cooldown will use {cfg.cooldown_min_sec}s."
        )

    return threshold_warnings, threshold_warnings + other_warnings


def validate_quick_batch(
    resolved_items: list[dict[str, Any]],
    cfg: QuickBatchConfig,
    channel_record: dict[str, Any] | None,
    schedule_preview: dict[str, Any] | None,
) -> tuple[bool, list[str], list[str]]:
    """Evaluate complete batch readiness without silent fallbacks."""
    blocking: list[str] = []
    warnings: list[str] = []

    if channel_record is None or not cfg.channel_id:
        blocking.append("Select an enabled target YouTube channel.")
    elif not bool(channel_record.get("is_enabled", True)):
        blocking.append(f"Selected channel '{channel_record.get('name')}' is disabled.")

    selected = [r for r in resolved_items if r["selected"]]
    if not selected:
        blocking.append("Select at least one video to upload.")

    for r in selected:
        for err in r["errors"]:
            blocking.append(f"{r['title'] or Path(r['video_path']).name}: {err}")
        if r["is_duplicate"] and not r["allow_reupload"]:
            blocking.append(
                f"{r['title']}: duplicate video detected (deselect or check 'Allow Re-upload')."
            )
        for w in r["warnings"]:
            warnings.append(f"{r['title']}: {w}")

    if cfg.visibility == "scheduled":
        if schedule_preview is None:
            blocking.append("Schedule preview is pending.")
        else:
            for e in schedule_preview.get("errors") or []:
                blocking.append(f"Schedule: {e}")
            for un in schedule_preview.get("unscheduled_items") or []:
                blocking.append(
                    f"Schedule: '{un}' does not fit within the configured date range or daily limits."
                )
            for w in schedule_preview.get("warnings") or []:
                warnings.append(f"Schedule: {w}")

    _, safety_warnings = analyze_batch_safety_warnings(selected, cfg, schedule_preview)
    warnings.extend(safety_warnings)

    # Deduplicate messages preserving order
    def _dedup(xs: list[str]) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for x in xs:
            if x not in seen:
                seen.add(x)
                out.append(x)
        return out

    blocking = _dedup(blocking)
    warnings = _dedup(warnings)
    return (len(blocking) == 0, blocking, warnings)
