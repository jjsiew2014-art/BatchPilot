"""YouTube Studio UI Components: honest progress reader, thumbnail uploader, confirmation dialog reader."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from ..pages.base_page import BaseStudioPage
from ..pages.upload_page import extract_youtube_video_id

_PERCENT_RE = re.compile(r"(\d{1,3})\s*%")


class ObservableUploadProgress(BaseModel):
    raw_text: str = ""
    percent: int | None = None
    indeterminate: bool = True
    upload_complete: bool = False
    processing_complete: bool = False
    error_text: str | None = None


class UploadProgressComponent(BaseStudioPage):
    """Reads observable upload/processing status from YouTube Studio without EVER fabricating percentages."""

    async def read_progress(self) -> ObservableUploadProgress:
        await self.assert_safe_page()
        error_text: str | None = None
        try:
            err_loc = self.page.locator("[data-testid='upload-error-banner'], ytcp-uploads-dialog .error-short").first
            if await err_loc.count() > 0 and await err_loc.is_visible():
                txt = (await err_loc.inner_text()).strip()
                if txt:
                    error_text = txt
        except Exception:
            pass

        raw_text = ""
        try:
            lbl = await self.find("upload_progress_label", stage="uploading", timeout_ms=1500)
            raw_text = (await lbl.inner_text()).strip()
        except Exception:
            if hasattr(self.page, "evaluate"):
                try:
                    raw_text = str(
                        await self.page.evaluate(
                            """() => {
                                const el = document.querySelector("ytcp-video-upload-progress, ytcp-uploads-dialog .progress-label");
                                return el ? (el.innerText || el.textContent || "").trim() : "";
                            }"""
                        )
                        or ""
                    ).strip()
                except Exception:
                    raw_text = ""
            if not raw_text:
                return ObservableUploadProgress(
                    raw_text="",
                    percent=None,
                    indeterminate=True,
                    error_text=error_text,
                )

        low = raw_text.lower()
        percent: int | None = None
        m = _PERCENT_RE.search(raw_text)
        if m:
            val = int(m.group(1))
            if 0 <= val <= 100:
                percent = val

        upload_complete_tokens = (
            "upload complete",
            "finished processing",
            "checks complete",
            "processing up to",
            "processing will begin",
            "processing",
            "上传完毕",
            "上傳完畢",
            "正在处理",
            "正在處理",
            "处理完毕",
            "處理完畢",
            "检查完毕",
            "檢查完畢",
            "已处理",
            "已處理",
            "高清",
            "标清",
            "標清",
        )
        processing_complete_tokens = (
            "finished processing",
            "checks complete",
            "ready",
            "处理完毕",
            "處理完畢",
            "检查完毕",
            "檢查完畢",
        )
        upload_complete = percent == 100 or any(tok in low for tok in upload_complete_tokens)
        processing_complete = any(tok in low for tok in processing_complete_tokens)

        return ObservableUploadProgress(
            raw_text=raw_text,
            percent=percent,
            indeterminate=(percent is None),
            upload_complete=upload_complete,
            processing_complete=processing_complete,
            error_text=error_text,
        )


class ThumbnailUploaderComponent(BaseStudioPage):
    """Uploads a validated custom thumbnail (2026 3-card & legacy layouts) and verifies preview."""

    async def is_shorts_thumbnail_disabled(self) -> bool:
        """Detect YouTube Shorts in desktop Studio where custom thumbnail upload is actually disabled."""
        try:
            return bool(
                await self.page.evaluate(
                    """() => {
                        const isVis = (el) => {
                            if (!el) return false;
                            const r = el.getBoundingClientRect();
                            if (r.width === 0 || r.height === 0) return false;
                            const cs = window.getComputedStyle(el);
                            return cs.display !== "none" && cs.visibility !== "hidden" && cs.opacity !== "0";
                        };
                        const root = document.querySelector("ytcp-uploads-dialog") || document.body;
                        if (!root) return false;
                        const txt = (root.innerText || "").toLowerCase();
                        const hasNotice = (
                            txt.includes("can't change the thumbnail on your short") ||
                            txt.includes("cannot change the thumbnail on your short") ||
                            txt.includes("can't change the thumbnail") ||
                            txt.includes("无法更改短视频缩略图") ||
                            txt.includes("無法變更 shorts 縮圖") ||
                            txt.includes("無法更改短片縮圖")
                        );
                        if (hasNotice) return true;

                        const shortLink = root.querySelector("a[href*='/shorts/']");
                        if (shortLink) {
                            const inputs = root.querySelectorAll(
                                "[data-testid='thumbnail-file-input'], ytcp-thumbnails-compact-editor-uploader input[type='file'], " +
                                "ytcp-thumbnail-editor input[type='file'], ytcp-thumbnail-uploader input[type='file'], #file-loader[type='file']"
                            );
                            const hasEnabledInput = Array.from(inputs).some((inp) => !inp.disabled);
                            const uploadCards = root.querySelectorAll(
                                "[data-testid='thumbnail-upload-file-card'], ytcp-thumbnails-compact-editor-uploader, " +
                                "ytcp-thumbnail-editor button"
                            );
                            const hasEnabledCard = Array.from(uploadCards).some((c) => {
                                if (!isVis(c)) return false;
                                if (c.disabled || c.hasAttribute("disabled") || (c.getAttribute("aria-disabled") || "").toLowerCase() === "true") {
                                    return false;
                                }
                                const t = (c.innerText || "").toLowerCase();
                                return !c.matches("button") || t.includes("upload file") || t.includes("上传文件") || t.includes("上傳檔案");
                            });
                            if (!hasEnabledInput && !hasEnabledCard) return true;
                        }
                        return false;
                    }"""
                )
            )
        except Exception:
            return False

    async def _probe_thumbnail_preview_dom(self) -> bool:
        """Check whether any thumbnail preview image or uploaded status indicator is visible in Studio."""
        if not hasattr(self.page, "evaluate"):
            return False
        try:
            return bool(
                await self.page.evaluate(
                    """() => {
                        const isVis = (el) => {
                            if (!el) return false;
                            const r = el.getBoundingClientRect();
                            if (r.width === 0 || r.height === 0) return false;
                            const cs = window.getComputedStyle(el);
                            return cs.display !== "none" && cs.visibility !== "hidden" && cs.opacity !== "0";
                        };
                        const explicit = document.querySelectorAll("[data-testid='thumbnail-preview'], img[data-thumbnail-uploaded='true']");
                        for (const img of explicit) {
                            const src = (img.getAttribute("src") || "").trim();
                            if ((src || img.getAttribute("data-thumbnail-uploaded") === "true") && isVis(img)) return true;
                        }
                        const containers = document.querySelectorAll(
                            "ytcp-thumbnail-editor, ytcp-thumbnails-compact-editor-uploader, ytcp-thumbnail-uploader, ytcp-still-cell"
                        );
                        for (const c of containers) {
                            for (const img of c.querySelectorAll("img")) {
                                if (!isVis(img)) continue;
                                const src = (img.getAttribute("src") || "").trim().toLowerCase();
                                if (src.startsWith("blob:") || src.startsWith("data:image") || src.includes("ytimg.com") || src.includes("googleusercontent.com")) {
                                    return true;
                                }
                            }
                        }
                        return false;
                    }"""
                )
            )
        except Exception:
            return False

    async def upload_and_verify(self, thumbnail_path: str | Path) -> bool:
        p = Path(thumbnail_path)
        if not p.is_file():
            raise FileNotFoundError(f"Thumbnail file missing: {p}")
        resolved = str(p.resolve())

        uploaded_via_input = False
        try:
            inp = await self.find(
                "thumbnail_file_input",
                stage="thumbnail_saving",
                timeout_ms=3500,
                must_be_visible=False,
            )
            if not await self.is_locator_disabled(inp):
                await inp.set_input_files(resolved)
                uploaded_via_input = True
        except Exception:
            uploaded_via_input = False

        if not uploaded_via_input:
            # 2026 3-card Thumbnail Editor ('Upload file' card): click card & handle native filechooser
            card = await self.find(
                "thumbnail_upload_file_card",
                stage="thumbnail_saving",
                timeout_ms=4500,
            )
            if hasattr(self.page, "expect_file_chooser"):
                try:
                    async with self.page.expect_file_chooser(timeout=4500) as fc_info:
                        await self.safe_click(card, timeout_ms=4500)
                    fc = await fc_info.value
                    await fc.set_files(resolved)
                    uploaded_via_input = True
                except Exception:
                    # Card click may have mounted the hidden <input type='file'> lazily
                    inp = await self.find(
                        "thumbnail_file_input",
                        stage="thumbnail_saving",
                        timeout_ms=3000,
                        must_be_visible=False,
                    )
                    await inp.set_input_files(resolved)
                    uploaded_via_input = True
            else:
                await self.safe_click(card, timeout_ms=4500)
                inp = await self.find(
                    "thumbnail_file_input",
                    stage="thumbnail_saving",
                    timeout_ms=3000,
                    must_be_visible=False,
                )
                await inp.set_input_files(resolved)
                uploaded_via_input = True

        # Wait briefly for preview image rendering in either legacy or 2026 3-card Thumbnail Editor
        for _ in range(12):
            if await self._probe_thumbnail_preview_dom():
                return True
            try:
                preview = await self.find(
                    "thumbnail_preview_img",
                    stage="thumbnail_saving",
                    timeout_ms=400,
                    must_be_visible=True,
                )
                src = (await preview.get_attribute("src")) or ""
                uploaded_attr = (await preview.get_attribute("data-thumbnail-uploaded")) or ""
                if bool(src.strip()) or uploaded_attr == "true":
                    return True
            except Exception:
                pass
            await self.page.wait_for_timeout(250)
        return False


class ConfirmationDialogComponent(BaseStudioPage):
    """Inspects post-save confirmation dialog for observable final status, Video ID, and URL."""

    async def read_confirmation(self) -> dict[str, Any]:
        await self.assert_safe_page()
        try:
            dlg = await self.find("confirmation_dialog", stage="verifying", timeout_ms=1200)
            text = (await dlg.inner_text()).strip()
            video_url = None
            link = dlg.locator("a[href*='youtu.be'], a[href*='youtube.com/watch'], a[href*='/shorts/']").first
            if await link.count() > 0:
                video_url = await link.get_attribute("href")
            vid = extract_youtube_video_id(video_url) or extract_youtube_video_id(text)
            if not video_url and vid:
                video_url = f"https://youtu.be/{vid}"
            return {
                "visible": True,
                "text": text,
                "video_id": vid,
                "video_url": video_url,
            }
        except Exception:
            return {
                "visible": False,
                "text": "",
                "video_id": None,
                "video_url": None,
            }
