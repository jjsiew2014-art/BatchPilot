"""Advanced Sandboxed Jinja2 Template Engine for YouTube Descriptions (Phase 2)."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from jinja2 import StrictUndefined, TemplateSyntaxError, UndefinedError, meta
from jinja2.sandbox import SandboxedEnvironment
from pydantic import BaseModel, Field

SUPPORTED_VARIABLES: tuple[str, ...] = (
    "title",
    "clean_title",
    "fixed_prefix_01",
    "fixed_prefix_02",
    "fixed_suffix",
    "srt",
    "filename",
    "channel_name",
    "upload_date",
    "year",
)

_SRT_TIMECODE_RE = re.compile(
    r"^\d{1,2}:\d{2}:\d{2}[,\.]\d{3}\s*-->\s*\d{1,2}:\d{2}:\d{2}[,\.]\d{3}"
)


def extract_srt_plain_text(srt_raw: str) -> str:
    """Extract clean spoken/lyric text lines from an .srt file, stripping cue indices and timecodes."""
    if not srt_raw:
        return ""
    lines: list[str] = []
    for raw_line in srt_raw.lstrip("\ufeff").splitlines():
        s = raw_line.strip()
        if not s:
            continue
        if s.isdigit():
            continue
        if _SRT_TIMECODE_RE.match(s):
            continue
        lines.append(s)
    return "\n".join(lines)


_PREFIX_BLOCK_RE = re.compile(r"^\{# ytbs_prefix #\}(.*?)\{# /ytbs_prefix #\}", re.DOTALL)
_SUFFIX_BLOCK_RE = re.compile(r"\{# ytbs_suffix #\}(.*?)\{# /ytbs_suffix #\}$", re.DOTALL)


def compose_template_with_affixes(prefix: str, body: str, suffix: str) -> str:
    """Wrap optional Fixed Prefix and Fixed Suffix with Jinja2 comment markers so all renderers apply them."""
    out = ""
    if prefix:
        out += f"{{# ytbs_prefix #}}{prefix}{{# /ytbs_prefix #}}"
    out += body
    if suffix:
        out += f"{{# ytbs_suffix #}}{suffix}{{# /ytbs_suffix #}}"
    return out


def split_template_affixes(content: str) -> tuple[str, str, str]:
    """Extract (fixed_prefix, body, fixed_suffix) from a template string."""
    text = str(content or "")
    prefix = ""
    suffix = ""
    m_pre = _PREFIX_BLOCK_RE.match(text)
    if m_pre:
        prefix = m_pre.group(1)
        text = text[m_pre.end():]
    m_suf = _SUFFIX_BLOCK_RE.search(text)
    if m_suf:
        suffix = m_suf.group(1)
        text = text[: m_suf.start()]
    return (prefix, text, suffix)


_LEADING_TRACK_NUM_RE = re.compile(r"^\s*\d+[\s._-]+")


def compute_clean_title(
    title: str,
    *,
    fixed_prefix: str = "",
    fixed_suffix: str = "",
) -> str:
    """Derive clean title by stripping fixed prefix, fixed suffix, and leading track numbers."""
    text = str(title or "").strip()
    if fixed_prefix and text.startswith(fixed_prefix):
        text = text[len(fixed_prefix):]
    elif fixed_prefix and text.startswith(fixed_prefix.strip()):
        text = text[len(fixed_prefix.strip()):]
    if fixed_suffix and text.endswith(fixed_suffix):
        text = text[: len(text) - len(fixed_suffix)]
    elif fixed_suffix and text.endswith(fixed_suffix.strip()):
        text = text[: len(text) - len(fixed_suffix.strip())]
    text = _LEADING_TRACK_NUM_RE.sub("", text.strip())
    return text.strip()


class TemplateRenderError(Exception):
    """Raised when a Jinja2 template fails syntax validation, security checks, or rendering."""


class TemplateContext(BaseModel):
    title: str = ""
    clean_title: str = ""
    fixed_prefix: str = ""
    fixed_prefix_01: str = ""
    fixed_prefix_02: str = ""
    fixed_suffix: str = ""
    artist: str = ""
    album: str = ""
    lyrics: str = ""
    srt: str = ""
    filename: str = ""
    channel_name: str = ""
    upload_date: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d")
    )
    year: str = ""
    custom_text: str = ""


class TemplateValidationResult(BaseModel):
    is_valid: bool
    syntax_error: str | None = None
    referenced_variables: list[str] = Field(default_factory=list)
    unknown_variables: list[str] = Field(default_factory=list)
    missing_value_warnings: list[str] = Field(default_factory=list)


class DescriptionTemplateEngine:
    """Deterministic, sandboxed Jinja2 template engine with AST variable validation.

    - Supports conditionals (`{% if artist %}...{% endif %}`), loops, and multilingual Unicode.
    - Prevents unsafe attribute/sandbox escapes via `SandboxedEnvironment`.
    - Never invents values for missing variables; surfaces clear warnings instead.
    """

    def __init__(self) -> None:
        self._env = SandboxedEnvironment(
            autoescape=False,
            trim_blocks=True,
            lstrip_blocks=True,
            undefined=StrictUndefined,
        )

    def extract_variables(self, template_source: str) -> list[str]:
        try:
            ast = self._env.parse(template_source)
        except TemplateSyntaxError as exc:
            raise TemplateRenderError(
                f"Template syntax error on line {exc.lineno}: {exc.message}"
            ) from exc
        return sorted(meta.find_undeclared_variables(ast))

    def inspect_template(
        self,
        template_source: str,
        context: TemplateContext | None = None,
    ) -> TemplateValidationResult:
        """Validate template syntax, detect unknown variables, and flag empty context values."""
        if not template_source or not template_source.strip():
            return TemplateValidationResult(
                is_valid=False,
                syntax_error="Template content cannot be empty",
            )
        try:
            referenced = self.extract_variables(template_source)
        except TemplateRenderError as exc:
            return TemplateValidationResult(
                is_valid=False,
                syntax_error=str(exc),
            )

        known = set(SUPPORTED_VARIABLES) | {
            "fixed_prefix",
            "artist",
            "album",
            "lyrics",
            "custom_text",
        }
        unknown = [v for v in referenced if v not in known]

        missing_warnings: list[str] = []
        if context is not None:
            ctx_map = context.model_dump()
            if not str(ctx_map.get("fixed_prefix") or ""):
                ctx_map["fixed_prefix"] = f"{ctx_map.get('fixed_prefix_01') or ''}{ctx_map.get('fixed_prefix_02') or ''}"
            if not str(ctx_map.get("clean_title") or "").strip() and str(ctx_map.get("title") or "").strip():
                tpl_pre, _body, tpl_suf = split_template_affixes(template_source)
                eff_pre = str(ctx_map.get("fixed_prefix") or "") or tpl_pre
                eff_suf = str(ctx_map.get("fixed_suffix") or "") or tpl_suf
                ctx_map["clean_title"] = compute_clean_title(
                    str(ctx_map["title"]), fixed_prefix=eff_pre, fixed_suffix=eff_suf
                )
            for var in referenced:
                if var in ctx_map and not str(ctx_map.get(var) or "").strip():
                    missing_warnings.append(var)

        return TemplateValidationResult(
            is_valid=(len(unknown) == 0),
            syntax_error=(
                f"Undefined template variable(s): {', '.join(unknown)}" if unknown else None
            ),
            referenced_variables=referenced,
            unknown_variables=unknown,
            missing_value_warnings=missing_warnings,
        )

    def validate_template(self, template_source: str) -> None:
        """Raise `TemplateRenderError` if syntax is invalid."""
        if not template_source or not template_source.strip():
            raise TemplateRenderError("Template content cannot be empty")
        try:
            self._env.parse(template_source)
        except TemplateSyntaxError as exc:
            raise TemplateRenderError(
                f"Template syntax error on line {exc.lineno}: {exc.message}"
            ) from exc

    def render(self, template_source: str, context: TemplateContext) -> str:
        """Deterministically render a Jinja2 template with strict undefined-variable checking."""
        self.validate_template(template_source)
        try:
            tpl = self._env.from_string(template_source)
            ctx_map = context.model_dump()
            if not str(ctx_map.get("fixed_prefix") or ""):
                ctx_map["fixed_prefix"] = f"{ctx_map.get('fixed_prefix_01') or ''}{ctx_map.get('fixed_prefix_02') or ''}"
            if not str(ctx_map.get("clean_title") or "").strip() and str(ctx_map.get("title") or "").strip():
                tpl_pre, _body, tpl_suf = split_template_affixes(template_source)
                eff_pre = str(ctx_map.get("fixed_prefix") or "") or tpl_pre
                eff_suf = str(ctx_map.get("fixed_suffix") or "") or tpl_suf
                ctx_map["clean_title"] = compute_clean_title(
                    str(ctx_map["title"]), fixed_prefix=eff_pre, fixed_suffix=eff_suf
                )
            rendered = tpl.render(**ctx_map)
            # Collapse excessive blank lines while preserving intentional paragraph breaks
            lines = [line.rstrip() for line in rendered.splitlines()]
            cleaned: list[str] = []
            blank_run = 0
            for line in lines:
                if not line:
                    blank_run += 1
                    if blank_run <= 2:
                        cleaned.append("")
                else:
                    blank_run = 0
                    cleaned.append(line)
            return "\n".join(cleaned).strip()
        except (TemplateSyntaxError, UndefinedError, SecurityErrorFallback) as exc:
            raise TemplateRenderError(f"Template rendering failed: {exc}") from exc
        except Exception as exc:
            raise TemplateRenderError(f"Template rendering error: {exc}") from exc

    @staticmethod
    def serialize_export_bundle(templates: list[dict[str, Any]]) -> str:
        bundle = {
            "format": "ytbs_templates_v1",
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "templates": [
                {
                    "name": t.get("name", ""),
                    "category": t.get("category", "General"),
                    "description": t.get("description", ""),
                    "content": t.get("content", ""),
                    "is_default": bool(t.get("is_default", False)),
                }
                for t in templates
            ],
        }
        return json.dumps(bundle, ensure_ascii=False, indent=2)

    @staticmethod
    def parse_import_bundle(raw_json: str) -> list[dict[str, Any]]:
        try:
            data = json.loads(raw_json)
        except json.JSONDecodeError as exc:
            raise TemplateRenderError(f"Invalid template bundle JSON: {exc}") from exc

        items = data.get("templates") if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise TemplateRenderError("Template bundle must contain a 'templates' list")

        engine = DescriptionTemplateEngine()
        validated: list[dict[str, Any]] = []
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                raise TemplateRenderError(f"Template entry #{idx + 1} must be an object")
            name = str(item.get("name") or "").strip()
            content = str(item.get("content") or "")
            if not name:
                raise TemplateRenderError(f"Template entry #{idx + 1} is missing 'name'")
            engine.validate_template(content)
            validated.append(
                {
                    "name": name,
                    "category": str(item.get("category") or "General").strip() or "General",
                    "description": str(item.get("description") or "").strip(),
                    "content": content,
                    "is_default": bool(item.get("is_default", False)),
                }
            )
        return validated


try:
    from jinja2.exceptions import SecurityError as SecurityErrorFallback
except ImportError:  # pragma: no cover
    SecurityErrorFallback = Exception
