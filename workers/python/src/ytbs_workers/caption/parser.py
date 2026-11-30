"""Unicode-safe TXT caption parser supporting UTF-8, UTF-8 BOM, UTF-16 LE/BE, CRLF/LF."""

from __future__ import annotations

import codecs
import unicodedata
from enum import Enum
from pathlib import Path

from pydantic import BaseModel


class CaptionStatus(str, Enum):
    MATCHED = "matched"
    MISSING_CAPTION = "missing_caption"
    EMPTY_CAPTION = "empty_caption"
    INVALID_CAPTION = "invalid_caption"
    ORPHAN_CAPTION = "orphan_caption"
    MANUALLY_ASSIGNED = "manually_assigned"


class CaptionParseResult(BaseModel):
    filename: str
    normalized_stem: str
    file_path: str
    encoding: str
    line_ending: str
    full_content: str
    content_preview: str
    is_empty: bool
    is_invalid: bool
    error_message: str | None = None


def normalize_stem(path: Path | str) -> str:
    """Normalize filename stem with Unicode NFC + lowercase for cross-platform exact matching."""
    stem = Path(path).stem
    return unicodedata.normalize("NFC", stem).strip().lower()


def _decode_bytes(raw: bytes) -> tuple[str, str]:
    if not raw:
        return "", "utf-8"
    if raw.startswith(codecs.BOM_UTF8):
        return raw[len(codecs.BOM_UTF8) :].decode("utf-8"), "utf-8-bom"
    if raw.startswith(codecs.BOM_UTF16_LE):
        return raw[len(codecs.BOM_UTF16_LE) :].decode("utf-16-le"), "utf-16-le"
    if raw.startswith(codecs.BOM_UTF16_BE):
        return raw[len(codecs.BOM_UTF16_BE) :].decode("utf-16-be"), "utf-16-be"
    if b"\x00" in raw:
        raise UnicodeDecodeError("utf-8", raw, 0, 1, "NUL byte detected in non-UTF-16 file")
    return raw.decode("utf-8"), "utf-8"


def parse_caption_file(path: Path | str) -> CaptionParseResult:
    """Parse a TXT caption file safely without crashing on invalid encodings or binary content."""
    p = Path(path)
    filename = p.name
    stem = normalize_stem(p)
    abs_path = str(p.resolve()) if p.exists() else str(p)

    try:
        raw = p.read_bytes()
    except OSError as exc:
        return CaptionParseResult(
            filename=filename,
            normalized_stem=stem,
            file_path=abs_path,
            encoding="unknown",
            line_ending="unknown",
            full_content="",
            content_preview="",
            is_empty=False,
            is_invalid=True,
            error_message=f"Could not read caption file: {exc}",
        )

    try:
        text, encoding = _decode_bytes(raw)
    except UnicodeDecodeError as exc:
        return CaptionParseResult(
            filename=filename,
            normalized_stem=stem,
            file_path=abs_path,
            encoding="invalid",
            line_ending="unknown",
            full_content="",
            content_preview="",
            is_empty=False,
            is_invalid=True,
            error_message=f"Invalid text encoding: {exc}",
        )

    if "\r\n" in text:
        line_ending = "crlf"
    elif "\r" in text:
        line_ending = "cr"
    else:
        line_ending = "lf"

    normalized_text = text.replace("\r\n", "\n").replace("\r", "\n")
    trimmed = normalized_text.strip()
    return CaptionParseResult(
        filename=filename,
        normalized_stem=stem,
        file_path=abs_path,
        encoding=encoding,
        line_ending=line_ending,
        full_content=normalized_text,
        content_preview=trimmed[:240],
        is_empty=(len(trimmed) == 0),
        is_invalid=False,
        error_message=None,
    )
