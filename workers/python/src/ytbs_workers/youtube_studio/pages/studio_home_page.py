"""YouTube Studio Home Page object: identity extraction and upload entry point."""

from __future__ import annotations

import json
import re
import urllib.request
from typing import Any
from urllib.parse import urlparse

from .base_page import BaseStudioPage
from ..selectors import STUDIO_SELECTORS, resolve_first_locator

_CHANNEL_ID_RE = re.compile(r"/channel/(UC[a-zA-Z0-9_-]{10,})")
_HANDLE_RE = re.compile(r"youtube\.com/(@[A-Za-z0-9._-]+)", re.IGNORECASE)
_COMPACT_NUM_RE = re.compile(
    r"(\d{1,3}(?:[,\s\u00a0\u202f]\d{3})+|\d+(?:\.\d+)?)\s*([KMBTkmbt万亿千萬億])?",
)
_YT_INITIAL_DATA_RE = re.compile(
    r"(?:var\s+ytInitialData|window\[\"ytInitialData\"\]|window\.ytInitialData)\s*=\s*(\{.*?\})\s*;",
    re.DOTALL,
)


def parse_compact_metric(text: str | None) -> int | None:
    """Parse localized subscriber/view/video count strings into an integer, or None if unparseable."""
    if not text:
        return None
    raw = str(text).replace("\u00a0", " ").replace("\u202f", " ").strip()
    if not raw or raw in ("—", "-", "--"):
        return None
    low = raw.lower()
    if (
        "no subscriber" in low
        or "no video" in low
        or "no view" in low
        or "暂无订阅" in raw
        or "没有订阅" in raw
        or "暂无视频" in raw
        or "没有视频" in raw
        or "暂无观看" in raw
        or "沒有訂閱" in raw
        or "沒有影片" in raw
    ):
        return 0
    m = _COMPACT_NUM_RE.search(raw)
    if not m:
        return None
    num_str = m.group(1).replace(",", "").replace(" ", "")
    suffix = (m.group(2) or "").lower()
    try:
        val = float(num_str)
    except ValueError:
        return None
    mult_map = {
        "": 1.0,
        "k": 1_000.0,
        "千": 1_000.0,
        "万": 10_000.0,
        "萬": 10_000.0,
        "m": 1_000_000.0,
        "亿": 100_000_000.0,
        "億": 100_000_000.0,
        "b": 1_000_000_000.0,
        "t": 1_000_000_000_000.0,
    }
    mult = mult_map.get(suffix, 1.0)
    result = int(round(val * mult))
    return result if result >= 0 else None


def build_public_channel_about_url(
    *,
    channel_id: str | None = None,
    channel_handle: str | None = None,
    channel_url: str | None = None,
) -> str | None:
    """Build the canonical public YouTube channel /about URL when possible."""
    cid = (channel_id or "").strip()
    if cid.startswith("UC") and len(cid) >= 12:
        return f"https://www.youtube.com/channel/{cid}/about"
    raw_url = (channel_url or "").strip()
    if raw_url:
        m_cid = _CHANNEL_ID_RE.search(raw_url)
        if m_cid:
            return f"https://www.youtube.com/channel/{m_cid.group(1)}/about"
    handle = (channel_handle or "").strip()
    if handle:
        h = handle if handle.startswith("@") else f"@{handle}"
        return f"https://www.youtube.com/{h}/about"
    if raw_url.startswith("@"):
        return f"https://www.youtube.com/{raw_url}/about"
    if raw_url:
        parsed = urlparse(raw_url)
        host = (parsed.hostname or "").lower()
        if host in ("youtube.com", "www.youtube.com", "m.youtube.com"):
            m_h = _HANDLE_RE.search(raw_url)
            if m_h:
                return f"https://www.youtube.com/{m_h.group(1)}/about"
            path = parsed.path.rstrip("/")
            if path.endswith("/about"):
                return f"https://www.youtube.com{path}"
            if path.startswith(("/channel/", "/@", "/c/", "/user/")):
                return f"https://www.youtube.com{path}/about"
    return None


def _runs_or_simple_text(node: Any) -> str | None:
    if isinstance(node, str):
        return node.strip() or None
    if isinstance(node, dict):
        if isinstance(node.get("simpleText"), str):
            return node["simpleText"].strip() or None
        if isinstance(node.get("content"), str):
            return node["content"].strip() or None
        runs = node.get("runs")
        if isinstance(runs, list):
            joined = "".join(str(r.get("text") or "") for r in runs if isinstance(r, dict)).strip()
            return joined or None
    return None


