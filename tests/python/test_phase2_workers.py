"""Phase 2 Python worker unit tests: Templates v2, CredentialStore, Ollama, LM Studio, OpenAI-Compat, Prompts, Diffs."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from ytbs_workers.description import (
    AICancelledError,
    AIGenerationError,
    DescriptionGenerationRequest,
    DescriptionTemplateEngine,
    LMStudioProvider,
    MockAIProvider,
    ModelConfig,
    OllamaProvider,
    OpenAICompatibleProvider,
    PromptContext,
    PromptResolver,
    PromptTemplate,
    TemplateContext,
    TemplateRenderError,
    compose_template_with_affixes,
    compute_line_diff,
    extract_srt_plain_text,
    render_diff_html,
)
from ytbs_workers.security import (
    CredentialStore,
    InMemoryCredentialBackend,
    sanitize_error_message,
)


def test_advanced_template_engine_variables_warnings_unicode_and_bundle() -> None:
    engine = DescriptionTemplateEngine()
    source = (
        "{{ title }}\n"
        "{% if artist %}Original Artist: {{ artist }}\n{% endif %}"
        "{% if album %}Album: {{ album }} ({{ year }})\n{% endif %}"
        "{{ lyrics }}\n"
        "{% if srt %}{{ srt }}\n{% endif %}"
        "{% if custom_text %}{{ custom_text }}\n{% endif %}"
        "Subscribe to {{ channel_name }} | {{ filename }} | {{ upload_date }}"
    )
    srt_plain = extract_srt_plain_text(
        "1\n00:00:00,000 --> 00:00:02,000\nFirst subtitle line\n\n2\n00:00:02,500 --> 00:00:04,000\nSecond subtitle line\n"
    )
    assert srt_plain == "First subtitle line\nSecond subtitle line"
    ctx = TemplateContext(
        title="夜晚的星光 · Starlight",
        artist="Acoustic Malay",
        album="Midnight Tape",
        year="2026",
        lyrics="中文歌词\nCahaya Bulan",
        srt=srt_plain,
        filename="001.mp4",
        channel_name="Retro Music",
        upload_date="2026-11-20",
        custom_text="No invented claims.",
    )
    inspect_ok = engine.inspect_template(source, ctx)
    assert inspect_ok.is_valid is True
    assert inspect_ok.unknown_variables == []
    assert inspect_ok.missing_value_warnings == []

    rendered = engine.render(source, ctx)
    assert "夜晚的星光 · Starlight" in rendered
    assert "Original Artist: Acoustic Malay" in rendered
    assert "Album: Midnight Tape (2026)" in rendered
    assert "中文歌词" in rendered
    assert "Cahaya Bulan" in rendered

    # Verify clean_title, fixed_prefix_01, fixed_prefix_02, and fixed_suffix rendering
    tpl_with_vars = "Artist={{ fixed_prefix_01 }} | Sep={{ fixed_prefix_02 }} | Clean={{ clean_title }} | Suffix={{ fixed_suffix }}"
    out_clean = engine.render(
        tpl_with_vars,
        TemplateContext(
            title="龙飘飘 - 01_阿飘 [Original Music Video]",
            fixed_prefix_01="龙飘飘",
            fixed_prefix_02=" - ",
            fixed_suffix=" [Original Music Video]",
        ),
    )
    assert out_clean == "Artist=龙飘飘 | Sep= -  | Clean=阿飘 | Suffix= [Original Music Video]"

    # Missing values emit clear warnings and are NOT replaced with invented data
    sparse_ctx = TemplateContext(title="Only Title")
    inspect_sparse = engine.inspect_template("{{ title }}\n{{ artist }}", sparse_ctx)
    assert inspect_sparse.is_valid is True
    assert "artist" in inspect_sparse.missing_value_warnings

    # Unknown variable emits clear warning and fails validation
    inspect_bad = engine.inspect_template("{{ title }} {{ invented_composer }}", ctx)
    assert inspect_bad.is_valid is False
    assert "invented_composer" in inspect_bad.unknown_variables
    with pytest.raises(TemplateRenderError):
        engine.render("{{ title }} {{ invented_composer }}", ctx)

    # Export & import bundle round-trip
    bundle_json = engine.serialize_export_bundle(
        [{"name": "Classic MV", "category": "Music", "description": "desc", "content": source}]
    )
    parsed = engine.parse_import_bundle(bundle_json)
    assert len(parsed) == 1
    assert parsed[0]["name"] == "Classic MV"


def test_credential_store_and_secret_sanitization() -> None:
    store = CredentialStore(backend=InMemoryCredentialBackend())
    ref = store.make_provider_ref("prov-123")
    assert ref == "ytbs:provider:prov-123"
    assert not store.has_api_key(ref)

    secret = "sk-live-verysecretapikey987654321"
    store.set_api_key(ref, secret)
    assert store.has_api_key(ref)
    assert store.get_api_key(ref) == secret

    sanitized = sanitize_error_message(
        f"HTTP 401 with Authorization: Bearer {secret} and key={secret}",
        secret=secret,
    )
    assert secret not in sanitized
    assert "[REDACTED]" in sanitized

    assert store.delete_api_key(ref) is True
    assert not store.has_api_key(ref)


@pytest.mark.asyncio
async def test_ollama_provider_discovery_streaming_not_found_and_cancellation() -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "llama3.2:latest",
                            "size": 2_000_000_000,
                            "details": {"family": "llama", "parameter_size": "3B"},
                        }
                    ]
                },
            )
        if request.url.path == "/api/chat":
            body = json.loads(request.content.decode("utf-8"))
            if body.get("model") == "missing-model":
                return httpx.Response(404, json={"error": "model 'missing-model' not found"})
            if body.get("stream"):
                ndjson = "\n".join(
                    [
                        json.dumps({"message": {"content": "Hello "}, "done": False}),
                        json.dumps(
                            {
                                "message": {"content": "YouTube listeners!"},
                                "done": True,
                                "done_reason": "stop",
                                "prompt_eval_count": 32,
                                "eval_count": 14,
                            }
                        ),
                    ]
                )
                return httpx.Response(200, text=ndjson)
            return httpx.Response(
                200,
                json={
                    "message": {"content": "Non-streamed Ollama draft."},
                    "done": True,
                    "done_reason": "stop",
                    "prompt_eval_count": 20,
                    "eval_count": 10,
                },
            )
        return httpx.Response(404)

    provider = OllamaProvider(transport=httpx.MockTransport(_handler))
    cfg = ModelConfig(
        provider_type="ollama",
        base_url="http://localhost:11434",
        model_name="llama3.2:latest",
        stream=True,
    )
    conn = await provider.test_connection(cfg)
    assert conn.ok is True
    assert len(conn.discovered_models) == 1
    assert conn.discovered_models[0].model_id == "llama3.2:latest"

    chunks: list[str] = []
    res = await provider.generate_async(
        DescriptionGenerationRequest(title="Starlight", caption_text="Lyrics line"),
        cfg,
        PromptTemplate(),
        on_chunk=chunks.append,
    )
    assert res.generated_text == "Hello YouTube listeners!"
    assert chunks == ["Hello ", "YouTube listeners!"]
    assert res.total_tokens == 46
    assert res.finish_reason == "stop"

    # Model-not-found error
    with pytest.raises(AIGenerationError) as exc_nf:
        await provider.generate_async(
            DescriptionGenerationRequest(title="Starlight"),
            cfg.model_copy(update={"model_name": "missing-model"}),
            PromptTemplate(),
        )
    assert exc_nf.value.code == "MODEL_NOT_FOUND"
    assert exc_nf.value.retryable is False

    # Pre-cancelled event aborts cleanly
    cancel_ev = asyncio.Event()
    cancel_ev.set()
    with pytest.raises(AICancelledError):
        await provider.generate_async(
            DescriptionGenerationRequest(title="Starlight"),
            cfg,
            PromptTemplate(),
            cancel_event=cancel_ev,
        )


@pytest.mark.asyncio
async def test_lm_studio_and_openai_compatible_retries_rate_limit_and_secret_redaction() -> None:
    attempts = {"count": 0}
    secret_key = "sk-test-secret-never-log-me-9999"

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={"data": [{"id": "qwen2.5-7b-instruct", "owned_by": "lm-studio"}]},
            )
        if request.url.path.endswith("/chat/completions"):
            attempts["count"] += 1
            body = json.loads(request.content.decode("utf-8"))
            if body.get("model") == "rate-limited-once" and attempts["count"] == 1:
                return httpx.Response(
                    429,
                    headers={"Retry-After": "0.01"},
                    json={"error": {"message": "Rate limit hit"}},
                )
            if body.get("model") == "bad-auth":
                return httpx.Response(
                    401,
                    json={"error": {"message": f"Invalid key {secret_key}"}},
                )
            return httpx.Response(
                200,
                json={
                    "model": body.get("model"),
                    "choices": [
                        {
                            "message": {"content": "Polished OpenAI-compatible draft."},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 50, "completion_tokens": 25, "total_tokens": 75},
                },
            )
        return httpx.Response(404)

    # LM Studio discovery + generation
    lm = LMStudioProvider(transport=httpx.MockTransport(_handler))
    lm_cfg = ModelConfig(provider_type="lm_studio", model_name="qwen2.5-7b-instruct")
    lm_conn = await lm.test_connection(lm_cfg)
    assert lm_conn.ok is True
    assert lm_conn.discovered_models[0].model_id == "qwen2.5-7b-instruct"
    lm_res = await lm.generate_async(
        DescriptionGenerationRequest(title="Midnight"), lm_cfg, PromptTemplate()
    )
    assert lm_res.generated_text == "Polished OpenAI-compatible draft."
    assert lm_res.total_tokens == 75

    # OpenAI-compatible retry after 429
    oai = OpenAICompatibleProvider(transport=httpx.MockTransport(_handler))
    oai_cfg = ModelConfig(
        provider_type="openai_compatible",
        base_url="https://api.example.com/v1",
        model_name="rate-limited-once",
        max_retries=2,
    )
    attempts["count"] = 0
    retry_res = await oai.generate_async(
        DescriptionGenerationRequest(title="Retry Test"),
        oai_cfg,
        PromptTemplate(),
        api_key=secret_key,
    )
    assert attempts["count"] == 2
    assert retry_res.generated_text == "Polished OpenAI-compatible draft."

    # 401 permanent auth failure does NOT retry and NEVER leaks API key
    attempts["count"] = 0
    with pytest.raises(AIGenerationError) as exc_auth:
        await oai.generate_async(
            DescriptionGenerationRequest(title="Auth Test"),
            oai_cfg.model_copy(update={"model_name": "bad-auth"}),
            PromptTemplate(),
            api_key=secret_key,
        )
    assert attempts["count"] == 1
    assert exc_auth.value.code == "AUTHENTICATION_FAILED"
    assert secret_key not in exc_auth.value.message


def test_prompt_resolver_and_diff_utilities() -> None:
    resolver = PromptResolver()
    preview = resolver.resolve(
        "Follow {{ writing_style }} style in {{ language_preference }}.",
        "Title: {{ title }}\nLyrics:\n{{ lyrics }}\nIntro: {{ fixed_intro }}",
        PromptContext(
            title="Cahaya Malam",
            lyrics="Lirik baris 1",
            writing_style="Nostalgic",
            language_preference="Malay",
            fixed_intro="Selamat datang!",
        ),
    )
    assert "Nostalgic" in preview.system_prompt
    assert "Cahaya Malam" in preview.user_prompt
    assert "Selamat datang!" in preview.combined_preview

    diffs = compute_line_diff("Line A\nLine B", "Line A\nLine B edited\nLine C")
    kinds = [d.kind for d in diffs]
    assert "equal" in kinds and "removed" in kinds and "added" in kinds
    html_out = render_diff_html("Line A", "Line B")
    assert "+ Line B" in html_out
    assert "- Line A" in html_out


@pytest.mark.asyncio
async def test_mock_provider_cancellation_and_failure_injection() -> None:
    mock = MockAIProvider(simulated_delay_seconds=0.05, fail_for_titles={"Bad Track"})
    with pytest.raises(AIGenerationError) as exc_f:
        await mock.generate_async(
            DescriptionGenerationRequest(title="Bad Track"),
            ModelConfig(provider_type="mock"),
            PromptTemplate(),
        )
    assert exc_f.value.code == "MOCK_INJECTED_FAILURE"
