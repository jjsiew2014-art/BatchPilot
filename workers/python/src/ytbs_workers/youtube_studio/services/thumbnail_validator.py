"""Module G — Custom Thumbnail validator (existence, format magic bytes, dimensions, 2 MiB limit, SHA-256)."""

from __future__ import annotations

import hashlib
import struct
from pathlib import Path

from pydantic import BaseModel, Field

MAX_YOUTUBE_THUMBNAIL_BYTES = 2 * 1024 * 1024  # 2 MiB
MIN_YOUTUBE_THUMBNAIL_WIDTH = 640


class ThumbnailValidationResult(BaseModel):
    file_path: str
    filename: str
    exists: bool
    is_valid: bool
    mime_type: str = ""
    width: int | None = None
    height: int | None = None
    file_size: int = 0
    sha256: str = ""
    issues: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def _parse_image_header(data: bytes) -> tuple[str, int | None, int | None]:
    """Parse MIME type and (width, height) from PNG, JPEG, or WEBP headers with zero external dependencies."""
    # PNG: 8-byte signature + IHDR chunk (width, height at bytes 16..24)
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = struct.unpack(">II", data[16:24])
        return ("image/png", int(w), int(h))

    # JPEG: starts with FFD8, scan markers for SOF0..SOF3
    if len(data) >= 4 and data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3):
                h, w = struct.unpack(">HH", data[i + 5 : i + 9])
                return ("image/jpeg", int(w), int(h))
            if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                i += 2
                continue
            if i + 4 > len(data):
                break
            seg_len = struct.unpack(">H", data[i + 2 : i + 4])[0]
            if seg_len < 2:
                break
            i += 2 + seg_len
        return ("image/jpeg", None, None)

    # WEBP: RIFF....WEBP
    if len(data) >= 30 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        chunk = data[12:16]
        if chunk == b"VP8X" and len(data) >= 30:
            w = 1 + int.from_bytes(data[24:27], "little")
            h = 1 + int.from_bytes(data[27:30], "little")
            return ("image/webp", w, h)
        if chunk == b"VP8 " and len(data) >= 30:
            w = struct.unpack("<H", data[26:28])[0] & 0x3FFF
            h = struct.unpack("<H", data[28:30])[0] & 0x3FFF
            return ("image/webp", int(w), int(h))
        if chunk == b"VP8L" and len(data) >= 25:
            bits = struct.unpack("<I", data[21:25])[0]
            w = (bits & 0x3FFF) + 1
            h = ((bits >> 14) & 0x3FFF) + 1
            return ("image/webp", int(w), int(h))
        return ("image/webp", None, None)

    return ("", None, None)


def validate_thumbnail_file(file_path: str | Path) -> ThumbnailValidationResult:
    p = Path(file_path)
    if not p.exists() or not p.is_file():
        return ThumbnailValidationResult(
            file_path=str(p),
            filename=p.name,
            exists=False,
            is_valid=False,
            issues=[f"Thumbnail file does not exist: {p}"],
        )

    size = p.stat().st_size
    issues: list[str] = []
    warnings: list[str] = []

    if size <= 0:
        issues.append("Thumbnail image file is empty (0 bytes).")
    if size > MAX_YOUTUBE_THUMBNAIL_BYTES:
        issues.append(
            f"Thumbnail file exceeds YouTube 2 MiB limit ({size} bytes > {MAX_YOUTUBE_THUMBNAIL_BYTES})."
        )

    raw_head = b""
    digest = hashlib.sha256()
    with p.open("rb") as fh:
        first_chunk = fh.read(65536)
        raw_head = first_chunk
        digest.update(first_chunk)
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            digest.update(chunk)

    mime, width, height = _parse_image_header(raw_head)
    if not mime:
        issues.append("Unsupported or corrupted image file (expected valid JPG, PNG, or WEBP).")
    else:
        if width is not None and width < MIN_YOUTUBE_THUMBNAIL_WIDTH:
            issues.append(
                f"Thumbnail width {width}px is below YouTube minimum ({MIN_YOUTUBE_THUMBNAIL_WIDTH}px)."
            )
        elif width is not None and height is not None and (width < 1280 or height < 720):
            warnings.append(
                f"Thumbnail dimensions {width}x{height} are below recommended 1280x720 (16:9)."
            )

    return ThumbnailValidationResult(
        file_path=str(p.resolve()),
        filename=p.name,
        exists=True,
        is_valid=(len(issues) == 0),
        mime_type=mime,
        width=width,
        height=height,
        file_size=size,
        sha256=digest.hexdigest(),
        issues=issues,
        warnings=warnings,
    )
