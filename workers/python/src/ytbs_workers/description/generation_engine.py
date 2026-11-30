"""Reusable Single-Video Description Generation Engine coordinated with Rust Core."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any, Protocol

from pydantic import BaseModel

from .ai_generator import (
    AICancelledError,
    AIDescriptionService,
    AIGenerationError,
    ChunkCallback,
    DescriptionGenerationRequest,
    ModelConfig,
    PromptTemplate,
)
from .prompt_studio import DEFAULT_MUSIC_SYSTEM_PROMPT, PromptContext, PromptResolver
from .template_engine import DescriptionTemplateEngine, TemplateContext

logger = logging.getLogger(__name__)


class CoreCaller(Protocol):
    def call(
        self, command: str, payload: dict[str, Any] | None = None, *, timeout: float | None = None
    ) -> Any: ...


class GenerationJobParams(BaseModel):
    video_id: str
    channel_id: str
    mode: str = "ai"  # "ai" or "template"
    provider_id: str | None = None
    model_name: str | None = None
    template_id: str | None = None
    prompt_preset_id: str | None = None
    title_override: str | None = None
    artist_override: str | None = None
    album_override: str | None = None
    year_override: str | None = None
    custom_text_override: str | None = None
    temperature: float = 0.2
    max_tokens: int = 800
    confirm_overwrite_approved: bool = False
    job_id: str | None = None


class SingleGenerationOutcome(BaseModel):
    video_id: str
    channel_id: str
    description_view: dict[str, Any]
    version_record: dict[str, Any]
    duration_ms: int = 0
    provider_name: str = ""
    model_name: str = ""


class DescriptionGenerationEngine:
    """Executes the full 13-step description generation pipeline while preserving Rust Core authority.

    1. Fetch video metadata + matched caption
    2. Fetch target channel + channel writing profile
    3. Resolve selected template (override -> channel default -> global default)
    4. Resolve selected prompt preset (override -> channel default -> global default)
    5. Render template context & resolve prompt variables
    6. Mark `(video, channel)` status as `generating` (respecting `APPROVED` overwrite guard)
    7. Call AI Provider (or save template-only output)
    8. Persist generated result strictly as `DRAFT` (never auto-approved) + record `ai_usage_logs`
    """

    def __init__(
        self,
        core: CoreCaller,
        ai_service: AIDescriptionService,
        template_engine: DescriptionTemplateEngine | None = None,
        prompt_resolver: PromptResolver | None = None,
    ) -> None:
        self._core = core
        self._ai = ai_service
        self._templates = template_engine or DescriptionTemplateEngine()
        self._prompts = prompt_resolver or PromptResolver()

    async def generate_single(
        self,
        params: GenerationJobParams,
        *,
        cancel_event: asyncio.Event | None = None,
        on_chunk: ChunkCallback | None = None,
    ) -> SingleGenerationOutcome:
        if cancel_event is not None and cancel_event.is_set():
            raise AICancelledError("engine")

        # 1. Load video + caption + channel + writing profile + existing description
        video = await asyncio.to_thread(self._core.call, "GET_VIDEO", {"id": params.video_id})
        captions_res = await asyncio.to_thread(self._core.call, "LIST_CAPTIONS", {})
        caption_rec = next(
            (c for c in (captions_res.get("captions") or []) if c.get("video_id") == params.video_id),
            None,
        )
        caption_text = str((caption_rec or {}).get("full_content") or "")

        channel = await asyncio.to_thread(self._core.call, "GET_CHANNEL", {"id": params.channel_id})
        profile = await asyncio.to_thread(
            self._core.call, "GET_CHANNEL_WRITING_PROFILE", {"channel_id": params.channel_id}
        )
        existing_desc_res = await asyncio.to_thread(
            self._core.call,
            "GET_VIDEO_DESCRIPTION",
            {"video_id": params.video_id, "channel_id": params.channel_id},
        )
        existing_desc = existing_desc_res.get("description") or {}

        # 2. Mark status -> generating (Rust Core validates & enforces approved overwrite guard!)
        await asyncio.to_thread(
            self._core.call,
            "SET_DESCRIPTION_STATUS",
            {
                "video_id": params.video_id,
                "channel_id": params.channel_id,
                "status": "generating",
                "confirm_overwrite_approved": params.confirm_overwrite_approved,
            },
        )

        # 3. Resolve metadata inputs (explicit override -> saved input -> video filename stem)
        title = (
            params.title_override
            if params.title_override is not None
            else (existing_desc.get("title_input") or video.get("approved_title") or video.get("normalized_stem") or "")
        )
        artist = (
            params.artist_override
            if params.artist_override is not None
            else (existing_desc.get("artist_input") or "")
        )
        album = (
            params.album_override
            if params.album_override is not None
            else (existing_desc.get("album_input") or "")
        )
        year = (
            params.year_override
            if params.year_override is not None
            else (existing_desc.get("year_input") or "")
        )
        custom_text = (
            params.custom_text_override
            if params.custom_text_override is not None
            else (existing_desc.get("custom_text") or "")
        )

        # 4. Resolve template
        templates_list = (
            await asyncio.to_thread(self._core.call, "LIST_DESCRIPTION_TEMPLATES", {})
        ).get("templates") or []
        chosen_tpl_id = params.template_id or profile.get("default_template_id")
        template_rec = next((t for t in templates_list if t["id"] == chosen_tpl_id), None)
        if template_rec is None:
            template_rec = next(
                (t for t in templates_list if t.get("channel_id") == params.channel_id), None
            ) or next((t for t in templates_list if t.get("is_default")), None)

        tpl_ctx = TemplateContext(
            title=title,
            artist=artist,
            album=album,
            lyrics=caption_text,
            filename=str(video.get("filename") or ""),
            channel_name=str(channel.get("name") or ""),
            upload_date=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            year=year,
            custom_text=custom_text,
        )
        template_rendered = ""
        if template_rec is not None:
            try:
                template_rendered = self._templates.render(template_rec["content"], tpl_ctx)
            except Exception as exc:
                if params.mode == "template":
                    await self._mark_failed(params, f"Template render error: {exc}")
                    raise
                logger.warning("Optional base template render failed in AI mode: %s", exc)

        # Template-only generation path
        if params.mode == "template":
            if not template_rendered.strip():
                err_msg = "No template selected or rendered description is empty"
                await self._mark_failed(params, err_msg)
                raise AIGenerationError("TEMPLATE_EMPTY", err_msg, provider="template")

            saved = await asyncio.to_thread(
                self._core.call,
                "SAVE_DESCRIPTION_VERSION",
                {
                    "video_id": params.video_id,
                    "channel_id": params.channel_id,
                    "content": template_rendered,
                    "source_type": "TEMPLATE_GENERATED",
                    "template_id": template_rec["id"] if template_rec else None,
                    "title_input": title,
                    "artist_input": artist,
                    "album_input": album,
                    "year_input": year,
                    "custom_text": custom_text,
                    "confirm_overwrite_approved": True,
                },
            )
            return SingleGenerationOutcome(
                video_id=params.video_id,
                channel_id=params.channel_id,
                description_view=saved["description"],
                version_record=saved["version"],
                duration_ms=1,
                provider_name="template",
                model_name="jinja2",
            )

        # 5. Resolve AI Provider & Model
        providers_list = (
            await asyncio.to_thread(self._core.call, "LIST_AI_PROVIDERS", {})
        ).get("providers") or []
        chosen_prov_id = params.provider_id or profile.get("default_provider_id")
        prov_rec = next((p for p in providers_list if p["id"] == chosen_prov_id), None)
        if prov_rec is None:
            prov_rec = next(
                (p for p in providers_list if p.get("is_default") and p.get("is_enabled")), None
            ) or next((p for p in providers_list if p.get("is_enabled")), None)
        if prov_rec is None:
            err = AIGenerationError(
                "NO_AI_PROVIDER", "No enabled AI provider is configured", provider="none"
            )
            await self._mark_failed(params, err.message)
            raise err

        model_name = (
            (params.model_name or "").strip()
            or str(profile.get("default_model") or "").strip()
            or str(prov_rec.get("default_model") or "").strip()
        )
        try:
            custom_headers = json.loads(prov_rec.get("custom_headers_json") or "{}")
            if not isinstance(custom_headers, dict):
                custom_headers = {}
        except ValueError:
            custom_headers = {}

        model_cfg = ModelConfig(
            provider_id=prov_rec["id"],
            provider_name=prov_rec["name"],
            provider_type=prov_rec["provider_type"],
            model_name=model_name or "mock-deterministic-v1",
            base_url=prov_rec.get("base_url") or None,
            credential_ref=prov_rec.get("credential_ref"),
            temperature=params.temperature,
            max_tokens=params.max_tokens,
            timeout_seconds=float(prov_rec.get("timeout_seconds") or 60.0),
            max_retries=int(prov_rec.get("max_retries") or 2),
            custom_headers=custom_headers,
            stream=(on_chunk is not None),
        )

        # 6. Resolve Prompt Preset
        presets_list = (
            await asyncio.to_thread(
                self._core.call, "LIST_PROMPT_PRESETS", {"channel_id": params.channel_id}
            )
        ).get("presets") or []
        chosen_preset_id = params.prompt_preset_id or profile.get("default_prompt_preset_id")
        preset_rec = next((p for p in presets_list if p["id"] == chosen_preset_id), None)
        if preset_rec is None:
            preset_rec = next(
                (p for p in presets_list if p.get("channel_id") == params.channel_id), None
            ) or next((p for p in presets_list if p.get("is_default")), None)

        sys_tpl = str(preset_rec["system_prompt"]) if preset_rec else DEFAULT_MUSIC_SYSTEM_PROMPT
        usr_tpl = str(preset_rec["user_prompt"]) if preset_rec else PromptTemplate().user_prompt_template

        prompt_ctx = PromptContext(
            title=title,
            artist=artist,
            album=album,
            year=year,
            lyrics=caption_text,
            filename=str(video.get("filename") or ""),
            channel_name=str(channel.get("name") or ""),
            upload_date=tpl_ctx.upload_date,
            custom_text=custom_text,
            writing_style=str(profile.get("writing_style") or "Professional"),
            language_preference=str(profile.get("language_preference") or "Auto"),
            hashtag_rules=str(profile.get("hashtag_rules") or ""),
            fixed_intro=str(profile.get("fixed_intro") or ""),
            copyright_notice=str(profile.get("copyright_notice") or ""),
            custom_instructions=str(profile.get("custom_instructions") or ""),
            template_rendered=template_rendered,
        )
        resolved_prompt = self._prompts.resolve(sys_tpl, usr_tpl, prompt_ctx)

        gen_req = DescriptionGenerationRequest(
            title=title,
            artist=artist,
            album=album,
            year=year,
            channel_name=str(channel.get("name") or ""),
            filename=str(video.get("filename") or ""),
            caption_text=caption_text,
            custom_text=custom_text,
            language_hint=prompt_ctx.language_preference,
            writing_style=prompt_ctx.writing_style,
            hashtag_rules=prompt_ctx.hashtag_rules,
            fixed_intro=prompt_ctx.fixed_intro,
            copyright_notice=prompt_ctx.copyright_notice,
            extra_instructions=prompt_ctx.custom_instructions,
            template_rendered=template_rendered,
            resolved_system_prompt=resolved_prompt.system_prompt,
            resolved_user_prompt=resolved_prompt.user_prompt,
        )

        # 7. Call AI Provider & record usage + persist DRAFT version
        try:
            ai_result = await self._ai.generate_description_async(
                gen_req,
                model_cfg,
                PromptTemplate(
                    name=preset_rec["name"] if preset_rec else "Default",
                    system_prompt=resolved_prompt.system_prompt,
                    user_prompt_template=resolved_prompt.user_prompt,
                ),
                cancel_event=cancel_event,
                on_chunk=on_chunk,
            )
        except Exception as exc:
            err_code = getattr(exc, "code", "GENERATION_FAILED")
            err_msg = str(exc)
            await self._mark_failed(params, err_msg)
            await self._record_usage(
                prov_rec,
                model_cfg.model_name,
                params,
                status="cancelled" if isinstance(exc, AICancelledError) else "failed",
                error_code=err_code,
                error_message=err_msg,
            )
            raise

        saved = await asyncio.to_thread(
            self._core.call,
            "SAVE_DESCRIPTION_VERSION",
            {
                "video_id": params.video_id,
                "channel_id": params.channel_id,
                "content": ai_result.generated_text,
                "source_type": "AI_GENERATED",
                "provider_id": prov_rec["id"],
                "provider_name": prov_rec["name"],
                "model_name": ai_result.model_name,
                "prompt_preset_id": preset_rec["id"] if preset_rec else None,
                "template_id": template_rec["id"] if template_rec else None,
                "prompt_resolved": resolved_prompt.combined_preview,
                "duration_ms": ai_result.duration_ms,
                "prompt_tokens": ai_result.prompt_tokens,
                "completion_tokens": ai_result.completion_tokens,
                "total_tokens": ai_result.total_tokens,
                "finish_reason": ai_result.finish_reason,
                "title_input": title,
                "artist_input": artist,
                "album_input": album,
                "year_input": year,
                "custom_text": custom_text,
                "confirm_overwrite_approved": True,
            },
        )

        await self._record_usage(
            prov_rec,
            ai_result.model_name,
            params,
            status="success",
            duration_ms=ai_result.duration_ms,
            prompt_tokens=ai_result.prompt_tokens,
            completion_tokens=ai_result.completion_tokens,
            total_tokens=ai_result.total_tokens,
            finish_reason=ai_result.finish_reason,
        )

        logger.info(
            "Generated DRAFT description v%s for video=%s channel=%s via %s/%s in %dms",
            saved["version"]["version_number"],
            params.video_id,
            params.channel_id,
            prov_rec["name"],
            ai_result.model_name,
            ai_result.duration_ms,
        )

        return SingleGenerationOutcome(
            video_id=params.video_id,
            channel_id=params.channel_id,
            description_view=saved["description"],
            version_record=saved["version"],
            duration_ms=ai_result.duration_ms,
            provider_name=prov_rec["name"],
            model_name=ai_result.model_name,
        )

    async def _mark_failed(self, params: GenerationJobParams, error_msg: str) -> None:
        try:
            await asyncio.to_thread(
                self._core.call,
                "SET_DESCRIPTION_STATUS",
                {
                    "video_id": params.video_id,
                    "channel_id": params.channel_id,
                    "status": "failed",
                    "last_error": error_msg[:500],
                    "confirm_overwrite_approved": True,
                },
            )
        except Exception as exc:
            logger.warning("Failed marking description status=failed: %s", exc)

    async def _record_usage(
        self,
        prov_rec: dict[str, Any],
        model_name: str,
        params: GenerationJobParams,
        *,
        status: str,
        duration_ms: int | None = None,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        total_tokens: int | None = None,
        finish_reason: str | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> None:
        try:
            await asyncio.to_thread(
                self._core.call,
                "RECORD_AI_USAGE",
                {
                    "provider_id": prov_rec["id"],
                    "provider_name": prov_rec["name"],
                    "model_name": model_name,
                    "video_id": params.video_id,
                    "channel_id": params.channel_id,
                    "job_id": params.job_id,
                    "status": status,
                    "duration_ms": duration_ms,
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": total_tokens,
                    "finish_reason": finish_reason,
                    "error_code": error_code,
                    "error_message": error_message,
                },
            )
        except Exception as exc:
            logger.warning("Failed recording AI usage log: %s", exc)