def _iter_dicts(obj: Any):
    """Iterative DFS yielding every dict inside a parsed JSON tree without hitting recursion limits."""
    stack = [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            yield cur
            for v in cur.values():
                if isinstance(v, (dict, list)):
                    stack.append(v)
        elif isinstance(cur, list):
            for item in cur:
                if isinstance(item, (dict, list)):
                    stack.append(item)


def extract_yt_initial_data_from_html(html: str) -> dict[str, Any] | None:
    """Extract the embedded `ytInitialData` JSON object from a public YouTube channel HTML page."""
    if not html:
        return None
    m = _YT_INITIAL_DATA_RE.search(html)
    if m:
        try:
            data = json.loads(m.group(1))
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
    # Brace-balanced fallback when `ytInitialData` contains inline semicolons inside strings
    for marker in ("var ytInitialData = ", 'window["ytInitialData"] = ', "window.ytInitialData = "):
        idx = html.find(marker)
        if idx < 0:
            continue
        start = html.find("{", idx + len(marker))
        if start < 0:
            continue
        try:
            decoder = json.JSONDecoder()
            obj, _end = decoder.raw_decode(html, start)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    return None


def extract_channel_metadata_from_yt_initial_data(data: dict[str, Any] | None) -> dict[str, Any]:
    """Parse avatar, subscriber_count, video_count, total_views, and description from `ytInitialData`."""
    out: dict[str, Any] = {
        "avatar_url": None,
        "subscriber_count": None,
        "video_count": None,
        "total_views": None,
        "channel_description": None,
    }
    if not isinstance(data, dict):
        return out

    def _classify_metric_text(txt: str) -> None:
        low = txt.lower()
        if out["subscriber_count"] is None and ("subscriber" in low or "订阅" in txt or "訂閱" in txt):
            out["subscriber_count"] = parse_compact_metric(txt)
        elif out["video_count"] is None and ("video" in low or "视频" in txt or "影片" in txt):
            out["video_count"] = parse_compact_metric(txt)
        elif out["total_views"] is None and ("view" in low or "观看" in txt or "觀看" in txt):
            out["total_views"] = parse_compact_metric(txt)

    about_desc: str | None = None
    fallback_desc: str | None = None

    for node in _iter_dicts(data):
        # 1. Modern YouTube /about panel schema (2024-2026): aboutChannelViewModel
        about_vm = node.get("aboutChannelViewModel")
        if isinstance(about_vm, dict):
            if out["subscriber_count"] is None:
                out["subscriber_count"] = parse_compact_metric(_runs_or_simple_text(about_vm.get("subscriberCountText")))
            if out["video_count"] is None:
                out["video_count"] = parse_compact_metric(_runs_or_simple_text(about_vm.get("videoCountText")))
            if out["total_views"] is None:
                out["total_views"] = parse_compact_metric(_runs_or_simple_text(about_vm.get("viewCountText")))
            if about_desc is None:
                desc = _runs_or_simple_text(about_vm.get("description"))
                if desc:
                    about_desc = desc[:2000]

        # 2. channelMetadataRenderer (always present on public channel pages)
        meta_r = node.get("channelMetadataRenderer")
        if isinstance(meta_r, dict):
            if fallback_desc is None:
                desc = _runs_or_simple_text(meta_r.get("description"))
                if desc:
                    fallback_desc = desc[:2000]
            if out["avatar_url"] is None:
                thumbs = (meta_r.get("avatar") or {}).get("thumbnails") if isinstance(meta_r.get("avatar"), dict) else None
                if isinstance(thumbs, list) and thumbs:
                    best = thumbs[-1]
                    u = str(best.get("url") or "").strip() if isinstance(best, dict) else ""
                    if u.startswith(("http://", "https://")):
                        out["avatar_url"] = u

        # 3. Legacy/hybrid c4TabbedHeaderRenderer
        c4 = node.get("c4TabbedHeaderRenderer")
        if isinstance(c4, dict):
            if out["subscriber_count"] is None:
                out["subscriber_count"] = parse_compact_metric(_runs_or_simple_text(c4.get("subscriberCountText")))
            if out["video_count"] is None:
                out["video_count"] = parse_compact_metric(_runs_or_simple_text(c4.get("videosCountText")))

        # 4. Modern pageHeaderViewModel -> contentMetadataViewModel rows
        cm_vm = node.get("contentMetadataViewModel")
        if isinstance(cm_vm, dict):
            rows = cm_vm.get("metadataRows")
            if isinstance(rows, list):
                for row in rows:
                    parts = row.get("metadataParts") if isinstance(row, dict) else None
                    if not isinstance(parts, list):
                        continue
                    for part in parts:
                        txt = _runs_or_simple_text(part.get("text")) if isinstance(part, dict) else None
                        if txt:
                            _classify_metric_text(txt)

        # 5. microformatDataRenderer fallback for avatar/description
        mf = node.get("microformatDataRenderer")
        if isinstance(mf, dict):
            if fallback_desc is None:
                desc = _runs_or_simple_text(mf.get("description"))
                if desc:
                    fallback_desc = desc[:2000]
            if out["avatar_url"] is None:
                thumbs = (mf.get("thumbnail") or {}).get("thumbnails") if isinstance(mf.get("thumbnail"), dict) else None
                if isinstance(thumbs, list) and thumbs:
                    best = thumbs[-1]
                    u = str(best.get("url") or "").strip() if isinstance(best, dict) else ""
                    if u.startswith(("http://", "https://")):
                        out["avatar_url"] = u

    out["channel_description"] = about_desc or fallback_desc
    return out


def merge_channel_metadata(primary: dict[str, Any], fallback: dict[str, Any]) -> dict[str, Any]:
    """Fill only missing (None) metadata fields in `primary` using `fallback`."""
    merged = dict(primary)
    for key in ("avatar_url", "subscriber_count", "video_count", "total_views", "channel_description"):
        if merged.get(key) is None and fallback.get(key) is not None:
            merged[key] = fallback[key]
    return merged


def fetch_public_channel_metadata_http(about_url: str, timeout: float = 10.0) -> dict[str, Any]:
    """Best-effort HTTP fetch of public YouTube channel /about metadata (no cookies, no challenge bypass)."""
    empty: dict[str, Any] = {
        "avatar_url": None,
        "subscriber_count": None,
        "video_count": None,
        "total_views": None,
        "channel_description": None,
    }
    if not about_url or not about_url.startswith(("http://", "https://")):
        return empty
    parsed = urlparse(about_url)
    host = (parsed.hostname or "").lower()
    if host not in ("youtube.com", "www.youtube.com", "m.youtube.com"):
        return empty
    try:
        req = urllib.request.Request(
            about_url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                ),
                "Accept-Language": "en-US,en;q=0.9",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            raw_bytes = resp.read(4 * 1024 * 1024)
        html = raw_bytes.decode("utf-8", errors="ignore")
        # Respect consent/bot walls silently without trying to bypass anything
        if "consent.youtube.com" in html[:2000] and "ytInitialData" not in html:
            return empty
        data = extract_yt_initial_data_from_html(html)
        if not data:
            return empty
        return extract_channel_metadata_from_yt_initial_data(data)
    except Exception:
        return empty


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

    async def read_observable_channel_metadata(self) -> dict[str, Any]:
        """Best-effort extraction of visible Studio channel avatar URL and public counters.

        Never touches cookies/credentials and never raises so identity verification stays reliable.
        """
        raw: dict[str, Any] = {}
        try:
            raw = await self.page.evaluate(
                """() => {
                    const out = {
                        avatar_url: null,
                        subscriber_text: null,
                        video_text: null,
                        views_text: null,
                        description: null,
                    };
                    const pickAttr = (selectors, attr) => {
                        for (const sel of selectors) {
                            const el = document.querySelector(sel);
                            if (!el) continue;
                            const v = (attr ? el.getAttribute(attr) : (el.innerText || el.textContent)) || "";
                            const trimmed = String(v).trim();
                            if (trimmed) return trimmed;
                        }
                        return null;
                    };

                    // 1. Avatar URL
                    const avatarSrc = pickAttr([
                        "[data-ytbs-channel-avatar]",
                        "ytcp-navigation-drawer #entity-image img",
                        "ytcp-navigation-drawer img#img",
                        "#entity-image img",
                        "ytcp-header button#avatar-btn img",
                        "ytcp-header img#img",
                    ], "src");
                    if (avatarSrc && /^https?:\\/\\//i.test(avatarSrc)) {
                        out.avatar_url = avatarSrc;
                    }

                    // 2. Explicit test/data attributes (mock Studio parity)
                    out.subscriber_text = pickAttr(["[data-ytbs-subscriber-count]"], "data-ytbs-subscriber-count")
                        || pickAttr(["[data-ytbs-subscriber-count]"], null);
                    out.video_text = pickAttr(["[data-ytbs-video-count]"], "data-ytbs-video-count")
                        || pickAttr(["[data-ytbs-video-count]"], null);
                    out.views_text = pickAttr(["[data-ytbs-total-views]"], "data-ytbs-total-views")
                        || pickAttr(["[data-ytbs-total-views]"], null);
                    out.description = pickAttr(["[data-ytbs-channel-description]"], "data-ytbs-channel-description")
                        || pickAttr(["[data-ytbs-channel-description]"], null);

                    // 3. YouTube Studio dashboard analytics card fallbacks
                    if (!out.subscriber_text) {
                        const subNodes = document.querySelectorAll(
                            "yta-latest-activity-card .metric-value, " +
                            "ytcp-channel-analytics-summary-card .metric-value, " +
                            ".metric-value-big"
                        );
                        for (const node of subNodes) {
                            const txt = (node.innerText || node.textContent || "").trim();
                            if (txt) {
                                out.subscriber_text = txt;
                                break;
                            }
                        }
                    }

                    // 4. Label-based scan across summary rows (EN / ZH)
                    const rows = document.querySelectorAll(
                        "yta-channel-analytics-summary-card .metric-row, " +
                        "ytcp-channel-analytics-summary-card .metric-row, " +
                        ".summary-table-row, [class*='metric']"
                    );
                    for (const row of rows) {
                        const txt = (row.innerText || row.textContent || "").replace(/\\s+/g, " ").trim();
                        if (!txt) continue;
                        const low = txt.toLowerCase();
                        if (!out.subscriber_text && (low.includes("current subscribers") || txt.includes("当前订阅") || txt.includes("訂閱人數"))) {
                            out.subscriber_text = txt;
                        }
                        if (!out.views_text && (low.includes("total views") || low.includes("lifetime views") || (low.includes("views") && !low.includes("last 28")) || txt.includes("总观看次数"))) {
                            out.views_text = txt;
                        }
                        if (!out.video_text && (low.includes("total videos") || txt.includes("视频总数"))) {
                            out.video_text = txt;
                        }
                    }
                    return out;
                }"""
            )
        except Exception:
            return {
                "avatar_url": None,
                "subscriber_count": None,
                "video_count": None,
                "total_views": None,
                "channel_description": None,
            }

        avatar_url = str(raw.get("avatar_url") or "").strip() or None
        if avatar_url and not avatar_url.startswith(("http://", "https://")):
            avatar_url = None
        desc = str(raw.get("description") or "").strip() or None
        if desc and len(desc) > 2000:
            desc = desc[:2000]
        return {
            "avatar_url": avatar_url,
            "subscriber_count": parse_compact_metric(raw.get("subscriber_text")),
            "video_count": parse_compact_metric(raw.get("video_text")),
            "total_views": parse_compact_metric(raw.get("views_text")),
            "channel_description": desc,
        }

    async def read_public_channel_about_metadata(self, about_url: str) -> dict[str, Any]:
        """Open a lightweight temporary tab on the existing browser context to read public channel /about stats."""
        empty: dict[str, Any] = {
            "avatar_url": None,
            "subscriber_count": None,
            "video_count": None,
            "total_views": None,
            "channel_description": None,
        }
        if not about_url or not about_url.startswith(("http://", "https://")):
            return empty
        parsed = urlparse(about_url)
        host = (parsed.hostname or "").lower()
        if host not in ("youtube.com", "www.youtube.com", "m.youtube.com"):
            return empty
        context = getattr(self.page, "context", None)
        if context is None or not hasattr(context, "new_page"):
            return empty
        temp_page = None
        try:
            temp_page = await context.new_page()
            await temp_page.goto(about_url, wait_until="domcontentloaded", timeout=20000)
            cur_url = str(getattr(temp_page, "url", "") or "").lower()
            if "consent.youtube." in cur_url or "accounts.google." in cur_url:
                return empty
            data = await temp_page.evaluate(
                "() => (window.ytInitialData && typeof window.ytInitialData === 'object') ? window.ytInitialData : null"
            )
            if isinstance(data, dict):
                return extract_channel_metadata_from_yt_initial_data(data)
            html = await temp_page.content()
            parsed_data = extract_yt_initial_data_from_html(html)
            if parsed_data:
                return extract_channel_metadata_from_yt_initial_data(parsed_data)
            return empty
        except Exception:
            return empty
        finally:
            if temp_page is not None:
                try:
                    await temp_page.close()
                except Exception:
                    pass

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
