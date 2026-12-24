"""Coordinates Python Workers asynchronously with Rust Core persistence (Phase 1 + Phase 2)."""

from __future__ import annotations

import asyncio
import json
import logging
import random
import threading
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from services.core_client import CoreClient
from ytbs_workers.description import (
    BatchGenerationOrchestrator,
    BatchProgressSnapshot,
    DescriptionGenerationEngine,
    DescriptionGenerationRequest,
    DescriptionTemplateEngine,
    GenerationJobParams,
    ModelConfig,
    PromptContext,
    PromptResolver,
    PromptTemplate,
    ProviderConnectionResult,
    SingleGenerationOutcome,
    create_default_ai_service,
)
from ytbs_workers.description.template_engine import TemplateContext, TemplateValidationResult
from ytbs_workers.browser import (
    DEFAULT_UPLOAD_WINDOW_MODE,
    BrowserManager,
    BrowserProfileManager,
    BrowserResourceManager,
    BrowserResourceStatus,
    build_target_studio_url,
    detect_system_browsers,
    normalize_window_mode,
    resolve_browser_engine,
)
from ytbs_workers.reporting import ReportExporter, ReportExportResult
from ytbs_workers.security import CredentialStore
from ytbs_workers.watcher import FolderWatcherService
from ytbs_workers.notifications import NotificationAdapter, NotificationPayload, NotificationService
from ytbs_workers.upload import (
    MockUploadAdapter,
    MockUploadMode,
    UploadOutcomeStatus,
    UploadProgress,
    UploadRequest,
    UploadResult,
)
from ytbs_workers.youtube_studio.pages.studio_home_page import (
    build_public_channel_about_url,
    fetch_public_channel_metadata_http,
    merge_channel_metadata,
)
from ytbs_workers.youtube_studio.services import (
    ChannelIdentityResult,
    ChannelIdentityVerifier,
    PlaylistStudioService,
    PlaylistSyncResult,
    RemoteRecoveryCheckResult,
    StudioUploadConfig,
    StudioUploadOutcome,
    UploadRecoveryService,
    YouTubeStudioUploadService,
)

logger = logging.getLogger(__name__)


class _TaskSignals(QObject):
    finished = Signal(object)
    failed = Signal(object)
    progress = Signal(object)
    chunk = Signal(str)


class _FuncRunnable(QRunnable):
    def __init__(self, fn: Callable[[_TaskSignals], Any]) -> None:
        super().__init__()
        self._fn = fn
        self.signals = _TaskSignals()

    def run(self) -> None:
        try:
            self.signals.finished.emit(self._fn(self.signals))
        except Exception as exc:
            self.signals.failed.emit(exc)


