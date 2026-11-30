"""Cross-platform runtime bootstrap: path resolution, Rust Core binary discovery, and logging."""

from __future__ import annotations

import logging
import os
import platform
import sys
from pathlib import Path

from ytbs_workers.browser.profile_manager import redact_sensitive_text


class _RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_sensitive_text(record.msg)
        return True


def repo_root() -> Path:
    """Resolve the monorepo root directory (or frozen executable directory)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def resolve_app_data_dir(override_dir: Path | str | None = None) -> Path:
    """Cross-platform application data directory matching Rust Core's AppPaths."""
    if override_dir is not None:
        return Path(override_dir).resolve()
    env_override = os.environ.get("YTBS_DATA_DIR", "").strip()
    if env_override:
        return Path(env_override).resolve()

    system = platform.system().lower()
    if system == "windows":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return base / "YTBatchStudio"
    if system == "darwin":
        return Path.home() / "Library" / "Application Support" / "YTBatchStudio"
    base = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return base / "YTBatchStudio"


def locate_core_binary() -> Path:
    """Locate the compiled Rust Core binary (`ytbs-core.exe` on Windows, `ytbs-core` on macOS/Linux)."""
    env_bin = os.environ.get("YTBS_CORE_BIN", "").strip()
    if env_bin:
        p = Path(env_bin)
        if p.is_file():
            return p

    exe_name = "ytbs-core.exe" if platform.system().lower() == "windows" else "ytbs-core"
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        meipass = getattr(sys, "_MEIPASS", None)
        candidates.extend([exe_dir / "bin" / exe_name, exe_dir / exe_name])
        if meipass:
            candidates.append(Path(meipass) / "bin" / exe_name)
    root = repo_root()
    candidates.extend([
        root / "core" / "rust" / "target" / "release" / exe_name,
        root / "core" / "rust" / "target" / "debug" / exe_name,
        root / "bin" / exe_name,
    ])
    for candidate in candidates:
        if candidate.is_file():
            return candidate

    raise FileNotFoundError(
        f"Rust Core binary '{exe_name}' not found. Build it with 'cargo build' inside core/rust/ "
        f"or set YTBS_CORE_BIN. Checked: {[str(c) for c in candidates]}"
    )


def configure_logging(data_dir: Path | None = None, level: int = logging.INFO) -> Path:
    """Configure timestamped console + file logging with sensitive-data redaction."""
    root_dir = data_dir or resolve_app_data_dir()
    logs_dir = root_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / "desktop.log"

    fmt = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S%z",
    )

    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    if not root_logger.handlers:
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setFormatter(fmt)
        file_handler.addFilter(_RedactingFilter())

        stream_handler = logging.StreamHandler(sys.stderr)
        stream_handler.setFormatter(fmt)
        stream_handler.addFilter(_RedactingFilter())

        root_logger.addHandler(file_handler)
        root_logger.addHandler(stream_handler)

    return log_file
