"""Unit tests for YT Batch Studio Python Workers (caption, Jinja2, Mock AI, browser, mock upload, reports)."""

from __future__ import annotations

import codecs
from pathlib import Path

import pytest

from ytbs_workers.browser import (
    BrowserManager,
    BrowserProfileManager,
    ProfileIsolationError,
    ProfileStatus,
    SecurityChallengeDetectedError,
    redact_sensitive_text,
)
from ytbs_workers.caption import normalize_stem, parse_caption_file
from ytbs_workers.description import (
    AIGenerationError,
    DescriptionGenerationRequest,
    DescriptionTemplateEngine,
    ModelConfig,
    TemplateContext,
    TemplateRenderError,
    create_default_ai_service,
)
from ytbs_workers.reporting import ReportExporter, UnsupportedReportFormatError
from ytbs_workers.upload import (
    MockUploadAdapter,
    MockUploadMode,
    UploadOutcomeStatus,
    UploadRequest,
)


def test_caption_parser_utf8_bom_utf16_empty_and_invalid(tmp_path: Path) -> None:
    bom_file = tmp_path / "夜晚_Lagu.txt"
    bom_file.write_bytes(codecs.BOM_UTF8 + "你好世界\r\nSelamat Malam\r\nHello".encode("utf-8"))
    res = parse_caption_file(bom_file)
    assert not res.is_invalid
    assert not res.is_empty
    assert res.encoding == "utf-8-bom"
    assert res.line_ending == "crlf"
    assert "你好世界" in res.full_content
    assert "Selamat Malam" in res.full_content
    assert normalize_stem(bom_file) == "夜晚_lagu"

    utf16_file = tmp_path / "track16.txt"
    utf16_file.write_bytes(codecs.BOM_UTF16_LE + "Lirik UTF-16 中文".encode("utf-16-le"))
    res16 = parse_caption_file(utf16_file)
    assert not res16.is_invalid
    assert res16.encoding == "utf-16-le"
    assert res16.full_content == "Lirik UTF-16 中文"

    empty_file = tmp_path / "empty.txt"
    empty_file.write_text("   \r\n  ", encoding="utf-8")
    res_empty = parse_caption_file(empty_file)
    assert res_empty.is_empty
    assert not res_empty.is_invalid

    invalid_file = tmp_path / "binary.txt"
    invalid_file.write_bytes(b"\x00\xff\x80\x00\xfe")
    res_invalid = parse_caption_file(invalid_file)
    assert res_invalid.is_invalid
    assert res_invalid.error_message is not None


def test_description_template_engine_renders_all_variables_and_handles_errors() -> None:
    engine = DescriptionTemplateEngine()
    template = (
        "{{ title }} - {{ artist }}\n"
        "{{ lyrics }}\n"
        "File: {{ filename }} | Date: {{ upload_date }} | Channel: {{ channel_name }}"
    )
    ctx = TemplateContext(
        title="Midnight Rain",
        artist="Acoustic Studio",
        lyrics="Line 1\nLine 2",
        filename="001.mp4",
        upload_date="2026-11-19",
        channel_name="Late Night Lyrics",
    )
    rendered = engine.render(template, ctx)
    assert "Midnight Rain - Acoustic Studio" in rendered
    assert "Line 1\nLine 2" in rendered
    assert "001.mp4" in rendered
    assert "2026-11-19" in rendered
    assert "Late Night Lyrics" in rendered

    with pytest.raises(TemplateRenderError):
        engine.render("{{ unclosed_tag", ctx)


def test_mock_ai_provider_offline_and_factual_and_error_handling() -> None:
    service = create_default_ai_service()
    assert "mock" in service.list_providers()
    assert "openai_compatible" in service.list_providers()

    req = DescriptionGenerationRequest(
        title="Starlight",
        artist="",
        channel_name="Demo Channel",
        filename="001.mp4",
        caption_text="夜晚的星光\nStarlight lyrics",
    )
    cfg = ModelConfig(provider_name="mock", model_name="mock-deterministic-v1")
    result = service.generate_description(req, cfg)
    assert result.is_mock is True
    assert "Starlight" in result.generated_text
    assert "夜晚的星光" in result.generated_text
    assert "Mock AI Provider" in result.generated_text
    # Must never invent copyright ownership or fake record labels
    assert "copyright ©" not in result.generated_text.lower()

    with pytest.raises(AIGenerationError) as exc_info:
        service.generate_description(req, ModelConfig(provider_name="nonexistent"))
    assert exc_info.value.code == "PROVIDER_NOT_FOUND"

    # OpenAI-compatible provider without base_url raises structured error cleanly
    with pytest.raises(AIGenerationError) as exc_info2:
        service.generate_description(req, ModelConfig(provider_name="openai_compatible"))
    assert exc_info2.value.code == "MISSING_BASE_URL"


