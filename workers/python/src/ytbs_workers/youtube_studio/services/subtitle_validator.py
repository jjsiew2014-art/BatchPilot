"""SRT Subtitle file validator and advisory language hint detector."""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel, Field

_CUE_TIMING_RE = re.compile(
    r"^\s*(\d{2}):(\d{2}):(\d{2})[,\.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,\.](\d{3})(?:\s.*)?$"
)


def _validate_cue_timing_match(m: re.Match[str]) -> str | None:
    h1, m1, s1, ms1, h2, m2, s2, ms2 = (int(x) for x in m.groups())
    if m1 >= 60 or s1 >= 60 or m2 >= 60 or s2 >= 60:
        return "Subtitle cue timing contains out-of-range minutes or seconds (expected 00..59)."
    start_ms = ((h1 * 3600) + (m1 * 60) + s1) * 1000 + ms1
    end_ms = ((h2 * 3600) + (m2 * 60) + s2) * 1000 + ms2
    if end_ms <= start_ms:
        return "Subtitle cue end time must be strictly after start time."
    return None
_LANG_SUFFIX_RE = re.compile(
    r"(?:^|[._-])(en|zh|zh-hans|zh-hant|ms|es|ja|ko|fr|de|id|pt|vi|th|hi|ar)$",
    re.IGNORECASE,
)


class SubtitleValidationResult(BaseModel):
    file_path: str
    filename: str
    exists: bool
    is_valid: bool
    encoding: str = ""
    cue_count: int = 0
    file_size: int = 0
    preview_text: str = ""
    language_hint: str | None = None
    error_message: str | None = None
    warnings: list[str] = Field(default_factory=list)


def detect_srt_language_hint(filename: str) -> str | None:
    """Detect optional advisory ISO language code from subtitle filename (e.g. Song_A.en.srt)."""
    stem = Path(filename).stem
    m = _LANG_SUFFIX_RE.search(stem)
    if m:
        return m.group(1).lower()
    return None


def _decode_srt_bytes(raw: bytes) -> tuple[str, str]:
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16"), "utf-16"
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig"), "utf-8-sig"
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace"), "utf-8-replace"


def validate_subtitle_file(path: str | Path) -> SubtitleValidationResult:
    p = Path(path)
    if not p.exists() or not p.is_file():
        return SubtitleValidationResult(
            file_path=str(p),
            filename=p.name,
            exists=False,
            is_valid=False,
            error_message=f"Subtitle file does not exist: {p}",
        )

    if p.suffix.lower() != ".srt":
        return SubtitleValidationResult(
            file_path=str(p.resolve()),
            filename=p.name,
            exists=True,
            is_valid=False,
            file_size=p.stat().st_size,
            error_message=f"Unsupported subtitle format '{p.suffix}' (only .srt is supported).",
        )

    size = p.stat().st_size
    if size <= 0:
        return SubtitleValidationResult(
            file_path=str(p.resolve()),
            filename=p.name,
            exists=True,
            is_valid=False,
            file_size=0,
            error_message="Subtitle .srt file is empty (0 bytes).",
        )

    raw = p.read_bytes()
    if b"\x00" in raw and not (raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff")):
        return SubtitleValidationResult(
            file_path=str(p.resolve()),
            filename=p.name,
            exists=True,
            is_valid=False,
            file_size=size,
            error_message="Subtitle .srt file appears to contain invalid binary bytes.",
        )

    text, encoding = _decode_srt_bytes(raw)
    lines = text.splitlines()
    cue_count = 0
    spoken_lines: list[str] = []
    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        m_cue = _CUE_TIMING_RE.match(line)
        if m_cue:
            cue_err = _validate_cue_timing_match(m_cue)
            if cue_err:
                return SubtitleValidationResult(
                    file_path=str(p.resolve()),
                    filename=p.name,
                    exists=True,
                    is_valid=False,
                    encoding=encoding,
                    cue_count=cue_count,
                    file_size=size,
                    language_hint=detect_srt_language_hint(p.name),
                    error_message=cue_err,
                )
            cue_count += 1
            continue
        if "-->" in line:
            return SubtitleValidationResult(
                file_path=str(p.resolve()),
                filename=p.name,
                exists=True,
                is_valid=False,
                encoding=encoding,
                cue_count=cue_count,
                file_size=size,
                language_hint=detect_srt_language_hint(p.name),
                error_message="Subtitle file contains malformed SRT cue timing (expected HH:MM:SS,mmm --> HH:MM:SS,mmm).",
            )
        if line.isdigit() and cue_count >= 0:
            continue
        spoken_lines.append(line)

    lang_hint = detect_srt_language_hint(p.name)
    warnings: list[str] = []
    if cue_count == 0:
        return SubtitleValidationResult(
            file_path=str(p.resolve()),
            filename=p.name,
            exists=True,
            is_valid=False,
            encoding=encoding,
            cue_count=0,
            file_size=size,
            language_hint=lang_hint,
            error_message="Subtitle file does not contain valid SRT timing cues (HH:MM:SS,mmm --> HH:MM:SS,mmm).",
        )

    preview = " | ".join(spoken_lines[:4])
    if len(preview) > 240:
        preview = preview[:237] + "..."

    if not lang_hint:
        warnings.append("No language code suffix detected in filename (optional; can be selected manually).")

    return SubtitleValidationResult(
        file_path=str(p.resolve()),
        filename=p.name,
        exists=True,
        is_valid=True,
        encoding=encoding,
        cue_count=cue_count,
        file_size=size,
        preview_text=preview,
        language_hint=lang_hint,
        warnings=warnings,
    )
