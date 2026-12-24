"""YouTube Studio Video Details, Video Elements, Checks, Visibility, and Content Page Objects."""

from __future__ import annotations

from datetime import date, datetime
import logging
from pathlib import Path
import re
from typing import Any

from ytbs_workers.browser import BrowserError

from .base_page import BaseStudioPage, ensure_page_active, wait_for_render_frame
from .upload_page import extract_youtube_video_id

logger = logging.getLogger(__name__)


class VideoDetailsPage(BaseStudioPage):
    async def set_title(self, title: str) -> None:
        loc = await self.find("title_input", stage="details_saving", timeout_ms=5000)
        await _fill_editable(loc, title)

    async def read_title(self) -> str:
        loc = await self.find("title_input", stage="verifying", timeout_ms=3000)
        return await _read_editable(loc)

    async def set_description(self, description: str) -> None:
        loc = await self.find("description_input", stage="details_saving", timeout_ms=5000)
        await _fill_editable(loc, description)

    async def read_description(self) -> str:
        loc = await self.find("description_input", stage="verifying", timeout_ms=3000)
        return await _read_editable(loc)

    async def _ensure_show_more_expanded(self) -> None:
        """Expand the Details 'Show more' collapsible section if it is not already open."""
        try:
            tags_probe = self.page.locator(
                "[data-testid='video-tags-input'], ytcp-form-input-container#tags-container, "
                "#language-input, ytcp-altered-content-select"
            ).first
            if await tags_probe.count() > 0 and await tags_probe.is_visible():
                return
        except Exception:
            pass
        try:
            show_more = await self.find("show_more_button", stage="details_saving", timeout_ms=2500)
            await self.safe_click(show_more, timeout_ms=5000)
            await wait_for_render_frame(self.page, frames=2, min_ms=150, timeout_ms=1200)
        except Exception:
            pass

    async def set_audience(self, audience_setting: str) -> None:
        key = (
            "audience_made_for_kids"
            if audience_setting == "made_for_kids"
            else ("audience_not_made_for_kids" if audience_setting == "not_made_for_kids" else "")
        )
        if not key:
            return

        # If channel defaults already match target audience and radio is collapsed or already checked, skip safely
        try:
            already_ok = await self.page.evaluate(
                """(want) => {
                    const targetSel = want === "made_for_kids"
                        ? "[data-testid='audience-made-for-kids'], [name='VIDEO_MADE_FOR_KIDS_MFK']"
                        : "[data-testid='audience-not-made-for-kids'], [name='VIDEO_MADE_FOR_KIDS_NOT_MFK']";
                    const rb = document.querySelector(targetSel);
                    if (rb && (rb.checked === true || rb.getAttribute("aria-checked") === "true" || rb.hasAttribute("checked"))) {
                        return true;
                    }
                    const audRoot = document.querySelector("ytcp-video-metadata-audience, #audience");
                    if (audRoot) {
                        const txt = (audRoot.innerText || "").toLowerCase();
                        if (want === "not_made_for_kids" && (
                            txt.includes("this video is set to not 'made for kids'") ||
                            txt.includes("set to not 'made for kids'") ||
                            txt.includes("此视频未面向儿童")
                        )) {
                            return !rb || (rb.getBoundingClientRect().width === 0);
                        }
                        if (want === "made_for_kids" && (
                            txt.includes("this video is set to 'made for kids'") ||
                            txt.includes("此视频面向儿童")
                        ) && !txt.includes("not 'made for kids'")) {
                            return !rb || (rb.getBoundingClientRect().width === 0);
                        }
                    }
                    return false;
                }""",
                audience_setting,
            )
            if already_ok:
                return
        except Exception:
            pass

        loc = await self.find(key, stage="details_saving", timeout_ms=4000)
        await self.safe_click(loc, timeout_ms=6000)
        try:
            tag = await loc.evaluate("el => el.tagName.toLowerCase()")
            if "radio-button" in tag and ((await loc.get_attribute("aria-checked")) or "").lower() != "true":
                inner = loc.locator("#radioContainer, #offRadio").first
                if await inner.count() > 0:
                    await self.safe_click(inner, timeout_ms=4000)
        except Exception:
            pass

    async def set_altered_content(self, altered_content: str) -> str:
        """Optionally select YouTube Studio's Altered Content ('yes' | 'no' | 'unset') disclosure."""
        val = (altered_content or "unset").strip().lower()
        if val not in ("yes", "no"):
            return "unset"
        key = "altered_content_yes" if val == "yes" else "altered_content_no"
        await self._ensure_show_more_expanded()
        try:
            loc = await self.find(key, stage="details_saving", timeout_ms=2500)
        except Exception:
            logger.info("Altered Content selector not visible in current YouTube Studio Details view; skipping.")
            return "not_present"
        try:
            await loc.scroll_into_view_if_needed()
        except Exception:
            pass
        await self.safe_click(loc, timeout_ms=5000)
        return val

    async def set_video_language(self, language_code_or_name: str) -> bool:
        """Set Video Language under Details -> Show more so Subtitles -> Add is unlocked."""
        raw = (language_code_or_name or "").strip().lower()
        lang_aliases: dict[str, list[str]] = {
            "": ["English", "英语", "英文", "英語"],
            "en": ["English", "英语", "英文", "英語"],
            "zh": ["Chinese (Simplified)", "Chinese", "中文（简体）", "中文 (简体)", "简体中文", "中文"],
            "zh-cn": ["Chinese (Simplified)", "Chinese", "中文（简体）", "中文 (简体)", "简体中文", "中文"],
            "zh-tw": ["Chinese (Traditional)", "Chinese", "中文（繁體）", "中文 (繁體)", "繁体中文", "中文"],
            "ms": ["Malay", "马来语", "馬來語", "Bahasa Melayu"],
            "es": ["Spanish", "西班牙语", "西班牙語"],
            "ja": ["Japanese", "日语", "日語"],
            "ko": ["Korean", "韩语", "韓語"],
            "fr": ["French", "法语", "法語"],
            "de": ["German", "德语", "德語"],
            "id": ["Indonesian", "印尼语", "印尼語"],
            "th": ["Thai", "泰语", "泰語"],
            "vi": ["Vietnamese", "越南语", "越南語"],
        }
        candidates = lang_aliases.get(raw) or [language_code_or_name.strip(), "English"]
        await self._ensure_show_more_expanded()
        try:
            trg = await self.find("video_language_dropdown", stage="details_saving", timeout_ms=3000)
        except Exception:
            return False

        try:
            await trg.scroll_into_view_if_needed()
        except Exception:
            pass

        try:
            tag = await trg.evaluate("el => el.tagName.toLowerCase()")
            if tag == "select":
                for cand in ([raw] if raw else []) + candidates:
                    if not cand:
                        continue
                    try:
                        await trg.select_option(value=cand)
                        return True
                    except Exception:
                        try:
                            await trg.select_option(label=cand)
                            return True
                        except Exception:
                            continue
                return False

            cur_txt = ((await trg.inner_text()) or "").strip().lower()
            if any(c.lower() in cur_txt for c in candidates):
                return True

            await self.safe_click(trg, timeout_ms=4000)
            await wait_for_render_frame(self.page, frames=2, min_ms=150, timeout_ms=1200)
            picked = await self.page.evaluate(
                """(cands) => {
                    document.querySelectorAll('[data-ytbs-vlang-pick]').forEach(el => el.removeAttribute('data-ytbs-vlang-pick'));
                    const lowCands = (cands || []).map(c => String(c || '').trim().toLowerCase()).filter(Boolean);
                    const opts = document.querySelectorAll(
                        "tp-yt-paper-dialog tp-yt-paper-item, tp-yt-iron-dropdown tp-yt-paper-item, " +
                        "ytcp-text-menu tp-yt-paper-item, [role='listbox'] [role='option'], [role='menu'] [role='menuitem']"
                    );
                    const visibleOpts = [];
                    for (const el of opts) {
                        const r = el.getBoundingClientRect();
                        const cs = window.getComputedStyle(el);
                        if (r.width === 0 || r.height === 0 || cs.display === 'none' || cs.visibility === 'hidden') continue;
                        const txt = (el.innerText || el.textContent || '').trim();
                        if (!txt) continue;
                        visibleOpts.push({ el, low: txt.toLowerCase() });
                    }
                    for (const cand of lowCands) {
                        const exact = visibleOpts.find(o => o.low === cand);
                        if (exact) { exact.el.setAttribute('data-ytbs-vlang-pick', '1'); return true; }
                    }
                    for (const cand of lowCands) {
                        const partial = visibleOpts.find(o => o.low.includes(cand));
                        if (partial) { partial.el.setAttribute('data-ytbs-vlang-pick', '1'); return true; }
                    }
                    return false;
                }""",
                candidates,
            )
            if picked:
                opt_loc = self.page.locator("[data-ytbs-vlang-pick='1']").first
                await opt_loc.scroll_into_view_if_needed()
                await self.safe_click(opt_loc, timeout_ms=4000)
                await wait_for_render_frame(self.page, frames=2, min_ms=150, timeout_ms=1200)
                try:
                    await self.page.evaluate(
                        "() => document.querySelectorAll('[data-ytbs-vlang-pick]').forEach(el => el.removeAttribute('data-ytbs-vlang-pick'))"
                    )
                except Exception:
                    pass
                return True
        except Exception:
            pass
        return False

    async def set_tags(self, tags: list[str]) -> None:
        cleaned = [str(t).strip() for t in tags if str(t).strip()]
        if not cleaned:
            return

        # In YouTube Studio, Tags are inside the collapsible "Show more" section.
        loc = None
        try:
            loc = await self.find("tags_input", stage="details_saving", timeout_ms=1000)
        except Exception:
            await self._ensure_show_more_expanded()
            loc = await self.find("tags_input", stage="details_saving", timeout_ms=4000)

        try:
            await loc.scroll_into_view_if_needed()
        except Exception:
            pass

        target = await _resolve_editable_target(loc)
        is_chip_bar = await target.evaluate(
            "el => !!el.closest('ytcp-chip-bar, ytcp-form-input-container#tags-container')"
        )
        if is_chip_bar:
            await self.safe_click(target, timeout_ms=5000)
            for tag in cleaned:
                await target.fill(tag)
                await target.press("Enter")
        else:
            await _fill_editable(target, ", ".join(cleaned))

    async def _wait_for_playlist_dialog_loaded(
        self,
        dialog: Any,
        *,
        timeout_ms: int = 8000,
    ) -> None:
        """Wait until the visible playlist dialog finishes loading rows or shows an explicit empty state.

        Never treat the always-present 'New playlist' footer button as proof that playlist rows loaded!
        """
        deadline_iters = max(1, timeout_ms // 200)
        for _ in range(deadline_iters):
            try:
                ready = await dialog.evaluate(
                    """(dlg) => {
                        const root = dlg.closest ? (dlg.closest("ytcp-playlist-dialog") || dlg) : dlg;
                        const rect = root.getBoundingClientRect();
                        if (rect.width === 0 && rect.height === 0) return false;
                        const spinners = root.querySelectorAll(
                            "tp-yt-paper-spinner-lite[active], ytcp-spinner[active], [role='progressbar']"
                        );
                        for (const sp of spinners) {
                            const sr = sp.getBoundingClientRect();
                            if (sr.width > 0 && sr.height > 0) return false;
                        }
                        const items = root.querySelectorAll(
                            "label.ytcp-checkbox-label, label.checkbox-label, ytcp-checkbox-lit, tp-yt-paper-checkbox, #playlists-list li, [role='checkbox']"
                        );
                        for (const it of items) {
                            const ir = it.getBoundingClientRect();
                            if (ir.width > 0 && ir.height > 0) return true;
                        }
                        const txt = (root.innerText || "").toLowerCase();
                        return (
                            txt.includes("no playlists") ||
                            txt.includes("no playlist") ||
                            txt.includes("no results") ||
                            txt.includes("you haven't created") ||
                            txt.includes("没有播放列表") ||
                            txt.includes("找不到") ||
                            txt.includes("无结果")
                        );
                    }"""
                )
                if ready:
                    await self.page.wait_for_timeout(150)
                    return
            except Exception:
                pass
            await self.page.wait_for_timeout(200)

    async def _check_playlist_in_dialog(
        self,
        dialog: Any,
        clean_name: str,
        *,
        playlist_id: str | None = None,
    ) -> bool:
        """Locate playlist row by ID or title inside the visible playlist dialog and check it via Playwright click."""
        try:
            probe = await dialog.evaluate(
                """(dlg, [targetTitle, targetId]) => {
                    document.querySelectorAll("[data-ytbs-pl-pick]").forEach(el => el.removeAttribute("data-ytbs-pl-pick"));

                    const root = (dlg && dlg.closest) ? (dlg.closest("ytcp-playlist-dialog") || dlg) : dlg;
                    if (!root) return "no_dialog";
                    const rootRect = root.getBoundingClientRect();
                    if (rootRect.width === 0 && rootRect.height === 0) return "no_dialog";

                    function normExact(s) {
                        return (s || "")
                            .replace(/[\\u200b-\\u200d\\ufeff]/g, "")
                            .replace(/\\u00a0/g, " ")
                            .normalize("NFC")
                            .replace(/\\s+/g, " ")
                            .trim()
                            .toLowerCase();
                    }
                    function normLoose(s) {
                        return normExact(s).replace(/[\\u2010-\\u2015\\u2212\\uff0d]/g, "-");
                    }

                    const wantExact = normExact(targetTitle);
                    const wantLoose = normLoose(targetTitle);
                    const wantId = (targetId || "").trim();
                    if (!wantExact && !wantId) return "empty";

                    function isRowChecked(el) {
                        if (el.checked === true || el.getAttribute("aria-checked") === "true" || el.hasAttribute("checked")) {
                            return true;
                        }
                        return !!el.querySelector(
                            "#checkbox[aria-checked='true'], ytcp-checkbox-lit[aria-checked='true'], tp-yt-paper-checkbox[aria-checked='true'], [role='checkbox'][aria-checked='true'], input[type='checkbox']:checked"
                        );
                    }

                    const seenRows = new Set();
                    const candidates = [];
                    const rawNodes = root.querySelectorAll(
                        "label.ytcp-checkbox-label, label.checkbox-label, #playlists-list li, li, tp-yt-paper-checkbox, ytcp-checkbox-lit, [role='checkbox']"
                    );
                    for (const node of rawNodes) {
                        let row = node;
                        if (node.matches("ytcp-checkbox-lit, [role='checkbox']")) {
                            row = node.closest("label.ytcp-checkbox-label, label.checkbox-label, li, .checkbox-container, ytcp-ve") || node;
                        }
                        if (seenRows.has(row)) continue;
                        seenRows.add(row);
                        candidates.push(row);
                    }

                    let matchedRow = null;
                    // Pass 1: exact YouTube playlist ID on ytcp-checkbox-lit[test-id='PL...']
                    if (wantId) {
                        for (const row of candidates) {
                            const rect = row.getBoundingClientRect();
                            if (rect.width === 0 && rect.height === 0) continue;
                            const lit = row.matches("ytcp-checkbox-lit") ? row : row.querySelector("ytcp-checkbox-lit");
                            if (lit && (lit.getAttribute("test-id") || "").trim() === wantId) {
                                matchedRow = row;
                                break;
                            }
                        }
                    }

                    // Pass 2: exact normalized title match, then dash-normalized match
                    if (!matchedRow && wantExact) {
                        for (const loosePass of [false, true]) {
                            for (const row of candidates) {
                                const rect = row.getBoundingClientRect();
                                if (rect.width === 0 && rect.height === 0) continue;
                                const labelEl =
                                    row.querySelector("span.checkbox-label, span.label, .playlist-label, #label, [id^='checkbox-label-'], label") ||
                                    row;
                                const rawText = (labelEl.innerText || labelEl.textContent || row.innerText || row.textContent || "").trim();
                                if (!rawText) continue;
                                const firstLine = rawText.split(/\\r?\\n/).map(s => s.trim()).filter(Boolean)[0] || rawText;
                                const ok = loosePass
                                    ? (normLoose(firstLine) === wantLoose || normLoose(rawText) === wantLoose)
                                    : (normExact(firstLine) === wantExact || normExact(rawText) === wantExact);
                                if (ok) {
                                    matchedRow = row;
                                    break;
                                }
                            }
                            if (matchedRow) break;
                        }
                    }

                    if (!matchedRow) return "not_found";
                    if (isRowChecked(matchedRow)) return "already_checked";

                    // Keep row inside dialog's internal scroll box without scrolling the outer page
                    const scroller = matchedRow.closest("tp-yt-iron-list, #playlists-list, .playlists-list, .dialog-content, #dialog-content");
                    if (scroller) {
                        const sr = scroller.getBoundingClientRect();
                        const rr = matchedRow.getBoundingClientRect();
                        if (rr.bottom > sr.bottom) {
                            scroller.scrollTop += (rr.bottom - sr.bottom) + 16;
                        } else if (rr.top < sr.top) {
                            scroller.scrollTop = Math.max(0, scroller.scrollTop - (sr.top - rr.top) - 16);
                        }
                    }

                    matchedRow.setAttribute("data-ytbs-pl-pick", "1");
                    return "needs_click";
                }""",
                [clean_name, playlist_id or ""],
            )

            if probe == "already_checked":
                return True
            if probe != "needs_click":
                return False

            async def _is_picked_checked() -> bool:
                return bool(
                    await self.page.evaluate(
                        """() => {
                            const row = document.querySelector("[data-ytbs-pl-pick='1']");
                            if (!row) return false;
                            return (
                                row.checked === true ||
                                row.getAttribute("aria-checked") === "true" ||
                                row.hasAttribute("checked") ||
                                !!row.querySelector(
                                    "#checkbox[aria-checked='true'], ytcp-checkbox-lit[aria-checked='true'], tp-yt-paper-checkbox[aria-checked='true'], [role='checkbox'][aria-checked='true'], input[type='checkbox']:checked"
                                )
                            );
                        }"""
                    )
                )

            async def _poll_checked(attempts: int = 5, step_ms: int = 160) -> bool:
                for _ in range(attempts):
                    await self.page.wait_for_timeout(step_ms)
                    if await _is_picked_checked():
                        return True
                return False

            pick_loc = self.page.locator("[data-ytbs-pl-pick='1']").first
            # Prefer clicking the actual checkbox widget first (avoiding empty right-side margin of wide <li> rows)
            inner_cb = pick_loc.locator("ytcp-checkbox-lit, #checkbox, [role='checkbox'], input[type='checkbox']").first
            clicked = False
            try:
                if await inner_cb.count() > 0 and await inner_cb.is_visible():
                    await inner_cb.click(timeout=4000)
                    clicked = True
            except Exception:
                clicked = False

            if not clicked:
                try:
                    await pick_loc.click(timeout=4000)
                except Exception:
                    pass

            verified_checked = await _poll_checked(attempts=5, step_ms=160)

            if not verified_checked:
                # Fallback 1: click label/text span directly
                try:
                    lbl_loc = pick_loc.locator("span.checkbox-label, span.label, .playlist-label, label").first
                    if await lbl_loc.count() > 0 and await lbl_loc.is_visible():
                        await lbl_loc.click(timeout=3000)
                    else:
                        await pick_loc.click(timeout=3000)
                except Exception:
                    pass
                verified_checked = await _poll_checked(attempts=4, step_ms=160)

            if not verified_checked:
                # Fallback 2: direct DOM click on inner checkbox/label
                try:
                    await pick_loc.evaluate(
                        """(el) => {
                            const t = el.querySelector("#checkbox, ytcp-checkbox-lit, [role='checkbox'], input, label") || el;
                            t.click();
                        }"""
                    )
                except Exception:
                    pass
                verified_checked = await _poll_checked(attempts=4, step_ms=160)

            await self.page.evaluate(
                "() => document.querySelectorAll('[data-ytbs-pl-pick]').forEach(el => el.removeAttribute('data-ytbs-pl-pick'))"
            )
            return bool(verified_checked)
        except Exception:
            return False

    async def _find_and_select_playlist_in_open_dialog(
        self,
        dialog: Any,
        clean_name: str,
        *,
        playlist_id: str | None = None,
    ) -> bool:
        """Run Step A (direct visible match), Step B (search filter), and Step C (full scroll scan) inside `dialog`."""
        await self._wait_for_playlist_dialog_loaded(dialog, timeout_ms=8000)

        # Step A: direct visible check (with brief settle retries in case Polymer is still binding rows)
        for attempt in range(3):
            if await self._check_playlist_in_dialog(dialog, clean_name, playlist_id=playlist_id):
                return True
            if attempt < 2:
                await self.page.wait_for_timeout(300)

        # Step B: Use YouTube Studio's built-in playlist search bar scoped strictly to `dialog`
        used_search = False
        search_inp = dialog.locator(
            "input#search-input, #search-input input, #search-container input, input[type='text'], input[placeholder*='Search' i]"
        ).first
        try:
            if await search_inp.count() > 0 and await search_inp.is_visible():
                used_search = True
                await search_inp.click(timeout=3000)
                try:
                    await search_inp.press("Control+a")
                    await search_inp.press("Backspace")
                except Exception:
                    pass
                await self.page.keyboard.insert_text(clean_name)
                cur_val = str(await search_inp.input_value()).strip()
                if cur_val != clean_name:
                    await search_inp.fill(clean_name)
                await self.page.keyboard.press("Enter")
                # Poll for filtered result (live filter + Enter RPC may take 300-2000ms)
                for _ in range(6):
                    await self.page.wait_for_timeout(350)
                    await self._wait_for_playlist_dialog_loaded(dialog, timeout_ms=2500)
                    if await self._check_playlist_in_dialog(
                        dialog, clean_name, playlist_id=playlist_id
                    ):
                        return True
        except Exception:
            pass

        # Step C: Clear search filter and scan the dialog's scrollable list from top to bottom
        if used_search:
            try:
                if await search_inp.count() > 0 and await search_inp.is_visible():
                    await search_inp.click(timeout=2000)
                    await search_inp.press("Control+a")
                    await search_inp.press("Backspace")
                    await self.page.keyboard.press("Enter")
                    await self.page.wait_for_timeout(450)
                    await self._wait_for_playlist_dialog_loaded(dialog, timeout_ms=5000)
            except Exception:
                pass

        await dialog.evaluate(
            """(dlg) => {
                const root = dlg.closest ? (dlg.closest("ytcp-playlist-dialog") || dlg) : dlg;
                const scrollers = root.querySelectorAll("tp-yt-iron-list, #playlists-list, .playlists-list, .dialog-content, #dialog-content");
                for (const sc of scrollers) {
                    sc.scrollTop = 0;
                    sc.dispatchEvent(new Event("scroll"));
                }
            }"""
        )
        await wait_for_render_frame(self.page, frames=2, min_ms=150, timeout_ms=1200)
        if await self._check_playlist_in_dialog(dialog, clean_name, playlist_id=playlist_id):
            return True

        for _ in range(35):
            scrolled = await dialog.evaluate(
                """(dlg) => {
                    const root = dlg.closest ? (dlg.closest("ytcp-playlist-dialog") || dlg) : dlg;
                    let scroller = root.querySelector("tp-yt-iron-list, #playlists-list, .playlists-list, .dialog-content, #dialog-content");
                    if (!scroller || scroller.scrollHeight <= scroller.clientHeight + 4) {
                        const all = root.querySelectorAll("*");
                        scroller = null;
                        for (const el of all) {
                            if (el.scrollHeight > el.clientHeight + 12) {
                                const st = getComputedStyle(el);
                                if (/(auto|scroll)/.test(st.overflowY || "")) {
                                    scroller = el;
                                    break;
                                }
                            }
                        }
                    }
                    if (!scroller || scroller.scrollHeight <= scroller.clientHeight + 4) return false;
                    const prev = scroller.scrollTop;
                    scroller.scrollTop = Math.min(scroller.scrollHeight, prev + Math.max(200, Math.floor(scroller.clientHeight * 0.75)));
                    scroller.dispatchEvent(new Event("scroll"));
                    return scroller.scrollTop > prev;
                }"""
            )
            if not scrolled:
                break
            await wait_for_render_frame(self.page, frames=1, min_ms=120, timeout_ms=1000)
            if await self._check_playlist_in_dialog(dialog, clean_name, playlist_id=playlist_id):
                return True
        return False

    async def _reset_playlist_dialog_search_and_scroll(self, dialog: Any) -> None:
        """Clear any prior search text and scroll the open playlist dialog back to top before picking the next playlist."""
        search_inp = dialog.locator(
            "input#search-input, #search-input input, #search-container input, input[type='text'], input[placeholder*='Search' i]"
        ).first
        try:
            if await search_inp.count() > 0 and await search_inp.is_visible():
                cur_val = str(await search_inp.input_value()).strip()
                if cur_val:
                    await search_inp.click(timeout=2000)
                    await search_inp.press("Control+a")
                    await search_inp.press("Backspace")
                    await self.page.keyboard.press("Enter")
                    await self.page.wait_for_timeout(400)
                    await self._wait_for_playlist_dialog_loaded(dialog, timeout_ms=4000)
        except Exception:
            pass
        try:
            await dialog.evaluate(
                """(dlg) => {
                    const root = dlg.closest ? (dlg.closest("ytcp-playlist-dialog") || dlg) : dlg;
                    const scrollers = root.querySelectorAll("tp-yt-iron-list, #playlists-list, .playlists-list, .dialog-content, #dialog-content");
                    for (const sc of scrollers) {
                        sc.scrollTop = 0;
                        sc.dispatchEvent(new Event("scroll"));
                    }
                }"""
            )
            await self.page.wait_for_timeout(180)
        except Exception:
            pass

    async def _create_missing_playlist_in_open_dialog(
        self,
        dialog: Any,
        clean_name: str,
        *,
        playlist_id: str | None = None,
    ) -> None:
        """Create a missing playlist directly inside YouTube Studio's open upload playlist dialog and check it."""
        new_btn = await self.find(
            "playlist_dialog_new_button", stage="details_saving", timeout_ms=3500
        )
        await new_btn.click(timeout=5000)
        await wait_for_render_frame(self.page, frames=2, min_ms=150, timeout_ms=1200)

        # Handle YouTube Studio's 2-step 'New playlist' popup menu (New playlist vs New podcast)
        try:
            creation_dlg = self.page.locator("ytcp-playlist-creation-dialog").first
            if await creation_dlg.count() == 0 or not await creation_dlg.is_visible():
                menu_opt = self.page.locator(
                    "tp-yt-paper-item[test-id='new-playlist'], "
                    "ytcp-text-menu tp-yt-paper-item:has-text('New playlist'), "
                    "ytcp-text-menu [role='menuitem']:has-text('New playlist'), "
                    "tp-yt-paper-listbox [role='menuitem']:has-text('New playlist'), "
                    "tp-yt-paper-listbox tp-yt-paper-item:has-text('New playlist'), "
                    "tp-yt-paper-item:has-text('New playlist'), "
                    "[role='menuitem']:has-text('New playlist'), "
                    "tp-yt-paper-item:has-text('新建播放列表'), "
                    "[role='menuitem']:has-text('新建播放列表'), "
                    "tp-yt-paper-item:has-text('新增播放清單'), "
                    "[role='menuitem']:has-text('新增播放清單')"
                ).first
                if await menu_opt.count() > 0 and await menu_opt.is_visible():
                    await menu_opt.click(timeout=4000)
        except Exception:
            pass

        title_loc = await self.find(
            "studio_playlist_title_input", stage="details_saving", timeout_ms=5000
        )
        target_tb = await _resolve_editable_target(title_loc)
        tb_tag = await target_tb.evaluate("el => el.tagName.toLowerCase()")
        if tb_tag in ("input", "textarea"):
            await target_tb.fill(clean_name)
        else:
            await target_tb.click(timeout=4000)
            await self.page.keyboard.insert_text(clean_name)
            if (await target_tb.inner_text()).strip() != clean_name:
                await _fill_editable(target_tb, clean_name)
        try:
            await self.page.keyboard.type(" ")
            await self.page.keyboard.press("Backspace")
        except Exception:
            pass

        confirm_btn = await self.find(
            "studio_playlist_create_confirm", stage="details_saving", timeout_ms=5000
        )
        for _ in range(15):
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
            await self.page.wait_for_timeout(200)
        await confirm_btn.click(timeout=6000)
        try:
            cdlg = self.page.locator("ytcp-playlist-creation-dialog").first
            if await cdlg.count() > 0:
                await cdlg.wait_for(state="hidden", timeout=6000)
        except Exception:
            pass
        await self.page.wait_for_timeout(400)
        await self._check_playlist_in_dialog(
            dialog, clean_name, playlist_id=playlist_id
        )

    async def set_playlists(self, playlists: list[tuple[str, str | None]]) -> None:
        """Select one or more playlists inside a single YouTube Studio playlist dialog session."""
        items: list[tuple[str, str | None]] = []
        seen: set[str] = set()
        for raw_name, raw_id in playlists:
            clean_name = (raw_name or "").strip()
            if not clean_name:
                continue
            key = clean_name.lower()
            if key in seen:
                continue
            seen.add(key)
            clean_id = (raw_id or "").strip() or None
            items.append((clean_name, clean_id))

        if not items:
            return

        # 1. Mock Studio or flat input fast path
        try:
            flat_loc = self.page.locator("[data-testid='video-playlist-input'], input[aria-label='Playlist']").first
            if await flat_loc.count() > 0 and await flat_loc.is_visible():
                await _fill_editable(flat_loc, ", ".join(name for name, _ in items))
                return
        except Exception:
            pass

        # 2. Real YouTube Studio dropdown + single ytcp-playlist-dialog session
        current_target = items[0][0]
        try:
            trigger = await self.find("playlist_dropdown_trigger", stage="details_saving", timeout_ms=4000)
            await self.safe_click(trigger, timeout_ms=6000)

            dialog = await self.find("playlist_dialog", stage="details_saving", timeout_ms=5000)

            for idx, (clean_name, playlist_id) in enumerate(items):
                current_target = clean_name
                if idx > 0:
                    await self._reset_playlist_dialog_search_and_scroll(dialog)

                matched = await self._find_and_select_playlist_in_open_dialog(
                    dialog, clean_name, playlist_id=playlist_id
                )

                # Retry once by closing and reopening the dialog on first item before creating
                # (eliminates transient YouTube Studio first-open load races & avoids accidental duplicate playlists).
                if not matched and idx == 0:
                    try:
                        await dialog.evaluate(
                            """(dlg) => {
                                const host = dlg.closest ? (dlg.closest("ytcp-playlist-dialog") || dlg) : dlg;
                                if (typeof host.close === "function") host.close();
                                if (typeof dlg.close === "function") dlg.close();
                                host.querySelectorAll("tp-yt-paper-dialog").forEach(d => {
                                    if (typeof d.close === "function") d.close();
                                });
                            }"""
                        )
                        await self.page.wait_for_timeout(450)
                    except Exception:
                        pass
                    trigger = await self.find("playlist_dropdown_trigger", stage="details_saving", timeout_ms=4000)
                    await self.safe_click(trigger, timeout_ms=6000)
                    dialog = await self.find("playlist_dialog", stage="details_saving", timeout_ms=5000)
                    matched = await self._find_and_select_playlist_in_open_dialog(
                        dialog, clean_name, playlist_id=playlist_id
                    )

                if not matched:
                    await self._create_missing_playlist_in_open_dialog(
                        dialog, clean_name, playlist_id=playlist_id
                    )

            done_btn = await self.find(
                "playlist_dialog_done_button", stage="details_saving", timeout_ms=3500
            )
            try:
                await done_btn.click(timeout=5000)
            except Exception:
                await self.safe_click(done_btn, timeout_ms=5000)
            try:
                await dialog.wait_for(state="hidden", timeout=2500)
            except Exception:
                try:
                    await dialog.evaluate(
                        """(dlg) => {
                            if (typeof dlg.close === "function") dlg.close();
                            dlg.querySelectorAll("tp-yt-paper-dialog").forEach(d => {
                                if (typeof d.close === "function") d.close();
                            });
                        }"""
                    )
                except Exception:
                    pass
        except BrowserError:
            raise
        except Exception as exc:
            raise BrowserError(
                "PLAYLIST_SELECTION_FAILED",
                f"Failed selecting/creating playlist '{current_target}' in YouTube Studio: {exc}",
                channel_id=self.channel_id,
            ) from exc

    async def set_playlist(self, playlist_name: str, *, playlist_id: str | None = None) -> None:
        clean_name = (playlist_name or "").strip()
        if not clean_name:
            return
        await self.set_playlists([(clean_name, playlist_id)])

    async def click_next(self) -> None:
        btn = await self.find("next_step_button", stage="details_saving", timeout_ms=4000)
        await self.safe_click(btn, timeout_ms=6000)


class MonetizationPage(BaseStudioPage):
    """Handles YouTube Partner Program (YPP) Monetization step during upload."""

    async def handle_monetization(self) -> str:
        await self.assert_safe_page()
        try:
            nxt = await self.find("next_step_button", stage="details_saving", timeout_ms=2500)
            if not await self.is_locator_disabled(nxt):
                return "default_kept"
        except Exception:
            pass

        try:
            trg = await self.find("monetization_dropdown", stage="details_saving", timeout_ms=3500)
            await self.safe_click(trg, timeout_ms=5000)
            await self.page.wait_for_timeout(200)

            on_picked = await self.page.evaluate(
                """() => {
                    const isVis = (el) => {
                        if (!el) return false;
                        const r = el.getBoundingClientRect();
                        if (r.width === 0 || r.height === 0) return false;
                        const cs = window.getComputedStyle(el);
                        return cs.display !== "none" && cs.visibility !== "hidden" && cs.opacity !== "0";
                    };
                    const labels = new Set(["on", "开启", "開啟", "启用", "啟用"]);
                    const items = document.querySelectorAll(
                        "tp-yt-paper-dialog tp-yt-paper-radio-button, tp-yt-paper-dialog tp-yt-paper-item, " +
                        "ytcp-video-monetization-edit-dialog tp-yt-paper-radio-button, [role='radio'], [role='option']"
                    );
                    for (const it of items) {
                        if (!isVis(it)) continue;
                        const t = (it.innerText || it.textContent || "").trim().toLowerCase();
                        const val = (it.getAttribute("name") || it.getAttribute("value") || "").trim().toLowerCase();
                        if (labels.has(t) || val === "on" || val === "monetize_on") {
                            it.click();
                            return true;
                        }
                    }
                    return false;
                }"""
            )
            if on_picked:
                await self.page.wait_for_timeout(150)
                try:
                    done_btn = self.page.locator(
                        "ytcp-video-monetization-edit-dialog #save-button button, "
                        "ytcp-video-monetization-edit-dialog button:has-text('Done'), "
                        "tp-yt-paper-dialog button:has-text('Done'), "
                        "tp-yt-paper-dialog button:has-text('完成')"
                    ).first
                    if await done_btn.count() > 0 and await done_btn.is_visible():
                        await self.safe_click(done_btn, timeout_ms=4000)
                        await self.page.wait_for_timeout(200)
                except Exception:
                    pass
        except Exception as exc:
            raise BrowserError(
                "MONETIZATION_REQUIRES_ATTENTION",
                f"Unable to configure Monetization step automatically: {exc}",
                channel_id=self.channel_id,
            ) from exc

        try:
            nxt = await self.find("next_step_button", stage="details_saving", timeout_ms=3000)
            if not await self.is_locator_disabled(nxt):
                return "enabled"
        except Exception:
            pass

        raise BrowserError(
            "MONETIZATION_REQUIRES_ATTENTION",
            "YouTube Studio Monetization step requires manual input before continuing.",
            channel_id=self.channel_id,
        )


class AdSuitabilityPage(BaseStudioPage):
    """Handles YouTube Partner Program (YPP) Ad Suitability self-certification step."""

    async def handle_ad_suitability(self) -> str:
        await self.assert_safe_page()
        try:
            nxt = await self.find("next_step_button", stage="details_saving", timeout_ms=2500)
            if not await self.is_locator_disabled(nxt):
                return "already_rated"
        except Exception:
            pass

        try:
            cb = await self.find(
                "ad_suitability_none_checkbox", stage="details_saving", timeout_ms=4000
            )
            try:
                await cb.scroll_into_view_if_needed()
            except Exception:
                pass
            inner_cb = cb.locator("#checkbox, [role='checkbox'], input[type='checkbox']").first
            if await inner_cb.count() > 0 and await inner_cb.is_visible():
                await self.safe_click(inner_cb, timeout_ms=5000)
            else:
                await self.safe_click(cb, timeout_ms=5000)
            await self.page.wait_for_timeout(200)

            sub_btn = await self.find(
                "ad_suitability_submit_button", stage="details_saving", timeout_ms=4000
            )
            await self.safe_click(sub_btn, timeout_ms=6000)

            for _ in range(16):
                await self.page.wait_for_timeout(400)
                nxt = await self.find("next_step_button", stage="details_saving", timeout_ms=2500)
                if not await self.is_locator_disabled(nxt):
                    return "submitted_none_of_above"
        except BrowserError:
            raise
        except Exception as exc:
            raise BrowserError(
                "AD_SUITABILITY_REQUIRES_ATTENTION",
                f"Unable to submit Ad Suitability self-certification automatically: {exc}",
                channel_id=self.channel_id,
            ) from exc

        raise BrowserError(
            "AD_SUITABILITY_REQUIRES_ATTENTION",
            "YouTube Studio Ad Suitability Next button stayed disabled after submitting rating.",
            channel_id=self.channel_id,
        )


class VideoElementsPage(BaseStudioPage):
    async def upload_subtitle(self, srt_path: str, language: str = "") -> bool:
        """Upload an SRT subtitle file inside the Video Elements step and verify real DOM confirmation."""
        await self.assert_safe_page()
        resolved = str(Path(srt_path).resolve())

        # 1. Mock Studio fast path (explicit [data-testid='subtitle-file-input'] or [data-testid='add-subtitles-button'])
        is_mock_flow = False
        try:
            mock_inp = self.page.locator("[data-testid='subtitle-file-input']").first
            mock_btn = self.page.locator("[data-testid='add-subtitles-button']").first
            if await mock_inp.count() > 0 or await mock_btn.count() > 0:
                is_mock_flow = True
        except Exception:
            is_mock_flow = False

        if is_mock_flow:
            try:
                add_btn = await self.find("add_subtitles_button", stage="details_saving", timeout_ms=1500)
                await self.safe_click(add_btn, timeout_ms=4000)
            except Exception:
                pass
            file_input = await self.find(
                "subtitle_file_input",
                stage="details_saving",
                timeout_ms=4000,
                must_be_visible=False,
            )
            await file_input.set_input_files(resolved)
            clean_lang = (language or "").strip()
            if clean_lang:
                try:
                    lang_loc = await self.find(
                        "subtitle_language_select", stage="details_saving", timeout_ms=2000
                    )
                    tag = await lang_loc.evaluate("el => el.tagName.toLowerCase()")
                    if tag == "select":
                        try:
                            await lang_loc.select_option(value=clean_lang)
                        except Exception:
                            await lang_loc.select_option(label=clean_lang)
                    else:
                        await _fill_editable(lang_loc, clean_lang)
                except Exception:
                    pass
            try:
                done_btn = await self.find("subtitle_done_button", stage="details_saving", timeout_ms=2000)
                await self.safe_click(done_btn, timeout_ms=4000)
            except Exception:
                pass
            try:
                indicator = await self.find(
                    "subtitle_saved_indicator",
                    stage="details_saving",
                    timeout_ms=4000,
                    must_be_visible=True,
                )
                saved_attr = (await indicator.get_attribute("data-subtitle-saved")) or ""
                return saved_attr.lower() == "true" or await indicator.is_visible()
            except Exception:
                return False

        # 2. Real YouTube Studio flow (strictly scoped Subtitles row -> Upload file -> With timing -> Continue -> Done)
        try:
            add_btn = await self.find("add_subtitles_button", stage="details_saving", timeout_ms=3500)
        except Exception:
            logger.warning("Could not locate Subtitles Add button in Video Elements; skipping SRT upload.")
            return False

        if await self.is_locator_disabled(add_btn):
            logger.warning(
                "Subtitles Add button is disabled in YouTube Studio (video language may be required before adding subtitles); skipping SRT upload."
            )
            return False

        await self.safe_click(add_btn, timeout_ms=5000)
        await self.page.wait_for_timeout(300)

        try:
            upload_card = await self.find("subtitle_upload_file_card", stage="details_saving", timeout_ms=4500)
            await self.safe_click(upload_card, timeout_ms=5000)
            await self.page.wait_for_timeout(200)
        except Exception:
            pass

        try:
            with_timing = await self.find("subtitle_with_timing_radio", stage="details_saving", timeout_ms=2000)
            await self.safe_click(with_timing, timeout_ms=4000)
            await self.page.wait_for_timeout(150)
        except Exception:
            pass

        file_injected = False
        try:
            cont_btn = await self.find("subtitle_continue_button", stage="details_saving", timeout_ms=2500)
            if hasattr(self.page, "expect_file_chooser"):
                try:
                    async with self.page.expect_file_chooser(timeout=4000) as fc_info:
                        await self.safe_click(cont_btn, timeout_ms=5000)
                    fc = await fc_info.value
                    await fc.set_files(resolved)
                    file_injected = True
                except Exception:
                    file_injected = False
            else:
                await self.safe_click(cont_btn, timeout_ms=5000)
        except Exception:
            pass

        if not file_injected:
            try:
                file_input = await self.find(
                    "subtitle_file_input",
                    stage="details_saving",
                    timeout_ms=4000,
                    must_be_visible=False,
                )
                await file_input.set_input_files(resolved)
                file_injected = True
            except Exception:
                return False

        await self.page.wait_for_timeout(450)
        try:
            done_btn = await self.find("subtitle_done_button", stage="details_saving", timeout_ms=5000)
            await self.safe_click(done_btn, timeout_ms=6000)
            await self.page.wait_for_timeout(300)
        except Exception:
            pass

        try:
            indicator = await self.find(
                "subtitle_saved_indicator",
                stage="details_saving",
                timeout_ms=4000,
                must_be_visible=True,
            )
            saved_attr = (await indicator.get_attribute("data-subtitle-saved")) or ""
            return saved_attr.lower() == "true" or await indicator.is_visible()
        except Exception:
            return file_injected

    async def click_next(self) -> None:
        btn = await self.find("next_step_button", stage="details_saving", timeout_ms=4000)
        await self.safe_click(btn, timeout_ms=6000)


class ChecksPage(BaseStudioPage):
    async def read_checks_summary(self) -> str:
        try:
            loc = await self.find("checks_status_text", stage="processing", timeout_ms=2500)
            return (await loc.inner_text()).strip()
        except Exception:
            return "Checks info unavailable"

    async def click_next(self) -> None:
        btn = await self.find("next_step_button", stage="visibility_configuring", timeout_ms=4000)
        await self.safe_click(btn, timeout_ms=6000)


class VisibilityPage(BaseStudioPage):
    async def select_visibility(self, visibility: str) -> None:
        vis_low = visibility.lower()
        key_map = {
            "private": "visibility_private",
            "unlisted": "visibility_unlisted",
            "public": "visibility_public",
            "scheduled": "visibility_schedule",
        }
        key = key_map.get(vis_low)
        if not key:
            raise ValueError(f"Unsupported YouTube visibility: {visibility}")

        if vis_low == "scheduled":
            # 1. Mock Studio radio fast path
            mock_sched = self.page.locator("[data-testid='visibility-schedule']").first
            try:
                if await mock_sched.count() > 0 and await mock_sched.is_visible():
                    await self.safe_click(mock_sched, timeout_ms=5000)
                    return
            except Exception:
                pass

            # 2. Real YouTube Studio: avoid collapsing #second-container if already expanded & checked
            already_expanded = False
            try:
                dp_trig = self.page.locator("#datepicker-trigger, #time-of-day-container").first
                sched_rb = self.page.locator("#schedule-radio-button, tp-yt-paper-radio-button[name='SCHEDULE']").first
                if await dp_trig.count() > 0 and await dp_trig.is_visible():
                    if await sched_rb.count() == 0 or ((await sched_rb.get_attribute("aria-checked")) or "").lower() == "true":
                        already_expanded = True
            except Exception:
                already_expanded = False

            if not already_expanded:
                radio = await self.find(key, stage="visibility_configuring", timeout_ms=5000)
                await self.safe_click(radio, timeout_ms=6000)
                await self.page.wait_for_timeout(200)
                try:
                    dp_trig = self.page.locator("#datepicker-trigger, #time-of-day-container").first
                    if await dp_trig.count() == 0 or not await dp_trig.is_visible():
                        exp_btn = self.page.locator("#second-container-expand-button").first
                        if await exp_btn.count() > 0 and await exp_btn.is_visible():
                            await self.safe_click(exp_btn, timeout_ms=5000)
                            await self.page.wait_for_timeout(200)
                except Exception:
                    pass
            return

        # For Private / Unlisted / Public: expand #first-container ("Save or publish") first if collapsed
        try:
            first_expand = self.page.locator(
                "#save-or-publish-radio-button, tp-yt-paper-radio-button[name='FIRST_CONTAINER'], #first-container-expand-button"
            ).first
            target_probe = self.page.locator(
                f"[data-testid='visibility-{vis_low}'], tp-yt-paper-radio-button[name='{vis_low.upper()}']"
            ).first
            if (await target_probe.count() == 0 or not await target_probe.is_visible()) and await first_expand.count() > 0 and await first_expand.is_visible():
                await self.safe_click(first_expand, timeout_ms=5000)
                await self.page.wait_for_timeout(200)
        except Exception:
            pass

        radio = await self.find(key, stage="visibility_configuring", timeout_ms=5000)
        await self.safe_click(radio, timeout_ms=6000)

        # Verify Polymer radio selection actually latched
        try:
            tag = await radio.evaluate("el => el.tagName.toLowerCase()")
            if "radio-button" in tag:
                aria = ((await radio.get_attribute("aria-checked")) or "").lower()
                if aria != "true":
                    inner = radio.locator("#radioContainer, #offRadio").first
                    if await inner.count() > 0:
                        await self.safe_click(inner, timeout_ms=4000)
                    else:
                        await radio.evaluate("el => el.click()")
        except Exception:
            pass

    async def set_schedule_local(self, date_str: str, time_str: str) -> None:
        # 1. Mock Studio flat inputs fast path
        mock_date = self.page.locator("[data-testid='schedule-date-input']").first
        mock_time = self.page.locator("[data-testid='schedule-time-input']").first
        try:
            if await mock_date.count() > 0 and await mock_date.is_visible():
                await _clear_and_fill_input(mock_date, date_str)
                await _clear_and_fill_input(mock_time, time_str)
                return
        except Exception:
            pass

        try:
            target_date = datetime.strptime((date_str or "").strip(), "%Y-%m-%d").date()
        except ValueError as exc:
            raise BrowserError(
                "SCHEDULE_INVALID_DATETIME",
                f"Invalid scheduled date '{date_str}'; expected YYYY-MM-DD.",
                channel_id=self.channel_id,
            ) from exc

        target_hm = _parse_studio_time_text(time_str)
        locale_hint = ""
        try:
            locale_hint = str(
                await self.page.evaluate(
                    "() => (document.documentElement && document.documentElement.lang) || navigator.language || ''"
                )
                or ""
            ).strip()
        except Exception:
            locale_hint = ""

        async def _read_datepicker_trigger_text() -> str:
            try:
                trg = self.page.locator("#datepicker-trigger").first
                if await trg.count() > 0:
                    raw = await trg.evaluate(
                        """(el) => {
                            const lbl = el.querySelector('.label-text, .dropdown-trigger-text, #text, span');
                            const txt = (lbl ? lbl.innerText : '') || el.innerText || el.textContent || '';
                            return txt.replace(/arrow_drop_down/gi, '').trim();
                        }"""
                    )
                    return _extract_first_nonempty_line(str(raw or ""))
            except Exception:
                pass
            return ""

        async def _ensure_date_picker_open() -> Any:
            dp_input = self.page.locator("ytcp-date-picker input").first
            if await dp_input.count() == 0 or not await dp_input.is_visible():
                trigger = self.page.locator("#datepicker-trigger").first
                if await trigger.count() > 0 and await trigger.is_visible():
                    await self.safe_click(trigger, timeout_ms=5000)
                    try:
                        await dp_input.wait_for(state="visible", timeout=3000)
                    except Exception:
                        await self.safe_click(trigger, timeout_ms=5000)
                        try:
                            await dp_input.wait_for(state="visible", timeout=2500)
                        except Exception:
                            pass
            return await self.find("schedule_date_input", stage="visibility_configuring", timeout_ms=4000)

        # 2. Real YouTube Studio: open #datepicker-trigger -> wait for ytcp-date-picker input
        trigger_text = await _read_datepicker_trigger_text()
        d_loc = await _ensure_date_picker_open()
        initial_val = await _read_editable(d_loc)
        sample_hint = trigger_text or initial_val
        candidates = _candidate_studio_date_strings(date_str, sample_hint, locale_hint)

        date_applied = False
        for cand in candidates:
            d_loc = await _ensure_date_picker_open()
            await _clear_and_fill_input(d_loc, cand)
            try:
                await d_loc.press("Enter")
            except Exception:
                pass
            await self.page.wait_for_timeout(180)

            if await self._has_schedule_picker_error("ytcp-date-picker"):
                continue

            obs_trigger = await _read_datepicker_trigger_text()
            obs_input = ""
            try:
                if await d_loc.is_visible():
                    obs_input = await _read_editable(d_loc)
            except Exception:
                pass

            if not obs_trigger and obs_input:
                # Some Polymer date inputs commit on blur rather than Enter
                try:
                    await d_loc.evaluate("el => { if (typeof el.blur === 'function') el.blur(); }")
                    await self.page.wait_for_timeout(120)
                    obs_trigger = await _read_datepicker_trigger_text()
                except Exception:
                    pass

            if obs_trigger:
                parsed_trg = _parse_studio_date_text(
                    obs_trigger, locale_hint=locale_hint, sample_hint=sample_hint
                )
                if parsed_trg == target_date:
                    date_applied = True
                    break
            elif obs_input:
                parsed_inp = _parse_studio_date_text(
                    obs_input, locale_hint=locale_hint, sample_hint=sample_hint
                )
                if parsed_inp == target_date:
                    date_applied = True
                    break

        if not date_applied:
            final_trg = await _read_datepicker_trigger_text()
            raise BrowserError(
                "SCHEDULE_INVALID_DATETIME",
                f"YouTube Studio rejected or reverted scheduled date '{date_str}' "
                f"(observed trigger='{final_trg}', tried formats: {candidates}).",
                channel_id=self.channel_id,
            )

        # Close ONLY ytcp-date-picker overlay (NEVER press Escape, which dismisses ytcp-uploads-dialog into Draft!)
        await self._dismiss_date_picker()

        final_trigger = await _read_datepicker_trigger_text()
        if final_trigger:
            parsed_final = _parse_studio_date_text(
                final_trigger, locale_hint=locale_hint, sample_hint=sample_hint
            )
            if parsed_final != target_date:
                raise BrowserError(
                    "SCHEDULE_INVALID_DATETIME",
                    f"YouTube Studio scheduled date remained '{final_trigger}' instead of '{date_str}'.",
                    channel_id=self.channel_id,
                )

        t_loc = await self.find("schedule_time_input", stage="visibility_configuring", timeout_ms=4000)
        in_date_picker = await t_loc.evaluate("el => !!el.closest('ytcp-date-picker')")
        if in_date_picker:
            raise BrowserError(
                "SCHEDULE_INVALID_DATETIME",
                "Resolved schedule_time_input inside ytcp-date-picker instead of time field.",
                channel_id=self.channel_id,
            )

        initial_time = await _read_editable(t_loc)
        time_applied = False

        # Strategy 1: Open the time-of-day dropdown and click the matching time option directly
        # (avoids Polymer listbox resetting typed values back to 12:00 AM on Enter).
        if target_hm is not None:
            try:
                await t_loc.click(timeout=4000)
                await self.page.wait_for_timeout(160)
                raw_options = await self.page.evaluate(
                    """() => {
                        document.querySelectorAll('[data-ytbs-time-idx]').forEach(el => el.removeAttribute('data-ytbs-time-idx'));
                        const selectors = [
                            '#time-of-day-container tp-yt-paper-item',
                            '#time-of-day-container [role="option"]',
                            'ytcp-time-of-day-picker tp-yt-paper-item',
                            'ytcp-time-of-day-picker [role="option"]',
                            'tp-yt-iron-dropdown tp-yt-paper-item',
                            'tp-yt-iron-dropdown [role="option"]',
                            'ytcp-text-menu tp-yt-paper-item',
                            'ytcp-text-menu [role="option"]'
                        ];
                        const seen = new Set();
                        const out = [];
                        let idx = 0;
                        for (const sel of selectors) {
                            for (const el of document.querySelectorAll(sel)) {
                                if (seen.has(el)) continue;
                                seen.add(el);
                                const r = el.getBoundingClientRect();
                                const cs = window.getComputedStyle(el);
                                if (r.width === 0 || r.height === 0 || cs.display === 'none' || cs.visibility === 'hidden') continue;
                                const txt = (el.innerText || el.textContent || '').trim();
                                if (!txt) continue;
                                el.setAttribute('data-ytbs-time-idx', String(idx));
                                out.push({ idx, text: txt });
                                idx += 1;
                            }
                        }
                        return out;
                    }"""
                )
                matched_idx: int | None = None
                for opt in raw_options or []:
                    if _parse_studio_time_text(str(opt.get("text") or "")) == target_hm:
                        matched_idx = int(opt["idx"])
                        break
                if matched_idx is not None:
                    opt_loc = self.page.locator(f"[data-ytbs-time-idx='{matched_idx}']").first
                    if await opt_loc.count() > 0:
                        try:
                            await opt_loc.scroll_into_view_if_needed()
                        except Exception:
                            pass
                        await opt_loc.click(timeout=4000)
                        await self.page.wait_for_timeout(160)
                        obs_after_pick = await _read_editable(t_loc)
                        if (
                            _parse_studio_time_text(obs_after_pick) == target_hm
                            and not await self._has_schedule_picker_error("#time-of-day-container, ytcp-time-of-day-picker")
                        ):
                            time_applied = True
            except Exception:
                pass
            finally:
                try:
                    await self.page.evaluate(
                        "() => document.querySelectorAll('[data-ytbs-time-idx]').forEach(el => el.removeAttribute('data-ytbs-time-idx'))"
                    )
                except Exception:
                    pass

        async def _close_time_dropdown_and_blur() -> None:
            try:
                await t_loc.evaluate(
                    """(el) => {
                        const inp = (el.matches("input, textarea") ? el : el.querySelector("input, textarea")) || el;
                        if (inp && typeof inp.blur === "function") inp.blur();
                        const dlgSelectors = [
                            "ytcp-time-of-day-picker tp-yt-paper-dialog",
                            "ytcp-time-of-day-picker tp-yt-iron-dropdown",
                            "#time-of-day-container tp-yt-paper-dialog",
                            "#time-of-day-container tp-yt-iron-dropdown",
                            "ytcp-time-of-day-picker ytcp-text-menu"
                        ].join(", ");
                        document.querySelectorAll(dlgSelectors).forEach(dlg => {
                            if (typeof dlg.close === "function") dlg.close();
                            else if (dlg.style) dlg.style.display = "none";
                        });
                    }"""
                )
            except Exception:
                pass

        # Strategy 2: Typed input fallback (used for non-15m times or simplified mocks without dropdowns)
        if not time_applied:
            time_candidates = _candidate_studio_time_strings(time_str, initial_time, locale_hint)
            for t_cand in time_candidates:
                await _clear_and_fill_input(t_loc, t_cand)
                await _close_time_dropdown_and_blur()
                await self.page.wait_for_timeout(140)
                obs_t = await _read_editable(t_loc)
                has_err = await self._has_schedule_picker_error(
                    "#time-of-day-container, ytcp-time-of-day-picker"
                )
                if not has_err and (target_hm is None or _parse_studio_time_text(obs_t) == target_hm):
                    time_applied = True
                    break
                # Only try Enter if no dropdown list is currently visible
                try:
                    has_open_list = await self.page.evaluate(
                        """() => {
                            const items = document.querySelectorAll(
                                '#time-of-day-container tp-yt-paper-item, ytcp-time-of-day-picker tp-yt-paper-item'
                            );
                            for (const it of items) {
                                const r = it.getBoundingClientRect();
                                if (r.width > 0 && r.height > 0) return true;
                            }
                            return false;
                        }"""
                    )
                    if not has_open_list:
                        await t_loc.press("Enter")
                        await self.page.wait_for_timeout(140)
                        obs_t = await _read_editable(t_loc)
                        has_err = await self._has_schedule_picker_error(
                            "#time-of-day-container, ytcp-time-of-day-picker"
                        )
                        if not has_err and (target_hm is None or _parse_studio_time_text(obs_t) == target_hm):
                            time_applied = True
                            break
                except Exception:
                    pass

        await _close_time_dropdown_and_blur()
        await self.page.wait_for_timeout(150)

        final_time = await _read_editable(t_loc)
        final_hm = _parse_studio_time_text(final_time)
        if (
            not time_applied
            or (target_hm is not None and final_hm != target_hm)
            or await self._has_schedule_picker_error("#time-of-day-container, #schedule-type, ytcp-date-picker")
        ):
            raise BrowserError(
                "SCHEDULE_INVALID_DATETIME",
                f"YouTube Studio reported an invalid or mismatched scheduled date/time for "
                f"'{date_str} {time_str}' (observed time: '{final_time}').",
                channel_id=self.channel_id,
            )

    async def _dismiss_date_picker(self) -> None:
        """Close `ytcp-date-picker` inner dialog cleanly without dispatching Escape to `ytcp-uploads-dialog`."""
        picker = self.page.locator("ytcp-date-picker tp-yt-paper-dialog, ytcp-date-picker input").first
        try:
            if await picker.count() > 0 and await picker.is_visible():
                await self.page.evaluate(
                    """() => {
                        const dp = document.querySelector("ytcp-date-picker");
                        if (!dp) return;
                        const inp = dp.querySelector("input");
                        if (inp && typeof inp.blur === "function") inp.blur();
                        let closedOverlay = false;
                        dp.querySelectorAll("tp-yt-paper-dialog, tp-yt-iron-dropdown").forEach(dlg => {
                            if (typeof dlg.close === "function") {
                                dlg.close();
                                closedOverlay = true;
                            } else {
                                dlg.style.display = "none";
                            }
                        });
                        if (!closedOverlay && dp.style && dp.style.display === "block") {
                            dp.style.display = "none";
                        }
                    }"""
                )
                try:
                    await picker.wait_for(state="hidden", timeout=1200)
                except Exception:
                    pass
        except Exception:
            pass

    async def _has_schedule_picker_error(self, scope_selector: str) -> bool:
        try:
            return bool(
                await self.page.evaluate(
                    """(sel) => {
                        const roots = document.querySelectorAll(sel);
                        for (const root of roots) {
                            const rect = root.getBoundingClientRect();
                            if (rect.width === 0 && rect.height === 0) continue;
                            if (root.hasAttribute('invalid')) return true;
                            const errs = root.querySelectorAll('[invalid], .error, .error-message, tp-yt-paper-input-error');
                            for (const e of errs) {
                                const r = e.getBoundingClientRect();
                                const t = (e.innerText || '').trim().toLowerCase();
                                if ((r.width > 0 || r.height > 0) && (t.includes('invalid') || e.hasAttribute('invalid'))) {
                                    return true;
                                }
                            }
                            const txt = (root.innerText || '').toLowerCase();
                            if (txt.includes('invalid date') || txt.includes('invalid time')) {
                                return true;
                            }
                        }
                        return false;
                    }""",
                    scope_selector,
                )
            )
        except Exception:
            return False

    async def read_schedule_inputs(self) -> tuple[str, str]:
        try:
            d_loc = await self.find("schedule_date_input", stage="verifying", timeout_ms=2000)
            t_loc = await self.find("schedule_time_input", stage="verifying", timeout_ms=2000)
            return (await _read_editable(d_loc), await _read_editable(t_loc))
        except Exception:
            return ("", "")

    async def set_schedule_premiere(self, enabled: bool = True) -> bool:
        """Toggle the 'Set as Premiere' checkbox inside YouTube Studio's Schedule section."""
        try:
            cb = await self.find(
                "schedule_premiere_checkbox",
                stage="visibility_configuring",
                timeout_ms=4000,
            )
        except Exception:
            logger.warning(
                "Could not locate 'Set as Premiere' checkbox in YouTube Studio Schedule section; "
                "skipping Premiere toggle (for example, Shorts do not support Premiere)."
            )
            return False

        async def _inspect_state() -> tuple[bool, bool]:
            try:
                res = await cb.evaluate(
                    """(el) => {
                        const tag = (el.tagName || '').toLowerCase();
                        if (tag === 'input' && (el.type || '').toLowerCase() === 'checkbox') {
                            return { checked: Boolean(el.checked), disabled: Boolean(el.disabled) };
                        }
                        const inner = el.querySelector('#checkbox, [role="checkbox"], input[type="checkbox"]');
                        const ariaSelf = (el.getAttribute('aria-checked') || '').toLowerCase();
                        const ariaInner = inner ? (inner.getAttribute('aria-checked') || '').toLowerCase() : '';
                        const checked = Boolean(
                            el.checked === true
                            || el.hasAttribute('checked')
                            || ariaSelf === 'true'
                            || ariaInner === 'true'
                            || (inner && inner.checked === true)
                        );
                        const disabled = Boolean(
                            el.disabled === true
                            || el.hasAttribute('disabled')
                            || (el.getAttribute('aria-disabled') || '').toLowerCase() === 'true'
                            || (inner && (
                                inner.disabled === true
                                || inner.hasAttribute('disabled')
                                || (inner.getAttribute('aria-disabled') || '').toLowerCase() === 'true'
                            ))
                        );
                        return { checked, disabled };
                    }"""
                )
                if isinstance(res, dict):
                    return (bool(res.get("checked")), bool(res.get("disabled")))
            except Exception:
                pass
            return (False, False)

        is_checked, is_disabled = await _inspect_state()
        if is_disabled:
            logger.warning(
                "'Set as Premiere' checkbox is disabled in YouTube Studio; continuing with standard scheduled publish."
            )
            return False
        if is_checked == enabled:
            return True

        # Click inner #checkbox for Polymer ytcp-checkbox-lit when present, otherwise click host element
        try:
            inner = cb.locator("#checkbox, [role='checkbox'], input[type='checkbox']").first
            if await inner.count() > 0 and await inner.is_visible():
                await self.safe_click(inner, timeout_ms=4000)
            else:
                await self.safe_click(cb, timeout_ms=4000)
        except Exception:
            await self.safe_click(cb, timeout_ms=4000)

        await wait_for_render_frame(self.page, frames=2, min_ms=150, timeout_ms=1200)
        is_checked, _ = await _inspect_state()
        if is_checked == enabled:
            return True

        # Fallback: direct JS click in case Polymer shadow/overlay intercepted pointer click
        try:
            await cb.evaluate(
                """(el) => {
                    const inner = el.querySelector('#checkbox, [role="checkbox"], input[type="checkbox"]');
                    if (inner && typeof inner.click === 'function') {
                        inner.click();
                    } else if (typeof el.click === 'function') {
                        el.click();
                    }
                }"""
            )
            await wait_for_render_frame(self.page, frames=2, min_ms=150, timeout_ms=1200)
        except Exception:
            pass

        is_checked, _ = await _inspect_state()
        if is_checked != enabled:
            raise BrowserError(
                "PREMIERE_TOGGLE_FAILED",
                f"Failed to set YouTube Studio 'Set as Premiere' checkbox to {enabled}.",
                channel_id=self.channel_id,
            )
        return True

    async def read_schedule_timezone_hint(self) -> str:
        """Read any visible timezone text/tooltip from YouTube Studio's Schedule panel."""
        if not hasattr(self.page, "evaluate"):
            return ""
        try:
            hint = await self.page.evaluate(
                """() => {
                    const roots = document.querySelectorAll(
                        "[data-testid='schedule-timezone-button'], #timezone-select-button, ytcp-timezone-picker, #schedule-type, #second-container"
                    );
                    for (const root of roots) {
                        const r = root.getBoundingClientRect();
                        if (r.width === 0 && r.height === 0) continue;
                        const aria = (root.getAttribute("aria-label") || "").trim();
                        if (/(gmt|utc|time\\s*zone|时区|時區)/i.test(aria) && /([+-]\\d{1,2}:?\\d{0,2}|[A-Za-z]+\\/[A-Za-z_]+)/.test(aria)) {
                            return aria;
                        }
                        const txt = (root.innerText || root.textContent || "").trim();
                        for (const line of txt.split(/\\r?\\n/)) {
                            const s = line.trim();
                            if (/(?:gmt|utc)\\s*[+-]\\d{1,2}(?::\\d{2})?/i.test(s) || /[A-Za-z]+\\/[A-Za-z_]+/.test(s)) {
                                return s;
                            }
                        }
                    }
                    return "";
                }"""
            )
            return str(hint or "").strip()
        except Exception:
            return ""

    async def ensure_schedule_timezone(
        self,
        target_tz: str,
        expected_offset_min: int | None,
    ) -> tuple[bool, str, str | None]:
        """Verify Studio's displayed Schedule timezone offset matches target offset; attempt correction if mismatched."""
        hint = await self.read_schedule_timezone_hint()
        if expected_offset_min is None or not hint:
            return (False, hint, None)

        obs_off = _parse_timezone_offset_minutes(hint)
        if obs_off is None or obs_off == expected_offset_min:
            return (False, hint, None)

        sign = "+" if expected_offset_min >= 0 else "-"
        abs_m = abs(expected_offset_min)
        hh, mm = divmod(abs_m, 60)
        offset_tokens = [
            f"gmt{sign}{hh:02d}:{mm:02d}",
            f"utc{sign}{hh:02d}:{mm:02d}",
            f"gmt{sign}{hh}:{mm:02d}",
            f"utc{sign}{hh}:{mm:02d}",
        ]
        if mm == 0:
            offset_tokens.extend([f"gmt{sign}{hh}", f"utc{sign}{hh}"])
        city_token = (
            target_tz.split("/")[-1].replace("_", " ").strip().lower()
            if "/" in (target_tz or "")
            else ""
        )

        corrected = False
        try:
            tz_btn = await self.find("schedule_timezone_button", stage="visibility_configuring", timeout_ms=2500)
            await self.safe_click(tz_btn, timeout_ms=4000)
            await self.page.wait_for_timeout(200)
            picked = await self.page.evaluate(
                """([cityTok, tzFull, offTokens]) => {
                    document.querySelectorAll('[data-ytbs-tz-pick]').forEach(el => el.removeAttribute('data-ytbs-tz-pick'));
                    const opts = document.querySelectorAll(
                        "tp-yt-paper-dialog tp-yt-paper-item, tp-yt-iron-dropdown tp-yt-paper-item, " +
                        "ytcp-text-menu tp-yt-paper-item, [role='listbox'] [role='option'], [role='menu'] [role='menuitem']"
                    );
                    const vis = [];
                    for (const el of opts) {
                        const r = el.getBoundingClientRect();
                        const cs = window.getComputedStyle(el);
                        if (r.width === 0 || r.height === 0 || cs.display === 'none' || cs.visibility === 'hidden') continue;
                        const txt = (el.innerText || el.textContent || '').trim();
                        if (txt) vis.push({ el, low: txt.toLowerCase() });
                    }
                    const searchTerms = [cityTok, (tzFull || '').toLowerCase(), ...(offTokens || [])].filter(Boolean);
                    for (const term of searchTerms) {
                        const hit = vis.find(o => o.low.includes(term));
                        if (hit) {
                            hit.el.setAttribute('data-ytbs-tz-pick', '1');
                            return true;
                        }
                    }
                    return false;
                }""",
                [city_token, (target_tz or "").strip(), offset_tokens],
            )
            if picked:
                opt_loc = self.page.locator("[data-ytbs-tz-pick='1']").first
                await opt_loc.scroll_into_view_if_needed()
                await self.safe_click(opt_loc, timeout_ms=4000)
                await self.page.wait_for_timeout(200)
                new_hint = await self.read_schedule_timezone_hint()
                if new_hint:
                    hint = new_hint
                new_off = _parse_timezone_offset_minutes(hint)
                corrected = new_off == expected_offset_min
            try:
                await self.page.evaluate(
                    "() => document.querySelectorAll('[data-ytbs-tz-pick]').forEach(el => el.removeAttribute('data-ytbs-tz-pick'))"
                )
            except Exception:
                pass
        except Exception:
            pass

        obs_final = _parse_timezone_offset_minutes(hint)
        if obs_final is not None and obs_final != expected_offset_min:
            warn = (
                f"YouTube Studio Schedule timezone displayed '{hint}' (offset {obs_final:+d} min) "
                f"which differs from task target offset {expected_offset_min:+d} min ({target_tz})."
            )
            return (corrected, hint, warn)
        return (corrected, hint, None)

    async def click_done_or_publish(self, expected_visibility: str | None = None) -> bool:
        uploads_dlg = self.page.locator("ytcp-uploads-dialog").first
        has_uploads_dlg = False
        saw_uploads_dlg = False
        try:
            has_uploads_dlg = await uploads_dlg.count() > 0
            saw_uploads_dlg = has_uploads_dlg and await self.is_uploads_dialog_open()
        except Exception:
            saw_uploads_dlg = False

        if has_uploads_dlg and not saw_uploads_dlg:
            raise BrowserError(
                "PUBLISH_DIALOG_CLOSED_EARLY",
                "YouTube Studio upload dialog closed prematurely before clicking Schedule/Publish/Save.",
                channel_id=self.channel_id,
            )

        # If YouTube Studio's previous #next-button click didn't finish transitioning to Visibility,
        # advance once more before searching for the final Save/Publish/Schedule button.
        try:
            btn = await self.find("done_publish_button", stage="visibility_configuring", timeout_ms=7000)
        except Exception:
            try:
                nxt = await self.find("next_step_button", stage="visibility_configuring", timeout_ms=1500)
                await self.safe_click(nxt, timeout_ms=5000)
                await self.page.wait_for_timeout(400)
            except Exception:
                pass
            btn = await self.find("done_publish_button", stage="visibility_configuring", timeout_ms=8000)

        # Guard against unlatched visibility radio in real Studio (e.g. button still saying 'Save' when 'Schedule'/'Public' requested)
        if saw_uploads_dlg and expected_visibility in ("scheduled", "public"):
            try:
                btn_label = ((await btn.inner_text()) or "").strip().lower()
                if btn_label in ("save", "保存", "儲存"):
                    await self.select_visibility(expected_visibility)
                    await self.page.wait_for_timeout(250)
                    btn = await self.find("done_publish_button", stage="visibility_configuring", timeout_ms=5000)
            except Exception:
                pass

        # Wait up to 30s for YouTube Studio to enable Publish/Schedule/Save (checking both ytcp-button and inner button)
        for _ in range(60):
            try:
                is_disabled = await btn.evaluate(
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
                if not is_disabled:
                    break
            except Exception:
                break
            await self.page.wait_for_timeout(500)

        # Re-resolve fresh in case Polymer/Lit re-rendered #done-button while enabling it, then click cleanly
        btn = await self.find("done_publish_button", stage="visibility_configuring", timeout_ms=5000)
        try:
            await btn.click(timeout=6000)
        except Exception:
            await self.safe_click(btn, timeout_ms=6000)

        # Real YouTube Studio sends an async Save/Publish RPC and may show a secondary
        # 'Checks still running -> Publish anyway' confirmation dialog, a post-schedule
        # "We're still checking your content -> Got it" warning modal, a 'Video published' share modal,
        # or a post-schedule 'Upload complete ... Processing will begin shortly' + 'Close' summary modal.
        confirm_sel = (
            "[data-testid='upload-confirmation-dialog'], "
            "ytcp-video-share-dialog tp-yt-paper-dialog, "
            "ytcp-uploads-post-publish-dialog tp-yt-paper-dialog, "
            "ytcp-video-share-dialog, "
            "ytcp-uploads-post-publish-dialog, "
            "tp-yt-paper-dialog:has-text('Video published'), "
            "tp-yt-paper-dialog:has-text('Video scheduled'), "
            "tp-yt-paper-dialog:has-text('Scheduled'), "
            "tp-yt-paper-dialog:has-text('Your video is set to'), "
            "tp-yt-paper-dialog:has-text('Share a link'), "
            "tp-yt-paper-dialog:has-text('Processing will begin shortly'), "
            "tp-yt-paper-dialog:has-text('Upload complete'), "
            "tp-yt-paper-dialog:has-text('已发布'), "
            "tp-yt-paper-dialog:has-text('已發布'), "
            "tp-yt-paper-dialog:has-text('已安排'), "
            "tp-yt-paper-dialog:has-text('已排程'), "
            "tp-yt-paper-dialog:has-text('已设时间'), "
            "tp-yt-paper-dialog:has-text('处理即将开始'), "
            "tp-yt-paper-dialog:has-text('上传完毕')"
        )
        secondary_sel = (
            "ytcp-uploads-still-processing-dialog #publish-button button, "
            "ytcp-uploads-still-processing-dialog #publish-button, "
            "ytcp-uploads-still-processing-dialog #got-it-button button, "
            "ytcp-uploads-still-processing-dialog #got-it-button, "
            "ytcp-uploads-still-processing-dialog ytcp-button:has-text('Publish'), "
            "ytcp-uploads-still-processing-dialog button:has-text('Publish'), "
            "ytcp-uploads-still-processing-dialog button:has-text('Schedule'), "
            "ytcp-uploads-still-processing-dialog button:has-text('Save'), "
            "ytcp-uploads-still-processing-dialog button:has-text('Got it'), "
            "tp-yt-paper-dialog:has-text('still checking') button:has-text('Publish'), "
            "tp-yt-paper-dialog:has-text('still checking') button:has-text('Got it'), "
            "tp-yt-paper-dialog:has-text('checking your content') button:has-text('Got it'), "
            "button:has-text('Got it'), "
            "button:has-text('Publish anyway'), "
            "button:has-text('Schedule anyway'), "
            "ytcp-button:has-text('知道了'), "
            "button:has-text('知道了'), "
            "ytcp-button:has-text('了解'), "
            "button:has-text('了解'), "
            "ytcp-button:has-text('仍然发布'), "
            "ytcp-button:has-text('照常发布'), "
            "button:has-text('仍然发布'), "
            "button:has-text('仍要發布')"
        )

        blocking_secondary_js = """(markTarget) => {
            if (markTarget) {
                document.querySelectorAll('[data-ytbs-sec-btn]').forEach(el => el.removeAttribute('data-ytbs-sec-btn'));
            }
            const isVis = (el) => {
                if (!el) return false;
                const r = el.getBoundingClientRect();
                if (r.width === 0 || r.height === 0) return false;
                const cs = window.getComputedStyle(el);
                return cs.display !== "none" && cs.visibility !== "hidden" && cs.opacity !== "0";
            };
            const norm = (s) => (s || "").replace(/[\\u2018\\u2019\\u02bc]/g, "'").replace(/\\s+/g, " ").trim().toLowerCase();
            const noticePhrases = [
                "still checking", "checking your content", "checking your video",
                "we recommend taking another look", "come back before your video is published",
                "checks are still running",
                "仍在检查", "仍在檢查", "正在检查", "正在檢查", "检查尚未完成", "檢查尚未完成"
            ];
            const excludedLabels = new Set(["cancel", "close", "back", "取消", "关闭", "關閉", "返回"]);
            const subLabels = [
                "got it", "publish anyway", "schedule anyway",
                "仍然发布", "照常发布", "仍要發布", "知道了", "我知道了", "了解"
            ];
            const exactLabels = new Set([
                "publish", "schedule", "save", "ok", "continue", "proceed",
                "好的", "确定", "確定"
            ]);
            const actionIds = new Set(["publish-button", "got-it-button", "confirm-button", "ok-button"]);
            const isBlockingAction = (el) => {
                if (!isVis(el)) return false;
                const id = (el.id || "").trim();
                const txt = norm(el.innerText || el.textContent || "");
                const aria = norm(el.getAttribute("aria-label") || "");
                const combined = txt || aria;
                if (!id && !combined) return false;
                if (excludedLabels.has(txt) || (aria && excludedLabels.has(aria) && !txt)) return false;
                if (actionIds.has(id)) return true;
                if (subLabels.some((p) => txt.includes(p) || aria.includes(p))) return true;
                if (exactLabels.has(txt) || exactLabels.has(aria)) return true;
                return false;
            };

            const containers = document.querySelectorAll(
                "ytcp-uploads-still-processing-dialog, ytcp-confirmation-dialog, ytcp-dialog, " +
                "tp-yt-paper-dialog, [role='dialog'], [aria-modal='true']"
            );
            for (const dlg of containers) {
                if (!isVis(dlg)) continue;
                const tag = (dlg.tagName || "").toLowerCase();
                const isExplicitSecondaryTag = (
                    tag === "ytcp-uploads-still-processing-dialog" ||
                    tag === "ytcp-confirmation-dialog"
                );
                if (!isExplicitSecondaryTag) {
                    const hasWizardControls = Array.from(
                        dlg.querySelectorAll(
                            "#done-button, #next-button, #title-textarea, " +
                            "[data-testid='done-publish-button'], [data-testid='next-step-button']"
                        )
                    ).some(isVis);
                    if (hasWizardControls) continue;
                }
                const dlgTxt = norm(dlg.innerText || dlg.textContent || "");
                const matchesNotice = isExplicitSecondaryTag || noticePhrases.some((p) => dlgTxt.includes(p));
                if (!matchesNotice) continue;

                const btnCands = dlg.querySelectorAll(
                    "#publish-button button, #publish-button, " +
                    "#got-it-button button, #got-it-button, " +
                    "#confirm-button button, #confirm-button, " +
                    "#ok-button button, #ok-button, " +
                    "ytcp-button-shape button, ytcp-button button, " +
                    "button, ytcp-button, ytcp-button-shape, [role='button']"
                );
                for (const cand of btnCands) {
                    if (!isBlockingAction(cand)) continue;
                    const innerBtn = cand.matches("button")
                        ? cand
                        : (cand.querySelector("button") || cand);
                    const target = isVis(innerBtn) ? innerBtn : cand;
                    if (markTarget) {
                        target.setAttribute("data-ytbs-sec-btn", "1");
                    }
                    return true;
                }
            }
            return false;
        }"""

        async def _has_blocking_secondary_dialog() -> bool:
            try:
                if hasattr(self.page, "evaluate"):
                    return bool(await self.page.evaluate(blocking_secondary_js, False))
                sec = self.page.locator(secondary_sel).first
                return await sec.count() > 0 and await sec.is_visible()
            except Exception:
                return False

        async def _click_secondary_publish_dialog_action() -> bool:
            if hasattr(self.page, "evaluate"):
                try:
                    found = bool(await self.page.evaluate(blocking_secondary_js, True))
                    if not found:
                        return False
                    target = self.page.locator("[data-ytbs-sec-btn='1']").first
                    clicked = False
                    if await target.count() > 0:
                        try:
                            await self.safe_click(target, timeout_ms=5000)
                            clicked = True
                        except Exception:
                            try:
                                clicked = bool(
                                    await target.evaluate(
                                        "(el) => { el.click(); return true; }"
                                    )
                                )
                            except Exception:
                                clicked = False
                    try:
                        await self.page.evaluate(
                            "() => document.querySelectorAll('[data-ytbs-sec-btn]').forEach(el => el.removeAttribute('data-ytbs-sec-btn'))"
                        )
                    except Exception:
                        pass
                    if clicked:
                        await wait_for_render_frame(self.page, frames=2, min_ms=150, timeout_ms=1200)
                        return True
                except Exception:
                    try:
                        await self.page.evaluate(
                            "() => document.querySelectorAll('[data-ytbs-sec-btn]').forEach(el => el.removeAttribute('data-ytbs-sec-btn'))"
                        )
                    except Exception:
                        pass

            try:
                sec = self.page.locator(secondary_sel).first
                if await sec.count() > 0 and await sec.is_visible():
                    await self.safe_click(sec, timeout_ms=5000)
                    await wait_for_render_frame(self.page, frames=2, min_ms=150, timeout_ms=1200)
                    return True
            except Exception:
                pass
            return False

        async def _is_confirm_visible() -> bool:
            try:
                if await _has_blocking_secondary_dialog():
                    return False
                if hasattr(self.page, "evaluate"):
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
                                const norm = (s) => (s || "").replace(/[\\u2018\\u2019\\u02bc]/g, "'").replace(/\\s+/g, " ").trim().toLowerCase();
                                const hasSecondaryActionIn = (root) => {
                                    if (!root) return false;
                                    return Array.from(
                                        root.querySelectorAll(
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
                                };
                                const direct = document.querySelectorAll(
                                    "[data-testid='upload-confirmation-dialog'], " +
                                    "ytcp-video-share-dialog tp-yt-paper-dialog, " +
                                    "ytcp-uploads-post-publish-dialog tp-yt-paper-dialog, " +
                                    "ytcp-video-share-dialog, " +
                                    "ytcp-uploads-post-publish-dialog"
                                );
                                for (const el of direct) {
                                    if (isVis(el)) return true;
                                }
                                // Post-schedule/post-publish 'Video processing / Processing will begin shortly' dialog
                                // (distinct from the secondary 'Checks still running -> Publish anyway / Got it' warning).
                                const stillProc = document.querySelector("ytcp-uploads-still-processing-dialog");
                                if (stillProc) {
                                    const spDlg = stillProc.querySelector("tp-yt-paper-dialog") || stillProc;
                                    if (isVis(spDlg) && !hasSecondaryActionIn(stillProc)) return true;
                                }
                                const phrases = [
                                    "video published", "video scheduled", "scheduled",
                                    "your video is set to", "share a link",
                                    "processing will begin shortly", "upload complete",
                                    "we'll check your video", "video processing",
                                    "已发布", "已發布", "已安排", "已排程", "已设时间",
                                    "上传完毕", "处理即将开始", "即將開始處理", "影片處理中"
                                ];
                                for (const dlg of document.querySelectorAll("tp-yt-paper-dialog")) {
                                    if (!isVis(dlg)) continue;
                                    // Skip active upload wizard dialog while wizard buttons/inputs are still shown.
                                    const hasWizardControls = Array.from(
                                        dlg.querySelectorAll(
                                            "#done-button, #next-button, #title-textarea, " +
                                            "[data-testid='done-publish-button'], [data-testid='next-step-button']"
                                        )
                                    ).some(isVis);
                                    if (hasWizardControls) continue;
                                    const txt = norm(dlg.innerText || "");
                                    if (
                                        txt.includes("still checking your content") ||
                                        txt.includes("we recommend taking another look") ||
                                        txt.includes("come back before your video is published") ||
                                        txt.includes("仍在检查") ||
                                        txt.includes("仍在檢查")
                                    ) {
                                        if (hasSecondaryActionIn(dlg)) continue;
                                    }
                                    const hasSecondary = Array.from(
                                        dlg.querySelectorAll(
                                            "#publish-button, #got-it-button, #confirm-button, " +
                                            "ytcp-button-shape button, button, ytcp-button"
                                        )
                                    ).some((b) => {
                                        if (!isVis(b)) return false;
                                        const id = (b.id || "").trim();
                                        const t = norm(b.innerText || b.getAttribute("aria-label") || "");
                                        return (
                                            id === "publish-button" ||
                                            id === "got-it-button" ||
                                            id === "confirm-button" ||
                                            t.includes("got it") ||
                                            t.includes("知道了") ||
                                            t.includes("我知道了") ||
                                            t.includes("了解") ||
                                            t.includes("publish anyway") ||
                                            t.includes("schedule anyway") ||
                                            t.includes("仍然发布") ||
                                            t.includes("照常发布")
                                        );
                                    });
                                    if (hasSecondary) continue;
                                    if (phrases.some((p) => txt.includes(p))) return true;
                                }
                                return false;
                            }"""
                        )
                    )
                conf = self.page.locator(confirm_sel).first
                return await conf.count() > 0 and await conf.is_visible()
            except Exception:
                return False

        async def _is_done_button_gone_cleanly() -> bool:
            """Return True when #done-button and #next-button are gone and no error/secondary warning is shown."""
            if await _has_blocking_secondary_dialog():
                return False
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
                            const doneOrNext = document.querySelectorAll(
                                "#done-button, #next-button, [data-testid='done-publish-button'], [data-testid='next-step-button']"
                            );
                            for (const el of doneOrNext) {
                                if (isVis(el)) return false;
                            }
                            const errors = document.querySelectorAll(
                                "[data-testid='upload-error-banner'], ytcp-uploads-dialog .error-short"
                            );
                            for (const err of errors) {
                                if (isVis(err) && (err.innerText || "").trim()) return false;
                            }
                            const secBtn = document.querySelector(
                                "ytcp-uploads-still-processing-dialog #publish-button, " +
                                "ytcp-uploads-still-processing-dialog #got-it-button"
                            );
                            if (isVis(secBtn)) return false;
                            return true;
                        }"""
                    )
                )
            except Exception:
                return False

        secondary_clicks = 0
        for _ in range(80):  # up to 20s
            if secondary_clicks < 3:
                if await _click_secondary_publish_dialog_action():
                    secondary_clicks += 1
                    continue

            if await _is_confirm_visible():
                await self.page.wait_for_timeout(400)
                return True

            if saw_uploads_dlg:
                if not await self.is_uploads_dialog_open() or await _is_done_button_gone_cleanly():
                    await self.page.wait_for_timeout(800)
                    return True

            await self.page.wait_for_timeout(250)

        # Fallback: first dismiss any late-appearing secondary dialog ('Got it' / 'Publish anyway'),
        # and only retry #done-button if the wizard modal is still open and unsubmitted.
        if await _has_blocking_secondary_dialog():
            await _click_secondary_publish_dialog_action()
            await self.page.wait_for_timeout(1500)

        if saw_uploads_dlg:
            still_open = await self.is_uploads_dialog_open()
            conf_vis = await _is_confirm_visible()
            done_gone = await _is_done_button_gone_cleanly()
            if still_open and not conf_vis and not done_gone:
                try:
                    if await btn.is_visible():
                        await self.safe_click(btn, timeout_ms=6000)
                        await self.page.wait_for_timeout(2500)
                        if await _has_blocking_secondary_dialog():
                            await _click_secondary_publish_dialog_action()
                            await self.page.wait_for_timeout(1000)
                except Exception:
                    pass
                still_open = await self.is_uploads_dialog_open()
                conf_vis = await _is_confirm_visible()
                done_gone = await _is_done_button_gone_cleanly()
                if still_open and not conf_vis and not done_gone:
                    raise BrowserError(
                        "PUBLISH_SAVE_DID_NOT_COMPLETE",
                        "YouTube Studio upload dialog stayed open after clicking Save/Publish (video may still be a Draft).",
                        channel_id=self.channel_id,
                    )
            return True
        return True

    async def advance_to_visibility_step(self) -> None:
        """Advance an open upload/draft dialog directly to the Visibility step (supports 4, 5, and 6 step wizards)."""
        try:
            vis_step = self.page.locator(
                "[test-id='REVIEW'], ytcp-stepper-badge:has-text('Visibility'), "
                "ytcp-stepper-badge:has-text('可见性'), ytcp-stepper-badge:has-text('公開範圍'), "
                "ytcp-stepper-badge:has-text('瀏覽權限')"
            ).first
            if await vis_step.count() > 0 and await vis_step.is_visible():
                await self.safe_click(vis_step, timeout_ms=4000)
                await self.page.wait_for_timeout(300)
                if await self.read_active_wizard_step() == "visibility":
                    return
        except Exception:
            pass
        for _ in range(7):
            try:
                if await self.read_active_wizard_step() == "visibility":
                    return
                vis_rb = self.page.locator(
                    "[data-testid='visibility-private'], tp-yt-paper-radio-button[name='PRIVATE'], #schedule-radio-button, #second-container-expand-button"
                ).first
                if await vis_rb.count() > 0 and await vis_rb.is_visible():
                    return
                step_now = await self.read_active_wizard_step()
                if step_now == "monetization":
                    await MonetizationPage(self.page, self.channel_id).handle_monetization()
                elif step_now == "ad_suitability":
                    await AdSuitabilityPage(self.page, self.channel_id).handle_ad_suitability()
                nxt = await self.find("next_step_button", stage="visibility_configuring", timeout_ms=2500)
                await self.safe_click(nxt, timeout_ms=5000)
                await self.page.wait_for_timeout(300)
            except Exception:
                break


class ContentPage(BaseStudioPage):
    async def open_draft_for_video(
        self,
        studio_url: str,
        video_id: str | None = None,
        expected_title: str | None = None,
    ) -> bool:
        """Open the YouTube Studio upload/draft dialog for an already-uploaded draft video without re-uploading."""
        await self.assert_safe_page()
        # 1. Check if the upload dialog is already open on the current page
        if await self.is_uploads_dialog_open():
            return True
        try:
            dlg = self.page.locator("#title-textarea #textbox, [data-testid='video-title-input']").first
            if await dlg.count() > 0 and await dlg.is_visible():
                return True
        except Exception:
            pass

        # 2. Navigate to Channel Content (/videos) to click 'Edit draft' on the uploaded video row
        base = (studio_url or "https://studio.youtube.com").strip()
        if not base.endswith(".html"):
            videos_url = f"{base.rstrip('/')}/videos"
            try:
                await self.page.goto(videos_url, wait_until="domcontentloaded", timeout=30000)
                await self.assert_safe_page()
                await self.page.locator("ytcp-video-row, [data-testid='content-video-row']").first.wait_for(state="visible", timeout=8000)
            except Exception:
                pass

        try:
            rows = self.page.locator("ytcp-video-row, [data-testid='content-video-row']")
            count = await rows.count()
            target_row = None
            for idx in range(min(count, 25)):
                row = rows.nth(idx)
                row_vid = (await row.get_attribute("data-video-id")) or ""
                if video_id and row_vid == video_id:
                    target_row = row
                    break
                if video_id:
                    link = row.locator(f"a[href*='/video/{video_id}']").first
                    if await link.count() > 0:
                        target_row = row
                        break
                if expected_title:
                    attr_title = (await row.get_attribute("data-video-title")) or ""
                    txt = (await row.inner_text()).lower()
                    if expected_title.strip().lower() in (attr_title.lower() + " " + txt):
                        target_row = row
                        break
            if target_row is None and count > 0 and video_id is None:
                target_row = rows.first

            if target_row is not None:
                try:
                    await target_row.hover(timeout=2000)
                except Exception:
                    pass
                edit_btn = target_row.locator(
                    "#primary-action-button button, .edit-draft-button button, .edit-draft-button, #edit-draft-button, ytcp-button.edit-draft-button, [aria-label*='Edit draft' i], [data-testid='edit-draft-button']"
                ).first
                if await edit_btn.count() > 0:
                    await self.safe_click(edit_btn, timeout_ms=6000)
                    await self.page.locator(
                        "ytcp-uploads-dialog tp-yt-paper-dialog, #title-textarea #textbox, [data-testid='video-title-input']"
                    ).first.wait_for(state="visible", timeout=8000)
                    return True
        except Exception:
            pass
        return False

    async def list_recent_videos(self) -> list[dict[str, str]]:
        """Read observable recent videos from YouTube Studio Content table (both mock & real Polymer DOM)."""
        await self.assert_safe_page()
        if hasattr(self.page, "evaluate"):
            try:
                raw_items = await self.page.evaluate(
                    """() => {
                        const rows = Array.from(document.querySelectorAll("[data-testid='content-video-row'], ytcp-video-row")).slice(0, 30);
                        return rows.map(row => {
                            let vid = row.getAttribute("data-video-id") || "";
                            let href = "";
                            const link = row.querySelector("a#video-title, a[href*='/video/'], a[href*='youtu.be/'], a[href*='watch?v=']");
                            if (link) {
                                href = link.getAttribute("href") || "";
                                if (!vid) {
                                    const m = href.match(/\\/video\\/([A-Za-z0-9_-]{6,20})/) ||
                                              href.match(/youtu\\.be\\/([A-Za-z0-9_-]{6,20})/) ||
                                              href.match(/[?&]v=([A-Za-z0-9_-]{6,20})/);
                                    if (m) vid = m[1];
                                }
                            }
                            let title = row.getAttribute("data-video-title") || "";
                            if (!title) {
                                const tEl = row.querySelector("#video-title, .video-title-text, a#video-title");
                                title = tEl ? (tEl.innerText || "").trim() : "";
                            }
                            if (!title) {
                                const lines = (row.innerText || "").split(/\\r?\\n/).map(s => s.trim()).filter(Boolean);
                                title = lines[0] || "";
                            }

                            let vis = (row.getAttribute("data-video-visibility") || "").trim().toLowerCase();
                            if (!vis) {
                                const vEl = row.querySelector(".tablecell-visibility, #privacy-select-button, ytcp-video-row .label-span");
                                const vRaw = (vEl ? vEl.innerText : "").trim().toLowerCase();
                                if (vRaw.includes("draft") || vRaw.includes("草稿")) vis = "draft";
                                else if (vRaw.includes("scheduled") || vRaw.includes("premiere") || vRaw.includes("已设时间") || vRaw.includes("定时") || vRaw.includes("已安排") || vRaw.includes("已排程") || vRaw.includes("排程")) vis = "scheduled";
                                else if (vRaw.includes("unlisted") || vRaw.includes("不公开") || vRaw.includes("不公開")) vis = "unlisted";
                                else if (vRaw.includes("private") || vRaw.includes("私享") || vRaw.includes("私人")) vis = "private";
                                else if (vRaw.includes("public") || vRaw.includes("公开") || vRaw.includes("公開")) vis = "public";
                            }

                            let sched = (row.getAttribute("data-video-schedule") || "").trim();
                            if (!sched) {
                                const dEl = row.querySelector(".tablecell-date");
                                sched = dEl ? (dEl.innerText || "").replace(/\\s+/g, " ").trim() : "";
                            }
                            return {
                                video_id: vid,
                                title: title.trim(),
                                visibility: vis,
                                schedule_text: sched,
                                url: vid ? ("https://youtu.be/" + vid) : href
                            };
                        });
                    }"""
                )
                return list(raw_items or [])
            except Exception:
                return []

        items: list[dict[str, str]] = []
        try:
            rows = self.page.locator("[data-testid='content-video-row'], ytcp-video-row")
            count = await rows.count()
            for idx in range(min(count, 25)):
                row = rows.nth(idx)
                vid = (await row.get_attribute("data-video-id")) or ""
                title = (await row.get_attribute("data-video-title")) or ""
                vis = (await row.get_attribute("data-video-visibility")) or ""
                sched = (await row.get_attribute("data-video-schedule")) or ""
                href = ""
                if not vid:
                    link = row.locator("a[href*='/video/']").first
                    if await link.count() > 0:
                        href = (await link.get_attribute("href")) or ""
                        vid = extract_youtube_video_id(href) or ""
                if not title:
                    raw_txt = await row.inner_text()
                    title = raw_txt.strip().splitlines()[0] if raw_txt else ""
                items.append(
                    {
                        "video_id": vid,
                        "title": title.strip(),
                        "visibility": vis.strip().lower(),
                        "schedule_text": sched.strip(),
                        "url": f"https://youtu.be/{vid}" if vid else href,
                    }
                )
        except Exception:
            pass
        return items


def _parse_timezone_offset_minutes(hint: str) -> int | None:
    """Parse 'GMT+08:00', 'UTC-5', 'GMT+8' from a Studio timezone hint into offset minutes."""
    m = re.search(r"(?:gmt|utc)\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?", str(hint or ""), re.IGNORECASE)
    if not m:
        return None
    sign = 1 if m.group(1) == "+" else -1
    hh = int(m.group(2))
    mm = int(m.group(3) or "0")
    if hh > 14 or mm > 59:
        return None
    return sign * (hh * 60 + mm)


def _extract_first_nonempty_line(text: str) -> str:
    """Return the first non-empty trimmed line from a potentially multiline UI label."""
    for line in str(text or "").splitlines():
        cleaned = line.strip()
        if cleaned:
            return cleaned
    return ""


def _parse_studio_date_text(
    raw: str,
    *,
    locale_hint: str = "",
    sample_hint: str = "",
) -> date | None:
    """Parse localized YouTube Studio date display/input text into a `date`."""
    clean = _extract_first_nonempty_line(raw)
    if not clean:
        return None

    m_iso = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", clean)
    if m_iso:
        try:
            return date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
        except ValueError:
            return None

    m_cjk = re.match(r"^(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日$", clean)
    if m_cjk:
        try:
            return date(int(m_cjk.group(1)), int(m_cjk.group(2)), int(m_cjk.group(3)))
        except ValueError:
            return None

    m_kr = re.match(r"^(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.?$", clean)
    if m_kr:
        try:
            return date(int(m_kr.group(1)), int(m_kr.group(2)), int(m_kr.group(3)))
        except ValueError:
            return None

    m_ymds = re.match(r"^(\d{4})/(\d{1,2})/(\d{1,2})$", clean)
    if m_ymds:
        try:
            return date(int(m_ymds.group(1)), int(m_ymds.group(2)), int(m_ymds.group(3)))
        except ValueError:
            return None

    m_dmy_word = re.match(r"^(\d{1,2})\s+([A-Za-z]+)\.?\s+(\d{4})$", clean)
    if m_dmy_word:
        day_num, mon_word, year_num = m_dmy_word.group(1), m_dmy_word.group(2), m_dmy_word.group(3)
        for fmt in ("%d %b %Y", "%d %B %Y"):
            try:
                return datetime.strptime(f"{int(day_num)} {mon_word} {year_num}", fmt).date()
            except ValueError:
                continue

    m_mdy_word = re.match(r"^([A-Za-z]+)\.?\s+(\d{1,2}),\s*(\d{4})$", clean)
    if m_mdy_word:
        mon_word, day_num, year_num = m_mdy_word.group(1), m_mdy_word.group(2), m_mdy_word.group(3)
        for fmt in ("%b %d %Y", "%B %d %Y"):
            try:
                return datetime.strptime(f"{mon_word} {int(day_num)} {year_num}", fmt).date()
            except ValueError:
                continue

    m_dot_dmy = re.match(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$", clean)
    if m_dot_dmy:
        try:
            return date(int(m_dot_dmy.group(3)), int(m_dot_dmy.group(2)), int(m_dot_dmy.group(1)))
        except ValueError:
            return None

    m_slash = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", clean)
    if m_slash:
        p1, p2, yr = int(m_slash.group(1)), int(m_slash.group(2)), int(m_slash.group(3))
        if p1 > 12 and p2 <= 12:
            prefer_mdy = False
        elif p2 > 12 and p1 <= 12:
            prefer_mdy = True
        else:
            sample_clean = _extract_first_nonempty_line(sample_hint)
            ms_hint = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", sample_clean)
            if ms_hint and int(ms_hint.group(1)) > 12:
                prefer_mdy = False
            elif ms_hint and int(ms_hint.group(2)) > 12:
                prefer_mdy = True
            else:
                prefer_mdy = locale_hint.strip().lower().startswith("en-us")
        try:
            return date(yr, p1, p2) if prefer_mdy else date(yr, p2, p1)
        except ValueError:
            try:
                return date(yr, p2, p1) if prefer_mdy else date(yr, p1, p2)
            except ValueError:
                return None

    return None


def _candidate_studio_date_strings(
    iso_date: str,
    observed_sample: str = "",
    locale_hint: str = "",
) -> list[str]:
    """Order date format candidates to match YouTube Studio's localized date picker first."""
    clean = (iso_date or "").strip()
    try:
        dt = datetime.strptime(clean, "%Y-%m-%d").date()
    except ValueError:
        return [clean] if clean else []

    d_mon_yyyy = f"{dt.day} {dt.strftime('%b %Y')}"
    d_mon_yyyy_pad = f"{dt.day:02d} {dt.strftime('%b %Y')}"
    mon_d_yyyy = f"{dt.strftime('%b')} {dt.day}, {dt.year}"
    mon_d_yyyy_pad = f"{dt.strftime('%b')} {dt.day:02d}, {dt.year}"
    cjk_ymd = f"{dt.year}年{dt.month}月{dt.day}日"
    cjk_ymd_pad = f"{dt.year}年{dt.month:02d}月{dt.day:02d}日"
    kr_ymd = f"{dt.year}. {dt.month}. {dt.day}."
    slash_ymd = f"{dt.year}/{dt.month}/{dt.day}"
    slash_ymd_pad = f"{dt.year}/{dt.month:02d}/{dt.day:02d}"
    dot_dmy = dt.strftime("%d.%m.%Y")
    dot_dmy_short = f"{dt.day}.{dt.month}.{dt.year}"
    slash_mdy = dt.strftime("%m/%d/%Y")
    slash_mdy_short = f"{dt.month}/{dt.day}/{dt.year}"
    slash_dmy = dt.strftime("%d/%m/%Y")
    slash_dmy_short = f"{dt.day}/{dt.month}/{dt.year}"

    sample = _extract_first_nonempty_line(observed_sample)
    loc_low = (locale_hint or "").strip().lower()
    ordered: list[str] = []
    if re.match(r"^\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日$", sample):
        ordered = [cjk_ymd, cjk_ymd_pad, slash_ymd, clean, d_mon_yyyy, mon_d_yyyy]
    elif re.match(r"^\d{4}\.\s*\d{1,2}\.\s*\d{1,2}\.?$", sample):
        ordered = [kr_ymd, clean, cjk_ymd, d_mon_yyyy, mon_d_yyyy]
    elif re.match(r"^\d{4}/\d{1,2}/\d{1,2}$", sample):
        ordered = [slash_ymd, slash_ymd_pad, clean, cjk_ymd, d_mon_yyyy, mon_d_yyyy]
    elif re.match(r"^\d{1,2}\s+[A-Za-z]{3,9}\.?\s+\d{4}$", sample):
        ordered = [d_mon_yyyy, d_mon_yyyy_pad, clean, mon_d_yyyy, slash_dmy, slash_mdy, cjk_ymd]
    elif re.match(r"^[A-Za-z]{3,9}\.?\s+\d{1,2},\s*\d{4}$", sample):
        ordered = [mon_d_yyyy, mon_d_yyyy_pad, d_mon_yyyy, clean, slash_mdy, slash_dmy, cjk_ymd]
    elif re.match(r"^\d{1,2}\.\d{1,2}\.\d{4}$", sample):
        ordered = [dot_dmy, dot_dmy_short, clean, d_mon_yyyy, mon_d_yyyy]
    elif re.match(r"^\d{1,2}/\d{1,2}/\d{4}$", sample):
        m_sl = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", sample)
        p1, p2 = (int(m_sl.group(1)), int(m_sl.group(2))) if m_sl else (0, 0)
        prefer_mdy = (p2 > 12 and p1 <= 12) or (p1 <= 12 and p2 <= 12 and loc_low.startswith("en-us"))
        if prefer_mdy:
            ordered = [slash_mdy, slash_mdy_short, slash_dmy, slash_dmy_short, clean, mon_d_yyyy, d_mon_yyyy]
        else:
            ordered = [slash_dmy, slash_dmy_short, slash_mdy, slash_mdy_short, clean, d_mon_yyyy, mon_d_yyyy]
    elif loc_low.startswith("zh"):
        ordered = [clean, cjk_ymd, slash_ymd, d_mon_yyyy, mon_d_yyyy]
    elif loc_low.startswith("en-us"):
        ordered = [clean, mon_d_yyyy, d_mon_yyyy, slash_mdy, slash_dmy]
    else:
        ordered = [clean, d_mon_yyyy, mon_d_yyyy, slash_dmy, slash_mdy, cjk_ymd]

    out: list[str] = []
    for item in ordered:
        if item and item not in out:
            out.append(item)
    return out


def _parse_studio_time_text(raw: str) -> tuple[int, int] | None:
    """Parse 24-hour, English 12-hour, or CJK/Korean 12-hour time text into `(hour24, minute)`."""
    clean = str(raw or "").strip().replace("：", ":")
    if not clean:
        return None

    m_cjk = re.match(
        r"^(上午|下午|午前|午後|오전|오후|凌晨|早上|中午|晚上)\s*(\d{1,2}):(\d{2})$",
        clean,
    )
    if m_cjk:
        mer, h, m = m_cjk.group(1), int(m_cjk.group(2)), int(m_cjk.group(3))
        if m > 59 or h > 23:
            return None
        if mer in ("下午", "午後", "오후", "晚上"):
            if h < 12:
                h += 12
        elif mer == "中午":
            if 1 <= h <= 11:
                h += 12
        else:
            if h == 12:
                h = 0
        return (h, m) if 0 <= h <= 23 else None

    m_ampm = re.match(r"^(\d{1,2}):(\d{2})\s*([AaPp][Mm])$", clean)
    if m_ampm:
        h, m, mer = int(m_ampm.group(1)), int(m_ampm.group(2)), m_ampm.group(3).upper()
        if not (1 <= h <= 12) or m > 59:
            return None
        if mer == "AM":
            h = 0 if h == 12 else h
        else:
            h = h if h == 12 else h + 12
        return (h, m)

    m_24 = re.match(r"^(\d{1,2}):(\d{2})$", clean)
    if m_24:
        h, m = int(m_24.group(1)), int(m_24.group(2))
        if 0 <= h <= 23 and 0 <= m <= 59:
            return (h, m)

    return None


def _candidate_studio_time_strings(
    hhmm: str,
    observed_sample: str = "",
    locale_hint: str = "",
) -> list[str]:
    """Order 24-hour, 12-hour AM/PM, and CJK time candidates to match YouTube Studio's time input."""
    clean = (hhmm or "").strip()
    try:
        dt = datetime.strptime(clean, "%H:%M")
    except ValueError:
        return [clean] if clean else []

    h24 = dt.strftime("%H:%M")
    hour12 = dt.hour % 12 or 12
    ampm = "AM" if dt.hour < 12 else "PM"
    h12_short = f"{hour12}:{dt.minute:02d} {ampm}"
    h12_padded = f"{hour12:02d}:{dt.minute:02d} {ampm}"

    zh_mer = "上午" if dt.hour < 12 else "下午"
    zh_short_sp = f"{zh_mer} {hour12}:{dt.minute:02d}"
    zh_short = f"{zh_mer}{hour12}:{dt.minute:02d}"
    zh_pad_sp = f"{zh_mer} {hour12:02d}:{dt.minute:02d}"
    zh_pad = f"{zh_mer}{hour12:02d}:{dt.minute:02d}"

    jp_mer = "午前" if dt.hour < 12 else "午後"
    jp_short = f"{jp_mer}{hour12}:{dt.minute:02d}"
    kr_mer = "오전" if dt.hour < 12 else "오후"
    kr_short = f"{kr_mer} {hour12}:{dt.minute:02d}"

    sample = (observed_sample or "").strip()
    sample_up = sample.upper()
    loc_low = (locale_hint or "").strip().lower()

    if "上午" in sample or "下午" in sample:
        ordered = [zh_short_sp, zh_short, zh_pad_sp, zh_pad, h24, h12_short, h12_padded]
    elif "午前" in sample or "午後" in sample:
        ordered = [jp_short, h24, h12_short]
    elif "오전" in sample or "오후" in sample:
        ordered = [kr_short, h24, h12_short]
    elif "AM" in sample_up or "PM" in sample_up:
        ordered = [h12_short, h12_padded, h24]
    elif loc_low.startswith("zh"):
        ordered = [h24, zh_short_sp, zh_short, h12_short, h12_padded]
    else:
        ordered = [h24, h12_short, h12_padded]

    out: list[str] = []
    for item in ordered:
        if item and item not in out:
            out.append(item)
    return out


async def _clear_and_fill_input(loc: Any, text: str) -> None:
    """Replace input value cleanly without appending onto prior text or triggering focus bleed."""
    target = await _resolve_editable_target(loc)
    await ensure_page_active(getattr(target, "page", None))
    tag = await target.evaluate("el => el.tagName.toLowerCase()")
    if tag in ("input", "textarea"):
        await target.click()
        try:
            await target.press("Control+a")
            await target.press("Backspace")
        except Exception:
            pass
        await target.fill(text)
        current = str(await target.input_value()).strip()
        if current != text.strip():
            await target.evaluate(
                """(el, val) => {
                    el.focus();
                    el.value = val;
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                    el.dispatchEvent(new Event('change', { bubbles: true }));
                }""",
                text,
            )
    else:
        await _fill_editable(target, text)


async def _resolve_editable_target(loc: Any) -> Any:
    """Ensure `loc` points to an actual `<input>`, `<textarea>`, or `[contenteditable]` element rather than a wrapper."""
    try:
        is_direct = await loc.evaluate(
            "el => ['input', 'textarea', 'select'].includes(el.tagName.toLowerCase()) || el.isContentEditable"
        )
        if is_direct:
            return loc
        child = loc.locator("input, textarea, [contenteditable='true'], #textbox").first
        if await child.count() > 0:
            return child
    except Exception:
        pass
    return loc


async def _fill_editable(loc: Any, text: str) -> None:
    target = await _resolve_editable_target(loc)
    await ensure_page_active(getattr(target, "page", None))
    tag = await target.evaluate("el => el.tagName.toLowerCase()")
    if tag in ("input", "textarea"):
        await target.fill(text)
    else:
        await target.click()
        try:
            await target.press("Control+a")
            await target.press("Backspace")
        except Exception:
            pass
        try:
            await target.fill(text)
        except Exception:
            await target.evaluate(
                """(el, val) => {
                    el.focus();
                    el.textContent = val;
                    el.dispatchEvent(new InputEvent('input', { bubbles: true }));
                    el.dispatchEvent(new Event('change', { bubbles: true }));
                }""",
                text,
            )
        # Ensure Polymer/YouTube Studio social-suggestions-textbox registers text change cleanly
        try:
            cur = (await target.inner_text()).strip()
            if not cur and text.strip():
                await target.evaluate(
                    """(el, val) => {
                        el.focus();
                        el.textContent = val;
                        el.dispatchEvent(new InputEvent('input', { bubbles: true }));
                        el.dispatchEvent(new Event('change', { bubbles: true }));
                    }""",
                    text,
                )
        except Exception:
            pass


async def _read_editable(loc: Any) -> str:
    target = await _resolve_editable_target(loc)
    tag = await target.evaluate("el => el.tagName.toLowerCase()")
    if tag in ("input", "textarea"):
        return str(await target.input_value()).strip()
    return str(await target.inner_text()).strip()
