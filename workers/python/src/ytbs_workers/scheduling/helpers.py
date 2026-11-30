"""Supporting scheduling worker helpers: media file checks, IANA timezone display, template import/export."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from pydantic import BaseModel, Field


COMMON_IANA_TIMEZONES: tuple[str, ...] = (
    "UTC",
    "Asia/Kuala_Lumpur",
    "Asia/Singapore",
    "Asia/Hong_Kong",
    "Asia/Shanghai",
    "Asia/Taipei",
    "Asia/Tokyo",
    "Asia/Seoul",
    "Asia/Bangkok",
    "Asia/Jakarta",
    "Asia/Manila",
    "Asia/Kolkata",
    "Asia/Dubai",
    "Australia/Sydney",
    "Europe/London",
    "Europe/Paris",
    "Europe/Berlin",
    "America/New_York",
    "America/Chicago",
    "America/Denver",
    "America/Los_Angeles",
    "America/Toronto",
    "America/Sao_Paulo",
)


class FileCheckReport(BaseModel):
    path: str
    exists: bool
    is_file: bool
    readable: bool
    size_bytes: int = 0
    is_growing: bool = False
    issues: list[str] = Field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.exists and self.is_file and self.readable and self.size_bytes > 0 and not self.is_growing


class ScheduleTemplateEntry(BaseModel):
    name: str
    description: str = ""
    config_json: str


class ScheduleTemplateBundle(BaseModel):
    schema_version: str = "1.0"
    exported_at: str
    templates: list[ScheduleTemplateEntry] = Field(default_factory=list)


def validate_media_file(
    file_path: str | Path,
    stability_delay_sec: float = 0.0,
) -> FileCheckReport:
    """Inspect a local video file for existence, readability, non-zero size, and optional write stability."""
    p = Path(file_path)
    issues: list[str] = []
    if not p.exists():
        return FileCheckReport(
            path=str(p),
            exists=False,
            is_file=False,
            readable=False,
            size_bytes=0,
            is_growing=False,
            issues=[f"Video file does not exist: {p}"],
        )
    if not p.is_file():
        return FileCheckReport(
            path=str(p),
            exists=True,
            is_file=False,
            readable=False,
            size_bytes=0,
            is_growing=False,
            issues=[f"Path is not a regular file: {p}"],
        )

    size1 = p.stat().st_size
    readable = False
    try:
        with p.open("rb") as fh:
            fh.read(16)
        readable = True
    except OSError as exc:
        issues.append(f"Video file cannot be read: {exc}")

    if size1 <= 0:
        issues.append("Video file size is 0 bytes.")

    is_growing = False
    if stability_delay_sec > 0.0:
        time.sleep(stability_delay_sec)
        try:
            size2 = p.stat().st_size
            if size2 != size1:
                is_growing = True
                issues.append(f"Video file is still being written ({size1} -> {size2} bytes).")
        except OSError as exc:
            issues.append(f"Video file became unreadable during stability check: {exc}")

    return FileCheckReport(
        path=str(p),
        exists=True,
        is_file=True,
        readable=readable,
        size_bytes=size1,
        is_growing=is_growing,
        issues=issues,
    )


def validate_timezone_name(tz_name: str) -> bool:
    """Validate an IANA timezone string using Python's zoneinfo + tzdata."""
    cleaned = (tz_name or "").strip()
    if not cleaned:
        return False
    try:
        ZoneInfo(cleaned)
        return True
    except ZoneInfoNotFoundError:
        return False


def list_common_iana_timezones() -> list[str]:
    """Return common IANA timezones first, followed by remaining sorted IANA zones."""
    all_zones = available_timezones()
    ordered = [z for z in COMMON_IANA_TIMEZONES if z in all_zones or validate_timezone_name(z)]
    seen = set(ordered)
    rest = sorted(z for z in all_zones if z not in seen and "/" in z)
    return ordered + rest


def format_utc_in_timezone(utc_rfc3339: str, tz_name: str) -> str:
    """Convert an RFC3339 UTC string into local display string YYYY-MM-DD HH:MM (TZ)."""
    cleaned = utc_rfc3339.replace("Z", "+00:00")
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    tz = ZoneInfo(tz_name)
    local_dt = dt.astimezone(tz)
    return local_dt.strftime("%Y-%m-%d %H:%M") + f" ({tz_name})"


def export_schedule_templates_bundle(
    templates: list[dict[str, Any]],
    target_path: str | Path,
) -> Path:
    """Export schedule templates to a portable JSON bundle."""
    entries: list[ScheduleTemplateEntry] = []
    for t in templates:
        cfg = t.get("config_json", "{}")
        if not isinstance(cfg, str):
            cfg = json.dumps(cfg, ensure_ascii=False)
        # Validate JSON
        json.loads(cfg)
        entries.append(
            ScheduleTemplateEntry(
                name=str(t.get("name", "")).strip() or "Unnamed Template",
                description=str(t.get("description", "")),
                config_json=cfg,
            )
        )
    bundle = ScheduleTemplateBundle(
        exported_at=datetime.now(timezone.utc).isoformat(),
        templates=entries,
    )
    out = Path(target_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(bundle.model_dump_json(indent=2), encoding="utf-8")
    return out.resolve()


def import_schedule_templates_bundle(source_path: str | Path) -> list[dict[str, str]]:
    """Read and validate a schedule template JSON bundle."""
    raw = Path(source_path).read_text(encoding="utf-8")
    data = json.loads(raw)
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict) and isinstance(data.get("templates"), list):
        items = data["templates"]
    else:
        raise ValueError("Invalid schedule template bundle: expected 'templates' list.")

    parsed: list[dict[str, str]] = []
    for item in items:
        name = str(item.get("name", "")).strip()
        if not name:
            raise ValueError("Each schedule template must include a non-empty 'name'.")
        cfg = item.get("config_json", "{}")
        if not isinstance(cfg, str):
            cfg = json.dumps(cfg, ensure_ascii=False)
        json.loads(cfg)
        parsed.append(
            {
                "name": name,
                "description": str(item.get("description", "")),
                "config_json": cfg,
            }
        )
    return parsed
