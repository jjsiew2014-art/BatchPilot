"""Reusable OpenAI-Compatible Provider (works with OpenAI, OpenRouter, Together, vLLM, Groq, LM Studio, etc.)."""

from __future__ import annotations

import asyncio
import logging
import os
import time

import httpx

from ytbs_workers.security import sanitize_error_message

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

logger = logging.getLogger(__name__)


class OpenAICompatibleProvider(AIProvider):
    """Reusable OpenAI `/v1/models` and `/v1/chat/completions` provider.

    - Supports configurable base URL, secure OS-stored API key, custom headers, retries with
      exponential backoff on rate-limit / 5xx / transient network errors, and cancellation.
    - Never retries permanent errors (400/401/403/404) indefinitely.
    - Sanitizes all exception messages so API keys never leak into logs or UI dialogs.
    """

    def __init__(
        self,
        *,
        provider_name: str = "openai_compatible",
        default_base_url: str = "",
        api_key_env_var: str = "YTBS_AI_API_KEY",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._provider_name = provider_name
        self._default_base_url = default_base_url.rstrip("/")
        self._api_key_env_var = api_key_env_var
        self._transport = transport

    @property
    def name(self) -> str:
        return self._provider_name

    def _resolve_base_url(self, model_config: ModelConfig) -> str:
        base = (model_config.base_url or self._default_base_url).strip().rstrip("/")
        if not base:
            raise AIGenerationError(
                code="MISSING_BASE_URL",
                message=(
                    f"Provider '{self.name}' requires a Base URL "
                    "(e.g., https://api.openai.com/v1 or http://localhost:1234/v1)"
                ),
                provider=self.name,
            )
        return base

    def _resolve_key(self, api_key: str | None) -> str | None:
        if api_key and api_key.strip():
            return api_key.strip()
        env_val = os.environ.get(self._api_key_env_var, "").strip()
        return env_val or None

    def _build_headers(self, model_config: ModelConfig, key: str | None) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        for k, v in (model_config.custom_headers or {}).items():
            if k.lower() != "authorization":
                headers[str(k)] = str(v)
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def _client(self, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=min(10.0, timeout)),
            transport=self._transport,
        )

    async def list_models(
        self,
        model_config: ModelConfig,
        *,
        api_key: str | None = None,
    ) -> list[DiscoveredModel]:
        base = self._resolve_base_url(model_config)
        key = self._resolve_key(api_key)
        endpoint = f"{base}/models"
        headers = self._build_headers(model_config, key)

        try:
            async with self._client(model_config.timeout_seconds) as client:
                resp = await client.get(endpoint, headers=headers)
        except httpx.TimeoutException as exc:
            raise AIGenerationError(
                code="PROVIDER_TIMEOUT",
                message=f"Timed out connecting to {base}/models",
                provider=self.name,
                retryable=True,
                secret_to_redact=key,
            ) from exc
        except httpx.HTTPError as exc:
            raise AIGenerationError(
                code="CONNECTION_FAILED",
                message=f"Failed connecting to {base}/models: {exc}",
                provider=self.name,
                retryable=True,
                secret_to_redact=key,
            ) from exc

        self._check_http_error(resp, model_config.model_name, key)
        try:
            body = resp.json()
        except ValueError as exc:
            raise AIGenerationError(
                code="INVALID_PROVIDER_RESPONSE",
                message=f"Endpoint returned invalid JSON from /models: {exc}",
                provider=self.name,
                secret_to_redact=key,
            ) from exc

        raw_list = body.get("data") if isinstance(body, dict) else body
        if not isinstance(raw_list, list):
            raw_list = []

        models: list[DiscoveredModel] = []
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            mid = str(item.get("id") or "").strip()
            if not mid:
                continue
            models.append(
                DiscoveredModel(
                    model_id=mid,
                    display_name=str(item.get("name") or mid),
                    context_length=item.get("context_length") or item.get("max_context_length"),
                    metadata={"owned_by": item.get("owned_by")},
                )
            )
        logger.info("Discovered %d model(s) from %s (%s)", len(models), self.name, base)
        return models

    async def test_connection(
        self,
        model_config: ModelConfig,
        *,
        api_key: str | None = None,
    ) -> ProviderConnectionResult:
        start = time.perf_counter()
        try:
            models = await self.list_models(model_config, api_key=api_key)
            elapsed = max(1, int((time.perf_counter() - start) * 1000))
            return ProviderConnectionResult(
                ok=True,
                provider_type=self.name,
                latency_ms=elapsed,
                message=f"Connected successfully ({len(models)} model(s) available)",
                discovered_models=models,
            )
        except AIGenerationError as exc:
            elapsed = max(1, int((time.perf_counter() - start) * 1000))
            return ProviderConnectionResult(
                ok=False,
                provider_type=self.name,
                latency_ms=elapsed,
                message=exc.message,
                discovered_models=[],
            )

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
        base = self._resolve_base_url(model_config)
        key = self._resolve_key(api_key)
        headers = self._build_headers(model_config, key)
        endpoint = f"{base}/chat/completions"

        system_prompt = request.resolved_system_prompt or prompt_template.system_prompt
        user_prompt = prompt_template.format_user_prompt(request)

        payload = {
            "model": model_config.model_name.strip(),
            "temperature": model_config.temperature,
            "max_tokens": model_config.max_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }

        max_attempts = max(1, model_config.max_retries + 1)
        last_err: AIGenerationError | None = None

        for attempt in range(1, max_attempts + 1):
            if cancel_event is not None and cancel_event.is_set():
                raise AICancelledError(self.name)
            start = time.perf_counter()
            try:
                async with self._client(model_config.timeout_seconds) as client:
                    resp = await client.post(endpoint, json=payload, headers=headers)
            except httpx.TimeoutException as exc:
                last_err = AIGenerationError(
                    code="PROVIDER_TIMEOUT",
                    message=f"AI endpoint timed out after {model_config.timeout_seconds}s",
                    provider=self.name,
                    retryable=True,
                    secret_to_redact=key,
                )
                if attempt >= max_attempts:
                    raise last_err from exc
                await asyncio.sleep(min(8.0, 0.5 * (2 ** (attempt - 1))))
                continue
            except httpx.HTTPError as exc:
                last_err = AIGenerationError(
                    code="CONNECTION_FAILED",
                    message=f"AI endpoint request failed: {exc}",
                    provider=self.name,
                    retryable=True,
                    secret_to_redact=key,
                )
                if attempt >= max_attempts:
                    raise last_err from exc
                await asyncio.sleep(min(8.0, 0.5 * (2 ** (attempt - 1))))
                continue

            if cancel_event is not None and cancel_event.is_set():
                raise AICancelledError(self.name)

            try:
                self._check_http_error(resp, model_config.model_name, key)
            except AIGenerationError as err:
                last_err = err
                if not err.retryable or attempt >= max_attempts:
                    raise
                retry_after = resp.headers.get("Retry-After")
                wait_s = (
                    min(15.0, float(retry_after))
                    if retry_after and retry_after.replace(".", "", 1).isdigit()
                    else min(8.0, 0.5 * (2 ** (attempt - 1)))
                )
                logger.warning(
                    "Provider %s retryable error (%s), retry %d/%d in %.1fs",
                    self.name,
                    err.code,
                    attempt + 1,
                    max_attempts,
                    wait_s,
                )
                await asyncio.sleep(wait_s)
                continue

            try:
                body = resp.json()
            except ValueError as exc:
                raise AIGenerationError(
                    code="INVALID_PROVIDER_RESPONSE",
                    message=f"AI endpoint returned invalid JSON: {exc}",
                    provider=self.name,
                    secret_to_redact=key,
                ) from exc

            choices = body.get("choices") or []
            if not choices or "message" not in choices[0]:
                raise AIGenerationError(
                    code="EMPTY_PROVIDER_RESPONSE",
                    message="AI endpoint returned no completion choices",
                    provider=self.name,
                    secret_to_redact=key,
                )

            choice = choices[0]
            content = str((choice.get("message") or {}).get("content") or "").strip()
            if not content:
                raise AIGenerationError(
                    code="EMPTY_PROVIDER_RESPONSE",
                    message="AI endpoint returned empty completion text",
                    provider=self.name,
                    secret_to_redact=key,
                )

            if on_chunk is not None:
                on_chunk(content)

            usage = body.get("usage") or {}
            duration_ms = max(1, int((time.perf_counter() - start) * 1000))
            return DescriptionGenerationResult(
                provider_name=self.name,
                model_name=str(body.get("model") or model_config.model_name),
                is_mock=False,
                prompt_used=user_prompt,
                generated_text=content,
                duration_ms=duration_ms,
                prompt_tokens=usage.get("prompt_tokens"),
                completion_tokens=usage.get("completion_tokens"),
                total_tokens=usage.get("total_tokens"),
                finish_reason=choice.get("finish_reason"),
                metadata={"endpoint": endpoint},
            )

        assert last_err is not None
        raise last_err

    def _check_http_error(
        self, resp: httpx.Response, model_name: str, key: str | None
    ) -> None:
        if resp.status_code < 400:
            return
        detail = ""
        try:
            body = resp.json()
            err_obj = body.get("error")
            if isinstance(err_obj, dict):
                detail = str(err_obj.get("message") or err_obj)
            elif err_obj:
                detail = str(err_obj)
            else:
                detail = resp.text
        except Exception:
            detail = resp.text

        safe_detail = sanitize_error_message(detail[:400], secret=key)
        if resp.status_code in (401, 403):
            raise AIGenerationError(
                code="AUTHENTICATION_FAILED",
                message=f"Authentication failed (HTTP {resp.status_code}): {safe_detail}",
                provider=self.name,
                retryable=False,
                status_code=resp.status_code,
                secret_to_redact=key,
            )
        if resp.status_code == 404:
            raise AIGenerationError(
                code="MODEL_NOT_FOUND",
                message=f"Model or endpoint not found for '{model_name}' (HTTP 404): {safe_detail}",
                provider=self.name,
                retryable=False,
                status_code=404,
                secret_to_redact=key,
            )
        if resp.status_code == 429:
            raise AIGenerationError(
                code="RATE_LIMITED",
                message=f"Rate limit exceeded (HTTP 429): {safe_detail}",
                provider=self.name,
                retryable=True,
                status_code=429,
                secret_to_redact=key,
            )
        retryable = resp.status_code in (500, 502, 503, 504)
        raise AIGenerationError(
            code="PROVIDER_HTTP_ERROR",
            message=f"Provider returned HTTP {resp.status_code}: {safe_detail}",
            provider=self.name,
            retryable=retryable,
            status_code=resp.status_code,
            secret_to_redact=key,
        )
