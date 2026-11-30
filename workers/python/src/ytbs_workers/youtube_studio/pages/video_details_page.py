"""YouTube Studio Video Details, Video Elements, Checks, Visibility, and Content Page Objects."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re
from typing import Any

from ytbs_workers.browser import BrowserError

from .base_page import BaseStudioPage
from .upload_page import extract_youtube_video_id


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

    async def set_audience(self, audience_setting: str) -> None:
        if audience_setting == "made_for_kids":
            loc = await self.find("audience_made_for_kids", stage="details_saving", timeout_ms=4000)
            await self.safe_click(loc, timeout_ms=6000)
        elif audience_setting == "not_made_for_kids":
            loc = await self.find("audience_not_made_for_kids", stage="details_saving", timeout_ms=4000)
            await self.safe_click(loc, timeout_ms=6000)

    async def set_tags(self, tags: list[str]) -> None:
        cleaned = [str(t).strip() for t in tags if str(t).strip()]
        if not cleaned:
            return

        # In YouTube Studio, Tags are inside the collapsible "Show more" section.
        loc = None
        try:
            loc = await self.find("tags_input", stage="details_saving", timeout_ms=1000)
        except Exception:
            show_more = await self.find("show_more_button", stage="details_saving", timeout_ms=4000)
            await self.safe_click(show_more, timeout_ms=6000)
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
        await self.page.wait_for_timeout(250)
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
            await self.page.wait_for_timeout(220)
            if await self._check_playlist_in_dialog(dialog, clean_name, playlist_id=playlist_id):
                return True
        return False

    async def set_playlist(self, playlist_name: str, *, playlist_id: str | None = None) -> None:
        clean_name = (playlist_name or "").strip()
        if not clean_name:
            return

        # 1. Mock Studio or flat input fast path
        try:
            flat_loc = self.page.locator("[data-testid='video-playlist-input'], input[aria-label='Playlist']").first
            if await flat_loc.count() > 0 and await flat_loc.is_visible():
                await _fill_editable(flat_loc, clean_name)
                return
        except Exception:
            pass

        # 2. Real YouTube Studio dropdown + ytcp-playlist-dialog path
        try:
            trigger = await self.find("playlist_dropdown_trigger", stage="details_saving", timeout_ms=4000)
            await self.safe_click(trigger, timeout_ms=6000)

            dialog = await self.find("playlist_dialog", stage="details_saving", timeout_ms=5000)
            matched = await self._find_and_select_playlist_in_open_dialog(
                dialog, clean_name, playlist_id=playlist_id
            )

            # Retry once by closing and reopening the playlist dialog before ever creating a new playlist
            # (eliminates transient YouTube Studio first-open load races & avoids accidental duplicate playlists).
            if not matched:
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
                # Create the missing playlist directly inside YouTube Studio's upload playlist dialog
                new_btn = await self.find(
                    "playlist_dialog_new_button", stage="details_saving", timeout_ms=3500
                )
                await new_btn.click(timeout=5000)
                await self.page.wait_for_timeout(300)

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
                f"Failed selecting/creating playlist '{clean_name}' in YouTube Studio: {exc}",
                channel_id=self.channel_id,
            ) from exc

    async def click_next(self) -> None:
        btn = await self.find("next_step_button", stage="details_saving", timeout_ms=4000)
        await self.safe_click(btn, timeout_ms=6000)


class VideoElementsPage(BaseStudioPage):
    async def upload_subtitle(self, srt_path: str, language: str = "") -> bool:
        """Upload an SRT subtitle file inside the Video Elements step and verify real DOM confirmation."""
        await self.assert_safe_page()
        resolved = str(Path(srt_path).resolve())

        try:
            add_btn = await self.find("add_subtitles_button", stage="details_saving", timeout_ms=1500)
            await add_btn.click()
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
                        try:
                            await lang_loc.select_option(label=clean_lang)
                        except Exception:
                            pass
                else:
                    await _fill_editable(lang_loc, clean_lang)
            except Exception:
                pass

        try:
            done_btn = await self.find("subtitle_done_button", stage="details_saving", timeout_ms=2000)
            await done_btn.click()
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

        # 2. Real YouTube Studio: open #datepicker-trigger -> ytcp-date-picker dialog
        try:
            dp_input = self.page.locator("ytcp-date-picker input").first
            if await dp_input.count() == 0 or not await dp_input.is_visible():
                trigger = self.page.locator("#datepicker-trigger").first
                if await trigger.count() > 0 and await trigger.is_visible():
                    await self.safe_click(trigger, timeout_ms=5000)
        except Exception:
            pass

        trigger_text = ""
        try:
            trg = self.page.locator("#datepicker-trigger").first
            if await trg.count() > 0:
                trigger_text = (await trg.inner_text()).strip()
        except Exception:
            pass

        d_loc = await self.find("schedule_date_input", stage="visibility_configuring", timeout_ms=4000)
        initial_val = await _read_editable(d_loc)
        candidates = _candidate_studio_date_strings(date_str, trigger_text or initial_val)

        date_applied = False
        for cand in candidates:
            await _clear_and_fill_input(d_loc, cand)
            try:
                await d_loc.press("Enter")
            except Exception:
                pass
            await self.page.wait_for_timeout(150)

            if not await self._has_schedule_picker_error("ytcp-date-picker"):
                date_applied = True
                break

        if not date_applied:
            raise BrowserError(
                "SCHEDULE_INVALID_DATETIME",
                f"YouTube Studio rejected scheduled date '{date_str}' (tried formats: {candidates}).",
                channel_id=self.channel_id,
            )

        # Close ONLY ytcp-date-picker overlay (NEVER press Escape, which dismisses ytcp-uploads-dialog into Draft!)
        await self._dismiss_date_picker()

        t_loc = await self.find("schedule_time_input", stage="visibility_configuring", timeout_ms=4000)
        in_date_picker = await t_loc.evaluate("el => !!el.closest('ytcp-date-picker')")
        if in_date_picker:
            raise BrowserError(
                "SCHEDULE_INVALID_DATETIME",
                "Resolved schedule_time_input inside ytcp-date-picker instead of time field.",
                channel_id=self.channel_id,
            )

        initial_time = await _read_editable(t_loc)
        time_candidates = _candidate_studio_time_strings(time_str, initial_time)
        time_applied = False
        for t_cand in time_candidates:
            await _clear_and_fill_input(t_loc, t_cand)
            try:
                await t_loc.press("Enter")
            except Exception:
                pass
            await self.page.wait_for_timeout(140)
            if not await self._has_schedule_picker_error("#time-of-day-container, ytcp-time-of-day-picker"):
                time_applied = True
                break

        # Blur time input & close ONLY inner time-picker dropdown (NEVER press Escape!)
        try:
            await t_loc.evaluate(
                """(el) => {
                    const inp = (el.matches("input, textarea") ? el : el.querySelector("input, textarea")) || el;
                    if (inp && typeof inp.blur === "function") inp.blur();
                    document.querySelectorAll(
                        "ytcp-time-of-day-picker tp-yt-paper-dialog, ytcp-time-of-day-picker tp-yt-iron-dropdown, #time-of-day-container tp-yt-paper-dialog, #time-of-day-container tp-yt-iron-dropdown"
                    ).forEach(dlg => {
                        if (typeof dlg.close === "function") dlg.close();
                    });
                }"""
            )
        except Exception:
            pass
        await self.page.wait_for_timeout(150)

        if not time_applied or await self._has_schedule_picker_error("#time-of-day-container, #schedule-type, ytcp-date-picker"):
            raise BrowserError(
                "SCHEDULE_INVALID_DATETIME",
                f"YouTube Studio reported an invalid scheduled date/time for '{date_str} {time_str}'.",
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
        # 'Checks still running -> Publish anyway' confirmation dialog, a 'Video published' share modal,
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
            "ytcp-uploads-still-processing-dialog ytcp-button:has-text('Publish'), "
            "ytcp-uploads-still-processing-dialog button:has-text('Publish'), "
            "ytcp-uploads-still-processing-dialog button:has-text('Schedule'), "
            "ytcp-uploads-still-processing-dialog button:has-text('Save'), "
            "tp-yt-paper-dialog:has-text('still checking') button:has-text('Publish'), "
            "button:has-text('Publish anyway'), "
            "button:has-text('Schedule anyway'), "
            "ytcp-button:has-text('仍然发布'), "
            "ytcp-button:has-text('照常发布'), "
            "button:has-text('仍然发布'), "
            "button:has-text('仍要發布')"
        )

        async def _is_confirm_visible() -> bool:
            try:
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
                                // (distinct from the secondary 'Checks still running -> Publish anyway' warning).
                                const stillProc = document.querySelector("ytcp-uploads-still-processing-dialog");
                                if (stillProc) {
                                    const spDlg = stillProc.querySelector("tp-yt-paper-dialog") || stillProc;
                                    const hasSecondaryAction = Array.from(
                                        stillProc.querySelectorAll("#publish-button, button, ytcp-button")
                                    ).some((b) => {
                                        if (!isVis(b)) return false;
                                        const t = (b.innerText || "").toLowerCase();
                                        return (
                                            b.id === "publish-button" ||
                                            t.includes("publish") ||
                                            t.includes("schedule") ||
                                            t.includes("仍然发布") ||
                                            t.includes("照常发布") ||
                                            t.includes("仍要發布")
                                        );
                                    });
                                    if (isVis(spDlg) && !hasSecondaryAction) return true;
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
                                    const hasSecondary = Array.from(
                                        dlg.querySelectorAll("#publish-button, button, ytcp-button")
                                    ).some((b) => {
                                        if (!isVis(b)) return false;
                                        const t = (b.innerText || "").toLowerCase();
                                        return (
                                            b.id === "publish-button" ||
                                            t.includes("publish anyway") ||
                                            t.includes("schedule anyway") ||
                                            t.includes("仍然发布") ||
                                            t.includes("照常发布")
                                        );
                                    });
                                    if (hasSecondary) continue;
                                    const txt = (dlg.innerText || "").toLowerCase();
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
                            const secBtn = document.querySelector("ytcp-uploads-still-processing-dialog #publish-button");
                            if (isVis(secBtn)) return false;
                            return true;
                        }"""
                    )
                )
            except Exception:
                return False

        clicked_secondary = False
        for _ in range(80):  # up to 20s
            if not clicked_secondary:
                try:
                    sec = self.page.locator(secondary_sel).first
                    if await sec.count() > 0 and await sec.is_visible():
                        await self.safe_click(sec, timeout_ms=5000)
                        clicked_secondary = True
                        await self.page.wait_for_timeout(300)
                        continue
                except Exception:
                    pass

            if await _is_confirm_visible():
                await self.page.wait_for_timeout(400)
                return True

            if saw_uploads_dlg:
                if not await self.is_uploads_dialog_open() or await _is_done_button_gone_cleanly():
                    await self.page.wait_for_timeout(800)
                    return True

            await self.page.wait_for_timeout(250)

        # Fallback: if upload dialog is STILL open and unsubmitted in real Studio, retry click once
        if saw_uploads_dlg:
            try:
                if await btn.is_visible():
                    await self.safe_click(btn, timeout_ms=6000)
                    await self.page.wait_for_timeout(2500)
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
        """Advance an open upload/draft dialog directly to the Visibility step."""
        try:
            vis_step = self.page.locator("#step-badge-3, [test-id='REVIEW']").first
            if await vis_step.count() > 0 and await vis_step.is_visible():
                await self.safe_click(vis_step, timeout_ms=4000)
                await self.page.wait_for_timeout(300)
                return
        except Exception:
            pass
        for _ in range(3):
            try:
                vis_rb = self.page.locator(
                    "[data-testid='visibility-private'], tp-yt-paper-radio-button[name='PRIVATE'], #schedule-radio-button, #second-container-expand-button"
                ).first
                if await vis_rb.count() > 0 and await vis_rb.is_visible():
                    return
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
                                else if (vRaw.includes("scheduled") || vRaw.includes("premiere") || vRaw.includes("已设时间") || vRaw.includes("定时") || vRaw.includes("已安排")) vis = "scheduled";
                                else if (vRaw.includes("unlisted") || vRaw.includes("不公开")) vis = "unlisted";
                                else if (vRaw.includes("private") || vRaw.includes("私享") || vRaw.includes("私人")) vis = "private";
                                else if (vRaw.includes("public") || vRaw.includes("公开")) vis = "public";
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