def test_browser_profile_isolation_and_secret_redaction_and_security_challenge(tmp_path: Path) -> None:
    pm = BrowserProfileManager(tmp_path / "profiles")
    p1 = pm.allocate_profile_dir("channel_001")
    p2 = pm.allocate_profile_dir("channel_002")

    pm.register_channel_profile("ch-1", p1)
    pm.register_channel_profile("ch-2", p2)

    # Sharing a profile directory between channels must be rejected
    with pytest.raises(ProfileIsolationError):
        pm.register_channel_profile("ch-3", p1)

    # Empty dir -> ProfileAvailable; populated dir -> LoginUnknown (never fake Authenticated!)
    assert pm.inspect_profile("ch-1", p1).status == ProfileStatus.PROFILE_AVAILABLE
    (p1 / "session_marker.tmp").write_text("local", encoding="utf-8")
    assert pm.inspect_profile("ch-1", p1).status == ProfileStatus.LOGIN_UNKNOWN

    # Clear profile requires confirmation
    with pytest.raises(ValueError):
        pm.clear_profile("ch-1", p1, confirmed=False)
    cleared = pm.clear_profile("ch-1", p1, confirmed=True)
    assert cleared.status == ProfileStatus.PROFILE_AVAILABLE

    # Sensitive log redaction
    redacted = redact_sensitive_text("Cookie=abc123; password:secret99; token=xyz")
    assert "abc123" not in redacted
    assert "secret99" not in redacted
    assert "xyz" not in redacted

    # Security challenge detection halts immediately (never bypasses)
    with pytest.raises(SecurityChallengeDetectedError):
        BrowserManager.assert_no_security_challenge(
            "ch-1", "https://accounts.google.com/v3/signin/challenge/recaptcha"
        )


def test_mock_upload_adapter_strictly_simulated(tmp_path: Path) -> None:
    video = tmp_path / "001.mp4"
    video.write_bytes(b"MOCK_VIDEO_BYTES")
    profile_dir = tmp_path / "profiles" / "channel_001"
    profile_dir.mkdir(parents=True)

    req = UploadRequest(
        task_id="task-1",
        video_id="vid-1",
        video_path=str(video),
        channel_id="ch-1",
        channel_name="Test Channel",
        profile_dir=str(profile_dir),
        title="Test Title",
        description="Test Description",
        is_simulated=True,
    )

    progress_events: list[int] = []
    adapter = MockUploadAdapter(step_delay_seconds=0.0, mode=MockUploadMode.SUCCESS)
    assert adapter.is_simulated is True
    res = adapter.execute(req, on_progress=lambda p: progress_events.append(p.percent))
    assert res.is_simulated is True
    assert res.status == UploadOutcomeStatus.COMPLETED
    assert "[SIMULATED]" in res.summary
    assert 100 in progress_events

    fail_adapter = MockUploadAdapter(step_delay_seconds=0.0, mode=MockUploadMode.FAIL_NETWORK)
    fail_res = fail_adapter.execute(req)
    assert fail_res.status == UploadOutcomeStatus.FAILED
    assert fail_res.is_simulated is True

    attn_adapter = MockUploadAdapter(
        step_delay_seconds=0.0, mode=MockUploadMode.REQUIRES_ATTENTION
    )
    attn_res = attn_adapter.execute(req)
    assert attn_res.status == UploadOutcomeStatus.REQUIRES_ATTENTION


def test_report_exporter_csv_json_html_and_pdf_hook(tmp_path: Path) -> None:
    exporter = ReportExporter(tmp_path / "reports")
    summary = {
        "generated_at": "2026-11-19T10:00:00Z",
        "total_videos": 5,
        "total_channels": 2,
        "total_tasks": 3,
        "simulated_tasks": 3,
        "completed_tasks": 2,
        "failed_tasks": 1,
        "pending_tasks": 0,
        "scheduled_tasks": 0,
        "cancelled_tasks": 0,
        "captions_matched": 3,
        "captions_missing": 2,
        "captions_orphan": 1,
        "by_channel": [
            {
                "channel_id": "ch-1",
                "channel_name": "Channel One",
                "total_tasks": 3,
                "completed_tasks": 2,
                "failed_tasks": 1,
                "pending_tasks": 0,
                "simulated_tasks": 3,
            }
        ],
    }

    for fmt in ("json", "csv", "html"):
        exported = exporter.export(summary, fmt=fmt)
        assert Path(exported.file_path).is_file()
        assert exported.format == fmt

    with pytest.raises(UnsupportedReportFormatError):
        exporter.export(summary, fmt="pdf")
