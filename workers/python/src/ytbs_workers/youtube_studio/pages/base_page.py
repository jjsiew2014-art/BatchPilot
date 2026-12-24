"""Base Page Object for YouTube Studio with mandatory security-challenge checks."""

from __future__ import annotations

import asyncio
from typing import Any

from ytbs_workers.browser import BrowserError, BrowserManager

from ..selectors import STUDIO_SELECTORS, resolve_first_locator


async def ensure_page_active(page: Any, *, force: bool = False) -> bool:
    """Invoke BrowserManager's attached non-activating minimize guard hook if present."""
    if page is None:
        return False
    hook = getattr(page, "_ytbs_ensure_active", None)
    if not callable(hook):
        return False
    try:
        return bool(await hook(force=force))
    except Exception:
        return False


async def wait_for_render_frame(
    page: Any,
    *,
    frames: int = 2,
    min_ms: int = 0,
    timeout_ms: int = 1500,
) -> None:
    """Wait for at least `min_ms` and `frames` requestAnimationFrame ticks (bounded by `timeout_ms`).

    Ensures YouTube Studio Polymer/Lit `afterNextRender` updates and layout calculations settle
    before querying `getBoundingClientRect()` or clicking controls, without stalling on slow frames.
    """
    if page is None:
        return
    if min_ms > 0:
        try:
            if hasattr(page, "wait_for_timeout"):
                await page.wait_for_timeout(min_ms)
            else:
                await asyncio.sleep(min_ms / 1000.0)
        except Exception:
            pass
    if not hasattr(page, "evaluate"):
        return
    try:
        await asyncio.wait_for(
            page.evaluate(
                """(n) => new Promise((res) => {
                    if (typeof requestAnimationFrame !== "function") {
                        res(true);
                        return;
                    }
                    let count = 0;
                    function step() {
                        if (++count >= n) {
                            res(true);
                        } else {
                            requestAnimationFrame(step);
                        }
                    }
                    requestAnimationFrame(step);
                })""",
                max(1, int(frames)),
            ),
            timeout=max(0.2, float(timeout_ms) / 1000.0),
        )
    except Exception:
        pass


async def is_locator_disabled(locator: Any) -> bool:
    """Return True if `locator` (or its Polymer host / inner button) is visibly disabled."""
    try:
        if await locator.count() == 0:
            return False
        return bool(
            await locator.evaluate(
                """(el) => {
                    if (!el) return false;
                    const check = (node) => {
                        if (!node) return false;
                        return (
                            node.disabled === true ||
                            node.hasAttribute("disabled") ||
                            (node.getAttribute("aria-disabled") || "").toLowerCase() === "true"
                        );
                    };
                    if (check(el)) return true;
                    const host = el.closest ? el.closest("ytcp-button, ytcp-button-shape, tp-yt-paper-button, ytcp-checkbox-lit") : null;
                    if (check(host)) return true;
                    const inner = el.querySelector ? el.querySelector("button, input") : null;
                    if (check(inner)) return true;
                    return false;
                }"""
            )
        )
    except Exception:
        return False


