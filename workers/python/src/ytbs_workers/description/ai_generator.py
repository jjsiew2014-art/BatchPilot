"""Unified Async AI Provider Abstraction & Registry (Phase 2)."""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from ytbs_workers.security import CredentialStore, sanitize_error_message


class ProviderType(str, Enum):
    MOCK = "mock"
    OLLAMA = "ollama"
    LM_STUDIO = "lm_studio"
    OPENAI_COMPATIBLE = "openai_compatible"


class AIGenerationError(Exception):
    """Structured, secret-sanitized error raised by AI description providers."""

    def __init__(
        self,
        code: str,
        message: str,
        provider: str = "unknown",
        *,
        retryable: bool = False,
        status_code: int | None = None,
        secret_to_redact: str | None = None,
    ) -> None:
        safe_msg = sanitize_error_message(message, secret=secret_to_redact)
        super().__init__(safe_msg)
        self.code = code
        self.message = safe_msg
        self.provider = provider
        self.retryable = retryable
        self.status_code = status_code


class AICancelledError(AIGenerationError):
    """Raised when an in-flight AI generation request is cancelled by the user."""

    def __init__(self, provider: str = "unknown") -> None:
        super().__init__(
            code="GENERATION_CANCELLED",
            message="AI description generation was cancelled",
            provider=provider,
            retryable=False,
        )


class DiscoveredModel(BaseModel):
    model_id: str
    display_name: str = ""
    context_length: int | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ProviderConnectionResult(BaseModel):
    ok: bool
    provider_type: str
    latency_ms: int = 0
    message: str = ""
    discovered_models: list[DiscoveredModel] = Field(default_factory=list)


class ModelConfig(BaseModel):
    provider_id: str | None = None
    provider_name: str = "mock"
    provider_type: str | None = None
    model_name: str = "mock-deterministic-v1"
    base_url: str | None = None
    credential_ref: str | None = None
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    max_tokens: int = Field(default=800, ge=64, le=16384)
    timeout_seconds: float = Field(default=60.0, gt=0.0)
    max_retries: int = Field(default=2, ge=0, le=10)
    custom_headers: dict[str, str] = Field(default_factory=dict)
    stream: bool = False

    def resolved_provider_type(self) -> str:
        return (self.provider_type or self.provider_name or "mock").strip().lower()


class PromptTemplate(BaseModel):
    name: str = "Default Factual Description Prompt"
    system_prompt: str = (
        "You are a professional YouTube music content writer.\n\n"
        "Generate an engaging YouTube video description.\n\n"
        "Rules:\n"
        "1. Use the provided video title.\n"
        "2. Use supplied lyrics only when relevant.\n"
        "3. Never invent artist credits or copyright ownership.\n"
        "4. Keep the description natural and readable.\n"
        "5. Include relevant hashtags only when appropriate.\n"
        "6. Avoid unnecessary repetition.\n"
        "7. Follow the selected channel's writing style.\n"
        "8. Do not invent album names, release dates, composers, or historical facts.\n"
        "9. Never claim 'Official Music Video' unless explicitly provided.\n"
        "10. If information is unavailable, omit it rather than guessing."
    )
    user_prompt_template: str = (
        "Title: {title}\n"
        "Artist: {artist}\n"
        "Channel: {channel_name}\n"
        "Filename: {filename}\n"
        "Caption / Lyrics Excerpt:\n{caption_text}\n\n"
        "Draft a clear YouTube description using ONLY the facts above."
    )

    def format_user_prompt(self, request: "DescriptionGenerationRequest") -> str:
        if request.resolved_user_prompt:
            return request.resolved_user_prompt
        return self.user_prompt_template.format(
            title=request.title or "(Untitled)",
            artist=request.artist or "(Not specified)",
            album=request.album or "(Not specified)",
            year=request.year or "(Not specified)",
            channel_name=request.channel_name or "(Not specified)",
            filename=request.filename or "",
            caption_text=request.caption_text or "(No caption text provided)",
        )


class DescriptionGenerationRequest(BaseModel):
    title: str = ""
    artist: str = ""
    album: str = ""
    year: str = ""
    channel_name: str = ""
    filename: str = ""
    caption_text: str = ""
    custom_text: str = ""
    language_hint: str = "auto"
    writing_style: str = "Professional"
    hashtag_rules: str = ""
    fixed_intro: str = ""
    copyright_notice: str = ""
    extra_instructions: str = ""
    template_rendered: str = ""
    # When PromptResolver has pre-rendered system/user prompts, providers send them verbatim
    resolved_system_prompt: str | None = None
    resolved_user_prompt: str | None = None


