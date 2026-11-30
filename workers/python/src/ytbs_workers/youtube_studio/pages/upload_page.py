"""YouTube Studio Upload Dialog Page object (file selection, progress, video URL capture)."""

from __future__ import annotations

import re
from pathlib import Path

from .base_page import BaseStudioPage

_YT_ID_PATTERNS = (
    re.compile(r"youtu\.be/([A-Za-z0-9_-]{6,20})"),
    re.compile(r"/shorts/([A-Za-z0-9_-]{6,20})"),
    re.compile(r"[?&]v=([A-Za-z0-9_-]{6,20})"),
    re.compile(r"/video/([A-Za-z0-9_-]{6,20})"),
)


def extract_youtube_video_id(url: str | None) -> str | None:
    if not url:
        return None
    for pat in _YT_ID_PATTERNS:
        m = pat.search(url)
        if m:
            return m.group(1)
    return None


class UploadPage(BaseStudioPage):
    async def select_video_file(self, video_path: str | Path) -> None:
        p = Path(video_path)
        if not p.is_file():
            raise FileNotFoundError(f"Video file does not exist: {p}")
        file_input = await self.find(
            "video_file_input",
            stage="uploading",
            timeout_ms=6000,
            must_be_visible=False,
        )
        await file_input.set_input_files(str(p.resolve()))

    async def read_video_url_and_id(self) -> tuple[str | None, str | None]:
        try:
            link = await self.find("video_url_link", stage="uploading", timeout_ms=3000)
            href = await link.get_attribute("href")
            if not href:
                href = (await link.inner_text()).strip()
            vid = extract_youtube_video_id(href)
            return (vid, href)
        except Exception:
            cur_url = str(getattr(self.page, "url", "") or "")
            vid = extract_youtube_video_id(cur_url)
            return (vid, f"https://youtu.be/{vid}" if vid else None)
