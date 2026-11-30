"""Concurrent, pauseable, cancellable, crash-recoverable Batch Description Generation Engine."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from .ai_generator import AICancelledError, AIGenerationError
from .generation_engine import CoreCaller, DescriptionGenerationEngine, GenerationJobParams

logger = logging.getLogger(__name__)


class BatchProgressSnapshot(BaseModel):
    job_id: str
    status: str
    total_items: int
    completed_items: int
    failed_items: int
    pending_items: int
    cancelled_items: int
    current_item_label: str = ""
    percent: float = 0.0
    elapsed_seconds: float = 0.0
    estimated_remaining_seconds: float | None = None


ProgressListener = Callable[[BatchProgressSnapshot], None]


class BatchJobController:
    """Thread-safe pause/resume/cancel control handle for an active batch generation run."""

    def __init__(self, job_id: str) -> None:
        self.job_id = job_id
        self._cancel_event = asyncio.Event()
        self._pause_event = asyncio.Event()
        self._pause_event.set()  # set == running, clear == paused

    @property
    def cancel_event(self) -> asyncio.Event:
        return self._cancel_event

    @property
    def is_paused(self) -> bool:
        return not self._pause_event.is_set()

    @property
    def is_cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def pause(self) -> None:
        self._pause_event.clear()

    def resume(self) -> None:
        self._pause_event.set()

    def cancel(self) -> None:
        self._cancel_event.set()
        self._pause_event.set()  # Unblock any paused waiter immediately

    async def wait_if_paused(self) -> None:
        await self._pause_event.wait()


class BatchGenerationOrchestrator:
    """Executes persisted Rust Core `description_jobs` with bounded concurrency, failure isolation,
    exponential backoff retries, pause/resume/cancel, and honest elapsed/ETA reporting.
    """

    def __init__(
        self,
        core: CoreCaller,
        engine: DescriptionGenerationEngine,
    ) -> None:
        self._core = core
        self._engine = engine
        self._controllers: dict[str, BatchJobController] = {}

    def get_controller(self, job_id: str) -> BatchJobController | None:
        return self._controllers.get(job_id)

    def pause_job(self, job_id: str) -> None:
        ctrl = self._controllers.get(job_id)
        if ctrl is not None:
            ctrl.pause()
        self._core.call("UPDATE_DESCRIPTION_JOB_STATUS", {"id": job_id, "status": "paused"})

    def resume_job(self, job_id: str) -> None:
        ctrl = self._controllers.get(job_id)
        if ctrl is not None:
            ctrl.resume()
        self._core.call("UPDATE_DESCRIPTION_JOB_STATUS", {"id": job_id, "status": "running"})

    def cancel_job(self, job_id: str) -> None:
        ctrl = self._controllers.get(job_id)
        if ctrl is not None:
            ctrl.cancel()
        self._core.call("UPDATE_DESCRIPTION_JOB_STATUS", {"id": job_id, "status": "cancelled"})

    async def run_job(
        self,
        job_id: str,
        *,
        on_progress: ProgressListener | None = None,
    ) -> dict[str, Any]:
        """Execute all pending/interrupted items of a persisted batch job."""
        detail = await asyncio.to_thread(self._core.call, "GET_DESCRIPTION_JOB", {"id": job_id})
        job = detail["job"]
        items: list[dict[str, Any]] = detail["items"]

        eligible = [i for i in items if i["status"] in ("pending", "interrupted")]
        if not eligible:
            return detail

        controller = BatchJobController(job_id)
        self._controllers[job_id] = controller
        concurrency = max(1, min(16, int(job.get("concurrency") or 1)))
        semaphore = asyncio.Semaphore(concurrency)

        await asyncio.to_thread(
            self._core.call,
            "UPDATE_DESCRIPTION_JOB_STATUS",
            {"id": job_id, "status": "running"},
        )

        start_ts = time.perf_counter()
        total_items = int(job.get("total_items") or len(items))
        completed_already = int(job.get("completed_items") or 0)
        failed_already = int(job.get("failed_items") or 0)
        cancelled_already = int(job.get("cancelled_items") or 0)

        state = {
            "completed": completed_already,
            "failed": failed_already,
            "cancelled": cancelled_already,
            "processed_this_run": 0,
            "current": "",
        }
        state_lock = asyncio.Lock()

        def _emit_snapshot(status_label: str) -> None:
            if on_progress is None:
                return
            elapsed = max(0.001, time.perf_counter() - start_ts)
            done = state["completed"] + state["failed"] + state["cancelled"]
            pending = max(0, total_items - done)
            pct = (done / total_items * 100.0) if total_items > 0 else 100.0
            # Only provide an ETA once at least 2 items have been processed in this run
            eta: float | None = None
            if state["processed_this_run"] >= 2 and pending > 0:
                rate = state["processed_this_run"] / elapsed
                if rate > 0:
                    eta = round(pending / rate, 1)
            on_progress(
                BatchProgressSnapshot(
                    job_id=job_id,
                    status=status_label,
                    total_items=total_items,
                    completed_items=state["completed"],
                    failed_items=state["failed"],
                    pending_items=pending,
                    cancelled_items=state["cancelled"],
                    current_item_label=state["current"],
                    percent=round(pct, 1),
                    elapsed_seconds=round(elapsed, 2),
                    estimated_remaining_seconds=eta,
                )
            )

        _emit_snapshot("running")

        async def _process_item(item: dict[str, Any]) -> None:
            async with semaphore:
                await controller.wait_if_paused()
                if controller.is_cancelled:
                    await asyncio.to_thread(
                        self._core.call,
                        "UPDATE_DESCRIPTION_JOB_ITEM",
                        {"item_id": item["id"], "status": "cancelled"},
                    )
                    async with state_lock:
                        state["cancelled"] += 1
                        _emit_snapshot("cancelled")
                    return

                label = f"{item.get('video_filename') or item['video_id']} → {item.get('channel_name') or item['channel_id']}"
                async with state_lock:
                    state["current"] = label
                    _emit_snapshot("paused" if controller.is_paused else "running")

                await asyncio.to_thread(
                    self._core.call,
                    "UPDATE_DESCRIPTION_JOB_ITEM",
                    {"item_id": item["id"], "status": "running", "increment_attempt": True},
                )

                params = GenerationJobParams(
                    video_id=item["video_id"],
                    channel_id=item["channel_id"],
                    mode="ai",
                    provider_id=job.get("provider_id"),
                    model_name=job.get("model_name") or None,
                    template_id=job.get("template_id"),
                    prompt_preset_id=job.get("prompt_preset_id"),
                    confirm_overwrite_approved=bool(job.get("overwrite_approved", False)),
                    job_id=job_id,
                )

                max_attempts = max(1, int(item.get("max_attempts") or 3))
                attempt = 0
                while True:
                    attempt += 1
                    try:
                        outcome = await self._engine.generate_single(
                            params, cancel_event=controller.cancel_event
                        )
                        await asyncio.to_thread(
                            self._core.call,
                            "UPDATE_DESCRIPTION_JOB_ITEM",
                            {
                                "item_id": item["id"],
                                "status": "completed",
                                "result_version_id": outcome.version_record["id"],
                            },
                        )
                        async with state_lock:
                            state["completed"] += 1
                            state["processed_this_run"] += 1
                            _emit_snapshot("paused" if controller.is_paused else "running")
                        return
                    except AICancelledError:
                        await asyncio.to_thread(
                            self._core.call,
                            "UPDATE_DESCRIPTION_JOB_ITEM",
                            {
                                "item_id": item["id"],
                                "status": "cancelled",
                                "error_code": "CANCELLED",
                                "error_message": "Cancelled by user",
                            },
                        )
                        async with state_lock:
                            state["cancelled"] += 1
                            _emit_snapshot("cancelled")
                        return
                    except Exception as exc:
                        retryable = isinstance(exc, AIGenerationError) and exc.retryable
                        if retryable and attempt < max_attempts and not controller.is_cancelled:
                            backoff = min(4.0, 0.25 * (2 ** (attempt - 1)))
                            logger.warning(
                                "Batch item %s transient error (%s), retry %d/%d in %.2fs",
                                item["id"],
                                exc,
                                attempt + 1,
                                max_attempts,
                                backoff,
                            )
                            await asyncio.sleep(backoff)
                            continue

                        err_code = getattr(exc, "code", "GENERATION_FAILED")
                        await asyncio.to_thread(
                            self._core.call,
                            "UPDATE_DESCRIPTION_JOB_ITEM",
                            {
                                "item_id": item["id"],
                                "status": "failed",
                                "error_code": str(err_code),
                                "error_message": str(exc)[:500],
                            },
                        )
                        async with state_lock:
                            state["failed"] += 1
                            state["processed_this_run"] += 1
                            _emit_snapshot("paused" if controller.is_paused else "running")
                        return

        try:
            tasks = [asyncio.create_task(_process_item(item)) for item in eligible]
            await asyncio.gather(*tasks)

            if controller.is_cancelled:
                final_status = "cancelled"
            elif state["failed"] > 0 and state["completed"] == 0:
                final_status = "failed"
            else:
                final_status = "completed"

            await asyncio.to_thread(
                self._core.call,
                "UPDATE_DESCRIPTION_JOB_STATUS",
                {"id": job_id, "status": final_status},
            )
            _emit_snapshot(final_status)
            return await asyncio.to_thread(self._core.call, "GET_DESCRIPTION_JOB", {"id": job_id})
        finally:
            self._controllers.pop(job_id, None)
