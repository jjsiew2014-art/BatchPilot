"""YouTube Studio Home Page object: identity extraction and upload entry point."""

from __future__ import annotations

import re

from .base_page import BaseStudioPage
from ..selectors import STUDIO_SELECTORS, resolve_first_locator

_CHANNEL_ID_RE = re.compile(r"/channel/(UC[a-zA-Z0-9_-]{10,})")


class StudioHomePage(BaseStudioPage):
    async def goto(self, studio_base_url: str = "https://studio.youtube.com") -> None:
        await self.page.goto(studio_base_url, wait_until="domcontentloaded", timeout=30000)
        await self.assert_safe_page()
        # Handle optional "SKIP TO YOUTUBE STUDIO" unsupported-browser splash screen if present
        try:
            skip_btn = self.page.get_by_text("SKIP TO YOUTUBE STUDIO", exact=False).first
            if await skip_btn.count() > 0 and await skip_btn.is_visible():
                await skip_btn.click()
                await self.page.wait_for_load_state("domcontentloaded", timeout=15000)
        except Exception:
            pass

    async def read_observable_channel_identity(self) -> dict[str, str | None]:
        """Extract observable YouTube Studio channel ID, name, and handle without touching cookies."""
        await self.assert_safe_page()

        # 1. Wait for Studio navigation drawer / entity name to render (also allows SPA /channel/UC... redirect to settle)
        name: str | None = None
        try:
            name_loc = await self.find("channel_identity_name", stage="authenticating", timeout_ms=8000)
            name = (await name_loc.inner_text()).strip() or None
        except Exception:
            name = None

        await self.assert_safe_page()
        url = str(getattr(self.page, "url", "") or "")
        channel_id: str | None = None
        m = _CHANNEL_ID_RE.search(url)
        if m:
            channel_id = m.group(1)

        if not channel_id:
            try:
                attr_el = self.page.locator("[data-ytbs-channel-id]").first
                if await attr_el.count() > 0:
                    channel_id = await attr_el.get_attribute("data-ytbs-channel-id")
            except Exception:
                pass

        if not channel_id:
            try:
                ytcfg_cid = await self.page.evaluate(
                    "() => (window.ytcfg && window.ytcfg.data_ && window.ytcfg.data_.CHANNEL_ID) || null"
                )
                if ytcfg_cid and isinstance(ytcfg_cid, str) and ytcfg_cid.startswith("UC"):
                    channel_id = ytcfg_cid.strip()
            except Exception:
                pass

        handle: str | None = None
        try:
            h_loc = await self.find("channel_identity_handle", stage="authenticating", timeout_ms=1500)
            handle = (await h_loc.inner_text()).strip() or None
        except Exception:
            handle = None

        return {
            "channel_id": channel_id,
            "channel_name": name,
            "channel_handle": handle,
            "url": url,
        }

    async def switch_channel_via_menu(
        self,
        *,
        expected_channel_id: str | None = None,
        expected_channel_name: str = "",
        expected_channel_handle: str | None = None,
    ) -> bool:
        """Open top-right YouTube Studio avatar menu -> Switch account -> click matching channel."""
        await self.assert_safe_page()
        try:
            avatar_btn = await resolve_first_locator(
                self.page,
                "studio_avatar_button",
                STUDIO_SELECTORS["studio_avatar_button"],
                stage="authenticating",
                timeout_ms=3000,
            )
            await avatar_btn.click()

            switch_btn = await resolve_first_locator(
                self.page,
                "studio_switch_account_menuitem",
                STUDIO_SELECTORS["studio_switch_account_menuitem"],
                stage="authenticating",
                timeout_ms=3500,
            )
            await switch_btn.click()
            await self.page.wait_for_timeout(300)
        except Exception:
            return False

        exp_id = (expected_channel_id or "").strip().lower()
        exp_handle = (expected_channel_handle or "").strip().lstrip("@").lower()
        exp_name = (expected_channel_name or "").strip().lower()

        items = self.page.locator(
            "[data-testid='studio-switch-channel-item'], ytd-account-item-renderer, tp-yt-paper-item[data-channel-id]"
        )
        try:
            await items.first.wait_for(state="visible", timeout=3500)
        except Exception:
            return False

        count = await items.count()
        matched_idx: int | None = None
        for idx in range(min(count, 50)):
            el = items.nth(idx)
            attr_cid = ((await el.get_attribute("data-channel-id")) or "").strip().lower()
            attr_handle = ((await el.get_attribute("data-channel-handle")) or "").strip().lstrip("@").lower()
            attr_name = ((await el.get_attribute("data-channel-name")) or "").strip().lower()
            inner = ((await el.inner_text()) or "").strip().lower()

            if exp_id and (attr_cid == exp_id or exp_id in inner):
                matched_idx = idx
                break
            if exp_handle and (attr_handle == exp_handle or f"@{exp_handle}" in inner):
                matched_idx = idx
                break
            if exp_name and (attr_name == exp_name or exp_name in inner.splitlines()):
                matched_idx = idx
                break

        if matched_idx is None and exp_name:
            for idx in range(min(count, 50)):
                inner = ((await items.nth(idx).inner_text()) or "").strip().lower()
                if exp_name in inner:
                    matched_idx = idx
                    break

        if matched_idx is None:
            return False

        await items.nth(matched_idx).click()
        try:
            await self.page.wait_for_load_state("domcontentloaded", timeout=15000)
        except Exception:
            pass
        await self.page.wait_for_timeout(400)
        await self.assert_safe_page()
        return True

    async def dismiss_post_publish_dialogs(self) -> None:
        """Close any leftover post-publish share/confirmation dialogs between consecutive batch uploads."""
        try:
            await self.page.evaluate(
                """() => {
                    const isVis = (el) => {
                        if (!el) return false;
                        const r = el.getBoundingClientRect();
                        if (r.width === 0 || r.height === 0) return false;
                        const cs = window.getComputedStyle(el);
                        return cs.display !== "none" && cs.visibility !== "hidden" && cs.opacity !== "0";
                    };
                    const norm = (s) => (s || "").replace(/[\\u2018\\u2019\\u02bc]/g, "'").replace(/\\s+/g, " ").trim().toLowerCase();
                    const selectors = [
                        "ytcp-video-share-dialog #close-button button",
                        "ytcp-video-share-dialog #close-button",
                        "ytcp-uploads-post-publish-dialog #close-button button",
                        "ytcp-uploads-post-publish-dialog #close-button",
                        "ytcp-uploads-still-processing-dialog #close-button button",
                        "ytcp-uploads-still-processing-dialog #close-button",
                        "ytcp-uploads-still-processing-dialog #got-it-button button",
                        "ytcp-uploads-still-processing-dialog #got-it-button",
                        "ytcp-uploads-still-processing-dialog button[aria-label='Close']",
                        "ytcp-uploads-mini-indicator #close-button button",
                        "ytcp-uploads-mini-indicator #close-button"
                    ];
                    for (const sel of selectors) {
                        document.querySelectorAll(sel).forEach(el => {
                            if (isVis(el)) {
                                const btn = el.querySelector("button") || el;
                                btn.click();
                            }
                        });
                    }
                    // Close post-publish summary dialogs ('Close') and leftover 'still checking -> Got it' notices
                    // without ever pressing Escape (which could revert an open upload wizard to Draft).
                    const dismissPhrases = [
                        "processing will begin shortly", "upload complete",
                        "video published", "video scheduled",
                        "still checking", "checking your content", "checking your video",
                        "we recommend taking another look", "come back before your video is published",
                        "处理即将开始", "上传完毕", "仍在检查", "仍在檢查", "正在检查", "正在檢查"
                    ];
                    const dismissLabels = new Set([
                        "close", "关闭", "關閉", "got it", "知道了", "我知道了", "了解"
                    ]);
                    document.querySelectorAll(
                        "tp-yt-paper-dialog, ytcp-dialog, ytcp-uploads-still-processing-dialog, " +
                        "ytcp-confirmation-dialog, [role='dialog'], [aria-modal='true']"
                    ).forEach(dlg => {
                        if (!isVis(dlg)) return;
                        const hasVisWizard = Array.from(
                            dlg.querySelectorAll("#done-button, #next-button, #title-textarea")
                        ).some(isVis);
                        if (hasVisWizard) return;
                        const txt = norm(dlg.innerText || dlg.textContent || "");
                        if (dismissPhrases.some((p) => txt.includes(p))) {
                            const actionBtn = Array.from(
                                dlg.querySelectorAll(
                                    "#close-button button, #close-button, #got-it-button button, #got-it-button, " +
                                    "#confirm-button button, #ok-button button, ytcp-button-shape button, " +
                                    "ytcp-button button, button, ytcp-button, ytcp-button-shape, [role='button']"
                                )
                            ).find(b => {
                                if (!isVis(b)) return false;
                                const t = norm(b.innerText || b.getAttribute("aria-label") || "");
                                return (
                                    b.id === "close-button" ||
                                    b.id === "got-it-button" ||
                                    dismissLabels.has(t) ||
                                    t.includes("got it") ||
                                    t.includes("知道了") ||
                                    t.includes("我知道了") ||
                                    t.includes("了解")
                                );
                            });
                            if (actionBtn) {
                                (actionBtn.querySelector("button") || actionBtn).click();
                            } else if (typeof dlg.close === "function") {
                                dlg.close();
                            }
                        }
                    });
                    document.querySelectorAll(
                        "ytcp-video-share-dialog tp-yt-paper-dialog, " +
                        "ytcp-uploads-post-publish-dialog tp-yt-paper-dialog, " +
                        "ytcp-uploads-still-processing-dialog tp-yt-paper-dialog"
                    ).forEach(dlg => {
                        if (isVis(dlg) && typeof dlg.close === "function") dlg.close();
                    });
                    const mockConf = document.querySelector("[data-testid='upload-confirmation-dialog']");
                    if (mockConf) mockConf.style.display = "none";
                }"""
            )
        except Exception:
            pass

    async def open_upload_dialog(self) -> None:
        await self.dismiss_post_publish_dialogs()
        btn = await self.find("create_upload_button", stage="preparing", timeout_ms=6000)
        await self.safe_click(btn, timeout_ms=6000)
        try:
            menu_item = await self.find("upload_menu_item", stage="preparing", timeout_ms=2500)
            await self.safe_click(menu_item, timeout_ms=5000)
        except Exception:
            # Direct upload button may already open the upload modal
            pass
