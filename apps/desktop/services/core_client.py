"""Non-blocking JSON Lines IPC client managing the Rust Core Engine subprocess."""

from __future__ import annotations

import logging
import os
import subprocess
import threading
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from bootstrap import locate_core_binary
from ytbs_workers.protocol import (
    PROTOCOL_VERSION,
    IpcEvent,
    IpcRequest,
    IpcResponse,
    parse_ipc_line,
)
from ytbs_workers.protocol.messages import IpcProtocolError

logger = logging.getLogger(__name__)


class CoreClientError(Exception):
    """Structured error returned by Rust Core or IPC transport."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


class CoreTimeoutError(CoreClientError):
    """Raised when a Rust Core IPC request exceeds its timeout."""

    def __init__(self, request_id: str, command: str, timeout: float) -> None:
        super().__init__(
            code="IPC_TIMEOUT",
            message=f"IPC request '{command}' ({request_id}) timed out after {timeout:.1f}s",
        )


class CoreDisconnectedError(CoreClientError):
    """Raised when the Rust Core process is not running or disconnects unexpectedly."""

    def __init__(self, message: str = "Rust Core Engine is disconnected") -> None:
        super().__init__(code="CORE_DISCONNECTED", message=message)


class _PendingCall:
    def __init__(self) -> None:
        self.event = threading.Event()
        self.response: IpcResponse | None = None
        self.error: Exception | None = None


class _AsyncCallSignals(QObject):
    succeeded = Signal(object)
    failed = Signal(object)


class _AsyncCallRunnable(QRunnable):
    def __init__(
        self,
        client: "CoreClient",
        command: str,
        payload: dict[str, Any],
        timeout: float,
    ) -> None:
        super().__init__()
        self._client = client
        self._command = command
        self._payload = payload
        self._timeout = timeout
        self.signals = _AsyncCallSignals()

    def run(self) -> None:
        try:
            result = self._client.call(self._command, self._payload, timeout=self._timeout)
            self.signals.succeeded.emit(result)
        except Exception as exc:
            self.signals.failed.emit(exc)


class CoreClient:
    """Thread-safe JSON Lines IPC client for Rust Core (`ytbs-core`).

    - Correlates every request/response by unique UUID.
    - Never blocks the Qt UI thread when invoked via `call_async(...)`.
    - Handles invalid JSON, timeouts, disconnection, and reconnection cleanly.
    """

    def __init__(
        self,
        *,
        core_binary: Path | None = None,
        data_dir: Path | None = None,
        on_event: Callable[[IpcEvent], None] | None = None,
        on_disconnect: Callable[[str], None] | None = None,
        on_reconnect: Callable[[], None] | None = None,
        default_timeout: float = 30.0,
    ) -> None:
        self._core_binary = core_binary
        self._data_dir = data_dir
        self._on_event = on_event
        self._on_disconnect = on_disconnect
        self._on_reconnect = on_reconnect
        self._default_timeout = default_timeout

        self._proc: subprocess.Popen[str] | None = None
        self._write_lock = threading.Lock()
        self._pending_lock = threading.Lock()
        self._pending: dict[str, _PendingCall] = {}
        self._ready_event = threading.Event()
        self._stop_requested = False
        self._reader_thread: threading.Thread | None = None
        self._stderr_thread: threading.Thread | None = None
        self._active_runnables: set[_AsyncCallRunnable] = set()

    @property
    def is_connected(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def set_callbacks(
        self,
        *,
        on_event: Callable[[IpcEvent], None] | None = None,
        on_disconnect: Callable[[str], None] | None = None,
        on_reconnect: Callable[[], None] | None = None,
    ) -> None:
        if on_event is not None:
            self._on_event = on_event
        if on_disconnect is not None:
            self._on_disconnect = on_disconnect
        if on_reconnect is not None:
            self._on_reconnect = on_reconnect

    def start(self, ready_timeout: float = 10.0) -> None:
        """Start the Rust Core subprocess and wait until CORE_READY or PING succeeds."""
        if self.is_connected:
            return

        binary = self._core_binary or locate_core_binary()
        cmd = [str(binary)]
        if self._data_dir is not None:
            cmd.extend(["--data-dir", str(self._data_dir)])

        env = os.environ.copy()
        if self._data_dir is not None:
            env["YTBS_DATA_DIR"] = str(self._data_dir)

        creationflags = 0
        if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
            creationflags = subprocess.CREATE_NO_WINDOW

        self._stop_requested = False
        self._ready_event.clear()

        logger.info("Launching Rust Core Engine: %s", binary)
        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
            creationflags=creationflags,
        )

        self._reader_thread = threading.Thread(
            target=self._stdout_reader_loop,
            args=(self._proc,),
            name="ytbs-core-stdout",
            daemon=True,
        )
        self._stderr_thread = threading.Thread(
            target=self._stderr_reader_loop,
            args=(self._proc,),
            name="ytbs-core-stderr",
            daemon=True,
        )
        self._reader_thread.start()
        self._stderr_thread.start()

        if not self._ready_event.wait(timeout=ready_timeout):
            # Fallback ping verify
            self.call("PING", {}, timeout=5.0)

    def reconnect(self, ready_timeout: float = 10.0) -> None:
        """Stop any dead process handle and launch a fresh Rust Core process."""
        self.stop()
        self.start(ready_timeout=ready_timeout)
        if self._on_reconnect is not None:
            self._on_reconnect()

    def stop(self) -> None:
        """Gracefully terminate the Rust Core subprocess."""
        self._stop_requested = True
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                if proc.stdin and not proc.stdin.closed:
                    proc.stdin.close()
            except OSError:
                pass
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
        self._fail_all_pending(CoreDisconnectedError("Rust Core client stopped"))

    def call(
        self,
        command: str,
        payload: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
        version: str = PROTOCOL_VERSION,
    ) -> Any:
        """Send a typed IPC request and wait synchronously for its correlated response."""
        if not self.is_connected or self._proc is None or self._proc.stdin is None:
            raise CoreDisconnectedError()

        req_id = f"req-{uuid.uuid4().hex[:12]}"
        req = IpcRequest(
            id=req_id,
            version=version,
            type=command,
            payload=payload or {},
        )
        pending = _PendingCall()
        with self._pending_lock:
            self._pending[req_id] = pending

        try:
            with self._write_lock:
                if self._proc is None or self._proc.stdin is None:
                    raise CoreDisconnectedError()
                self._proc.stdin.write(req.to_json_line() + "\n")
                self._proc.stdin.flush()
        except OSError as exc:
            with self._pending_lock:
                self._pending.pop(req_id, None)
            raise CoreDisconnectedError(f"Failed writing to Rust Core stdin: {exc}") from exc

        effective_timeout = self._default_timeout if timeout is None else timeout
        if not pending.event.wait(timeout=effective_timeout):
            with self._pending_lock:
                self._pending.pop(req_id, None)
            logger.error("IPC request timed out: %s (%s)", command, req_id)
            raise CoreTimeoutError(req_id, command, effective_timeout)

        if pending.error is not None:
            raise pending.error
        if pending.response is None:
            raise CoreClientError("EMPTY_RESPONSE", f"No response received for {command}")
        if pending.response.status != "success":
            err = pending.response.error
            if err is not None:
                raise CoreClientError(err.code, err.message, err.details)
            raise CoreClientError("CORE_ERROR", f"Command '{command}' failed without details")
        return pending.response.result

    def send_raw_line(self, raw_line: str, expected_id: str = "unknown", timeout: float = 5.0) -> IpcResponse:
        """Send a raw line to Rust Core (used by tests to verify invalid JSON error handling)."""
        if not self.is_connected or self._proc is None or self._proc.stdin is None:
            raise CoreDisconnectedError()
        pending = _PendingCall()
        with self._pending_lock:
            self._pending[expected_id] = pending
        with self._write_lock:
            self._proc.stdin.write(raw_line.rstrip("\n") + "\n")
            self._proc.stdin.flush()
        if not pending.event.wait(timeout=timeout):
            with self._pending_lock:
                self._pending.pop(expected_id, None)
            raise CoreTimeoutError(expected_id, "RAW_LINE", timeout)
        if pending.error is not None:
            raise pending.error
        assert pending.response is not None
        return pending.response

    def call_async(
        self,
        command: str,
        payload: dict[str, Any] | None = None,
        *,
        on_success: Callable[[Any], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
        timeout: float | None = None,
    ) -> None:
        """Execute an IPC call on Qt's thread pool so the UI thread is never blocked."""
        runnable = _AsyncCallRunnable(
            self,
            command,
            payload or {},
            self._default_timeout if timeout is None else timeout,
        )
        self._active_runnables.add(runnable)

        def _cleanup_and_ok(res: Any) -> None:
            self._active_runnables.discard(runnable)
            if on_success is not None:
                on_success(res)

        def _cleanup_and_err(err: Exception) -> None:
            self._active_runnables.discard(runnable)
            if on_error is not None:
                on_error(err)
            else:
                logger.error("Unhandled async IPC error for %s: %s", command, err)

        runnable.signals.succeeded.connect(_cleanup_and_ok)
        runnable.signals.failed.connect(_cleanup_and_err)
        QThreadPool.globalInstance().start(runnable)

    def _stdout_reader_loop(self, proc: subprocess.Popen[str]) -> None:
        assert proc.stdout is not None
        try:
            for raw_line in proc.stdout:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    msg = parse_ipc_line(line)
                except IpcProtocolError as exc:
                    logger.error("Ignoring malformed IPC output from core: %s", exc)
                    continue

                if isinstance(msg, IpcEvent):
                    if msg.event == "CORE_READY":
                        self._ready_event.set()
                    if self._on_event is not None:
                        try:
                            self._on_event(msg)
                        except Exception as exc:
                            logger.exception("Error in IPC event handler for %s: %s", msg.event, exc)
                elif isinstance(msg, IpcResponse):
                    with self._pending_lock:
                        pending = self._pending.pop(msg.id, None)
                    if pending is not None:
                        pending.response = msg
                        pending.event.set()
                    else:
                        logger.debug("Received response for untracked request id=%s", msg.id)
        except Exception as exc:
            logger.exception("Rust Core stdout reader encountered an error: %s", exc)
        finally:
            code = proc.poll()
            if not self._stop_requested:
                reason = f"Rust Core Engine exited unexpectedly (exit code {code})"
                logger.error(reason)
                self._fail_all_pending(CoreDisconnectedError(reason))
                if self._on_disconnect is not None:
                    self._on_disconnect(reason)

    def _stderr_reader_loop(self, proc: subprocess.Popen[str]) -> None:
        assert proc.stderr is not None
        for raw_line in proc.stderr:
            line = raw_line.rstrip()
            if line:
                logger.info("[rust-core] %s", line)

    def _fail_all_pending(self, error: Exception) -> None:
        with self._pending_lock:
            items = list(self._pending.values())
            self._pending.clear()
        for pending in items:
            pending.error = error
            pending.event.set()