class DescriptionGenerationResult(BaseModel):
    provider_name: str
    model_name: str
    is_mock: bool
    prompt_used: str
    generated_text: str
    duration_ms: int = 0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    finish_reason: str | None = None
    error_details: str | None = None
    generated_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    metadata: dict[str, Any] = Field(default_factory=dict)


ChunkCallback = Callable[[str], None]


class AIProvider(ABC):
    """Unified async interface implemented by Mock, Ollama, LM Studio, and OpenAI-Compatible providers."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique provider type identifier ('mock', 'ollama', 'lm_studio', 'openai_compatible')."""

    @abstractmethod
    async def test_connection(
        self,
        model_config: ModelConfig,
        *,
        api_key: str | None = None,
    ) -> ProviderConnectionResult:
        """Test provider reachability and return discovered models when available."""

    @abstractmethod
    async def list_models(
        self,
        model_config: ModelConfig,
        *,
        api_key: str | None = None,
    ) -> list[DiscoveredModel]:
        """Retrieve installed or available models from the provider."""

    @abstractmethod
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
        """Generate a YouTube description draft asynchronously with cancellation & retry support."""

    def generate(
        self,
        request: DescriptionGenerationRequest,
        model_config: ModelConfig,
        prompt_template: PromptTemplate,
        *,
        api_key: str | None = None,
    ) -> DescriptionGenerationResult:
        """Synchronous convenience wrapper preserving Phase 1 compatibility."""
        return asyncio.run(
            self.generate_async(request, model_config, prompt_template, api_key=api_key)
        )


class AIDescriptionService:
    """Registry and secure facade for executing AI providers with OS-backed credential resolution."""

    def __init__(self, credential_store: CredentialStore | None = None) -> None:
        self._providers: dict[str, AIProvider] = {}
        self._credentials = credential_store or CredentialStore()

    @property
    def credential_store(self) -> CredentialStore:
        return self._credentials

    def register_provider(self, provider: AIProvider) -> None:
        self._providers[provider.name] = provider

    def get_provider(self, provider_type: str) -> AIProvider:
        key = provider_type.strip().lower()
        provider = self._providers.get(key)
        if provider is None:
            raise AIGenerationError(
                code="PROVIDER_NOT_FOUND",
                message=f"AI provider '{provider_type}' is not registered",
                provider=provider_type,
            )
        return provider

    def list_providers(self) -> list[str]:
        return sorted(self._providers.keys())

    def _resolve_api_key(self, model_config: ModelConfig, explicit_api_key: str | None) -> str | None:
        if explicit_api_key is not None and explicit_api_key.strip():
            return explicit_api_key.strip()
        if model_config.credential_ref:
            return self._credentials.get_api_key(model_config.credential_ref)
        return None

    async def test_connection(
        self,
        model_config: ModelConfig,
        *,
        api_key: str | None = None,
    ) -> ProviderConnectionResult:
        provider = self.get_provider(model_config.resolved_provider_type())
        resolved_key = self._resolve_api_key(model_config, api_key)
        return await provider.test_connection(model_config, api_key=resolved_key)

    async def list_models(
        self,
        model_config: ModelConfig,
        *,
        api_key: str | None = None,
    ) -> list[DiscoveredModel]:
        provider = self.get_provider(model_config.resolved_provider_type())
        resolved_key = self._resolve_api_key(model_config, api_key)
        return await provider.list_models(model_config, api_key=resolved_key)

    async def generate_description_async(
        self,
        request: DescriptionGenerationRequest,
        model_config: ModelConfig,
        prompt_template: PromptTemplate | None = None,
        *,
        api_key: str | None = None,
        cancel_event: asyncio.Event | None = None,
        on_chunk: ChunkCallback | None = None,
    ) -> DescriptionGenerationResult:
        provider = self.get_provider(model_config.resolved_provider_type())
        resolved_key = self._resolve_api_key(model_config, api_key)
        tpl = prompt_template or PromptTemplate()
        return await provider.generate_async(
            request,
            model_config,
            tpl,
            api_key=resolved_key,
            cancel_event=cancel_event,
            on_chunk=on_chunk,
        )

    def generate_description(
        self,
        request: DescriptionGenerationRequest,
        model_config: ModelConfig,
        prompt_template: PromptTemplate | None = None,
        *,
        api_key: str | None = None,
    ) -> DescriptionGenerationResult:
        """Backward-compatible synchronous facade."""
        return asyncio.run(
            self.generate_description_async(
                request, model_config, prompt_template, api_key=api_key
            )
        )
