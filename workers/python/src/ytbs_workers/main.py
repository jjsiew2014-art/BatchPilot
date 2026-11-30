"""Entry point and self-check utility for the BatchPilot Python Workers package."""

from __future__ import annotations

import json
import sys

from . import __version__
from .description import create_default_ai_service
from .protocol import PROTOCOL_VERSION


def worker_capabilities() -> dict[str, object]:
    ai_service = create_default_ai_service()
    return {
        "package": "ytbs-workers",
        "version": __version__,
        "phase": 4,
        "ipc_protocol_version": PROTOCOL_VERSION,
        "ai_providers": ai_service.list_providers(),
        "upload_adapters": ["mock_upload_adapter", "playwright_youtube_studio"],
        "real_youtube_upload_enabled": True,
        "schedule_reports": ["csv", "json", "html"],
        "upload_reports": ["csv", "json", "html"],
    }


def main() -> int:
    print(json.dumps(worker_capabilities(), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