class WorkerManager:
    """Executes all Python worker tasks off the Qt UI thread with cancellation and progress support."""

    def __init__(
        self,
        core_client: CoreClient,
        reports_dir: Path,
        credential_store: CredentialStore | None = None,
        notification_adapter: NotificationAdapter | None = None,
    ) -> None:
        self._core = core_client
        self._credentials = credential_store or CredentialStore()
        self._template_engine = DescriptionTemplateEngine()
        self._prompt_resolver = PromptResolver()
        self._ai_service = create_default_ai_service(credential_store=self._credentials)
        self._generation_engine = DescriptionGenerationEngine(
            self._core,
            self._ai_service,
            template_engine=self._template_engine,
            prompt_resolver=self._prompt_resolver,
        )
        self._batch_orchestrator = BatchGenerationOrchestrator(
            self._core, self._generation_engine
        )
        self._report_exporter = ReportExporter(reports_dir)
        self._diagnostics_dir = Path(reports_dir).parent / "diagnostics"
        self._profiles_dir = Path(reports_dir).parent / "profiles"
        self._avatars_dir = Path(reports_dir).parent / "cache" / "avatars"
        self._profile_manager = BrowserProfileManager(self._profiles_dir)
        self._folder_watcher = FolderWatcherService(self._core)
        self._notification_service = NotificationService(self._core, adapter=notification_adapter)
        self._active_jobs: set[_FuncRunnable] = set()
        self._single_cancel_lock = threading.Lock()
        self._single_cancel_hooks: dict[str, Callable[[], None]] = {}
        self._upload_cancel_hooks: dict[str, Callable[[], None]] = {}
        self._upload_confirm_hooks: dict[str, Callable[[], None]] = {}
        self._quick_batch_controls: dict[str, dict[str, Any]] = {}
        self._batch_loops: dict[str, asyncio.AbstractEventLoop] = {}
        self._max_upload_concurrency = 1
        self._max_active_browsers = 2
        self._active_upload_count = 0

    @property
    def folder_watcher(self) -> FolderWatcherService:
        return self._folder_watcher

    @property
    def notification_service(self) -> NotificationService:
        return self._notification_service

    def start_folder_watcher(self) -> None:
        self._folder_watcher.start()

    def stop_folder_watcher(self) -> None:
        self._folder_watcher.stop()

    def shutdown(self) -> None:
        self._folder_watcher.stop()
        self._notification_service.stop()

    @property
    def template_engine(self) -> DescriptionTemplateEngine:
        return self._template_engine

    @property
    def prompt_resolver(self) -> PromptResolver:
        return self._prompt_resolver

    @property
    def credential_store(self) -> CredentialStore:
        return self._credentials

    @property
    def ai_providers(self) -> list[str]:
        return self._ai_service.list_providers()

    def render_template(self, template_source: str, context: TemplateContext) -> str:
        return self._template_engine.render(template_source, context)

    def inspect_template(
        self, template_source: str, context: TemplateContext | None = None
    ) -> TemplateValidationResult:
        return self._template_engine.inspect_template(template_source, context)

    def resolve_prompt_preview(
        self, system_prompt: str, user_prompt: str, context: PromptContext
    ):
        return self._prompt_resolver.resolve(system_prompt, user_prompt, context)

    # --- Phase 2: AI Provider Connection Test & Model Discovery ---
    def test_provider_connection_async(
        self,
        provider_record: dict[str, Any],
        *,
        on_success: Callable[[ProviderConnectionResult], None],
        on_error: Callable[[Exception], None],
    ) -> None:
        def _run(_sig: _TaskSignals) -> ProviderConnectionResult:
            cfg = self._model_config_from_record(provider_record)
            result = asyncio.run(self._ai_service.test_connection(cfg))
            status = "ok" if result.ok else "error"
            self._core.call(
                "UPDATE_AI_PROVIDER_TEST_STATUS",
                {
                    "id": provider_record["id"],
                    "status": status,
                    "message": result.message,
                },
            )
            if result.ok and result.discovered_models:
                self._core.call(
                    "UPSERT_AI_MODELS",
                    {
                        "provider_id": provider_record["id"],
                        "models": [
                            {
                                "model_id": m.model_id,
                                "display_name": m.display_name or m.model_id,
                                "context_length": m.context_length,
                                "metadata_json": json.dumps(m.metadata),
                            }
                            for m in result.discovered_models
                        ],
                    },
                )
            return result

        self._submit(_run, on_success=on_success, on_error=on_error)

    def discover_provider_models_async(
        self,
        provider_record: dict[str, Any],
        *,
        on_success: Callable[[list[dict[str, Any]]], None],
        on_error: Callable[[Exception], None],
    ) -> None:
        def _run(_sig: _TaskSignals) -> list[dict[str, Any]]:
            cfg = self._model_config_from_record(provider_record)
            models = asyncio.run(self._ai_service.list_models(cfg))
            res = self._core.call(
                "UPSERT_AI_MODELS",
                {
                    "provider_id": provider_record["id"],
                    "models": [
                        {
                            "model_id": m.model_id,
                            "display_name": m.display_name or m.model_id,
                            "context_length": m.context_length,
                            "metadata_json": json.dumps(m.metadata),
                        }
                        for m in models
                    ],
                },
            )
            return list(res.get("models") or [])

        self._submit(_run, on_success=on_success, on_error=on_error)

    # --- Phase 2: Single Video Description Generation (Cancellable + Streaming Chunks) ---
    def generate_single_description_async(
        self,
        params: GenerationJobParams,
        *,
        on_success: Callable[[SingleGenerationOutcome], None],
        on_error: Callable[[Exception], None],
        on_chunk: Callable[[str], None] | None = None,
    ) -> str:
        key = f"{params.video_id}:{params.channel_id}"

        def _run(sig: _TaskSignals) -> SingleGenerationOutcome:
            async def _coro() -> SingleGenerationOutcome:
                loop = asyncio.get_running_loop()
                cancel_ev = asyncio.Event()
                with self._single_cancel_lock:
                    self._single_cancel_hooks[key] = lambda: loop.call_soon_threadsafe(
                        cancel_ev.set
                    )
                try:
                    return await self._generation_engine.generate_single(
                        params,
                        cancel_event=cancel_ev,
                        on_chunk=(sig.chunk.emit if on_chunk is not None else None),
                    )
                finally:
                    with self._single_cancel_lock:
                        self._single_cancel_hooks.pop(key, None)

            return asyncio.run(_coro())

        self._submit(_run, on_success=on_success, on_error=on_error, on_chunk=on_chunk)
        return key

    def cancel_single_generation(self, key: str) -> bool:
        with self._single_cancel_lock:
            hook = self._single_cancel_hooks.get(key)
        if hook is not None:
            hook()
            return True
        return False

    # --- Phase 2: Prompt Studio Test Generation ---
    def test_prompt_generation_async(
        self,
        provider_record: dict[str, Any],
        model_name: str,
        system_prompt: str,
        user_prompt: str,
        context: PromptContext,
        *,
        on_success: Callable[[Any], None],
        on_error: Callable[[Exception], None],
    ) -> None:
        def _run(_sig: _TaskSignals) -> Any:
            resolved = self._prompt_resolver.resolve(system_prompt, user_prompt, context)
            cfg = self._model_config_from_record(provider_record, model_override=model_name)
            req = DescriptionGenerationRequest(
                title=context.title,
                artist=context.artist,
                album=context.album,
                year=context.year,
                channel_name=context.channel_name,
                filename=context.filename,
                caption_text=context.lyrics,
                custom_text=context.custom_text,
                language_hint=context.language_preference,
                writing_style=context.writing_style,
                hashtag_rules=context.hashtag_rules,
                fixed_intro=context.fixed_intro,
                copyright_notice=context.copyright_notice,
                extra_instructions=context.custom_instructions,
                resolved_system_prompt=resolved.system_prompt,
                resolved_user_prompt=resolved.user_prompt,
            )
            tpl = PromptTemplate(
                name="Prompt Studio Test",
                system_prompt=resolved.system_prompt,
                user_prompt_template=resolved.user_prompt,
            )
            return asyncio.run(self._ai_service.generate_description_async(req, cfg, tpl))

        self._submit(_run, on_success=on_success, on_error=on_error)

    # --- Phase 2: Batch Generation Orchestration ---
    def run_batch_job_async(
        self,
        job_id: str,
        *,
        on_progress: Callable[[BatchProgressSnapshot], None] | None = None,
        on_success: Callable[[dict[str, Any]], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        def _run(sig: _TaskSignals) -> dict[str, Any]:
            async def _coro() -> dict[str, Any]:
                loop = asyncio.get_running_loop()
                self._batch_loops[job_id] = loop
                try:
                    return await self._batch_orchestrator.run_job(
                        job_id,
                        on_progress=sig.progress.emit,
                    )
                finally:
                    self._batch_loops.pop(job_id, None)

            return asyncio.run(_coro())

        self._submit(
            _run,
            on_success=on_success,
            on_error=on_error,
            on_progress=on_progress,
        )

    def pause_batch_job(self, job_id: str) -> None:
        loop = self._batch_loops.get(job_id)
        ctrl = self._batch_orchestrator.get_controller(job_id)
        if loop is not None and ctrl is not None:
            loop.call_soon_threadsafe(ctrl.pause)
        self._core.call_async(
            "UPDATE_DESCRIPTION_JOB_STATUS", {"id": job_id, "status": "paused"}
        )

    def resume_batch_job(
        self,
        job_id: str,
        *,
        on_progress: Callable[[BatchProgressSnapshot], None] | None = None,
        on_success: Callable[[dict[str, Any]], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        loop = self._batch_loops.get(job_id)
        ctrl = self._batch_orchestrator.get_controller(job_id)
        if loop is not None and ctrl is not None:
            loop.call_soon_threadsafe(ctrl.resume)
            self._core.call_async(
                "UPDATE_DESCRIPTION_JOB_STATUS", {"id": job_id, "status": "running"}
            )
            return
        # Job was interrupted across restart or not currently attached -> re-attach runner
        self.run_batch_job_async(
            job_id, on_progress=on_progress, on_success=on_success, on_error=on_error
        )

    def cancel_batch_job(self, job_id: str) -> None:
        loop = self._batch_loops.get(job_id)
        ctrl = self._batch_orchestrator.get_controller(job_id)
        if loop is not None and ctrl is not None:
            loop.call_soon_threadsafe(ctrl.cancel)
        self._core.call_async(
            "UPDATE_DESCRIPTION_JOB_STATUS", {"id": job_id, "status": "cancelled"}
        )

    # --- Backward-compatible Phase 1 helpers ---
    def generate_ai_description_async(
        self,
        request: DescriptionGenerationRequest,
        model_config: ModelConfig,
        prompt_template: PromptTemplate | None,
        *,
        on_success: Callable[[Any], None],
        on_error: Callable[[Exception], None],
    ) -> None:
        def _run(_sig: _TaskSignals) -> Any:
            return self._ai_service.generate_description(request, model_config, prompt_template)

        self._submit(_run, on_success=on_success, on_error=on_error)

    def run_simulated_upload_async(
        self,
        task_view: dict[str, Any],
        channel_profile_dir: str,
        *,
        mode: MockUploadMode = MockUploadMode.SUCCESS,
        on_success: Callable[[UploadResult], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        """Execute a Phase 1 Mock Upload Adapter run and persist all transitions in Rust Core."""

        def _run(_sig: _TaskSignals) -> UploadResult:
            task_id = str(task_view["id"])
            adapter = MockUploadAdapter(step_delay_seconds=0.12, mode=mode)

            session = self._core.call(
                "CREATE_UPLOAD_SESSION",
                {
                    "task_id": task_id,
                    "adapter_name": adapter.name,
                    "is_simulated": True,
                },
            )
            session_id = str(session["id"])

            self._core.call(
                "TRANSITION_TASK_STATE",
                {
                    "task_id": task_id,
                    "target_state": "uploading",
                    "session_id": session_id,
                    "message": "[SIMULATED] Started local MockUploadAdapter run",
                },
            )

            def _on_progress(prog: UploadProgress) -> None:
                try:
                    self._core.call(
                        "UPDATE_TASK_PROGRESS",
                        {
                            "task_id": task_id,
                            "progress_percent": prog.percent,
                            "message": prog.message,
                            "session_id": session_id,
                        },
                    )
                except Exception as exc:
                    logger.warning("Progress update failed for task %s: %s", task_id, exc)

            req = UploadRequest(
                task_id=task_id,
                video_id=str(task_view["video_id"]),
                video_path=str(task_view["video_file_path"]),
                channel_id=str(task_view["channel_id"]),
                channel_name=str(task_view["channel_name"]),
                profile_dir=channel_profile_dir,
                title=str(task_view.get("title") or task_view.get("video_filename") or ""),
                description=str(task_view.get("description") or ""),
                scheduled_at=task_view.get("scheduled_at"),
                is_simulated=True,
            )

            result = adapter.execute(req, on_progress=_on_progress)

            if result.status == UploadOutcomeStatus.COMPLETED:
                self._core.call(
                    "TRANSITION_TASK_STATE",
                    {
                        "task_id": task_id,
                        "target_state": "processing",
                        "session_id": session_id,
                        "message": "[SIMULATED] Entering simulated processing stage",
                    },
                )
                self._core.call(
                    "TRANSITION_TASK_STATE",
                    {
                        "task_id": task_id,
                        "target_state": "completed",
                        "session_id": session_id,
                        "message": result.summary,
                    },
                )
            elif result.status == UploadOutcomeStatus.REQUIRES_ATTENTION:
                self._core.call(
                    "TRANSITION_TASK_STATE",
                    {
                        "task_id": task_id,
                        "target_state": "requires_attention",
                        "session_id": session_id,
                        "error_code": result.error_code,
                        "error_message": result.error_message,
                        "message": result.summary,
                    },
                )
            else:
                self._core.call(
                    "TRANSITION_TASK_STATE",
                    {
                        "task_id": task_id,
                        "target_state": "failed",
                        "session_id": session_id,
                        "error_code": result.error_code,
                        "error_message": result.error_message,
                        "message": result.summary,
                    },
                )

            self._core.call(
                "COMPLETE_UPLOAD_SESSION",
                {
                    "session_id": session_id,
                    "status": result.status.value,
                    "summary": result.summary,
                },
            )
            return result

        self._submit(_run, on_success=on_success, on_error=on_error)

    def export_report_async(
        self,
        fmt: str,
        *,
        on_success: Callable[[ReportExportResult], None],
        on_error: Callable[[Exception], None],
    ) -> None:
        def _run(_sig: _TaskSignals) -> ReportExportResult:
            summary = self._core.call("GET_REPORT_SUMMARY", {})
            exported = self._report_exporter.export(summary, fmt=fmt, report_type="local_summary")
            self._core.call(
                "RECORD_REPORT",
                {
                    "report_type": exported.report_type,
                    "format": exported.format,
                    "file_path": exported.file_path,
                    "summary_json": exported.summary_json,
                },
            )
            return exported

        self._submit(_run, on_success=on_success, on_error=on_error)

    def export_schedule_report_async(
        self,
        fmt: str,
        *,
        on_success: Callable[[ReportExportResult], None],
        on_error: Callable[[Exception], None],
    ) -> None:
        def _run(_sig: _TaskSignals) -> ReportExportResult:
            summary = self._core.call("GET_SCHEDULE_REPORT_SUMMARY", {})
            exported = self._report_exporter.export_schedule_report(
                summary, fmt=fmt, report_type="schedule_summary"
            )
            self._core.call(
                "RECORD_REPORT",
                {
                    "report_type": exported.report_type,
                    "format": exported.format,
                    "file_path": exported.file_path,
                    "summary_json": exported.summary_json,
                },
            )
            return exported

        self._submit(_run, on_success=on_success, on_error=on_error)

    # --- Phase 4: Browser Profiles, Identity Verification, Playwright Uploads & Upload Reports ---
    def _read_browser_settings(self) -> tuple[str, str | None, bool]:
        """Read (preferred_channel, custom_executable_path, auto_verify_after_login) from Rust Core settings."""
        try:
            res = self._core.call("GET_SETTINGS", {})
            settings = res.get("settings") or {}
            pref = str(settings.get("browser.channel") or "auto").strip().lower()
            exe = str(settings.get("browser.executable_path") or "").strip() or None
            auto_ver = bool(settings.get("browser.auto_verify_after_login", True))
            return (pref, exe, auto_ver)
        except Exception:
            return ("auto", None, True)

    def _read_browser_window_mode(self) -> str:
        """Read `browser.upload_window_mode` (`visible_guarded | background | visible`) from Rust Core settings."""
        try:
            res = self._core.call("GET_SETTINGS", {})
            settings = res.get("settings") or {}
            return normalize_window_mode(settings.get("browser.upload_window_mode"))
        except Exception:
            return DEFAULT_UPLOAD_WINDOW_MODE

    def read_auto_upload_settings(self) -> dict[str, Any]:
        """Read Auto-Upload Start Time settings from Rust Core (defaults to silent background mode)."""
        defaults: dict[str, Any] = {
            "window_mode": "background",
            "prevent_sleep": True,
            "minimize_to_tray_on_close": True,
            "misfire_grace_minutes": 30,
        }
        try:
            res = self._core.call("GET_SETTINGS", {})
            settings = res.get("settings") or {}
            wm = str(settings.get("auto_upload.window_mode") or "background").strip().lower()
            defaults["window_mode"] = normalize_window_mode(wm)
            if "auto_upload.prevent_sleep" in settings:
                defaults["prevent_sleep"] = bool(settings["auto_upload.prevent_sleep"])
            if "auto_upload.minimize_to_tray_on_close" in settings:
                defaults["minimize_to_tray_on_close"] = bool(
                    settings["auto_upload.minimize_to_tray_on_close"]
                )
            if "auto_upload.misfire_grace_minutes" in settings:
                defaults["misfire_grace_minutes"] = int(settings["auto_upload.misfire_grace_minutes"])
        except Exception:
            pass
        return defaults

    def has_active_uploads(self) -> bool:
        """Return True if any single or batch Playwright upload is currently running."""
        with self._single_cancel_lock:
            return bool(
                self._active_upload_count > 0
                or self._quick_batch_controls
                or self._single_cancel_hooks
            )

    def get_fast_resource_counts(self) -> dict[str, int]:
        """Pure in-memory resource counts with zero IPC or filesystem probing."""
        return {
            "max_concurrent_uploads": self._max_upload_concurrency,
            "max_active_browsers": self._max_active_browsers,
            "active_uploads": self._active_upload_count,
        }

    def get_browser_resource_snapshot(self) -> dict[str, Any]:
        pref, exe, _ = self._read_browser_settings()
        engine_ch, resolved_exe = resolve_browser_engine(pref, exe)
        return {
            "max_concurrent_uploads": self._max_upload_concurrency,
            "max_active_browsers": self._max_active_browsers,
            "active_uploads": self._active_upload_count,
            "browser_channel": engine_ch,
            "executable_path": resolved_exe or "playwright-chromium",
            "detected_browsers": detect_system_browsers(),
        }

    def open_channel_browser_for_login_async(
        self,
        channel: dict[str, Any],
        *,
        studio_url: str = "https://studio.youtube.com",
        on_success: Callable[[dict[str, Any]], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        """Launch a pure native system Chrome/Edge window (no Playwright automation flags) for manual login & 2FA."""

        def _run(_sig: _TaskSignals) -> dict[str, Any]:
            async def _coro() -> dict[str, Any]:
                pref_ch, custom_exe, auto_verify = self._read_browser_settings()
                cid = str(channel["id"])
                pdir = str(channel.get("profile_dir") or "")
                ch_url = str(channel.get("url") or "")

                settings = self._core.call("GET_CHANNEL_UPLOAD_SETTINGS", {"channel_id": cid})
                prof_info = self._core.call("GET_BROWSER_PROFILE_INFO", {"channel_id": cid})
                expected_uc_id = (
                    settings.get("expected_youtube_channel_id")
                    or prof_info.get("expected_youtube_channel_id")
                    or prof_info.get("verified_channel_id")
                )
                target_url = build_target_studio_url(studio_url, expected_uc_id, ch_url)

                bm = BrowserManager(
                    self._profile_manager,
                    preferred_channel=pref_ch,
                    custom_executable_path=custom_exe,
                )
                login_res = await bm.launch_native_browser_for_login(
                    cid,
                    pdir,
                    target_url=target_url,
                    preferred_channel=pref_ch,
                    custom_executable_path=custom_exe,
                    account_group=str(channel.get("account_group") or ""),
                )
                await bm.close_all()
                return {
                    **login_res.model_dump(),
                    "auto_verify": auto_verify,
                }

            return asyncio.run(_coro())

        self._submit(_run, on_success=on_success, on_error=on_error)

    def _cache_channel_avatar(self, channel_id: str, avatar_url: str | None) -> str | None:
        """Safely download a public channel avatar image (no cookies/secrets, max 5 MB) into cache/avatars."""
        if not avatar_url or not str(avatar_url).startswith(("http://", "https://")):
            return None
        try:
            import urllib.request

            req = urllib.request.Request(
                str(avatar_url),
                headers={"User-Agent": "BatchPilot/1.1"},
            )
            with urllib.request.urlopen(req, timeout=8) as resp:  # noqa: S310
                ctype = str(resp.headers.get("Content-Type") or "").lower()
                if ctype and not ctype.startswith("image/"):
                    return None
                data = resp.read(5 * 1024 * 1024 + 1)
                if not data or len(data) > 5 * 1024 * 1024:
                    return None
            ext = ".jpg"
            if "png" in ctype:
                ext = ".png"
            elif "webp" in ctype:
                ext = ".webp"
            elif "gif" in ctype:
                ext = ".gif"
            self._avatars_dir.mkdir(parents=True, exist_ok=True)
            safe_id = "".join(ch for ch in str(channel_id) if ch.isalnum() or ch in ("-", "_")) or "channel"
            dest = self._avatars_dir / f"{safe_id}{ext}"
            tmp = self._avatars_dir / f".{safe_id}.tmp"
            tmp.write_bytes(data)
            tmp.replace(dest)
            return str(dest)
        except Exception:
            return None

    def sync_channel_public_metadata_async(
        self,
        channel: dict[str, Any],
        *,
        verified_channel_id: str | None = None,
        verified_channel_handle: str | None = None,
        on_success: Callable[[dict[str, Any]], None],
        on_error: Callable[[Exception], None],
    ) -> None:
        """Fast lightweight sync of public avatar, subscribers, videos, views, and bio via /about ytInitialData."""

        def _run(_sig: _TaskSignals) -> dict[str, Any]:
            cid = str(channel["id"])
            ch_url = str(channel.get("url") or "")
            prof_info = self._core.call("GET_BROWSER_PROFILE_INFO", {"channel_id": cid})
            about_url = build_public_channel_about_url(
                channel_id=verified_channel_id or prof_info.get("verified_channel_id") or prof_info.get("expected_youtube_channel_id"),
                channel_handle=verified_channel_handle or prof_info.get("verified_channel_handle"),
                channel_url=ch_url,
            )
            if not about_url:
                return {"synced": False, "reason": "no_public_url", "message": "No YouTube channel URL or ID available to sync."}

            meta = fetch_public_channel_metadata_http(about_url)
            avatar_cache_path = (
                self._cache_channel_avatar(cid, meta.get("avatar_url"))
                if meta.get("avatar_url")
                else None
            )
            has_meta = any(
                meta.get(k) is not None
                for k in ("subscriber_count", "video_count", "total_views", "channel_description")
            ) or avatar_cache_path is not None

            if not has_meta:
                return {
                    "synced": False,
                    "reason": "empty_metadata",
                    "message": "Could not read public stats from YouTube /about page. Try 'Verify Identity' in Settings.",
                }

            now_iso = datetime.now(timezone.utc).isoformat()
            self._core.call(
                "UPDATE_BROWSER_PROFILE_AUTH",
                {
                    "channel_id": cid,
                    "auth_status": str(prof_info.get("auth_status") or "not_configured"),
                    "auth_message": str(prof_info.get("auth_message") or ""),
                    "avatar_cache_path": avatar_cache_path,
                    "subscriber_count": meta.get("subscriber_count"),
                    "video_count": meta.get("video_count"),
                    "total_views": meta.get("total_views"),
                    "channel_description": meta.get("channel_description"),
                    "metadata_synced_at": now_iso,
                },
            )
            parts = []
            if meta.get("subscriber_count") is not None:
                parts.append(f"{meta['subscriber_count']:,} subscribers")
            if meta.get("video_count") is not None:
                parts.append(f"{meta['video_count']:,} videos")
            if meta.get("total_views") is not None:
                parts.append(f"{meta['total_views']:,} views")
            summary = ", ".join(parts) if parts else "avatar/description updated"
            return {
                "synced": True,
                "about_url": about_url,
                "metadata": meta,
                "message": f"Synced '{channel.get('name', '')}': {summary}.",
            }

        self._submit(_run, on_success=on_success, on_error=on_error)

    def verify_channel_identity_async(
        self,
        channel: dict[str, Any],
        *,
        studio_url: str = "https://studio.youtube.com",
        headless: bool = False,
        on_success: Callable[[ChannelIdentityResult], None],
        on_error: Callable[[Exception], None],
    ) -> None:
        """Verify observable YouTube Studio channel identity using the configured system browser and target /channel/UC... URL."""

        def _run(_sig: _TaskSignals) -> ChannelIdentityResult:
            async def _coro() -> ChannelIdentityResult:
                pref_ch, custom_exe, _ = self._read_browser_settings()
                win_mode = self._read_browser_window_mode()
                bm = BrowserManager(
                    self._profile_manager,
                    preferred_channel=pref_ch,
                    custom_executable_path=custom_exe,
                    window_mode=win_mode,
                )
                cid = str(channel["id"])
                pdir = str(channel.get("profile_dir") or "")
                ch_url = str(channel.get("url") or "")
                settings = self._core.call("GET_CHANNEL_UPLOAD_SETTINGS", {"channel_id": cid})
                prof_info = self._core.call("GET_BROWSER_PROFILE_INFO", {"channel_id": cid})
                expected_uc_id = (
                    settings.get("expected_youtube_channel_id")
                    or prof_info.get("expected_youtube_channel_id")
                    or prof_info.get("verified_channel_id")
                )
                target_url = build_target_studio_url(studio_url, expected_uc_id, ch_url)
                try:
                    sess = await bm.open_channel_context(
                        cid,
                        pdir,
                        headless=headless,
                        browser_channel=pref_ch,
                        executable_path=custom_exe,
                        account_group=str(channel.get("account_group") or ""),
                    )
                    page = await bm.get_or_create_page(cid)
                    res = await ChannelIdentityVerifier().verify_channel(
                        page,
                        internal_channel_id=cid,
                        expected_channel_name=str(channel.get("name") or ""),
                        expected_youtube_channel_id=expected_uc_id,
                        expected_youtube_handle=settings.get("expected_youtube_channel_handle"),
                        channel_url=ch_url,
                        studio_url=target_url,
                        navigate=True,
                    )
                    if res.verified and any(
                        getattr(res, fld) is None
                        for fld in (
                            "observed_avatar_url",
                            "observed_subscriber_count",
                            "observed_video_count",
                            "observed_total_views",
                            "observed_channel_description",
                        )
                    ):
                        about_url = build_public_channel_about_url(
                            channel_id=res.observed_channel_id or expected_uc_id,
                            channel_handle=res.observed_channel_handle or settings.get("expected_youtube_channel_handle"),
                            channel_url=ch_url,
                        )
                        if about_url:
                            cur_meta = {
                                "avatar_url": res.observed_avatar_url,
                                "subscriber_count": res.observed_subscriber_count,
                                "video_count": res.observed_video_count,
                                "total_views": res.observed_total_views,
                                "channel_description": res.observed_channel_description,
                            }
                            http_meta = fetch_public_channel_metadata_http(about_url)
                            merged = merge_channel_metadata(cur_meta, http_meta)
                            res = res.model_copy(
                                update={
                                    "observed_avatar_url": merged.get("avatar_url"),
                                    "observed_subscriber_count": merged.get("subscriber_count"),
                                    "observed_video_count": merged.get("video_count"),
                                    "observed_total_views": merged.get("total_views"),
                                    "observed_channel_description": merged.get("channel_description"),
                                }
                            )

                    avatar_cache_path = (
                        self._cache_channel_avatar(cid, res.observed_avatar_url)
                        if res.verified and res.observed_avatar_url
                        else None
                    )
                    has_meta = any(
                        x is not None
                        for x in (
                            avatar_cache_path,
                            res.observed_subscriber_count,
                            res.observed_video_count,
                            res.observed_total_views,
                            res.observed_channel_description,
                        )
                    )
                    metadata_synced_at = (
                        datetime.now(timezone.utc).isoformat() if (res.verified and has_meta) else None
                    )
                    self._core.call(
                        "UPDATE_BROWSER_PROFILE_AUTH",
                        {
                            "channel_id": cid,
                            "auth_status": res.auth_status.value,
                            "verified_channel_id": res.observed_channel_id,
                            "verified_channel_name": res.observed_channel_name,
                            "verified_channel_handle": res.observed_channel_handle,
                            "auth_message": res.message,
                            "browser_version": sess.browser_version or None,
                            "playwright_version": sess.playwright_version or None,
                            "avatar_cache_path": avatar_cache_path,
                            "subscriber_count": res.observed_subscriber_count,
                            "video_count": res.observed_video_count,
                            "total_views": res.observed_total_views,
                            "channel_description": res.observed_channel_description,
                            "metadata_synced_at": metadata_synced_at,
                        },
                    )
                    if res.verified:
                        parts = []
                        if res.observed_subscriber_count is not None:
                            parts.append(f"{res.observed_subscriber_count:,} subs")
                        if res.observed_video_count is not None:
                            parts.append(f"{res.observed_video_count:,} videos")
                        if res.observed_total_views is not None:
                            parts.append(f"{res.observed_total_views:,} views")
                        if parts:
                            res = res.model_copy(update={"message": f"{res.message} · {', '.join(parts)}"})
                    return res
                finally:
                    await bm.close_all()

            return asyncio.run(_coro())

        self._submit(_run, on_success=on_success, on_error=on_error)

    def run_playwright_upload_async(
        self,
        task_id: str,
        *,
        studio_url: str = "https://studio.youtube.com",
        headless: bool = False,
        window_mode_override: str | None = None,
        on_success: Callable[[StudioUploadOutcome], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        """Execute a real Playwright YouTube Studio upload task off the Qt UI thread."""

        def _run(_sig: _TaskSignals) -> StudioUploadOutcome:
            async def _coro() -> StudioUploadOutcome:
                pref_ch, custom_exe, _ = self._read_browser_settings()
                win_mode = (
                    normalize_window_mode(window_mode_override)
                    if window_mode_override
                    else self._read_browser_window_mode()
                )
                loop = asyncio.get_running_loop()
                cancel_ev = asyncio.Event()
                confirm_ev = asyncio.Event()
                bm = BrowserManager(
                    self._profile_manager,
                    preferred_channel=pref_ch,
                    custom_executable_path=custom_exe,
                    window_mode=win_mode,
                )
                rm = BrowserResourceManager(
                    bm,
                    max_concurrent_uploads=self._max_upload_concurrency,
                    max_active_browsers=self._max_active_browsers,
                )
                try:
                    svc = YouTubeStudioUploadService(
                        self._core,
                        rm,
                        config=StudioUploadConfig(
                            studio_base_url=studio_url,
                            headless=headless,
                            window_mode=win_mode,
                            browser_channel=pref_ch,
                            executable_path=custom_exe,
                            diagnostics_dir=str(self._diagnostics_dir),
                        ),
                    )
                    exec_task = asyncio.create_task(
                        svc.execute_task(
                            task_id,
                            cancel_event=cancel_ev,
                            confirm_event=confirm_ev,
                        )
                    )

                    def _abort_single() -> None:
                        def _do() -> None:
                            cancel_ev.set()
                            if not exec_task.done():
                                exec_task.cancel()
                            asyncio.create_task(bm.close_all())

                        loop.call_soon_threadsafe(_do)

                    with self._single_cancel_lock:
                        self._upload_cancel_hooks[task_id] = _abort_single
                        self._upload_confirm_hooks[task_id] = lambda: loop.call_soon_threadsafe(confirm_ev.set)
                        self._active_upload_count += 1

                    try:
                        return await exec_task
                    except asyncio.CancelledError:
                        try:
                            self._core.call(
                                "CANCEL_UPLOAD_TASK",
                                {"task_id": task_id, "reason": "Cancelled by user"},
                            )
                        except Exception:
                            pass
                        return StudioUploadOutcome(
                            task_id=task_id,
                            session_id="",
                            final_stage="cancelled",
                            summary="Upload task cancelled safely.",
                            error_code="USER_CANCELLED",
                            error_message="Cancelled by user",
                        )
                finally:
                    await bm.close_all()
                    with self._single_cancel_lock:
                        self._upload_cancel_hooks.pop(task_id, None)
                        self._upload_confirm_hooks.pop(task_id, None)
                        self._active_upload_count = max(0, self._active_upload_count - 1)

            return asyncio.run(_coro())

        self._submit(_run, on_success=on_success, on_error=on_error)

    def cancel_playwright_upload(self, task_id: str) -> bool:
        with self._single_cancel_lock:
            hook = self._upload_cancel_hooks.get(task_id)
        if hook is not None:
            hook()
            return True
        return False

    def confirm_playwright_upload(self, task_id: str) -> bool:
        with self._single_cancel_lock:
            hook = self._upload_confirm_hooks.get(task_id)
        if hook is not None:
            hook()
            return True
        return False

    # --- Quick Upload Workspace Workers (Scanning, Studio Playlists & Batch Publishing) ---
    def scan_quick_upload_folder_async(
        self,
        folder_path: str,
        *,
        recursive: bool = True,
        stability_ms: int = 250,
        channel_id: str | None = None,
        on_success: Callable[[dict[str, Any]], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        """Scan a video folder via Rust Core off the Qt UI thread."""

        def _run(_sig: _TaskSignals) -> dict[str, Any]:
            return self._core.call(
                "SCAN_QUICK_UPLOAD_FOLDER",
                {
                    "folder_path": folder_path,
                    "recursive": recursive,
                    "stability_ms": stability_ms,
                    "channel_id": channel_id,
                },
            )

        self._submit(_run, on_success=on_success, on_error=on_error)

    def refresh_channel_playlists_async(
        self,
        channel: dict[str, Any],
        *,
        studio_url: str = "https://studio.youtube.com",
        headless: bool = False,
        on_success: Callable[[PlaylistSyncResult], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        """Sync playlists from real/mock YouTube Studio using the channel's isolated Browser Profile."""

        def _run(_sig: _TaskSignals) -> PlaylistSyncResult:
            async def _coro() -> PlaylistSyncResult:
                pref_ch, custom_exe, _ = self._read_browser_settings()
                win_mode = self._read_browser_window_mode()
                bm = BrowserManager(
                    self._profile_manager,
                    preferred_channel=pref_ch,
                    custom_executable_path=custom_exe,
                    window_mode=win_mode,
                )
                try:
                    svc = PlaylistStudioService()
                    return await asyncio.wait_for(
                        svc.refresh_playlists(
                            self._core,
                            bm,
                            channel,
                            studio_url=studio_url,
                            headless=headless,
                        ),
                        timeout=120.0,
                    )
                except asyncio.TimeoutError as exc:
                    raise TimeoutError("Timed out syncing playlists from YouTube Studio (120s).") from exc
                finally:
                    await bm.close_all()

            return asyncio.run(_coro())

        self._submit(_run, on_success=on_success, on_error=on_error)

    def create_channel_playlist_async(
        self,
        channel: dict[str, Any],
        title: str,
        visibility: str = "public",
        *,
        studio_url: str = "https://studio.youtube.com",
        headless: bool = False,
        on_success: Callable[[PlaylistSyncResult], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        """Create a real playlist in YouTube Studio and persist it to SQLite via Rust Core."""

        def _run(_sig: _TaskSignals) -> PlaylistSyncResult:
            async def _coro() -> PlaylistSyncResult:
                pref_ch, custom_exe, _ = self._read_browser_settings()
                win_mode = self._read_browser_window_mode()
                bm = BrowserManager(
                    self._profile_manager,
                    preferred_channel=pref_ch,
                    custom_executable_path=custom_exe,
                    window_mode=win_mode,
                )
                try:
                    svc = PlaylistStudioService()
                    return await asyncio.wait_for(
                        svc.create_playlist(
                            self._core,
                            bm,
                            channel,
                            title=title,
                            visibility=visibility,
                            studio_url=studio_url,
                            headless=headless,
                        ),
                        timeout=90.0,
                    )
                except asyncio.TimeoutError as exc:
                    raise TimeoutError("Timed out creating playlist in YouTube Studio (90s).") from exc
                finally:
                    await bm.close_all()

            return asyncio.run(_coro())

        self._submit(_run, on_success=on_success, on_error=on_error)

    def run_quick_upload_batch_async(
        self,
        task_ids: list[str],
        *,
        studio_url: str = "https://studio.youtube.com",
        headless: bool = False,
        window_mode_override: str | None = None,
        min_delay_sec: float = 5.0,
        max_delay_sec: float = 10.0,
        on_task_progress: Callable[[dict[str, Any]], None] | None = None,
        on_success: Callable[[dict[str, Any]], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> str:
        """Execute submitted Quick Upload batch tasks sequentially off the UI thread."""
        batch_run_id = uuid.uuid4().hex
        state: dict[str, Any] = {
            "paused": False,
            "cancelled": False,
            "current_task_id": None,
        }
        with self._single_cancel_lock:
            self._quick_batch_controls[batch_run_id] = state

        def _run(sig: _TaskSignals) -> dict[str, Any]:
            async def _coro() -> dict[str, Any]:
                pref_ch, custom_exe, _ = self._read_browser_settings()
                win_mode = (
                    normalize_window_mode(window_mode_override)
                    if window_mode_override
                    else self._read_browser_window_mode()
                )
                loop = asyncio.get_running_loop()
                outcomes: list[StudioUploadOutcome] = []
                bm = BrowserManager(
                    self._profile_manager,
                    preferred_channel=pref_ch,
                    custom_executable_path=custom_exe,
                    window_mode=win_mode,
                )
                with self._single_cancel_lock:
                    state["loop"] = loop
                    state["browser_manager"] = bm
                rm = BrowserResourceManager(
                    bm,
                    max_concurrent_uploads=self._max_upload_concurrency,
                    max_active_browsers=self._max_active_browsers,
                )
                svc = YouTubeStudioUploadService(
                    self._core,
                    rm,
                    config=StudioUploadConfig(
                        studio_base_url=studio_url,
                        headless=headless,
                        window_mode=win_mode,
                        browser_channel=pref_ch,
                        executable_path=custom_exe,
                        close_browser_on_complete=False,
                        diagnostics_dir=str(self._diagnostics_dir),
                    ),
                )
                processed_tids: set[str] = set()
                try:
                    for idx, tid in enumerate(task_ids):
                        while True:
                            with self._single_cancel_lock:
                                is_cancelled = bool(state["cancelled"])
                                is_paused = bool(state["paused"])
                            if is_cancelled:
                                break
                            if not is_paused:
                                break
                            await asyncio.sleep(0.2)

                        with self._single_cancel_lock:
                            if state["cancelled"]:
                                break
                            state["current_task_id"] = tid

                        cancel_ev = asyncio.Event()
                        confirm_ev = asyncio.Event()

                        def _on_stage(
                            stage: str,
                            msg: str,
                            pct: int | None,
                            *,
                            _tid: str = tid,
                            _idx: int = idx,
                        ) -> None:
                            sig.progress.emit(
                                {
                                    "batch_run_id": batch_run_id,
                                    "task_id": _tid,
                                    "index": _idx,
                                    "total": len(task_ids),
                                    "stage": stage,
                                    "message": msg,
                                    "progress_percent": pct,
                                }
                            )

                        exec_task = asyncio.create_task(
                            svc.execute_task(
                                tid,
                                cancel_event=cancel_ev,
                                confirm_event=confirm_ev,
                                on_stage=_on_stage,
                            )
                        )

                        def _abort_batch_item(
                            ev: asyncio.Event = cancel_ev,
                            et: asyncio.Task[Any] = exec_task,
                            lp: asyncio.AbstractEventLoop = loop,
                            mgr: BrowserManager = bm,
                        ) -> None:
                            def _do_abort() -> None:
                                ev.set()
                                if not et.done():
                                    et.cancel()
                                asyncio.create_task(mgr.close_all())

                            lp.call_soon_threadsafe(_do_abort)

                        with self._single_cancel_lock:
                            if state["cancelled"]:
                                cancel_ev.set()
                                exec_task.cancel()
                            self._upload_cancel_hooks[tid] = _abort_batch_item
                            self._upload_confirm_hooks[tid] = lambda ev=confirm_ev, lp=loop: lp.call_soon_threadsafe(ev.set)
                            self._active_upload_count += 1

                        try:
                            try:
                                out = await exec_task
                            except asyncio.CancelledError:
                                try:
                                    self._core.call(
                                        "CANCEL_UPLOAD_TASK",
                                        {"task_id": tid, "reason": "Stopped by user"},
                                    )
                                except Exception:
                                    pass
                                out = StudioUploadOutcome(
                                    task_id=tid,
                                    session_id="",
                                    final_stage="cancelled",
                                    summary="Upload stopped by user.",
                                    error_code="USER_CANCELLED",
                                    error_message="Stopped by user",
                                )
                            processed_tids.add(tid)
                            outcomes.append(out)
                            sig.progress.emit(
                                {
                                    "batch_run_id": batch_run_id,
                                    "task_id": tid,
                                    "index": idx,
                                    "total": len(task_ids),
                                    "stage": out.final_stage,
                                    "message": out.summary,
                                    "progress_percent": 100
                                    if out.final_stage in ("completed", "scheduled", "verified")
                                    else None,
                                    "youtube_video_id": out.youtube_video_id,
                                    "youtube_video_url": out.youtube_video_url,
                                    "completed_item": True,
                                }
                            )
                        finally:
                            with self._single_cancel_lock:
                                self._upload_cancel_hooks.pop(tid, None)
                                self._upload_confirm_hooks.pop(tid, None)
                                self._active_upload_count = max(0, self._active_upload_count - 1)
                                if state.get("current_task_id") == tid:
                                    state["current_task_id"] = None

                        with self._single_cancel_lock:
                            if state["cancelled"]:
                                break

                        # Simulate human pacing with a cancel/pause-responsive random cooldown
                        # between completed videos (never after the final video).
                        if idx + 1 < len(task_ids):
                            eff_min = max(0.0, float(min_delay_sec))
                            eff_max = max(eff_min, float(max_delay_sec))
                            if eff_max > 0.0:
                                delay = random.uniform(eff_min, eff_max)
                                sig.progress.emit(
                                    {
                                        "batch_run_id": batch_run_id,
                                        "task_id": task_ids[idx + 1],
                                        "index": idx + 1,
                                        "total": len(task_ids),
                                        "stage": "cooldown",
                                        "message": f"Waiting {delay:.1f}s safety cooldown before next upload…",
                                        "progress_percent": 0,
                                    }
                                )
                                remaining = delay
                                last_emit = delay
                                while remaining > 0.0:
                                    with self._single_cancel_lock:
                                        is_cancelled = bool(state["cancelled"])
                                        is_paused = bool(state["paused"])
                                    if is_cancelled:
                                        break
                                    if is_paused:
                                        await asyncio.sleep(0.2)
                                        continue
                                    step = min(0.2, remaining)
                                    await asyncio.sleep(step)
                                    remaining -= step
                                    if last_emit - remaining >= 0.6 and remaining > 0.0:
                                        last_emit = remaining
                                        sig.progress.emit(
                                            {
                                                "batch_run_id": batch_run_id,
                                                "task_id": task_ids[idx + 1],
                                                "index": idx + 1,
                                                "total": len(task_ids),
                                                "stage": "cooldown",
                                                "message": f"Waiting {remaining:.1f}s safety cooldown before next upload…",
                                                "progress_percent": 0,
                                            }
                                        )

                    # When stopped mid-batch, cancel all remaining unstarted tasks in SQLite & UI
                    with self._single_cancel_lock:
                        was_cancelled = bool(state["cancelled"])
                    if was_cancelled:
                        for rem_idx, rem_tid in enumerate(task_ids):
                            if rem_tid in processed_tids:
                                continue
                            try:
                                self._core.call(
                                    "CANCEL_UPLOAD_TASK",
                                    {"task_id": rem_tid, "reason": "Batch upload stopped by user"},
                                )
                            except Exception:
                                pass
                            sig.progress.emit(
                                {
                                    "batch_run_id": batch_run_id,
                                    "task_id": rem_tid,
                                    "index": rem_idx,
                                    "total": len(task_ids),
                                    "stage": "cancelled",
                                    "message": "Cancelled (batch stopped by user).",
                                    "progress_percent": 0,
                                    "completed_item": True,
                                }
                            )
                finally:
                    await bm.close_all()
                    with self._single_cancel_lock:
                        self._quick_batch_controls.pop(batch_run_id, None)

                if outcomes:
                    ok_cnt = sum(
                        1
                        for o in outcomes
                        if o.final_stage in ("completed", "scheduled", "verified")
                    )
                    fail_cnt = sum(1 for o in outcomes if o.final_stage == "failed")
                    attn_cnt = sum(1 for o in outcomes if o.final_stage == "requires_attention")
                    parts = [f"{ok_cnt}/{len(outcomes)} succeeded"]
                    if fail_cnt:
                        parts.append(f"{fail_cnt} failed")
                    if attn_cnt:
                        parts.append(f"{attn_cnt} require attention")
                    if state["cancelled"]:
                        parts.append("cancelled")
                    sev = "warning" if (fail_cnt or attn_cnt or state["cancelled"]) else "success"
                    self._notification_service.notify_async(
                        NotificationPayload(
                            event_type="batch_completed",
                            title="BatchPilot — Batch Finished",
                            message="Quick Upload batch summary: " + ", ".join(parts) + ".",
                            severity=sev,
                            important=True,
                        )
                    )

                return {
                    "batch_run_id": batch_run_id,
                    "cancelled": bool(state["cancelled"]),
                    "outcomes": [o.model_dump() for o in outcomes],
                }

            return asyncio.run(_coro())

        self._submit(
            _run,
            on_success=on_success,
            on_error=on_error,
            on_progress=on_task_progress,
        )
        return batch_run_id

    def pause_quick_batch(self, batch_run_id: str) -> bool:
        with self._single_cancel_lock:
            st = self._quick_batch_controls.get(batch_run_id)
            if st is None:
                return False
            st["paused"] = True
            return True

    def resume_quick_batch(self, batch_run_id: str) -> bool:
        with self._single_cancel_lock:
            st = self._quick_batch_controls.get(batch_run_id)
            if st is None:
                return False
            st["paused"] = False
            return True

    def cancel_quick_batch(self, batch_run_id: str) -> bool:
        with self._single_cancel_lock:
            st = self._quick_batch_controls.get(batch_run_id)
            if st is None:
                return False
            st["cancelled"] = True
            st["paused"] = False
            cur_tid = st.get("current_task_id")
            hook = self._upload_cancel_hooks.get(cur_tid) if cur_tid else None
            loop = st.get("loop")
            bm = st.get("browser_manager")
        if hook is not None:
            hook()
        elif loop is not None and bm is not None:
            try:
                loop.call_soon_threadsafe(lambda: asyncio.create_task(bm.close_all()))
            except Exception:
                pass
        return True

    def export_upload_report_async(
        self,
        fmt: str,
        *,
        on_success: Callable[[ReportExportResult], None],
        on_error: Callable[[Exception], None],
    ) -> None:
        def _run(_sig: _TaskSignals) -> ReportExportResult:
            summary = self._core.call("GET_UPLOAD_REPORT_SUMMARY", {})
            exported = self._report_exporter.export_upload_report(
                summary, fmt=fmt, report_type="upload_summary"
            )
            self._core.call(
                "RECORD_REPORT",
                {
                    "report_type": exported.report_type,
                    "format": exported.format,
                    "file_path": exported.file_path,
                    "summary_json": exported.summary_json,
                },
            )
            return exported

        self._submit(_run, on_success=on_success, on_error=on_error)

    # --- Phase 5: Upload History Export, Automated Reporting, Recovery, Folder Monitoring & Notifications ---
    def _configured_reports_output_dir(self, override: str | Path | None = None) -> Path | None:
        if override and str(override).strip():
            return Path(str(override).strip())
        try:
            res = self._core.call("GET_SETTINGS", {})
            raw = str((res.get("settings") or {}).get("reports.output_dir") or "").strip()
            if raw:
                return Path(raw)
        except Exception:
            pass
        return None

    def export_upload_history_async(
        self,
        filters: dict[str, Any],
        fmt: str,
        *,
        output_dir: str | Path | None = None,
        on_success: Callable[[ReportExportResult], None],
        on_error: Callable[[Exception], None],
    ) -> None:
        def _run(_sig: _TaskSignals) -> ReportExportResult:
            res = self._core.call("GET_UPLOAD_HISTORY", {**filters, "limit": 1000})
            tasks = list(res.get("tasks") or [])
            dest = self._configured_reports_output_dir(output_dir)
            exported = self._report_exporter.export_upload_history(
                tasks, fmt=fmt, output_dir=dest, report_type="upload_history"
            )
            self._core.call(
                "RECORD_REPORT",
                {
                    "report_type": exported.report_type,
                    "format": exported.format,
                    "file_path": exported.file_path,
                    "summary_json": exported.summary_json,
                    "channel_id": filters.get("channel_id") if filters.get("channel_id") != "all" else None,
                    "filters_json": json.dumps(filters),
                    "row_count": len(tasks),
                },
            )
            return exported

        self._submit(_run, on_success=on_success, on_error=on_error)

    def generate_phase5_report_async(
        self,
        report_type: str,
        fmt: str,
        *,
        filters: dict[str, Any] | None = None,
        output_dir: str | Path | None = None,
        job_id: str | None = None,
        on_success: Callable[[ReportExportResult], None],
        on_error: Callable[[Exception], None],
    ) -> None:
        flt = dict(filters or {})

        def _run(_sig: _TaskSignals) -> ReportExportResult:
            data = self._core.call(
                "GENERATE_REPORT_DATA",
                {
                    "report_type": report_type,
                    "channel_id": flt.get("channel_id"),
                    "start_date_utc": flt.get("start_date_utc"),
                    "end_date_utc": flt.get("end_date_utc"),
                    "status": flt.get("status"),
                    "include_simulated": flt.get("include_simulated", True),
                },
            )
            dest = self._configured_reports_output_dir(output_dir)
            exported = self._report_exporter.export_phase5_report(
                data, fmt=fmt, report_type=report_type, output_dir=dest
            )
            row_count = int((data.get("summary") or {}).get("matching_records", 0))
            self._core.call(
                "RECORD_REPORT",
                {
                    "report_type": exported.report_type,
                    "format": exported.format,
                    "file_path": exported.file_path,
                    "summary_json": exported.summary_json,
                    "channel_id": flt.get("channel_id") if flt.get("channel_id") != "all" else None,
                    "filters_json": json.dumps(flt),
                    "job_id": job_id,
                    "row_count": row_count,
                },
            )
            if job_id:
                self._core.call("MARK_REPORT_JOB_EXECUTED", {"id": job_id})
            return exported

        self._submit(_run, on_success=on_success, on_error=on_error)

    def run_due_report_jobs_async(
        self,
        *,
        on_success: Callable[[list[ReportExportResult]], None],
        on_error: Callable[[Exception], None],
    ) -> None:
        def _run(_sig: _TaskSignals) -> list[ReportExportResult]:
            due = list((self._core.call("LIST_DUE_REPORT_JOBS", {})).get("due_jobs") or [])
            results: list[ReportExportResult] = []
            for job in due:
                try:
                    flt = json.loads(str(job.get("filters_json") or "{}"))
                except Exception:
                    flt = {}
                if job.get("channel_id"):
                    flt["channel_id"] = job["channel_id"]
                data = self._core.call(
                    "GENERATE_REPORT_DATA",
                    {
                        "report_type": job["report_type"],
                        "channel_id": flt.get("channel_id"),
                        "start_date_utc": flt.get("start_date_utc"),
                        "end_date_utc": flt.get("end_date_utc"),
                        "status": flt.get("status"),
                        "include_simulated": flt.get("include_simulated", True),
                    },
                )
                dest = self._configured_reports_output_dir(job.get("output_dir") or None)
                exported = self._report_exporter.export_phase5_report(
                    data,
                    fmt=str(job["format"]),
                    report_type=str(job["report_type"]),
                    output_dir=dest,
                )
                row_count = int((data.get("summary") or {}).get("matching_records", 0))
                self._core.call(
                    "RECORD_REPORT",
                    {
                        "report_type": exported.report_type,
                        "format": exported.format,
                        "file_path": exported.file_path,
                        "summary_json": exported.summary_json,
                        "channel_id": job.get("channel_id"),
                        "filters_json": json.dumps(flt),
                        "job_id": job["id"],
                        "row_count": row_count,
                    },
                )
                self._core.call("MARK_REPORT_JOB_EXECUTED", {"id": job["id"]})
                results.append(exported)
            return results

        self._submit(_run, on_success=on_success, on_error=on_error)

    def run_remote_recovery_check_async(
        self,
        task_id: str,
        *,
        studio_url: str = "https://studio.youtube.com",
        headless: bool = True,
        on_success: Callable[[dict[str, Any]], None],
        on_error: Callable[[Exception], None],
    ) -> None:
        """Inspect remote YouTube Studio Content for an interrupted task and run Rust Core recovery diagnostic."""

        def _run(_sig: _TaskSignals) -> dict[str, Any]:
            async def _coro() -> dict[str, Any]:
                bundle = self._core.call("GET_UPLOAD_STATUS", {"task_id": task_id})
                task = bundle["task"]
                cid = str(task["channel_id"])
                pdir = str(task.get("profile_dir") or "")
                ch_settings = self._core.call("GET_CHANNEL_UPLOAD_SETTINGS", {"channel_id": cid})
                prof_info = self._core.call("GET_BROWSER_PROFILE_INFO", {"channel_id": cid})
                pref_ch, custom_exe, _ = self._read_browser_settings()
                bm = BrowserManager(
                    self._profile_manager,
                    preferred_channel=pref_ch,
                    custom_executable_path=custom_exe,
                )
                remote_res: RemoteRecoveryCheckResult | None = None
                try:
                    if pdir and Path(pdir).is_dir():
                        await bm.open_channel_context(
                            cid,
                            pdir,
                            headless=headless,
                            browser_channel=pref_ch,
                            executable_path=custom_exe,
                            account_group=str(task.get("account_group") or ""),
                        )
                        page = await bm.get_or_create_page(cid)
                        expected_uc = (
                            ch_settings.get("expected_youtube_channel_id")
                            or prof_info.get("expected_youtube_channel_id")
                            or prof_info.get("verified_channel_id")
                        )
                        target_url = build_target_studio_url(
                            studio_url, expected_uc, str(task.get("channel_url") or "")
                        )
                        id_res = await ChannelIdentityVerifier().verify_channel(
                            page,
                            internal_channel_id=cid,
                            expected_channel_name=str(task.get("channel_name") or ""),
                            expected_youtube_channel_id=expected_uc,
                            channel_url=str(task.get("channel_url") or ""),
                            studio_url=target_url,
                            navigate=True,
                        )
                        if id_res.verified:
                            remote_res = await UploadRecoveryService().inspect_remote_content(
                                page,
                                channel_id=cid,
                                expected_title=str(task.get("title") or task.get("video_filename") or ""),
                                known_video_id=task.get("youtube_video_id"),
                            )
                except Exception as exc:
                    logger.warning("Remote recovery check failed (falling back to local diagnostic): %s", exc)
                finally:
                    await bm.close_all()

                diag = self._core.call(
                    "RUN_RECOVERY_DIAGNOSTIC",
                    {
                        "task_id": task_id,
                        "remote_check": remote_res.model_dump() if remote_res else None,
                    },
                )
                return {
                    "diagnostic": diag,
                    "remote_check": remote_res.model_dump() if remote_res else None,
                }

            return asyncio.run(_coro())

        self._submit(_run, on_success=on_success, on_error=on_error)

    def scan_watch_folder_async(
        self,
        watch_folder_id: str | None = None,
        *,
        on_success: Callable[[list[dict[str, Any]]], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        def _run(_sig: _TaskSignals) -> list[dict[str, Any]]:
            return self._folder_watcher.scan_once(target_folder_id=watch_folder_id)

        self._submit(_run, on_success=on_success, on_error=on_error)

    def send_test_notification_async(
        self,
        *,
        on_success: Callable[[Any], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        def _run(_sig: _TaskSignals) -> Any:
            return self._notification_service.notify(
                NotificationPayload(
                    event_type="test_notification",
                    title="BatchPilot — Test Notification",
                    message="Desktop notifications are configured and operational while BatchPilot is running.",
                    severity="info",
                    important=True,
                )
            )

        self._submit(_run, on_success=on_success, on_error=on_error)

    @staticmethod
    def _model_config_from_record(
        rec: dict[str, Any], *, model_override: str | None = None
    ) -> ModelConfig:
        try:
            headers = json.loads(rec.get("custom_headers_json") or "{}")
            if not isinstance(headers, dict):
                headers = {}
        except ValueError:
            headers = {}
        return ModelConfig(
            provider_id=rec.get("id"),
            provider_name=str(rec.get("name") or rec.get("provider_type") or "mock"),
            provider_type=str(rec.get("provider_type") or "mock"),
            model_name=(model_override or rec.get("default_model") or "").strip(),
            base_url=rec.get("base_url") or None,
            credential_ref=rec.get("credential_ref"),
            timeout_seconds=float(rec.get("timeout_seconds") or 60.0),
            max_retries=int(rec.get("max_retries") or 2),
            custom_headers=headers,
        )

    def _submit(
        self,
        fn: Callable[[_TaskSignals], Any],
        *,
        on_success: Callable[[Any], None] | None,
        on_error: Callable[[Exception], None] | None,
        on_progress: Callable[[Any], None] | None = None,
        on_chunk: Callable[[str], None] | None = None,
    ) -> None:
        job = _FuncRunnable(fn)
        self._active_jobs.add(job)

        def _done(val: Any) -> None:
            self._active_jobs.discard(job)
            if on_success is not None:
                on_success(val)

        def _err(exc: Exception) -> None:
            self._active_jobs.discard(job)
            if on_error is not None:
                on_error(exc)
            else:
                logger.error("Worker job failed: %s", exc)

        job.signals.finished.connect(_done)
        job.signals.failed.connect(_err)
        if on_progress is not None:
            job.signals.progress.connect(on_progress)
        if on_chunk is not None:
            job.signals.chunk.connect(on_chunk)
        QThreadPool.globalInstance().start(job)
