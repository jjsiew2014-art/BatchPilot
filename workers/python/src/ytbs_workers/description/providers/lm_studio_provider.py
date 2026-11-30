"""LM Studio local OpenAI-compatible provider (defaults to http://localhost:1234/v1)."""

from __future__ import annotations

import httpx

from .openai_compat import OpenAICompatibleProvider

DEFAULT_LM_STUDIO_BASE_URL = "http://localhost:1234/v1"


class LMStudioProvider(OpenAICompatibleProvider):
    """Connects to a local LM Studio server using its OpenAI-compatible API.

    Supports configurable base URL, optional API key, connection test, model discovery,
    cancellation, timeout, and structured error handling.
    """

    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        super().__init__(
            provider_name="lm_studio",
            default_base_url=DEFAULT_LM_STUDIO_BASE_URL,
            api_key_env_var="YTBS_LM_STUDIO_API_KEY",
            transport=transport,
        )
