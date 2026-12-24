"""Qt signal bridge translating asynchronous Rust Core IPC events onto the UI event loop."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from ytbs_workers.protocol import IpcEvent


class EventListener(QObject):
    """Receives background thread events from `CoreClient` and emits thread-safe Qt signals."""

    core_ready = Signal(dict)
    core_disconnected = Signal(str)
    core_reconnected = Signal()
    channel_changed = Signal(str, dict)
    video_imported = Signal(dict)
    import_progress = Signal(dict)
    import_completed = Signal(dict)
    caption_matched = Signal(dict)
    description_generated = Signal(dict)
    template_updated = Signal(dict)
    ai_provider_updated = Signal(dict)
    prompt_preset_updated = Signal(dict)
    description_v2_changed = Signal(str, dict)
    batch_job_changed = Signal(str, dict)
    task_changed = Signal(str, dict)
    upload_v4_changed = Signal(str, dict)
    schedule_changed = Signal(dict)
    watch_folder_changed = Signal(str, dict)
    recovery_changed = Signal(str, dict)
    report_generated = Signal(dict)
    notification_recorded = Signal(dict)
    database_backed_up = Signal(dict)
    raw_event = Signal(str, dict)

    def handle_ipc_event(self, event: IpcEvent) -> None:
        name = event.event
        payload = event.payload
        self.raw_event.emit(name, payload)

        if name == "CORE_READY":
            self.core_ready.emit(payload)
        elif name in ("CHANNEL_ADDED", "CHANNEL_UPDATED", "CHANNEL_REMOVED"):
            self.channel_changed.emit(name, payload)
        elif name == "VIDEO_IMPORTED":
            self.video_imported.emit(payload)
        elif name == "IMPORT_PROGRESS":
            self.import_progress.emit(payload)
        elif name == "IMPORT_COMPLETED":
            self.import_completed.emit(payload)
        elif name == "CAPTION_MATCHED":
            self.caption_matched.emit(payload)
        elif name == "DESCRIPTION_GENERATED":
            self.description_generated.emit(payload)
        elif name == "TEMPLATE_UPDATED":
            self.template_updated.emit(payload)
        elif name == "AI_PROVIDER_UPDATED":
            self.ai_provider_updated.emit(payload)
        elif name == "PROMPT_PRESET_UPDATED":
            self.prompt_preset_updated.emit(payload)
        elif name in (
            "DESCRIPTION_STATUS_CHANGED",
            "DESCRIPTION_VERSION_SAVED",
            "DESCRIPTION_APPROVED",
        ):
            self.description_v2_changed.emit(name, payload)
        elif name in (
            "BATCH_JOB_CREATED",
            "BATCH_JOB_PROGRESS",
            "BATCH_JOB_UPDATED",
            "BATCH_JOB_COMPLETED",
            "BATCH_JOB_INTERRUPTED",
        ):
            self.batch_job_changed.emit(name, payload)
        elif name in (
            "TASK_CREATED",
            "TASK_SCHEDULED",
            "TASK_STARTED",
            "TASK_UPDATED",
            "TASK_COMPLETED",
            "TASK_FAILED",
            "TASK_DELETED",
        ):
            self.task_changed.emit(name, payload)
        elif name in (
            "UPLOAD_TASK_CREATED",
            "QUICK_UPLOAD_BATCH_SUBMITTED",
            "UPLOAD_STARTED",
            "BROWSER_STARTED",
            "CHANNEL_VERIFIED",
            "UPLOAD_PROGRESS",
            "UPLOAD_COMPLETED",
            "METADATA_SAVED",
            "THUMBNAIL_SAVED",
            "VISIBILITY_CONFIGURED",
            "UPLOAD_VERIFICATION_STARTED",
            "UPLOAD_VERIFIED",
            "UPLOAD_FAILED",
            "UPLOAD_REQUIRES_ATTENTION",
            "BROWSER_CRASHED",
            "AUTHENTICATION_REQUIRED",
            "UPLOAD_RECOVERY_STARTED",
            "UPLOAD_RECOVERY_COMPLETED",
            "AUTO_UPLOAD_MISFIRED",
        ):
            self.upload_v4_changed.emit(name, payload)
            self.task_changed.emit(name, payload)
            if name in ("UPLOAD_RECOVERY_STARTED", "UPLOAD_RECOVERY_COMPLETED", "UPLOAD_REQUIRES_ATTENTION", "UPLOAD_FAILED", "AUTO_UPLOAD_MISFIRED"):
                self.recovery_changed.emit(name, payload)
        elif name in ("WATCH_FOLDER_UPDATED", "WATCH_EVENT_RECORDED", "WATCH_FILE_IMPORTED"):
            self.watch_folder_changed.emit(name, payload)
        elif name == "REPORT_GENERATED":
            self.report_generated.emit(payload)
        elif name == "NOTIFICATION_RECORDED":
            self.notification_recorded.emit(payload)
        elif name in (
            "SCHEDULE_CREATED",
            "SCHEDULE_UPDATED",
            "SCHEDULE_DELETED",
            "SCHEDULE_STATUS_CHANGED",
            "SCHEDULE_CONFLICT_DETECTED",
            "SCHEDULE_CONFLICT_RESOLVED",
            "SCHEDULE_VALIDATION_UPDATED",
            "SCHEDULE_TASK_DUE",
            "SCHEDULE_EXECUTION_PENDING",
            "SCHEDULE_REQUIRES_ATTENTION",
            "BULK_SCHEDULE_CONFIRMED",
            "CHANNEL_SCHEDULE_PROFILE_UPDATED",
            "RECURRING_RULE_UPDATED",
            "SCHEDULE_TEMPLATE_UPDATED",
        ):
            self.schedule_changed.emit({"event": name, **payload})
        elif name == "DATABASE_BACKED_UP":
            self.database_backed_up.emit(payload)

    def handle_disconnect(self, reason: str) -> None:
        self.core_disconnected.emit(reason)

    def handle_reconnect(self) -> None:
        self.core_reconnected.emit()
