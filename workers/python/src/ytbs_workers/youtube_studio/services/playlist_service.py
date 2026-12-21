"""YouTube Studio Playlist Sync & Real Creation Service via Playwright."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from pydantic import BaseModel, Field

from ytbs_workers.browser import (
    BrowserAuthStatus,
    BrowserError,
    BrowserManager,
    build_target_studio_url,
)

from ..pages.base_page import safe_click
from ..pages.studio_home_page import StudioHomePage
from ..pages.video_details_page import _fill_editable, _resolve_editable_target
from ..selectors import STUDIO_SELECTORS, resolve_first_locator
from .identity_verifier import ChannelIdentityVerifier


class PlaylistSyncResult(BaseModel):
    channel_id: str
    playlists: list[dict[str, Any]] = Field(default_factory=list)
    created_playlist: dict[str, Any] | None = None
    message: str = ""


def _extract_created_playlist_id(node: Any) -> str | None:
    """Extract a newly created playlistId from a youtubei playlist/create response."""
    if isinstance(node, dict):
        pid = node.get("playlistId")
        if isinstance(pid, str) and len(pid.strip()) >= 4 and pid.strip().lower() != "playlists":
            return pid.strip()
        for val in node.values():
            if isinstance(val, (dict, list)):
                found = _extract_created_playlist_id(val)
                if found:
                    return found
    elif isinstance(node, list):
        for item in node:
            if isinstance(item, (dict, list)):
                found = _extract_created_playlist_id(item)
                if found:
                    return found
    return None


def _extract_playlists_from_youtubei_json(node: Any, out: list[dict[str, Any]]) -> None:
    """Extract creator playlist entries from YouTube Studio first-party youtubei JSON responses."""
    if isinstance(node, dict):
        pid = node.get("playlistId")
        if isinstance(pid, str) and len(pid) >= 4 and pid.lower() != "playlists":
            raw_title = node.get("title")
            title = ""
            if isinstance(raw_title, str):
                title = raw_title.strip()
            elif isinstance(raw_title, dict):
                if isinstance(raw_title.get("simpleText"), str):
                    title = raw_title["simpleText"].strip()
                elif isinstance(raw_title.get("runs"), list):
                    title = "".join(
                        str(r.get("text") or "") for r in raw_title["runs"] if isinstance(r, dict)
                    ).strip()
            if title:
                priv = str(
                    node.get("privacy")
                    or node.get("privacyStatus")
                    or node.get("visibility")
                    or "PUBLIC"
                ).upper()
                vis = "public"
                if "PRIVATE" in priv:
                    vis = "private"
                elif "UNLISTED" in priv:
                    vis = "unlisted"
                out.append(
                    {
                        "youtube_playlist_id": pid.strip(),
                        "title": title,
                        "visibility": vis,
                        "source": "studio_synced",
                    }
                )
        for val in node.values():
            if isinstance(val, (dict, list)):
                _extract_playlists_from_youtubei_json(val, out)
    elif isinstance(node, list):
        for item in node:
            if isinstance(item, (dict, list)):
                _extract_playlists_from_youtubei_json(item, out)


class PlaylistStudioService:
    """Refreshes and creates YouTube channel playlists using isolated per-channel Studio sessions.

    Never fabricates playlist IDs or fake playlists on authentication/UI failure.
    """

    @staticmethod
    def _is_real_studio_host(url: str) -> bool:
        return "studio.youtube.com" in (url or "").lower()

    @staticmethod
    async def _has_studio_oops_error(page: Any) -> bool:
        """Detect YouTube Studio 'Oops, something went wrong' page or toast errors."""
        try:
            return bool(
                await page.evaluate(
                    """() => {
                        const errSelectors = [
                            "ytcp-error-section",
                            "ytcp-toast",
                            "tp-yt-paper-toast",
                            "ytcp-playlist-creation-dialog .error",
                            "tp-yt-paper-dialog .error-message"
                        ];
                        for (const sel of errSelectors) {
                            for (const el of document.querySelectorAll(sel)) {
                                const r = el.getBoundingClientRect();
                                if (r.width === 0 && r.height === 0) continue;
                                const txt = (el.innerText || "").toLowerCase();
                                if (
                                    txt.includes("something went wrong") ||
                                    txt.includes("oops") ||
                                    txt.includes("出错") ||
                                    txt.includes("发生错误")
                                ) {
                                    return true;
                                }
                            }
                        }
                        const bodyTxt = (document.body ? document.body.innerText : "").slice(0, 1500).toLowerCase();
                        return bodyTxt.includes("oops, something went wrong") || bodyTxt.includes("糟糕，出错了");
                    }"""
                )
            )
        except Exception:
            return False

    @staticmethod
    async def _wait_for_playlists_loaded(page: Any, timeout_ms: int = 8000) -> None:
        try:
            await page.wait_for_function(
                """() => {
                    const spinners = document.querySelectorAll("tp-yt-paper-spinner-lite[active], ytcp-spinner[active]");
                    for (const sp of spinners) {
                        const r = sp.getBoundingClientRect();
                        if (r.width > 0 && r.height > 0) return false;
                    }
                    const cands = document.querySelectorAll(
                        "[data-testid='studio-playlist-row'], [data-testid='studio-new-playlist-button'], ytcp-playlist-row, ytcp-playlist-section ytcp-video-row, ytcp-empty-state, .no-content"
                    );
                    for (const el of cands) {
                        const r = el.getBoundingClientRect();
                        if (r.width > 0 && r.height > 0) return true;
                    }
                    return false;
                }""",
                timeout=timeout_ms,
            )
        except Exception:
            pass

    @staticmethod
    async def _has_visible_playlists_surface(page: Any) -> bool:
        try:
            return bool(
                await page.evaluate(
                    """() => {
                        const sels = [
                            "[data-testid='studio-playlist-row']",
                            "[data-testid='studio-new-playlist-button']",
                            "ytcp-playlist-row",
                            "ytcp-playlist-section ytcp-video-row",
                            "ytcp-empty-state",
                            "#playlists-view",
                            "#playlists-section"
                        ];
                        for (const sel of sels) {
                            for (const el of document.querySelectorAll(sel)) {
                                const r = el.getBoundingClientRect();
                                if (r.width > 0 && r.height > 0) return true;
                            }
                        }
                        return false;
                    }"""
                )
            )
        except Exception:
            return False

    @staticmethod
    async def _is_confirmed_empty_playlists(page: Any) -> bool:
        try:
            return bool(
                await page.evaluate(
                    """() => {
                        const empty = document.querySelector("ytcp-empty-state, .no-content");
                        if (empty) {
                            const r = empty.getBoundingClientRect();
                            if (r.width > 0 && r.height > 0) return true;
                        }
                        if (document.querySelector("[data-testid='studio-new-playlist-button']") &&
                            document.querySelectorAll("[data-testid='studio-playlist-row']").length === 0) {
                            return true;
                        }
                        return false;
                    }"""
                )
            )
        except Exception:
            return False

    async def _open_verified_studio_home(
        self,
        core_client: Any,
        browser_manager: BrowserManager,
        channel: dict[str, Any],
        *,
        studio_url: str,
        headless: bool,
    ) -> tuple[Any, str, str, dict[str, Any]]:
        cid = str(channel["id"])
        prof_info = core_client.call("GET_BROWSER_PROFILE_INFO", {"channel_id": cid})
        pdir = str(channel.get("profile_dir") or prof_info.get("profile_dir") or "")
        if not pdir:
            raise BrowserError(
                "PROFILE_NOT_CONFIGURED",
                f"Channel '{channel.get('name', cid)}' has no isolated browser profile configured.",
                channel_id=cid,
            )

        settings = core_client.call("GET_CHANNEL_UPLOAD_SETTINGS", {"channel_id": cid})
        expected_uc_id = (
            settings.get("expected_youtube_channel_id")
            or prof_info.get("expected_youtube_channel_id")
            or prof_info.get("verified_channel_id")
        )
        expected_handle = (
            settings.get("expected_youtube_channel_handle")
            or prof_info.get("verified_channel_handle")
        )
        ch_url = str(channel.get("url") or "")
        account_group = str(channel.get("account_group") or "")

        await browser_manager.open_channel_context(
            cid, pdir, headless=headless, account_group=account_group
        )
        page = await browser_manager.get_or_create_page(cid)

        target_home = build_target_studio_url(studio_url, expected_uc_id, ch_url)
        ident = await ChannelIdentityVerifier().verify_channel(
            page,
            internal_channel_id=cid,
            expected_channel_name=str(channel.get("name") or ""),
            expected_youtube_channel_id=expected_uc_id,
            expected_youtube_handle=expected_handle,
            channel_url=ch_url,
            studio_url=target_home,
            navigate=True,
        )
        if ident.auth_status != BrowserAuthStatus.AUTHENTICATED or not ident.verified:
            raise BrowserError(
                "CHANNEL_AUTH_REQUIRED",
                ident.message or "Channel must be signed in and verified in YouTube Studio before managing playlists.",
                channel_id=cid,
            )

        verified_home = build_target_studio_url(
            studio_url,
            ident.observed_channel_id or expected_uc_id,
            ch_url,
        )
        meta = {
            "expected_uc_id": ident.observed_channel_id or expected_uc_id,
            "expected_name": str(channel.get("name") or ""),
            "expected_handle": expected_handle,
        }
        return page, cid, verified_home, meta

    async def _navigate_to_playlists_view(self, page: Any, target_home: str, cid: str) -> None:
        """Navigate to Studio Playlists view using SPA clicks on real Studio (never cold `/content/playlists`)."""
        if target_home.endswith(".html"):
            return

        # Recover first if currently sitting on an 'Oops, something went wrong' error screen
        if await self._has_studio_oops_error(page):
            await page.goto(target_home, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(500)

        tab_sel = (
            "#playlist-list-tab, "
            "#playlists-tab, "
            "tp-yt-paper-tab:has-text('Playlists'), "
            "tp-yt-paper-tab:has-text('播放列表'), "
            "tp-yt-paper-tab:has-text('播放清單'), "
            "[role='tab']:has-text('Playlists'), "
            "[role='tab']:has-text('播放列表'), "
            "[role='tab']:has-text('播放清單')"
        )

        if not await self._has_visible_playlists_surface(page):
            # 1. Prefer SPA click ('Content' sidebar -> 'Playlists' tab) whenever present on Studio Home
            await self._spa_click_playlists_tab(page, tab_sel)

        if await self._has_studio_oops_error(page):
            # Recover once from transient post-navigation 'Oops, something went wrong' via Studio Home SPA
            await page.goto(target_home, wait_until="domcontentloaded", timeout=20000)
            await page.wait_for_timeout(500)
            await self._spa_click_playlists_tab(page, tab_sel)

        if not await self._has_visible_playlists_surface(page) and not await self._has_studio_oops_error(page):
            # 2. Fallback to /playlists (never cold /content/playlists on studio.youtube.com!)
            pl_url = f"{target_home.rstrip('/')}/playlists"
            if pl_url != page.url:
                await page.goto(pl_url, wait_until="domcontentloaded", timeout=25000)
            await self._wait_for_playlists_loaded(
                page, timeout_ms=8000 if self._is_real_studio_host(target_home) else 2500
            )

            # 3. Local test mock servers that mount playlists only on /content/playlists
            if not self._is_real_studio_host(target_home) and not await self._has_visible_playlists_surface(page):
                alt_url = f"{target_home.rstrip('/')}/content/playlists"
                await page.goto(alt_url, wait_until="domcontentloaded", timeout=20000)
                await self._wait_for_playlists_loaded(page, timeout_ms=3000)

        if await self._has_studio_oops_error(page):
            # Final single recovery attempt if fallback /playlists hit Oops
            await page.goto(target_home, wait_until="domcontentloaded", timeout=20000)
            await page.wait_for_timeout(500)
            await self._spa_click_playlists_tab(page, tab_sel)
            if await self._has_studio_oops_error(page):
                raise BrowserError(
                    "STUDIO_OOPS_ERROR",
                    "YouTube Studio displayed 'Oops, something went wrong' while loading playlists.",
                    channel_id=cid,
                )

        title = await page.title()
        snippet = ""
        try:
            snippet = await page.locator("body").inner_text(timeout=1000)
        except Exception:
            pass
        BrowserManager.assert_no_security_challenge(cid, str(page.url), title, snippet[:1200])

    async def _spa_click_playlists_tab(self, page: Any, tab_sel: str) -> None:
        try:
            tab = page.locator(tab_sel).first
            if await tab.count() == 0 or not await tab.is_visible():
                content_nav = page.locator(
                    "a#menu-item-1, a#menu-paper-icon-item-1, a[href*='/videos'], tp-yt-paper-icon-item#menu-paper-icon-item-1, tp-yt-paper-icon-item:has-text('Content'), tp-yt-paper-icon-item:has-text('内容'), tp-yt-paper-icon-item:has-text('內容')"
                ).first
                if await content_nav.count() > 0 and await content_nav.is_visible():
                    await safe_click(content_nav, timeout_ms=5000)
                    await page.wait_for_timeout(500)

            tab = page.locator(tab_sel).first
            if await tab.count() > 0 and await tab.is_visible():
                aria_sel = ((await tab.get_attribute("aria-selected")) or "").lower()
                if aria_sel != "true":
                    await safe_click(tab, timeout_ms=5000)
                    await page.wait_for_timeout(500)
                await self._wait_for_playlists_loaded(page, timeout_ms=6000)
        except Exception:
            pass

    @staticmethod
    async def _read_visible_dom_playlists(page: Any) -> list[dict[str, Any]]:
        """Extract all playlists currently mounted in the Studio Playlists DOM."""
        try:
            raw_items = await page.evaluate(
                """() => {
                    const out = [];
                    const seen = new Set();

                    function parsePlaylistId(href) {
                        if (!href) return null;
                        let m = href.match(/[?&]list=([A-Za-z0-9_-]{4,})/);
                        if (m) return m[1];
                        m = href.match(/\\/playlist\\/([A-Za-z0-9_-]{4,})(?:\\/|$|\\?)/);
                        if (m && m[1].toLowerCase() !== "playlists") return m[1];
                        return null;
                    }

                    function parseVisibility(text, attrVis) {
                        const v = (attrVis || "").trim().toLowerCase();
                        if (v === "public" || v === "unlisted" || v === "private") return v;
                        const low = (text || "").toLowerCase();
                        if (low.includes("private") || low.includes("私享") || low.includes("私人")) return "private";
                        if (low.includes("unlisted") || low.includes("不公开")) return "unlisted";
                        return "public";
                    }

                    const rowNodes = Array.from(
                        document.querySelectorAll(
                            "[data-testid='studio-playlist-row'], ytcp-playlist-row, ytcp-video-row, ytcp-table-row"
                        )
                    )
                        .map((row, idx) => ({ row, idx, rect: row.getBoundingClientRect() }))
                        .filter(({ row, rect }) => !row.closest("ytcp-table-header") && (rect.width > 0 || rect.height > 0))
                        .sort((a, b) => (a.rect.top - b.rect.top) || (a.idx - b.idx));

                    for (const { row } of rowNodes) {
                        const isMock = row.getAttribute("data-testid") === "studio-playlist-row";
                        let pid = (row.getAttribute("data-playlist-id") || "").trim() || null;

                        const plLinks = Array.from(row.querySelectorAll("a[href*='/playlist/'], a[href*='list=']"));
                        for (const a of plLinks) {
                            if (!pid) pid = parsePlaylistId(a.getAttribute("href") || "");
                        }

                        const tagName = row.tagName.toLowerCase();
                        if (!isMock && tagName !== "ytcp-playlist-row" && plLinks.length === 0 && !pid) {
                            continue;
                        }

                        let title = (row.getAttribute("data-playlist-title") || "").trim();
                        if (!title) {
                            const titleCandidates = [
                                row.querySelector("#video-title"),
                                row.querySelector("#video-title-text"),
                                row.querySelector("#playlist-title"),
                                row.querySelector("#playlist-title-text"),
                                row.querySelector(".playlist-title"),
                                row.querySelector(".playlist-title-text"),
                                row.querySelector("a#video-title"),
                                row.querySelector("a#playlist-title"),
                                ...plLinks.filter(a => a.id !== "thumbnail-anchor" && !a.closest("ytcp-thumbnail, ytcp-playlist-thumbnail"))
                            ];
                            for (const el of titleCandidates) {
                                if (!el) continue;
                                const t = (el.innerText || el.textContent || "").trim();
                                if (t) {
                                    title = t.split(/\\r?\\n/)[0].trim();
                                    break;
                                }
                            }
                        }
                        if (!title && isMock) {
                            const raw = (row.innerText || "").trim();
                            title = raw ? raw.split(/\\r?\\n/)[0].trim() : "";
                        }
                        if (!title) continue;

                        const key = (pid ? `id:${pid}` : `t:${title.toLowerCase()}`);
                        if (seen.has(key) || seen.has(`t:${title.toLowerCase()}`)) continue;
                        seen.add(key);
                        seen.add(`t:${title.toLowerCase()}`);

                        const visCell = row.querySelector(".tablecell-visibility, #privacy-select-button, .label-span");
                        const vis = parseVisibility(
                            visCell ? visCell.innerText : row.innerText,
                            row.getAttribute("data-playlist-visibility")
                        );
                        out.push({
                            youtube_playlist_id: pid,
                            title: title,
                            visibility: vis,
                            source: "studio_synced"
                        });
                    }

                    if (out.length === 0) {
                        const anchors = Array.from(document.querySelectorAll("a[href*='/playlist/'], a[href*='list=']"));
                        for (const a of anchors) {
                            const rect = a.getBoundingClientRect();
                            if (rect.width === 0 && rect.height === 0) continue;
                            if (a.id === "thumbnail-anchor" || a.closest("ytcp-thumbnail, ytcp-playlist-thumbnail")) continue;
                            const pid = parsePlaylistId(a.getAttribute("href") || "");
                            const title = (a.innerText || "").trim().split(/\\r?\\n/)[0].trim();
                            if (!title || /^\\d+\\s+(videos?|个视频)$/i.test(title)) continue;
                            const key = `t:${title.toLowerCase()}`;
                            if (seen.has(key)) continue;
                            seen.add(key);
                            out.push({
                                youtube_playlist_id: pid,
                                title: title,
                                visibility: "public",
                                source: "studio_synced"
                            });
                        }
                    }

                    return out;
                }"""
            )
            return list(raw_items or [])
        except Exception:
            return []

    @staticmethod
    def _merge_playlist_items(
        collected: list[dict[str, Any]],
        seen_ids: set[str],
        seen_titles: set[str],
        items: list[dict[str, Any]],
    ) -> int:
        added = 0
        for item in items:
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            pid = (str(item.get("youtube_playlist_id") or "").strip()) or None
            t_low = title.lower()
            if (pid and pid in seen_ids) or t_low in seen_titles:
                # Backfill missing playlist ID if discovered later
                if pid:
                    for existing in collected:
                        if str(existing.get("title") or "").strip().lower() == t_low and not existing.get("youtube_playlist_id"):
                            existing["youtube_playlist_id"] = pid
                            seen_ids.add(pid)
                continue
            if pid:
                seen_ids.add(pid)
            seen_titles.add(t_low)
            collected.append(
                {
                    "youtube_playlist_id": pid,
                    "title": title,
                    "visibility": str(item.get("visibility") or "public").lower(),
                    "source": str(item.get("source") or "studio_synced"),
                }
            )
            added += 1
        return added

    @classmethod
    async def _scroll_and_harvest_page(
        cls,
        page: Any,
        collected: list[dict[str, Any]],
        seen_ids: set[str],
        seen_titles: set[str],
    ) -> int:
        """Incrementally scroll down the playlist list so virtualized & infinite-scroll rows mount and get harvested."""
        page_added = 0
        page_added += cls._merge_playlist_items(
            collected, seen_ids, seen_titles, await cls._read_visible_dom_playlists(page)
        )
        if page_added == 0 and await cls._has_studio_oops_error(page):
            return 0

        # Position mouse over playlist table body so wheel scrolling also drives iron-list/virtual scrollers
        try:
            first_row = page.locator(
                "ytcp-playlist-row, ytcp-playlist-section, [data-testid='studio-playlist-row']"
            ).first
            if await first_row.count() > 0 and await first_row.is_visible():
                box = await first_row.bounding_box()
                if box:
                    await page.mouse.move(box["x"] + min(120, box["width"] / 2), box["y"] + 20)
        except Exception:
            pass

        idle_at_bottom_rounds = 0
        deadline = time.monotonic() + 20.0
        for _step in range(50):
            if time.monotonic() > deadline:
                break
            scroll_info = await page.evaluate(
                """(delta) => {
                    const cands = new Set([
                        document.scrollingElement,
                        document.documentElement,
                        document.body,
                        document.querySelector("#scrollable-content"),
                        document.querySelector("ytcp-playlist-section"),
                        document.querySelector("main"),
                        document.querySelector("#main")
                    ]);
                    const sampleRow = document.querySelector("ytcp-playlist-row, ytcp-video-row, [data-testid='studio-playlist-row']");
                    let cur = sampleRow ? sampleRow.parentElement : null;
                    while (cur) {
                        cands.add(cur);
                        cur = cur.parentElement;
                    }
                    let moved = false;
                    for (const el of cands) {
                        if (!el || el.scrollHeight <= el.clientHeight + 4) continue;
                        const prev = el.scrollTop;
                        el.scrollTop = Math.min(el.scrollHeight, prev + delta);
                        if (el.scrollTop > prev) moved = true;
                    }
                    return moved;
                }""",
                420,
            )
            if not scroll_info:
                try:
                    await page.mouse.wheel(0, 420)
                except Exception:
                    pass

            await page.wait_for_timeout(180)
            # If infinite-scroll spinner activated at the bottom, wait for the next batch of playlists
            try:
                sp = page.locator("tp-yt-paper-spinner-lite[active], ytcp-spinner[active]").first
                if await sp.count() > 0 and await sp.is_visible():
                    await cls._wait_for_playlists_loaded(page, timeout_ms=4000)
            except Exception:
                pass

            newly_added = cls._merge_playlist_items(
                collected, seen_ids, seen_titles, await cls._read_visible_dom_playlists(page)
            )
            page_added += newly_added

            if not scroll_info and newly_added == 0:
                idle_at_bottom_rounds += 1
                if idle_at_bottom_rounds >= 2:
                    break
            else:
                idle_at_bottom_rounds = 0

        return page_added

    @staticmethod
    async def _reset_scroll_to_top(page: Any) -> None:
        try:
            await page.evaluate(
                """() => {
                    document.querySelectorAll("#scrollable-content, ytcp-playlist-section, main, #main").forEach(el => {
                        el.scrollTop = 0;
                    });
                    if (document.scrollingElement) document.scrollingElement.scrollTop = 0;
                }"""
            )
        except Exception:
            pass

    @classmethod
    async def _try_expand_page_size_to_50(cls, page: Any) -> bool:
        """Switch YouTube Studio's `Rows per page` footer from 10/30 to 50 when present."""
        try:
            footer_trg = page.locator(
                "ytcp-table-footer #page-size ytcp-text-dropdown-trigger, "
                "ytcp-table-footer ytcp-select ytcp-text-dropdown-trigger, "
                "ytcp-table-footer ytcp-text-dropdown-trigger, "
                "ytcp-table-footer #page-size"
            ).first
            if await footer_trg.count() == 0 or not await footer_trg.is_visible():
                return False
            cur_txt = (await footer_trg.inner_text()).strip()
            if "50" in cur_txt:
                return False
            await safe_click(footer_trg, timeout_ms=3000)
            await page.wait_for_timeout(250)
            opt50 = page.locator(
                "tp-yt-paper-item:has-text('50'), ytcp-ve:has-text('50'), [role='option']:has-text('50')"
            ).first
            if await opt50.count() > 0 and await opt50.is_visible():
                await safe_click(opt50, timeout_ms=3000)
                await page.wait_for_timeout(400)
                await cls._wait_for_playlists_loaded(page, timeout_ms=6000)
                await cls._reset_scroll_to_top(page)
                return True
        except Exception:
            pass
        return False

    @staticmethod
    def _backfill_playlist_ids_from_api(
        collected: list[dict[str, Any]],
        api_captured: list[dict[str, Any]] | None,
    ) -> None:
        """Backfill missing youtube_playlist_id onto DOM-ordered entries without altering order."""
        if not collected or not api_captured:
            return
        id_by_title: dict[str, str] = {}
        for item in api_captured:
            t = str(item.get("title") or "").strip().lower()
            pid = str(item.get("youtube_playlist_id") or "").strip()
            if t and pid and t not in id_by_title:
                id_by_title[t] = pid
        for existing in collected:
            if existing.get("youtube_playlist_id"):
                continue
            t = str(existing.get("title") or "").strip().lower()
            if t in id_by_title:
                existing["youtube_playlist_id"] = id_by_title[t]

    @classmethod
    async def _read_playlists_from_dom(
        cls,
        page: Any,
        *,
        api_captured: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """Read all channel playlists in exact YouTube Studio top-to-bottom visual order."""
        collected: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        seen_titles: set[str] = set()

        await cls._reset_scroll_to_top(page)
        switched_50 = False
        for page_idx in range(50):
            await cls._scroll_and_harvest_page(page, collected, seen_ids, seen_titles)

            if page_idx == 0 and not switched_50:
                if await cls._try_expand_page_size_to_50(page):
                    switched_50 = True
                    # Re-harvest cleanly from top after expanding page size so order is strictly contiguous
                    collected.clear()
                    seen_ids.clear()
                    seen_titles.clear()
                    await cls._reset_scroll_to_top(page)
                    await cls._scroll_and_harvest_page(page, collected, seen_ids, seen_titles)

            # Check YouTube Studio table footer Next Page button
            try:
                next_btn = page.locator(
                    "ytcp-table-footer #navigate-after, "
                    "ytcp-icon-button#navigate-after, "
                    "tp-yt-paper-icon-button#navigate-after, "
                    "button[aria-label*='Next page' i], "
                    "button[aria-label*='下一页']"
                ).first
                if await next_btn.count() == 0 or not await next_btn.is_visible():
                    break
                is_disabled = await next_btn.evaluate(
                    """(el) => {
                        const inner = el.querySelector("button") || el;
                        return (
                            el.disabled === true ||
                            el.hasAttribute("disabled") ||
                            el.getAttribute("aria-disabled") === "true" ||
                            inner.disabled === true ||
                            inner.hasAttribute("disabled") ||
                            inner.getAttribute("aria-disabled") === "true"
                        );
                    }"""
                )
                if is_disabled:
                    break
                before_total = len(collected)
                await safe_click(next_btn, timeout_ms=4000)
                await page.wait_for_timeout(550)
                await cls._wait_for_playlists_loaded(page, timeout_ms=6000)
                await cls._reset_scroll_to_top(page)
                if page_idx >= 2 and len(collected) == before_total:
                    pass
            except Exception:
                break

        if collected:
            cls._backfill_playlist_ids_from_api(collected, api_captured)
        elif api_captured:
            cls._merge_playlist_items(collected, seen_ids, seen_titles, api_captured)

        return collected

    async def refresh_playlists(
        self,
        core_client: Any,
        browser_manager: BrowserManager,
        channel: dict[str, Any],
        *,
        studio_url: str = "https://studio.youtube.com",
        headless: bool = False,
    ) -> PlaylistSyncResult:
        page, cid, target_home, _meta = await self._open_verified_studio_home(
            core_client,
            browser_manager,
            channel,
            studio_url=studio_url,
            headless=headless,
        )

        api_captured: list[dict[str, Any]] = []
        pending_tasks: set[asyncio.Task[Any]] = set()

        async def _parse_resp(resp: Any) -> None:
            try:
                url = str(getattr(resp, "url", "") or "")
                if "/youtubei/v1/" not in url:
                    return
                if int(getattr(resp, "status", 0) or 0) != 200:
                    return
                data = await resp.json()
                _extract_playlists_from_youtubei_json(data, api_captured)
            except Exception:
                pass

        def _on_response(resp: Any) -> None:
            try:
                t = asyncio.create_task(_parse_resp(resp))
                pending_tasks.add(t)
                t.add_done_callback(pending_tasks.discard)
            except Exception:
                pass

        page.on("response", _on_response)
        try:
            await self._navigate_to_playlists_view(page, target_home, cid)
            observed = await self._read_playlists_from_dom(page, api_captured=api_captured)
            if pending_tasks:
                try:
                    await asyncio.wait_for(
                        asyncio.gather(*list(pending_tasks), return_exceptions=True),
                        timeout=2.0,
                    )
                except Exception:
                    pass
                if observed:
                    self._backfill_playlist_ids_from_api(observed, api_captured)
                elif api_captured:
                    self._merge_playlist_items(observed, set(), set(), api_captured)
        finally:
            try:
                page.remove_listener("response", _on_response)
            except Exception:
                pass

        for idx, item in enumerate(observed):
            item["sort_order"] = idx

        confirmed_empty = await self._is_confirmed_empty_playlists(page)
        # Never wipe previously persisted playlists if DOM/API scrape returned 0 without an empty-state screen
        replace_synced = bool(observed) or confirmed_empty
        res = core_client.call(
            "UPSERT_CHANNEL_PLAYLISTS",
            {
                "channel_id": cid,
                "playlists": observed,
                "replace_synced": replace_synced,
            },
        )
        saved_list = list(res.get("playlists") or [])
        return PlaylistSyncResult(
            channel_id=cid,
            playlists=saved_list,
            message=f"Synced {len(saved_list)} playlist(s) from YouTube Studio (saved to local cache).",
        )

    async def _submit_create_playlist_dialog(
        self,
        page: Any,
        clean_title: str,
        clean_vis: str,
    ) -> None:
        # Open creation dialog: direct New playlist button if on playlists page, else top '+ Create -> New playlist'
        opened = False
        try:
            direct_btn = page.locator(
                "[data-testid='studio-new-playlist-button'], #new-playlist-button, ytcp-button:has-text('New playlist'), button:has-text('新建播放列表')"
            ).first
            if await direct_btn.count() > 0 and await direct_btn.is_visible():
                await safe_click(direct_btn, timeout_ms=5000)
                await page.wait_for_timeout(250)
                cdlg = page.locator(
                    "ytcp-playlist-creation-dialog, [data-testid='studio-playlist-title-input'], tp-yt-paper-dialog:has-text('Create a new playlist')"
                ).first
                if await cdlg.count() > 0 and await cdlg.is_visible():
                    opened = True
                else:
                    menu_item = await resolve_first_locator(
                        page,
                        "studio_new_playlist_menuitem",
                        STUDIO_SELECTORS["studio_new_playlist_menuitem"],
                        stage="playlist_create",
                        timeout_ms=1500,
                    )
                    await safe_click(menu_item, timeout_ms=4000)
                    opened = True
        except Exception:
            opened = False

        if not opened:
            # Close any stray upload modal before clicking top-right '+ Create' menu button
            try:
                up_close = page.locator(
                    "ytcp-uploads-dialog #close-button button, ytcp-uploads-dialog #close-button"
                ).first
                if await up_close.count() > 0 and await up_close.is_visible():
                    await safe_click(up_close, timeout_ms=3000)
                    await page.wait_for_timeout(300)
            except Exception:
                pass

            # Strictly resolve ONLY the top-right '+ Create' dropdown button (NEVER #upload-icon!)
            create_btn = await resolve_first_locator(
                page,
                "studio_header_create_button",
                STUDIO_SELECTORS["studio_header_create_button"],
                stage="playlist_create",
                timeout_ms=5000,
            )
            await safe_click(create_btn, timeout_ms=5000)
            await page.wait_for_timeout(250)
            menu_item = await resolve_first_locator(
                page,
                "studio_new_playlist_menuitem",
                STUDIO_SELECTORS["studio_new_playlist_menuitem"],
                stage="playlist_create",
                timeout_ms=4500,
            )
            await safe_click(menu_item, timeout_ms=5000)

        title_loc = await resolve_first_locator(
            page,
            "studio_playlist_title_input",
            STUDIO_SELECTORS["studio_playlist_title_input"],
            stage="playlist_create",
            timeout_ms=6000,
        )
        target = await _resolve_editable_target(title_loc)
        tag = await target.evaluate("el => el.tagName.toLowerCase()")
        if tag in ("input", "textarea"):
            await safe_click(target, timeout_ms=4000)
            await target.fill(clean_title)
        else:
            # Genuine Chromium insert_text on Polymer/Lit contenteditable updates internal title state cleanly
            await safe_click(target, timeout_ms=4000)
            try:
                await target.press("Control+a")
                await target.press("Backspace")
            except Exception:
                pass
            await page.keyboard.insert_text(clean_title)
            cur_txt = (await target.inner_text()).strip()
            if cur_txt != clean_title:
                await _fill_editable(target, clean_title)

        try:
            await page.keyboard.type(" ")
            await page.keyboard.press("Backspace")
        except Exception:
            pass

        # Set visibility only when needed, strictly scoped to visibility control (never Default sort)
        try:
            vis_loc = await resolve_first_locator(
                page,
                "studio_playlist_visibility_select",
                STUDIO_SELECTORS["studio_playlist_visibility_select"],
                stage="playlist_create",
                timeout_ms=2000,
            )
            vis_tag = await vis_loc.evaluate("el => el.tagName.toLowerCase()")
            if vis_tag == "select":
                await vis_loc.select_option(value=clean_vis)
            else:
                cur_vis_txt = ((await vis_loc.inner_text()) or "").strip().lower()
                already_matches = (
                    (clean_vis == "public" and ("public" in cur_vis_txt or "公开" in cur_vis_txt or "公開" in cur_vis_txt))
                    or (clean_vis == "unlisted" and ("unlisted" in cur_vis_txt or "不公开" in cur_vis_txt or "不公開" in cur_vis_txt))
                    or (clean_vis == "private" and ("private" in cur_vis_txt or "私享" in cur_vis_txt or "私人" in cur_vis_txt))
                )
                if not already_matches:
                    await safe_click(vis_loc, timeout_ms=4000)
                    await page.wait_for_timeout(250)
                    vis_test_id = clean_vis.upper()
                    vis_labels = {
                        "public": ("Public", "公开", "公開"),
                        "unlisted": ("Unlisted", "不公开", "不公開"),
                        "private": ("Private", "私享", "私人"),
                    }[clean_vis]
                    label_sels = ", ".join(
                        f"tp-yt-paper-item:has-text('{lbl}'), ytcp-ve:has-text('{lbl}'), [role='option']:has-text('{lbl}')"
                        for lbl in vis_labels
                    )
                    opt_sel = f"tp-yt-paper-item[test-id='{vis_test_id}'], {label_sels}"
                    opt = page.locator(opt_sel).first
                    if await opt.count() > 0 and await opt.is_visible():
                        await safe_click(opt, timeout_ms=4000)
        except Exception:
            pass

        confirm_btn = await resolve_first_locator(
            page,
            "studio_playlist_create_confirm",
            STUDIO_SELECTORS["studio_playlist_create_confirm"],
            stage="playlist_create",
            timeout_ms=5000,
        )
        for _ in range(20):
            try:
                dis = await confirm_btn.evaluate(
                    """(el) => {
                        const host = el.closest("ytcp-button") || el;
                        const inner = host.querySelector("button") || el;
                        return (
                            host.disabled === true ||
                            host.hasAttribute("disabled") ||
                            host.getAttribute("aria-disabled") === "true" ||
                            inner.disabled === true ||
                            inner.hasAttribute("disabled") ||
                            inner.getAttribute("aria-disabled") === "true"
                        );
                    }"""
                )
                if not dis:
                    break
            except Exception:
                break
            await page.wait_for_timeout(200)
        await safe_click(confirm_btn, timeout_ms=6000)

    async def create_playlist(
        self,
        core_client: Any,
        browser_manager: BrowserManager,
        channel: dict[str, Any],
        *,
        title: str,
        visibility: str = "public",
        studio_url: str = "https://studio.youtube.com",
        headless: bool = False,
    ) -> PlaylistSyncResult:
        clean_title = (title or "").strip()
        if not clean_title:
            raise ValueError("Playlist title cannot be empty.")
        clean_vis = (visibility or "public").strip().lower()
        if clean_vis not in ("public", "unlisted", "private"):
            clean_vis = "public"

        page, cid, target_home, meta = await self._open_verified_studio_home(
            core_client,
            browser_manager,
            channel,
            studio_url=studio_url,
            headless=headless,
        )

        # On mock servers without top-bar '+ Create -> New playlist', open /playlists modal page
        if not self._is_real_studio_host(target_home) and not target_home.endswith(".html"):
            has_top_menu = await page.locator(
                "[data-testid='studio-new-playlist-menuitem'], #create-menu"
            ).count()
            direct_btn = page.locator("[data-testid='studio-new-playlist-button']").first
            direct_visible = await direct_btn.count() > 0 and await direct_btn.is_visible()
            if has_top_menu == 0 and not direct_visible:
                await self._navigate_to_playlists_view(page, target_home, cid)

        api_captured: list[dict[str, Any]] = []
        pending_tasks: set[asyncio.Task[Any]] = set()
        created_from_api: dict[str, Any] | None = None
        api_created_event = asyncio.Event()

        async def _parse_create_resp(resp: Any) -> None:
            nonlocal created_from_api
            try:
                url = str(getattr(resp, "url", "") or "")
                if "/youtubei/v1/" in url and int(getattr(resp, "status", 0) or 0) == 200:
                    data = await resp.json()
                    _extract_playlists_from_youtubei_json(data, api_captured)
                    is_create_endpoint = "/playlist/create" in url.lower()
                    pid = _extract_created_playlist_id(data) if (
                        is_create_endpoint or (isinstance(data, dict) and isinstance(data.get("playlistId"), str))
                    ) else None
                    if pid:
                        entry = {
                            "youtube_playlist_id": pid,
                            "title": clean_title,
                            "visibility": clean_vis,
                            "source": "studio_created",
                        }
                        api_captured.append(entry)
                        if created_from_api is None:
                            created_from_api = dict(entry)
                            api_created_event.set()
            except Exception:
                pass

        def _on_resp(resp: Any) -> None:
            try:
                t = asyncio.create_task(_parse_create_resp(resp))
                pending_tasks.add(t)
                t.add_done_callback(pending_tasks.discard)
            except Exception:
                pass

        async def _flush_pending_responses(timeout_sec: float = 2.0) -> None:
            if pending_tasks:
                try:
                    await asyncio.wait_for(
                        asyncio.gather(*list(pending_tasks), return_exceptions=True),
                        timeout=timeout_sec,
                    )
                except Exception:
                    pass

        page.on("response", _on_resp)
        observed: list[dict[str, Any]] = []
        prepend_only = False
        dialog_closed = True
        try:
            await self._submit_create_playlist_dialog(page, clean_title, clean_vis)

            # Wait briefly for authoritative youtubei/v1/playlist/create HTTP 200 confirmation
            try:
                await asyncio.wait_for(api_created_event.wait(), timeout=3.0)
            except asyncio.TimeoutError:
                pass
            await _flush_pending_responses(2.0)

            # Self-healing recovery ONLY when creation has NOT been confirmed by YouTube's backend yet.
            # If created_from_api is already set and Studio subsequently refreshes into 'Oops, something went wrong',
            # NEVER retry creation (which would duplicate or hang!).
            if created_from_api is None and await self._has_studio_oops_error(page):
                await page.goto(target_home, wait_until="domcontentloaded", timeout=20000)
                await StudioHomePage(page, cid).switch_channel_via_menu(
                    expected_channel_id=meta["expected_uc_id"],
                    expected_channel_name=meta["expected_name"],
                    expected_channel_handle=meta["expected_handle"],
                )
                await page.wait_for_timeout(500)
                await self._submit_create_playlist_dialog(page, clean_title, clean_vis)
                try:
                    await asyncio.wait_for(api_created_event.wait(), timeout=3.0)
                except asyncio.TimeoutError:
                    pass
                await _flush_pending_responses(2.0)
                if created_from_api is None and await self._has_studio_oops_error(page):
                    raise BrowserError(
                        "STUDIO_PLAYLIST_CREATE_ERROR",
                        "YouTube Studio returned 'Oops, something went wrong' while creating the playlist.",
                        channel_id=cid,
                    )

            async def _wait_for_title_row(wait_ms: int = 4000) -> bool:
                try:
                    await page.wait_for_function(
                        """(t) => {
                            const rows = document.querySelectorAll(
                                "[data-testid='studio-playlist-row'], ytcp-playlist-row, ytcp-video-row, ytcp-table-row, a[href*='list='], a[href*='/playlist/']"
                            );
                            return Array.from(rows).some(r => {
                                const dt = (r.getAttribute('data-playlist-title') || r.innerText || '').trim().toLowerCase();
                                return dt.includes(t.toLowerCase());
                            });
                        }""",
                        arg=clean_title,
                        timeout=wait_ms,
                    )
                    return True
                except Exception:
                    return False

            if created_from_api is not None:
                # Backend already confirmed creation with a real playlistId.
                # Avoid navigating/refreshing into a potential post-create Studio 'Oops' screen!
                if not await self._has_studio_oops_error(page) and await self._has_visible_playlists_surface(page):
                    await _wait_for_title_row(2000)
                    if not await self._has_studio_oops_error(page):
                        observed = await self._read_playlists_from_dom(page, api_captured=api_captured)
                has_created = any(
                    str(p.get("title") or "").strip().lower() == clean_title.lower()
                    for p in observed
                )
                if not has_created:
                    # Persist immediately at top of cached list without risking a broken refresh
                    observed = [dict(created_from_api)]
                    prepend_only = True
            else:
                # Wait for creation dialog to close cleanly (e.g., mock servers or non-youtubei flow)
                try:
                    dlg = page.locator(
                        "ytcp-playlist-creation-dialog, tp-yt-paper-dialog:has-text('Create a new playlist')"
                    ).first
                    if await dlg.count() > 0 and await dlg.is_visible():
                        await dlg.wait_for(state="hidden", timeout=8000)
                except Exception:
                    dialog_closed = False

                await _flush_pending_responses(1.5)
                if created_from_api is not None:
                    observed = [dict(created_from_api)]
                    prepend_only = True
                else:
                    found = await _wait_for_title_row(3000)
                    if not found:
                        await self._navigate_to_playlists_view(page, target_home, cid)
                        found = await _wait_for_title_row(5000)
                    observed = await self._read_playlists_from_dom(page, api_captured=api_captured)
        finally:
            try:
                page.remove_listener("response", _on_resp)
            except Exception:
                pass

        created_entry = next(
            (p for p in observed if p["title"].strip().lower() == clean_title.lower()),
            None,
        )
        if created_entry is None and created_from_api is not None:
            created_entry = dict(created_from_api)
            observed = [created_entry]
            prepend_only = True
        elif created_entry is None and dialog_closed and self._is_real_studio_host(target_home) and api_captured:
            created_entry = next(
                (p for p in api_captured if p["title"].strip().lower() == clean_title.lower()),
                None,
            )
            if created_entry:
                observed = [dict(created_entry)]
                prepend_only = True

        if created_entry is None:
            raise BrowserError(
                "PLAYLIST_CREATE_UNVERIFIED",
                f"Playlist '{clean_title}' creation could not be confirmed in YouTube Studio DOM.",
                channel_id=cid,
            )

        created_entry["source"] = "studio_created"
        if not prepend_only:
            for idx, item in enumerate(observed):
                item["sort_order"] = idx
        res = core_client.call(
            "UPSERT_CHANNEL_PLAYLISTS",
            {
                "channel_id": cid,
                "playlists": observed,
                "replace_synced": False,
                "prepend": prepend_only,
            },
        )
        saved_list = list(res.get("playlists") or [])
        saved_created = next(
            (p for p in saved_list if str(p.get("title", "")).strip().lower() == clean_title.lower()),
            created_entry,
        )
        return PlaylistSyncResult(
            channel_id=cid,
            playlists=saved_list,
            created_playlist=saved_created,
            message=f"Created playlist '{clean_title}' in YouTube Studio and saved to local cache.",
        )
