"""Phase 3 Python Workers unit tests: file validation, IANA/DST formatting, templates, schedule reports."""

from __future__ import annotations

import json
from pathlib import Path

from ytbs_workers.main import worker_capabilities
from ytbs_workers.reporting import ReportExporter
from ytbs_workers.scheduling import (
    export_schedule_templates_bundle,
    format_utc_in_timezone,
    import_schedule_templates_bundle,
    list_common_iana_timezones,
    validate_media_file,
    validate_timezone_name,
)


def test_worker_capabilities_phase3_boundary() -> None:
    caps = worker_capabilities()
    assert int(caps["phase"]) >= 3
    assert "csv" in caps["schedule_reports"]
    assert "playwright_youtube_studio" in caps["upload_adapters"]


def test_validate_media_file_checks(tmp_path: Path) -> None:
    missing = validate_media_file(tmp_path / "does_not_exist.mp4")
    assert not missing.passed
    assert not missing.exists

    empty = tmp_path / "empty.mp4"
    empty.write_bytes(b"")
    empty_rep = validate_media_file(empty)
    assert not empty_rep.passed
    assert empty_rep.size_bytes == 0

    good = tmp_path / "good_mv.mp4"
    good.write_bytes(b"MP4_HEADER_BYTES_1234567890")
    good_rep = validate_media_file(good, stability_delay_sec=0.05)
    assert good_rep.passed
    assert good_rep.readable
    assert not good_rep.is_growing


def test_iana_timezones_and_dst_formatting() -> None:
    assert validate_timezone_name("UTC")
    assert validate_timezone_name("Asia/Kuala_Lumpur")
    assert validate_timezone_name("America/New_York")
    assert not validate_timezone_name("Invalid/Mars_Time")

    zones = list_common_iana_timezones()
    assert "Asia/Kuala_Lumpur" in zones
    assert "UTC" in zones

    # KL is UTC+8
    assert format_utc_in_timezone("2030-05-01T01:00:00Z", "Asia/Kuala_Lumpur") == "2030-05-01 09:00 (Asia/Kuala_Lumpur)"
    # NY in winter (EST = UTC-5) vs summer (EDT = UTC-4)
    assert format_utc_in_timezone("2030-01-15T17:00:00Z", "America/New_York") == "2030-01-15 12:00 (America/New_York)"
    assert format_utc_in_timezone("2030-07-15T16:00:00Z", "America/New_York") == "2030-07-15 12:00 (America/New_York)"


def test_schedule_template_bundle_roundtrip(tmp_path: Path) -> None:
    src = [
        {
            "name": "Daily KL Evening",
            "description": "1 video daily at 20:00 MYT",
            "config_json": json.dumps({"timezone": "Asia/Kuala_Lumpur", "times": ["20:00"], "max_per_day": 1}),
        }
    ]
    out = export_schedule_templates_bundle(src, tmp_path / "templates.json")
    assert out.is_file()
    loaded = import_schedule_templates_bundle(out)
    assert len(loaded) == 1
    assert loaded[0]["name"] == "Daily KL Evening"
    assert json.loads(loaded[0]["config_json"])["timezone"] == "Asia/Kuala_Lumpur"


def test_schedule_report_exports_csv_json_html(tmp_path: Path) -> None:
    exporter = ReportExporter(tmp_path / "reports")
    sample_summary = {
        "generated_at": "2030-05-01T00:00:00Z",
        "total_publications": 5,
        "upcoming_count": 3,
        "ready_count": 2,
        "execution_pending_count": 1,
        "requires_attention_count": 1,
        "paused_count": 0,
        "cancelled_count": 0,
        "unresolved_conflicts": 1,
        "failed_validations": 1,
        "by_day": [{"bucket": "2030-05-01", "count": 3}],
        "by_week": [{"bucket": "2030-W18", "count": 5}],
        "by_month": [{"bucket": "2030-05", "count": 5}],
        "by_channel": [
            {"channel_id": "ch-1", "channel_name": "KL Hits", "total": 5, "scheduled": 3, "ready": 2, "attention": 1, "cancelled": 0}
        ],
        "upcoming": [
            {
                "id": "pub-1",
                "channel_name": "KL Hits",
                "video_filename": "001.mp4",
                "title": "Song 001",
                "intended_local_datetime": "2030-05-01T12:00",
                "scheduled_at_utc": "2030-05-01T04:00:00Z",
                "timezone": "Asia/Kuala_Lumpur",
                "status": "ready",
                "validation_status": "pass",
                "description_status": "approved",
            }
        ],
        "conflicts": [
            {
                "id": "c-1",
                "publication_id": "pub-2",
                "conflict_code": "SLOT_COLLISION",
                "severity": "blocked",
                "message": "Slot occupied",
                "suggested_resolution": "Move to next slot",
            }
        ],
        "failed_items": [],
        "cancelled_items": [],
    }

    for fmt in ("csv", "json", "html"):
        res = exporter.export_schedule_report(sample_summary, fmt)
        p = Path(res.file_path)
        assert p.is_file()
        text = p.read_text(encoding="utf-8")
        assert "KL Hits" in text
        if fmt == "html":
            assert "execution_pending" in text
            assert "Local Scheduling Notice" in text
