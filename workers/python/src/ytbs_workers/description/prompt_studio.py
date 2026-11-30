"""AI Prompt Studio resolver: safely previews and renders system & user prompts without leaking secrets."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from jinja2 import TemplateSyntaxError
from jinja2.sandbox import SandboxedEnvironment
from pydantic import BaseModel, Field

from ytbs_workers.security import sanitize_error_message

PROMPT_VARIABLES: tuple[str, ...] = (
    "title",
    "artist",
    "album",
    "year",
    "lyrics",
    "filename",
    "channel_name",
    "upload_date",
    "custom_text",
    "writing_style",
    "language_preference",
    "hashtag_rules",
    "fixed_intro",
    "copyright_notice",
    "custom_instructions",
    "template_rendered",
)

DEFAULT_MUSIC_SYSTEM_PROMPT = (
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


class PromptContext(BaseModel):
    title: str = ""
    artist: str = ""
    album: str = ""
    year: str = ""
    lyrics: str = ""
    filename: str = ""
    channel_name: str = ""
    upload_date: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d")
    )
    custom_text: str = ""
    writing_style: str = "Professional"
    language_preference: str = "Auto"
    hashtag_rules: str = "Include 2-5 relevant music hashtags only when appropriate."
    fixed_intro: str = ""
    copyright_notice: str = ""
    custom_instructions: str = ""
    template_rendered: str = ""


class ResolvedPromptPreview(BaseModel):
    system_prompt: str
    user_prompt: str
    combined_preview: str


class PromptResolutionError(Exception):
    """Raised when a prompt template has invalid syntax."""


class PromptResolver:
    """Safely resolves Jinja2 or `{var}` placeholders in system and user prompts for preview and execution."""

    def __init__(self) -> None:
        self._env = SandboxedEnvironment(
            autoescape=False,
            trim_blocks=True,
            lstrip_blocks=True,
        )

    def resolve(
        self,
        system_prompt: str,
        user_prompt: str,
        context: PromptContext,
    ) -> ResolvedPromptPreview:
        ctx_dict: dict[str, Any] = context.model_dump()
        ctx_dict.setdefault("caption_text", context.lyrics)

        resolved_sys = self._render_text(system_prompt, ctx_dict)
        resolved_usr = self._render_text(user_prompt, ctx_dict)

        # Guarantee credentials or accidental secrets never appear in prompt previews
        resolved_sys = sanitize_error_message(resolved_sys)
        resolved_usr = sanitize_error_message(resolved_usr)

        combined = f"=== SYSTEM PROMPT ===\n{resolved_sys}\n\n=== USER PROMPT ===\n{resolved_usr}"
        return ResolvedPromptPreview(
            system_prompt=resolved_sys,
            user_prompt=resolved_usr,
            combined_preview=combined,
        )

    def _render_text(self, template_str: str, ctx: dict[str, Any]) -> str:
        # Support both Jinja2 (`{{ title }}`) and legacy `{title}` placeholders safely
        if "{{" in template_str or "{%" in template_str:
            try:
                tpl = self._env.from_string(template_str)
                return tpl.render(**ctx).strip()
            except TemplateSyntaxError as exc:
                raise PromptResolutionError(
                    f"Prompt template syntax error on line {exc.lineno}: {exc.message}"
                ) from exc
            except Exception as exc:
                raise PromptResolutionError(f"Prompt resolution failed: {exc}") from exc

        class _SafeDict(dict):
            def __missing__(self, key: str) -> str:
                return ""

        try:
            return template_str.format_map(_SafeDict(ctx)).strip()
        except Exception as exc:
            raise PromptResolutionError(f"Prompt format error: {exc}") from exc
