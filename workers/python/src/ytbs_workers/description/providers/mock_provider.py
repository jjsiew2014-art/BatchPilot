"""Offline deterministic Mock AI Provider (Phase 2 async upgrade).

Strictly uses only user-supplied facts and metadata; never fabricates artist credits,
album names, release years, record labels, or copyright ownership.
"""

from __future__ import annotations

import asyncio
import time

from ..ai_generator import (
    AICancelledError,
    AIGenerationError,
    AIProvider,
    ChunkCallback,
    DescriptionGenerationRequest,
    DescriptionGenerationResult,
    DiscoveredModel,
    ModelConfig,
    PromptTemplate,
    ProviderConnectionResult,
)


class MockAIProvider(AIProvider):
    """Deterministic offline AI provider with cancellation, streaming, and failure-injection hooks."""

    def __init__(
        self,
        *,
        simulated_delay_seconds: float = 0.0,
        fail_for_titles: set[str] | None = None,
    ) -> None:
        self._delay = max(0.0, simulated_delay_seconds)
        self._fail_for_titles = fail_for_titles or set()

    @property
    def name(self) -> str:
        return "mock"

    async def test_connection(
        self,
        model_config: ModelConfig,
        *,
        api_key: str | None = None,
    ) -> ProviderConnectionResult:
        models = await self.list_models(model_config, api_key=api_key)
        return ProviderConnectionResult(
            ok=True,
            provider_type=self.name,
            latency_ms=1,
            message="Mock AI Provider is ready offline (deterministic testing mode)",
            discovered_models=models,
        )

    async def list_models(
        self,
        model_config: ModelConfig,
        *,
        api_key: str | None = None,
    ) -> list[DiscoveredModel]:
        return [
            DiscoveredModel(
                model_id="mock-deterministic-v1",
                display_name="Mock Deterministic v1 (Offline)",
                context_length=8192,
                metadata={"offline": True},
            ),
            DiscoveredModel(
                model_id="mock-concise-v1",
                display_name="Mock Concise v1 (Offline)",
                context_length=4096,
                metadata={"offline": True, "concise": True},
            ),
        ]

    async def generate_async(
        self,
        request: DescriptionGenerationRequest,
        model_config: ModelConfig,
        prompt_template: PromptTemplate,
        *,
        api_key: str | None = None,
        cancel_event: asyncio.Event | None = None,
        on_chunk: ChunkCallback | None = None,
    ) -> DescriptionGenerationResult:
        start = time.perf_counter()
        if cancel_event is not None and cancel_event.is_set():
            raise AICancelledError(self.name)

        if self._delay > 0:
            steps = max(1, int(self._delay / 0.02))
            step_sleep = self._delay / steps
            for _ in range(steps):
                if cancel_event is not None and cancel_event.is_set():
                    raise AICancelledError(self.name)
                await asyncio.sleep(step_sleep)

        title = request.title.strip() or request.filename.strip() or "Untitled Video"
        if title in self._fail_for_titles or request.filename in self._fail_for_titles:
            raise AIGenerationError(
                code="MOCK_INJECTED_FAILURE",
                message=f"Simulated provider failure for '{title}'",
                provider=self.name,
                retryable=False,
            )

        prompt_used = prompt_template.format_user_prompt(request)

        lines: list[str] = []
        if request.fixed_intro.strip():
            lines.append(request.fixed_intro.strip())
            lines.append("")

        lines.append(title)
        if request.writing_style.strip():
            lines.append(f"[{request.writing_style.strip()} · {request.language_hint}]")
        lines.append("")

        if request.artist.strip():
            lines.append(f"Artist: {request.artist.strip()}")
        if request.album.strip():
            lines.append(f"Album: {request.album.strip()}")
        if request.year.strip():
            lines.append(f"Year: {request.year.strip()}")
        if request.channel_name.strip():
            lines.append(f"Channel: {request.channel_name.strip()}")
        if any(
            x.strip()
            for x in (request.artist, request.album, request.year, request.channel_name)
        ):
            lines.append("")

        caption = request.caption_text.strip()
        max_lines = 5 if model_config.model_name == "mock-concise-v1" else 12
        if caption:
            excerpt_lines = [ln.strip() for ln in caption.splitlines() if ln.strip()]
            lines.append("Notes / Caption:")
            lines.extend(excerpt_lines[:max_lines])
            if len(excerpt_lines) > max_lines:
                lines.append("...")
            lines.append("")
        else:
            lines.append("No caption text was provided for this video.")
            lines.append("")

        if request.custom_text.strip():
            lines.append(request.custom_text.strip())
            lines.append("")

        if request.copyright_notice.strip():
            lines.append(request.copyright_notice.strip())
            lines.append("")

        lines.append(
            "[Draft generated by Mock AI Provider — review and edit manually before approval]"
        )

        text = "\n".join(lines).strip()
        if on_chunk is not None:
            for chunk in text.splitlines(keepends=True):
                if cancel_event is not None and cancel_event.is_set():
                    raise AICancelledError(self.name)
                on_chunk(chunk)

        elapsed_ms = max(1, int((time.perf_counter() - start) * 1000))
        prompt_toks = max(1, len(prompt_used.split()))
        comp_toks = max(1, len(text.split()))

        return DescriptionGenerationResult(
            provider_name=self.name,
            model_name=model_config.model_name or "mock-deterministic-v1",
            is_mock=True,
            prompt_used=prompt_used,
            generated_text=text,
            duration_ms=elapsed_ms,
            prompt_tokens=prompt_toks,
            completion_tokens=comp_toks,
            total_tokens=prompt_toks + comp_toks,
            finish_reason="stop",
            metadata={
                "mode": "mock",
                "factual_guard": "strict_user_inputs_only",
            },
        )
