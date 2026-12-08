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


SYSTEM_TIMEZONE_SENTINEL = "SYSTEM_DEFAULT"

COMMON_IANA_TIMEZONES: tuple[str, ...] = (
    "Pacific/Midway",
    "Pacific/Honolulu",
    "America/Anchorage",
    "America/Los_Angeles",
    "America/Vancouver",
    "America/Phoenix",
    "America/Denver",
    "America/Chicago",
    "America/Mexico_City",
    "America/New_York",
    "America/Toronto",
    "America/Bogota",
    "America/Lima",
    "America/Halifax",
    "America/Santiago",
    "America/St_Johns",
    "America/Sao_Paulo",
    "America/Argentina/Buenos_Aires",
    "Atlantic/Azores",
    "UTC",
    "Europe/London",
    "Europe/Dublin",
    "Europe/Lisbon",
    "Africa/Casablanca",
    "Europe/Paris",
    "Europe/Berlin",
    "Europe/Madrid",
    "Europe/Rome",
    "Europe/Amsterdam",
    "Europe/Zurich",
    "Europe/Stockholm",
    "Europe/Warsaw",
    "Africa/Lagos",
    "Europe/Athens",
    "Europe/Helsinki",
    "Europe/Bucharest",
    "Africa/Cairo",
    "Africa/Johannesburg",
    "Asia/Jerusalem",
    "Europe/Istanbul",
    "Europe/Moscow",
    "Asia/Riyadh",
    "Asia/Dubai",
    "Asia/Tehran",
    "Asia/Karachi",
    "Asia/Tashkent",
    "Asia/Kolkata",
    "Asia/Kathmandu",
    "Asia/Dhaka",
    "Asia/Almaty",
    "Asia/Yangon",
    "Asia/Bangkok",
    "Asia/Ho_Chi_Minh",
    "Asia/Jakarta",
    "Asia/Kuala_Lumpur",
    "Asia/Singapore",
    "Asia/Hong_Kong",
    "Asia/Shanghai",
    "Asia/Taipei",
    "Asia/Manila",
    "Australia/Perth",
    "Asia/Tokyo",
    "Asia/Seoul",
    "Australia/Adelaide",
    "Australia/Darwin",
    "Australia/Brisbane",
    "Australia/Sydney",
    "Australia/Melbourne",
    "Pacific/Guam",
    "Pacific/Auckland",
    "Pacific/Fiji",
    "Pacific/Kiritimati",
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


def detect_system_iana_timezone() -> str:
    """Detect the host OS local IANA timezone (e.g. 'Asia/Kuala_Lumpur'), falling back to 'UTC'."""
    try:
        from PySide6.QtCore import QTimeZone

        raw = bytes(QTimeZone.systemTimeZoneId()).decode("utf-8", errors="ignore").strip()
        if raw and validate_timezone_name(raw):
            return raw
    except Exception:
        pass

    try:
        local_tz = datetime.now().astimezone().tzinfo
        key = getattr(local_tz, "key", None)
        if isinstance(key, str) and validate_timezone_name(key):
            return key
    except Exception:
        pass

    return "UTC"


def get_timezone_offset_minutes(tz_name: str, at_dt: datetime | None = None) -> int | None:
    """Return integer UTC offset in minutes for an IANA timezone at `at_dt` (default now UTC)."""
    cleaned = (tz_name or "").strip()
    if not cleaned:
        return None
    try:
        tz = ZoneInfo(cleaned)
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        return None
    ref = at_dt if at_dt is not None else datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    offset = ref.astimezone(tz).utcoffset()
    if offset is None:
        return None
    return int(round(offset.total_seconds() / 60))


def format_utc_offset(tz_name: str, at_dt: datetime | None = None) -> str:
    """Format an IANA timezone's UTC offset as e.g. 'UTC+08:00', 'UTC-05:00', or 'UTC+00:00'."""
    mins = get_timezone_offset_minutes(tz_name, at_dt=at_dt)
    if mins is None:
        return ""
    sign = "+" if mins >= 0 else "-"
    abs_m = abs(mins)
    return f"UTC{sign}{abs_m // 60:02d}:{abs_m % 60:02d}"


def timezones_have_same_offset(
    tz_a: str,
    tz_b: str,
    at_dt: datetime | None = None,
) -> bool:
    """Return True if both IANA timezones resolve to the same UTC offset at `at_dt`."""
    off_a = get_timezone_offset_minutes(tz_a, at_dt=at_dt)
    off_b = get_timezone_offset_minutes(tz_b, at_dt=at_dt)
    if off_a is None or off_b is None:
        return (tz_a or "").strip() == (tz_b or "").strip()
    return off_a == off_b


def list_common_iana_timezones() -> list[str]:
    """Return common IANA timezones first, followed by remaining sorted IANA zones."""
    all_zones = available_timezones()
    ordered = [z for z in COMMON_IANA_TIMEZONES if z in all_zones or validate_timezone_name(z)]
    seen = set(ordered)
    rest = sorted(z for z in all_zones if z not in seen and "/" in z)
    return ordered + rest


def format_timezone_label(tz_value: str, at_dt: datetime | None = None) -> str:
    """Format an IANA timezone (or SYSTEM_TIMEZONE_SENTINEL) with its UTC offset for UI display."""
    cleaned = (tz_value or "").strip()
    if not cleaned or cleaned == SYSTEM_TIMEZONE_SENTINEL:
        sys_tz = detect_system_iana_timezone()
        sys_off = format_utc_offset(sys_tz, at_dt=at_dt) or "UTC+00:00"
        return f"Use System Timezone ({sys_off} · {sys_tz})"
    off = format_utc_offset(cleaned, at_dt=at_dt)
    return f"({off}) {cleaned}" if off else cleaned


def list_international_timezone_entries(
    at_dt: datetime | None = None,
    *,
    include_system_default: bool = True,
) -> list[tuple[str, str]]:
    """Return sorted `(tz_value, display_label)` pairs with UTC offsets for international timezones."""
    all_zones = available_timezones()
    sys_tz = detect_system_iana_timezone()
    candidates: list[str] = []
    seen: set[str] = set()
    for z in [sys_tz, *COMMON_IANA_TIMEZONES]:
        if z and z not in seen and (z in all_zones or validate_timezone_name(z)):
            seen.add(z)
            candidates.append(z)

    candidates.sort(
        key=lambda z: (
            get_timezone_offset_minutes(z, at_dt=at_dt) or 0,
            0 if z == "UTC" else 1,
            z,
        )
    )
    entries: list[tuple[str, str]] = [
        (z, format_timezone_label(z, at_dt=at_dt)) for z in candidates
    ]
    if include_system_default:
        entries.insert(
            0,
            (
                SYSTEM_TIMEZONE_SENTINEL,
                format_timezone_label(SYSTEM_TIMEZONE_SENTINEL, at_dt=at_dt),
            ),
        )
    return entries


def extract_iana_timezone(raw_text: str) -> str:
    """Extract raw IANA zone or SYSTEM_TIMEZONE_SENTINEL from a formatted UI label or plain input."""
    cleaned = (raw_text or "").strip()
    low = cleaned.lower()
    if (
        not cleaned
        or cleaned == SYSTEM_TIMEZONE_SENTINEL
        or low.startswith("use system timezone")
        or low.startswith("follow system")
    ):
        return SYSTEM_TIMEZONE_SENTINEL
    if low.startswith("(utc") and ")" in cleaned:
        after = cleaned.split(")", 1)[1].strip()
        if after:
            return after
    return cleaned


def resolve_timezone_value(raw_value: str) -> str:
    """Resolve UI timezone selection (`SYSTEM_DEFAULT` or formatted label) to a concrete IANA timezone."""
    extracted = extract_iana_timezone(raw_value)
    if extracted == SYSTEM_TIMEZONE_SENTINEL:
        return detect_system_iana_timezone()
    return extracted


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
