"""Native Ollama local LLM provider supporting model discovery, streaming, retries, and cancellation."""

from __future__ import annotations

import asyncio
import json
import logging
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

DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434"


class OllamaProvider(AIProvider):
    """Connects to a local Ollama server (`/api/tags`, `/api/chat`).

    - Never assumes any specific model is installed.
    - Supports streaming NDJSON responses, cancellation via `cancel_event`, and exponential backoff retries.
    """

    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport

    @property
    def name(self) -> str:
        return "ollama"

    @staticmethod
    def _base_url(model_config: ModelConfig) -> str:
        raw = (model_config.base_url or DEFAULT_OLLAMA_BASE_URL).strip().rstrip("/")
        # If user pasted `/v1` suffix out of habit, strip it for native Ollama endpoints
        if raw.endswith("/v1"):
            raw = raw[:-3]
        return raw or DEFAULT_OLLAMA_BASE_URL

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
        base = self._base_url(model_config)
        endpoint = f"{base}/api/tags"
        try:
            async with self._client(model_config.timeout_seconds) as client:
                resp = await client.get(endpoint, headers=model_config.custom_headers)
                resp.raise_for_status()
                body = resp.json()
        except httpx.TimeoutException as exc:
            raise AIGenerationError(
                code="PROVIDER_TIMEOUT",
                message=f"Ollama server at {base} timed out while listing models",
                provider=self.name,
                retryable=True,
            ) from exc
        except httpx.HTTPError as exc:
            raise AIGenerationError(
                code="CONNECTION_FAILED",
                message=f"Could not connect to Ollama server at {base}: {exc}",
                provider=self.name,
                retryable=True,
            ) from exc
        except ValueError as exc:
            raise AIGenerationError(
                code="INVALID_PROVIDER_RESPONSE",
                message=f"Ollama returned invalid JSON from /api/tags: {exc}",
                provider=self.name,
            ) from exc

        raw_models = body.get("models") or []
        models: list[DiscoveredModel] = []
        for item in raw_models:
            mid = str(item.get("name") or item.get("model") or "").strip()
            if not mid:
                continue
            details = item.get("details") or {}
            models.append(
                DiscoveredModel(
                    model_id=mid,
                    display_name=mid,
                    context_length=None,
                    metadata={
                        "size": item.get("size"),
                        "family": details.get("family"),
                        "parameter_size": details.get("parameter_size"),
                        "quantization_level": details.get("quantization_level"),
                    },
                )
            )
        logger.info("Discovered %d Ollama model(s) from %s", len(models), base)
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
                message=f"Connected to Ollama ({len(models)} model(s) installed)",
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
        if not model_config.model_name.strip():
            raise AIGenerationError(
                code="MODEL_NOT_SELECTED",
                message="Select an installed Ollama model before generating",
                provider=self.name,
            )

        base = self._base_url(model_config)
        endpoint = f"{base}/api/chat"
        system_prompt = request.resolved_system_prompt or prompt_template.system_prompt
        user_prompt = prompt_template.format_user_prompt(request)
        want_stream = bool(model_config.stream or on_chunk is not None)

        payload = {
            "model": model_config.model_name.strip(),
            "stream": want_stream,
            "options": {
                "temperature": model_config.temperature,
                "num_predict": model_config.max_tokens,
            },
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }

        max_attempts = max(1, model_config.max_retries + 1)
        last_error: AIGenerationError | None = None

        for attempt in range(1, max_attempts + 1):
            if cancel_event is not None and cancel_event.is_set():
                raise AICancelledError(self.name)
            start = time.perf_counter()
            try:
                async with self._client(model_config.timeout_seconds) as client:
                    if want_stream:
                        return await self._execute_streaming(
                            client,
                            endpoint,
                            payload,
                            model_config,
                            user_prompt,
                            start,
                            cancel_event,
                            on_chunk,
                        )
                    return await self._execute_non_streaming(
                        client,
                        endpoint,
                        payload,
                        model_config,
                        user_prompt,
                        start,
                        cancel_event,
                    )
            except AICancelledError:
                raise
            except AIGenerationError as err:
                last_error = err
                if not err.retryable or attempt >= max_attempts:
                    raise
                backoff = min(8.0, 0.5 * (2 ** (attempt - 1)))
                logger.warning(
                    "Ollama transient error (%s), retrying attempt %d/%d in %.1fs",
                    err.code,
                    attempt + 1,
                    max_attempts,
                    backoff,
                )
                await asyncio.sleep(backoff)

        assert last_error is not None
        raise last_error

    async def _execute_non_streaming(
        self,
        client: httpx.AsyncClient,
        endpoint: str,
        payload: dict,
        model_config: ModelConfig,
        user_prompt: str,
        start: float,
        cancel_event: asyncio.Event | None,
    ) -> DescriptionGenerationResult:
        try:
            resp = await client.post(
                endpoint,
                json=payload,
                headers={"Content-Type": "application/json", **model_config.custom_headers},
            )
        except httpx.TimeoutException as exc:
            raise AIGenerationError(
                code="PROVIDER_TIMEOUT",
                message=f"Ollama request timed out after {model_config.timeout_seconds}s",
                provider=self.name,
                retryable=True,
            ) from exc
        except httpx.HTTPError as exc:
            raise AIGenerationError(
                code="CONNECTION_FAILED",
                message=f"Ollama connection error: {exc}",
                provider=self.name,
                retryable=True,
            ) from exc

        if cancel_event is not None and cancel_event.is_set():
            raise AICancelledError(self.name)

        self._check_http_error(resp, model_config.model_name)

        try:
            body = resp.json()
        except ValueError as exc:
            raise AIGenerationError(
                code="INVALID_PROVIDER_RESPONSE",
                message=f"Ollama returned invalid JSON: {exc}",
                provider=self.name,
            ) from exc

        content = str((body.get("message") or {}).get("content") or body.get("response") or "").strip()
        if not content:
            raise AIGenerationError(
                code="EMPTY_PROVIDER_RESPONSE",
                message="Ollama returned an empty response",
                provider=self.name,
            )

        prompt_tokens = body.get("prompt_eval_count")
        completion_tokens = body.get("eval_count")
        total_tokens = (
            (int(prompt_tokens) + int(completion_tokens))
            if prompt_tokens is not None and completion_tokens is not None
            else None
        )
        duration_ms = max(1, int((time.perf_counter() - start) * 1000))
        return DescriptionGenerationResult(
            provider_name=self.name,
            model_name=model_config.model_name,
            is_mock=False,
            prompt_used=user_prompt,
            generated_text=content,
            duration_ms=duration_ms,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            finish_reason=str(body.get("done_reason") or "stop"),
            metadata={"endpoint": endpoint, "streamed": False},
        )

    async def _execute_streaming(
        self,
        client: httpx.AsyncClient,
        endpoint: str,
        payload: dict,
        model_config: ModelConfig,
        user_prompt: str,
        start: float,
        cancel_event: asyncio.Event | None,
        on_chunk: ChunkCallback | None,
    ) -> DescriptionGenerationResult:
        chunks: list[str] = []
        prompt_tokens: int | None = None
        completion_tokens: int | None = None
        finish_reason = "stop"

        try:
            async with client.stream(
                "POST",
                endpoint,
                json=payload,
                headers={"Content-Type": "application/json", **model_config.custom_headers},
            ) as resp:
                if resp.status_code >= 400:
                    await resp.aread()
                    self._check_http_error(resp, model_config.model_name)

                async for line in resp.aiter_lines():
                    if cancel_event is not None and cancel_event.is_set():
                        raise AICancelledError(self.name)
                    line_clean = line.strip()
                    if not line_clean:
                        continue
                    try:
                        obj = json.loads(line_clean)
                    except json.JSONDecodeError:
                        continue
                    piece = str((obj.get("message") or {}).get("content") or obj.get("response") or "")
                    if piece:
                        chunks.append(piece)
                        if on_chunk is not None:
                            on_chunk(piece)
                    if obj.get("done"):
                        prompt_tokens = obj.get("prompt_eval_count")
                        completion_tokens = obj.get("eval_count")
                        finish_reason = str(obj.get("done_reason") or "stop")
                        break
        except AICancelledError:
            raise
        except httpx.TimeoutException as exc:
            raise AIGenerationError(
                code="PROVIDER_TIMEOUT",
                message=f"Ollama streaming request timed out after {model_config.timeout_seconds}s",
                provider=self.name,
                retryable=True,
            ) from exc
        except httpx.HTTPError as exc:
            raise AIGenerationError(
                code="CONNECTION_FAILED",
                message=f"Ollama streaming connection failed: {exc}",
                provider=self.name,
                retryable=True,
            ) from exc

        content = "".join(chunks).strip()
        if not content:
            raise AIGenerationError(
                code="EMPTY_PROVIDER_RESPONSE",
                message="Ollama streaming returned empty content",
                provider=self.name,
            )
        total_tokens = (
            (int(prompt_tokens) + int(completion_tokens))
            if prompt_tokens is not None and completion_tokens is not None
            else None
        )
        duration_ms = max(1, int((time.perf_counter() - start) * 1000))
        return DescriptionGenerationResult(
            provider_name=self.name,
            model_name=model_config.model_name,
            is_mock=False,
            prompt_used=user_prompt,
            generated_text=content,
            duration_ms=duration_ms,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            finish_reason=finish_reason,
            metadata={"endpoint": endpoint, "streamed": True},
        )

    def _check_http_error(self, resp: httpx.Response, model_name: str) -> None:
        if resp.status_code < 400:
            return
        detail = ""
        try:
            body = resp.json()
            detail = str(body.get("error") or resp.text)
        except Exception:
            detail = resp.text
        detail = sanitize_error_message(detail[:400])

        if resp.status_code == 404 or "not found" in detail.lower():
            raise AIGenerationError(
                code="MODEL_NOT_FOUND",
                message=f"Ollama model '{model_name}' not found: {detail}",
                provider=self.name,
                retryable=False,
                status_code=resp.status_code,
            )
        retryable = resp.status_code in (429, 500, 502, 503, 504)
        raise AIGenerationError(
            code="RATE_LIMITED" if resp.status_code == 429 else "PROVIDER_HTTP_ERROR",
            message=f"Ollama returned HTTP {resp.status_code}: {detail}",
            provider=self.name,
            retryable=retryable,
            status_code=resp.status_code,
        )