async def safe_click(locator: Any, *, timeout_ms: int = 8000, allow_disabled: bool = False) -> None:
    """Click a Playwright locator with disabled guard, bounded timeout, and Polymer JS fallback.

    Prevents 30,000ms hangs when YouTube Studio wraps `<button>` inside `<ytcp-button>` or
    ripple/iron-overlay containers, and NEVER silently JS-clicks a disabled control.
    """
    if not allow_disabled and await is_locator_disabled(locator):
        raise BrowserError(
            "STUDIO_CONTROL_DISABLED",
            "Target YouTube Studio control is disabled and cannot be clicked.",
        )
    page = getattr(locator, "page", None)
    if page is not None:
        await ensure_page_active(page)
    try:
        await locator.scroll_into_view_if_needed(timeout=3000)
    except Exception:
        try:
            await locator.evaluate(
                """(el) => {
                    if (el && el.isConnected && typeof el.scrollIntoView === "function") {
                        el.scrollIntoView({ block: "center", inline: "nearest", behavior: "instant" });
                    }
                }"""
            )
            if page is not None:
                await wait_for_render_frame(page, frames=1, timeout_ms=800)
        except Exception:
            pass
    try:
        await locator.click(timeout=timeout_ms)
        return
    except Exception as first_exc:
        if not allow_disabled and await is_locator_disabled(locator):
            raise BrowserError(
                "STUDIO_CONTROL_DISABLED",
                "Target YouTube Studio control is disabled and cannot be clicked.",
            ) from first_exc
        try:
            if await locator.count() == 0:
                raise first_exc
            clicked = await locator.evaluate(
                """(el, allowDis) => {
                    if (!el || el.isConnected === false) return false;
                    const isDis = (n) => n && (
                        n.disabled === true ||
                        n.hasAttribute("disabled") ||
                        (n.getAttribute("aria-disabled") || "").toLowerCase() === "true"
                    );
                    const host = el.closest ? el.closest("ytcp-button, ytcp-button-shape, tp-yt-paper-button") : null;
                    const innerBtn = el.querySelector ? el.querySelector("button") : null;
                    if (!allowDis && (isDis(el) || isDis(host) || isDis(innerBtn))) {
                        return "DISABLED";
                    }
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
                }""",
                allow_disabled,
            )
            if clicked == "DISABLED":
                raise BrowserError(
                    "STUDIO_CONTROL_DISABLED",
                    "Target YouTube Studio control is disabled and cannot be clicked.",
                ) from first_exc
            if clicked:
                return
        except BrowserError:
            raise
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

    async def is_locator_disabled(self, locator: Any) -> bool:
        return await is_locator_disabled(locator)

    async def safe_click(
        self,
        locator: Any,
        *,
        timeout_ms: int = 8000,
        allow_disabled: bool = False,
    ) -> None:
        await safe_click(locator, timeout_ms=timeout_ms, allow_disabled=allow_disabled)

    async def ensure_page_active(self, *, force: bool = False) -> bool:
        return await ensure_page_active(self.page, force=force)

    async def wait_for_render_frame(
        self,
        *,
        frames: int = 2,
        min_ms: int = 0,
        timeout_ms: int = 1500,
    ) -> None:
        await wait_for_render_frame(
            self.page, frames=frames, min_ms=min_ms, timeout_ms=timeout_ms
        )

    async def read_active_wizard_step(self) -> str:
        """Identify the currently active upload wizard step across Real and Mock YouTube Studio.

        Returns one of: 'details', 'monetization', 'ad_suitability', 'video_elements',
        'checks', 'visibility', or 'unknown'.
        """
        if not hasattr(self.page, "evaluate"):
            return "unknown"
        try:
            res = await self.page.evaluate(
                """() => {
                    const isVis = (el) => {
                        if (!el) return false;
                        const r = el.getBoundingClientRect();
                        if (r.width === 0 || r.height === 0) return false;
                        const cs = window.getComputedStyle(el);
                        return cs.display !== "none" && cs.visibility !== "hidden" && cs.opacity !== "0";
                    };
                    const mapToken = (raw) => {
                        const t = (raw || "").trim().toUpperCase();
                        if (!t) return null;
                        if (t.includes("DETAIL") || t.includes("详细") || t.includes("詳細")) return "details";
                        if (t.includes("AD_SUITABILITY") || t.includes("SUITABILITY") || t.includes("广告适宜") || t.includes("廣告合適") || t.includes("SELF_CERT")) return "ad_suitability";
                        if (t.includes("MONETIZ") || t.includes("获利") || t.includes("營利") || t.includes("营利")) return "monetization";
                        if (t.includes("ELEMENT") || t.includes("VIDEO_ELEMENT") || t.includes("视频元素") || t.includes("影片元素")) return "video_elements";
                        if (t.includes("CHECK") || t.includes("检查") || t.includes("檢查")) return "checks";
                        if (t.includes("REVIEW") || t.includes("VISIBIL") || t.includes("公开范围") || t.includes("瀏覽權限") || t.includes("可见性")) return "visibility";
                        return null;
                    };

                    // 1. Mock Studio panels (explicit named panels + #step-1..4 mock layouts)
                    const mockPanels = [
                        ["#step-visibility", "visibility"],
                        ["#step-checks", "checks"],
                        ["#step-elements", "video_elements"],
                        ["#step-ad-suitability", "ad_suitability"],
                        ["#step-monetization", "monetization"],
                        ["#step-details", "details"],
                        ["#step-4", "visibility"],
                        ["#step-3", "checks"],
                        ["#step-2", "video_elements"],
                        ["#step-1", "details"],
                    ];
                    for (const [sel, name] of mockPanels) {
                        const el = document.querySelector(sel);
                        if (isVis(el)) return name;
                    }

                    // 2. Real Studio stepper active badge
                    const badges = document.querySelectorAll(
                        "ytcp-stepper [test-id], ytcp-stepper-badge, #step-badge-0, #step-badge-1, #step-badge-2, #step-badge-3, #step-badge-4, #step-badge-5"
                    );
                    for (const b of badges) {
                        if (!isVis(b)) continue;
                        const st = (b.getAttribute("state") || "").toLowerCase();
                        const ariaCur = (b.getAttribute("aria-current") || "").toLowerCase();
                        const ariaSel = (b.getAttribute("aria-selected") || "").toLowerCase();
                        const isActive = (
                            st === "active" ||
                            ariaCur === "step" ||
                            ariaCur === "true" ||
                            ariaSel === "true" ||
                            b.hasAttribute("active") ||
                            b.classList.contains("active")
                        );
                        if (!isActive) continue;
                        const mapped = mapToken(
                            (b.getAttribute("test-id") || "") + " " + (b.innerText || b.getAttribute("aria-label") || "")
                        );
                        if (mapped) return mapped;
                    }

                    // 3. Real Studio step content containers (ordered most specific -> fallback)
                    const realPanels = [
                        ["[data-testid='visibility-private'], [name='PRIVATE'], ytcp-uploads-review, #privacy-radios, #schedule-radio-button", "visibility"],
                        ["ytcp-uploads-checks, [data-testid='checks-status-text']", "checks"],
                        ["ytcp-uploads-video-elements, #subtitles-button, [data-testid='add-subtitles-button']", "video_elements"],
                        ["ytcp-self-certification-questionnaire, ytcp-uploads-ad-suitability, #submit-questionnaire-button, #all-none-checkbox", "ad_suitability"],
                        ["ytcp-uploads-monetization, ytcp-video-monetization", "monetization"],
                        ["ytcp-uploads-details, #title-textarea, [data-testid='video-title-input']", "details"],
                    ];
                    for (const [sel, name] of realPanels) {
                        const els = document.querySelectorAll(sel);
                        for (const el of els) {
                            if (isVis(el)) return name;
                        }
                    }
                    return "unknown";
                }"""
            )
            return str(res or "unknown")
        except Exception:
            return "unknown"

    async def read_details_validation_errors(self) -> list[str]:
        """Extract visible Details step validation errors (e.g., title > 100 chars or missing required fields)."""
        if not hasattr(self.page, "evaluate"):
            return []
        try:
            errs = await self.page.evaluate(
                """() => {
                    const isVis = (el) => {
                        if (!el) return false;
                        const r = el.getBoundingClientRect();
                        if (r.width === 0 || r.height === 0) return false;
                        const cs = window.getComputedStyle(el);
                        return cs.display !== "none" && cs.visibility !== "hidden" && cs.opacity !== "0";
                    };
                    const out = [];
                    const seen = new Set();
                    const pushErr = (msg) => {
                        const s = (msg || "").replace(/\\s+/g, " ").trim();
                        if (s && !seen.has(s)) {
                            seen.add(s);
                            out.push(s);
                        }
                    };
                    const scope = document.querySelector("ytcp-uploads-dialog") || document.body;
                    if (!scope) return out;

                    // Explicit invalid error containers / tooltips
                    const errNodes = scope.querySelectorAll(
                        ".error-short, [invalid] .error, tp-yt-paper-input-error, #error-message, " +
                        "ytcp-social-suggestions-textbox[invalid], #title-textarea[invalid], [data-testid='upload-error-banner']"
                    );
                    for (const n of errNodes) {
                        if (!isVis(n)) continue;
                        if (n.matches("#title-textarea[invalid], ytcp-social-suggestions-textbox#title-textarea[invalid]")) {
                            const charCounter = n.querySelector(".char-counter, #char-counter");
                            const cntTxt = charCounter ? (charCounter.innerText || "").trim() : "";
                            pushErr(cntTxt ? `Title validation error (${cntTxt})` : "Title validation error");
                            continue;
                        }
                        const txt = (n.innerText || n.textContent || "").trim();
                        if (txt) pushErr(txt);
                    }

                    // Title length counter over 100 (e.g. '137/100') inside title box
                    const titleWrap = scope.querySelector("#title-textarea");
                    if (titleWrap && isVis(titleWrap)) {
                        const raw = titleWrap.innerText || "";
                        const m = raw.match(/(\\d+)\\s*\\/\\s*100\\b/);
                        if (m && parseInt(m[1], 10) > 100) {
                            pushErr(`Your title is too long (${m[1]}/100)`);
                        }
                    }

                    // Red error tooltip or badge on Details step
                    const detailsBadge = scope.querySelector("[test-id='DETAILS'], #step-badge-0");
                    if (detailsBadge && isVis(detailsBadge)) {
                        const st = (detailsBadge.getAttribute("state") || "").toLowerCase();
                        if (st === "error" || detailsBadge.hasAttribute("error") || detailsBadge.hasAttribute("invalid")) {
                            if (out.length === 0) pushErr("YouTube Studio Details step has a validation error blocking Next.");
                        }
                    }
                    return out;
                }"""
            )
            return list(errs or [])
        except Exception:
            return []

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
