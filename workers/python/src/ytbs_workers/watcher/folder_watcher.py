"""Cross-platform Automatic Folder Watcher with copy stabilization, dedup, and IPC ingestion."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)

_TEMP_EXTENSIONS = {".part", ".tmp", ".crdownload", ".download", ".partial", ".swp", ".bak"}
_IGNORED_FILENAMES = {".ds_store", "thumbs.db", "desktop.ini"}


def is_temporary_or_ignored_file(path: Path) -> bool:
    name = path.name
    lower = name.lower()
    if lower in _IGNORED_FILENAMES or name.startswith("~$") or name.startswith("._") or name.startswith("."):
        return True
    if path.suffix.lower() in _TEMP_EXTENSIONS:
        return True
    return False


@dataclass
class TrackedFileState:
    path: str
    size: int
    mtime_ns: int
    stable_since: float
    ingested: bool = False
    deleted_reported: bool = False
    last_error: str | None = None
    event_count: int = 1


class FolderWatcherService:
    """Monitors user-configured channel watch folders and delegates ingestion to Rust Core over IPC.

    Operational limitation:
    Local folder monitoring runs ONLY while BatchPilot is running and the computer is awake.
    """

    def __init__(
        self,
        core_client: Any,
        *,
        poll_interval_sec: float = 0.25,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self._core = core_client
        self._poll_interval = max(0.1, float(poll_interval_sec))
        self._on_event = on_event
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        # folder_id -> { resolved_path_str: TrackedFileState }
        self._tracked: dict[str, dict[str, TrackedFileState]] = {}
        self._folder_status_cache: dict[str, str] = {}
        self._known_files_snapshot: dict[str, dict[str, tuple[int, int]]] = {}

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        with self._lock:
            if self.is_running:
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                name="ytbs-folder-watcher",
                daemon=True,
            )
            self._thread.start()
            logger.info("FolderWatcherService started (poll=%.2fs)", self._poll_interval)

    def stop(self, timeout: float = 3.0) -> None:
        self._stop_event.set()
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=timeout)
        self._thread = None
        logger.info("FolderWatcherService stopped")

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.scan_once()
            except Exception as exc:
                logger.warning("FolderWatcherService scan cycle error: %s", exc)
            self._stop_event.wait(self._poll_interval)

    def scan_once(self, target_folder_id: str | None = None) -> list[dict[str, Any]]:
        """Execute one deterministic poll/stabilization/ingestion cycle across active watch folders."""
        if not self._core.is_connected:
            return []
        res = self._core.call("LIST_WATCH_FOLDERS", {})
        folders = list(res.get("watch_folders") or [])
        results: list[dict[str, Any]] = []
        for wf in folders:
            if target_folder_id and wf["id"] != target_folder_id:
                continue
            if not wf.get("is_enabled", True) or wf.get("is_paused", False):
                continue
            results.extend(self._scan_folder(wf))
        return results

    def _set_folder_status_if_changed(
        self, folder_id: str, status: str, last_error: str | None = None
    ) -> None:
        prev = self._folder_status_cache.get(folder_id)
        if prev != status:
            self._folder_status_cache[folder_id] = status
            try:
                self._core.call(
                    "UPDATE_WATCH_FOLDER_STATUS",
                    {"id": folder_id, "status": status, "last_error": last_error},
                )
            except Exception as exc:
                logger.debug("Failed updating watch folder status: %s", exc)

    def _emit_callback(self, payload: dict[str, Any]) -> None:
        if self._on_event is not None:
            try:
                self._on_event(payload)
            except Exception as exc:
                logger.debug("Watcher callback failed: %s", exc)

    def _scan_folder(self, wf: dict[str, Any]) -> list[dict[str, Any]]:
        fid = str(wf["id"])
        folder_path = Path(str(wf["folder_path"]))
        recursive = bool(wf.get("recursive", False))
        stability_sec = max(0.2, float(wf.get("stability_seconds") or 2.0))
        try:
            allowed_video_exts = {
                str(e).lower().lstrip(".")
                for e in json.loads(str(wf.get("video_extensions_json") or '["mp4","mov","mkv","avi","webm"]'))
            }
        except Exception:
            allowed_video_exts = {"mp4", "mov", "mkv", "avi", "webm"}

        if not folder_path.exists() or not folder_path.is_dir():
            self._set_folder_status_if_changed(
                fid, "disconnected", f"Watch folder path unavailable: {folder_path}"
            )
            return []

        try:
            entries = self._enumerate_files(folder_path, recursive)
        except PermissionError as exc:
            self._set_folder_status_if_changed(
                fid, "permission_error", f"Permission denied reading folder: {exc}"
            )
            return []
        except OSError as exc:
            self._set_folder_status_if_changed(fid, "error", str(exc))
            return []

        self._set_folder_status_if_changed(fid, "watching", None)

        folder_tracked = self._tracked.setdefault(fid, {})
        now_mono = time.monotonic()
        current_paths: dict[str, tuple[int, int]] = {}
        events_out: list[dict[str, Any]] = []

        # Collect current non-temp video candidate paths
        for p in entries:
            if is_temporary_or_ignored_file(p):
                continue
            ext = p.suffix.lower().lstrip(".")
            if ext not in allowed_video_exts:
                continue
            try:
                st = p.stat()
                resolved = str(p.resolve())
                current_paths[resolved] = (int(st.st_size), int(st.st_mtime_ns))
            except PermissionError as exc:
                self._record_file_error(fid, str(p), f"Permission error stating file: {exc}")
            except OSError:
                continue

        # Detect deletions or renames for previously seen paths
        disappeared = [k for k in list(folder_tracked.keys()) if k not in current_paths]
        newly_appeared = [k for k in current_paths.keys() if k not in folder_tracked]

        for old_path in disappeared:
            old_state = folder_tracked[old_path]
            if old_state.deleted_reported:
                continue
            # Check if a newly appeared file matches exact byte size (rename detection heuristic)
            renamed_to = None
            for cand in newly_appeared:
                if current_paths[cand][0] == old_state.size and old_state.size > 0:
                    renamed_to = cand
                    break
            if renamed_to:
                try:
                    ev = self._core.call(
                        "RECORD_WATCH_EVENT",
                        {
                            "watch_folder_id": fid,
                            "file_path": renamed_to,
                            "event_type": "renamed",
                            "status": "ok",
                            "file_size": old_state.size,
                            "message": f"Detected rename from '{Path(old_path).name}' to '{Path(renamed_to).name}'",
                        },
                    )
                    events_out.append({"status": "renamed", "event": ev})
                except Exception:
                    pass
                folder_tracked.pop(old_path, None)
            else:
                old_state.deleted_reported = True
                try:
                    ev = self._core.call(
                        "RECORD_WATCH_EVENT",
                        {
                            "watch_folder_id": fid,
                            "file_path": old_path,
                            "event_type": "deleted",
                            "status": "ok",
                            "file_size": old_state.size,
                            "message": f"Watched file '{Path(old_path).name}' was removed from disk.",
                        },
                    )
                    events_out.append({"status": "deleted", "event": ev})
                except Exception:
                    pass
                folder_tracked.pop(old_path, None)

        # Update stability state & ingest stable readable files
        for path_str, (sz, mtime_ns) in current_paths.items():
            state = folder_tracked.get(path_str)
            if state is None:
                folder_tracked[path_str] = TrackedFileState(
                    path=path_str,
                    size=sz,
                    mtime_ns=mtime_ns,
                    stable_since=now_mono,
                )
                continue

            if state.ingested:
                continue

            if state.size != sz or state.mtime_ns != mtime_ns:
                # File is still growing / being modified -> reset stability window (dedup events)
                state.size = sz
                state.mtime_ns = mtime_ns
                state.stable_since = now_mono
                state.event_count += 1
                continue

            if sz <= 0:
                continue

            if (now_mono - state.stable_since) < stability_sec:
                continue

            # Confirm file can actually be opened & read (not locked by copy/transcode process)
            if not self._can_open_for_read(Path(path_str)):
                state.stable_since = now_mono
                continue

            try:
                ingest_res = self._core.call(
                    "INGEST_WATCHED_FILE",
                    {"watch_folder_id": fid, "file_path": path_str},
                )
                state.ingested = True
                state.last_error = None
                events_out.append(ingest_res)
                self._emit_callback(ingest_res)
            except Exception as exc:
                msg = str(exc)
                if state.last_error != msg:
                    state.last_error = msg
                    self._record_file_error(fid, path_str, f"Watch ingestion failed: {msg}")

        self._known_files_snapshot[fid] = current_paths
        return events_out

    def _record_file_error(self, folder_id: str, file_path: str, message: str) -> None:
        try:
            self._core.call(
                "RECORD_WATCH_EVENT",
                {
                    "watch_folder_id": folder_id,
                    "file_path": file_path,
                    "event_type": "error",
                    "status": "error",
                    "message": message,
                },
            )
        except Exception:
            pass

    @staticmethod
    def _enumerate_files(folder_path: Path, recursive: bool) -> list[Path]:
        found: list[Path] = []
        if not recursive:
            with os.scandir(folder_path) as it:
                for entry in it:
                    if entry.is_file():
                        found.append(Path(entry.path))
        else:
            for root, _dirs, files in os.walk(folder_path):
                for fname in files:
                    found.append(Path(root) / fname)
        found.sort()
        return found

    @staticmethod
    def _can_open_for_read(path: Path) -> bool:
        try:
            with path.open("rb") as fh:
                fh.read(1)
            return True
        except OSError:
            return False
