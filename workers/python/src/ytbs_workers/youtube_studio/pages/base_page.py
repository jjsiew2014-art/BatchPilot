"""Base Page Object for YouTube Studio with mandatory security-challenge checks."""

from __future__ import annotations

from typing import Any

from ytbs_workers.browser import BrowserManager

from ..selectors import STUDIO_SELECTORS, resolve_first_locator


async def safe_click(locator: Any, *, timeout_ms: int = 8000) -> None:
    """Click a Playwright locator with bounded timeout and Polymer inner-button JS fallback.

    Prevents 30,000ms hangs when YouTube Studio wraps `<button>` inside `<ytcp-button>` or
    ripple/iron-overlay containers that intercept pointer actionability checks.
    """
    try:
        await locator.scroll_into_view_if_needed(timeout=1500)
    except Exception:
        pass
    try:
        await locator.click(timeout=timeout_ms)
        return
    except Exception as first_exc:
        try:
            if await locator.count() == 0:
                raise first_exc
            clicked = await locator.evaluate(
                """(el) => {
                    if (!el) return false;
                    const rect = el.getBoundingClientRect();
                    const target =
                        el.querySelector("button:not([disabled]), #radioContainer, #checkbox, [role='button'], [role='radio'], [role='checkbox']") ||
                        el;
                    if (!target) return false;
                    if (rect.width === 0 && rect.height === 0) {
                        const tr = target.getBoundingClientRect();
                        if (tr.width === 0 && tr.height === 0) return false;
                    }
                    target.click();
                    return true;
                }"""
            )
            if clicked:
                return
        except Exception:
            pass
        raise first_exc


class BaseStudioPage:
    def __init__(self, page: Any, channel_id: str) -> None:
        self.page = page
        self.channel_id = channel_id

    async def assert_safe_page(self) -> None:
        """Halt immediately if Google sign-in, CAPTCHA, 2FA, or verification challenge appears."""
        url = str(getattr(self.page, "url", "") or "")
        try:
            title = await self.page.title()
        except Exception:
            title = ""
        try:
            snippet = await self.page.locator("body").inner_text(timeout=1000)
        except Exception:
            snippet = ""
        BrowserManager.assert_no_security_challenge(
            self.channel_id, url, title, snippet[:1200]
        )

    async def is_uploads_dialog_open(self) -> bool:
        """Return True when YouTube Studio's active upload wizard modal is visibly open on screen.

        In 2026 YouTube Studio, `<ytcp-uploads-dialog>` is an inline 0x0 custom-element host
        while its inner `<tp-yt-paper-dialog id="dialog">` (or step controls) holds the visible box.
        Once Publish/Schedule completes, YouTube Studio replaces the wizard with a post-publish
        processing/share summary modal (`Upload complete ... Processing will begin shortly` + `Close`)
        with no `#done-button` / `#next-button` / `#title-textarea`; that post-publish summary must
        return False so publish completion is recognized accurately.
        """
        if not hasattr(self.page, "evaluate"):
            try:
                loc = self.page.locator("ytcp-uploads-dialog").first
                return await loc.count() > 0 and await loc.is_visible()
            except Exception:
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
                        const u = document.querySelector("ytcp-uploads-dialog");
                        if (!u) return false;

                        // Active wizard step controls take precedence: if any wizard step is visible, dialog is open.
                        const wizardCands = u.querySelectorAll(
                            "#done-button, #next-button, #title-textarea, ytcp-uploads-file-picker, " +
                            "ytcp-uploads-details, ytcp-uploads-review, " +
                            "[data-testid='done-publish-button'], [data-testid='next-step-button'], [data-testid='video-title-input']"
                        );
                        for (const el of wizardCands) {
                            if (isVis(el)) return true;
                        }

                        // If YouTube Studio has transitioned to the post-publish / post-schedule summary modal
                        // (e.g. 'Upload complete ... Processing will begin shortly' with only a Close button),
                        // the upload wizard itself is closed.
                        const postPhrases = [
                            "video published", "video scheduled", "your video is set to", "share a link",
                            "processing will begin shortly", "upload complete", "we'll check your video",
                            "video processing", "still processing",
                            "已发布", "已發布", "已安排", "已排程", "已设时间",
                            "上传完毕", "处理即将开始", "即將開始處理", "影片處理中"
                        ];
                        const norm = (s) => (s || "").replace(/[\\u2018\\u2019\\u02bc]/g, "'").replace(/\\s+/g, " ").trim().toLowerCase();
                        const stillProc = document.querySelector("ytcp-uploads-still-processing-dialog");
                        if (stillProc) {
                            const spDlg = stillProc.querySelector("tp-yt-paper-dialog") || stillProc;
                            const hasBlockingAction = Array.from(
                                stillProc.querySelectorAll(
                                    "#publish-button, #got-it-button, #confirm-button, #ok-button, " +
                                    "ytcp-button-shape button, ytcp-button button, button, ytcp-button, [role='button']"
                                )
                            ).some((b) => {
                                if (!isVis(b)) return false;
                                const id = (b.id || "").trim();
                                const t = norm(b.innerText || b.getAttribute("aria-label") || "");
                                return (
                                    id === "publish-button" ||
                                    id === "got-it-button" ||
                                    id === "confirm-button" ||
                                    id === "ok-button" ||
                                    t.includes("got it") ||
                                    t.includes("知道了") ||
                                    t.includes("我知道了") ||
                                    t.includes("了解") ||
                                    t.includes("publish") ||
                                    t.includes("schedule") ||
                                    t.includes("仍然发布") ||
                                    t.includes("照常发布") ||
                                    t.includes("仍要發布")
                                );
                            });
                            if (isVis(spDlg) && !hasBlockingAction) return false;
                        }

                        const innerDlgs = u.querySelectorAll(
                            "tp-yt-paper-dialog#dialog, tp-yt-paper-dialog, .dialog-content"
                        );
                        for (const el of innerDlgs) {
                            if (!isVis(el)) continue;
                            const txt = (el.innerText || "").toLowerCase();
                            if (postPhrases.some((p) => txt.includes(p))) {
                                return false;
                            }
                            return true;
                        }
                        return isVis(u);
                    }"""
                )
            )
        except Exception:
            return False

    async def safe_click(self, locator: Any, *, timeout_ms: int = 8000) -> None:
        await safe_click(locator, timeout_ms=timeout_ms)

    async def find(
        self,
        key: str,
        *,
        stage: str = "",
        timeout_ms: int = 4000,
        must_be_visible: bool = True,
    ) -> Any:
        await self.assert_safe_page()
        return await resolve_first_locator(
            self.page,
            key,
            STUDIO_SELECTORS[key],
            stage=stage,
            timeout_ms=timeout_ms,
            must_be_visible=must_be_visible,
        )