def _candidate_studio_date_strings(iso_date: str, observed_sample: str = "") -> list[str]:
    """Order date format candidates to match YouTube Studio's localized date picker first."""
    clean = (iso_date or "").strip()
    try:
        dt = datetime.strptime(clean, "%Y-%m-%d").date()
    except ValueError:
        return [clean] if clean else []

    d_mon_yyyy = f"{dt.day} {dt.strftime('%b %Y')}"
    mon_d_yyyy = f"{dt.strftime('%b')} {dt.day}, {dt.year}"
    slash_mdy = dt.strftime("%m/%d/%Y")
    slash_dmy = dt.strftime("%d/%m/%Y")

    sample = (observed_sample or "").strip()
    ordered: list[str] = []
    if re.match(r"^\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}$", sample):
        ordered = [d_mon_yyyy, clean, mon_d_yyyy, slash_dmy, slash_mdy]
    elif re.match(r"^[A-Za-z]{3,9}\s+\d{1,2},\s*\d{4}$", sample):
        ordered = [mon_d_yyyy, d_mon_yyyy, clean, slash_mdy, slash_dmy]
    elif "/" in sample:
        ordered = [slash_mdy, slash_dmy, clean, d_mon_yyyy, mon_d_yyyy]
    else:
        ordered = [clean, d_mon_yyyy, mon_d_yyyy, slash_mdy, slash_dmy]

    out: list[str] = []
    for item in ordered:
        if item and item not in out:
            out.append(item)
    return out


def _candidate_studio_time_strings(hhmm: str, observed_sample: str = "") -> list[str]:
    """Order 24-hour and 12-hour AM/PM candidates to match YouTube Studio's localized time input."""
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

    sample_up = (observed_sample or "").strip().upper()
    if "AM" in sample_up or "PM" in sample_up:
        ordered = [h12_short, h12_padded, h24]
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
