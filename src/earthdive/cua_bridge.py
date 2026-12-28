"""Text-first browser driver abstraction (V1: Playwright CDP; V2: reserved cua-driver)."""
from __future__ import annotations

import json
import time
import urllib.request
from typing import Protocol

from playwright.sync_api import Browser, Page, sync_playwright

from .config import AppSpec


class BrowserDriver(Protocol):
    def is_ready(self, app: AppSpec) -> bool: ...
    def get_current_url(self, app: AppSpec) -> str: ...
    def navigate(self, app: AppSpec, url: str) -> str: ...
    def list_sidebar_links(self, app: AppSpec) -> list[dict]: ...
    def click_sidebar_match(self, app: AppSpec, query: str) -> dict | None: ...
    def fill_and_send(self, app: AppSpec, text: str, auto_submit: bool, image_paths: list[str] | None = None) -> dict: ...
    def read_latest_reply(self, app: AppSpec) -> dict: ...
    def stop_generation(self, app: AppSpec) -> dict: ...
    def ensure_think_enabled(self, app: AppSpec) -> dict: ...
    def switch_model(self, app: AppSpec, target_index: int | None = None) -> dict: ...
    def wait_for_reply(
        self,
        app: AppSpec,
        *,
        baseline_count: int = -1,
        baseline_text: str = "",
        stall_timeout_s: float = 120.0,
        max_nudges: int = 2,
        nudge_text: str = "Still there? Please continue.",
        poll_interval_s: float = 3.0,
        max_wait_s: float = 360.0,
    ) -> dict: ...


def cdp_is_alive(cdp_port: int, timeout: float = 0.8) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{int(cdp_port)}/json/version", timeout=timeout) as r:
            return r.status == 200 and b"webSocketDebuggerUrl" in r.read()
    except Exception:
        return False


def wait_for_cdp(cdp_port: int, timeout_s: float = 15.0) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if cdp_is_alive(cdp_port):
            return True
        time.sleep(0.25)
    return False


class PlaywrightCdpDriver:
    """Zero-screenshot, zero-focus-steal DOM driver over Edge/Chrome CDP."""

    def _with_page(self, app: AppSpec, fn):
        endpoint = f"http://127.0.0.1:{int(app.cdp_port)}"
        with sync_playwright() as p:
            browser: Browser = p.chromium.connect_over_cdp(endpoint, timeout=5000)
            page = self._pick_page(browser, app)
            if page is None:
                raise RuntimeError(f"No browser page found on {endpoint}")
            return fn(page)

    @staticmethod
    def _pick_page(browser: Browser, app: AppSpec) -> Page | None:
        pages: list[Page] = []
        for ctx in browser.contexts:
            pages.extend(ctx.pages)
        if not pages:
            return None
        for pg in pages:
            if app.is_url_allowed(pg.url):
                return pg
        return pages[0]

    def is_ready(self, app: AppSpec) -> bool:
        return cdp_is_alive(app.cdp_port)

    def get_current_url(self, app: AppSpec) -> str:
        return self._with_page(app, lambda page: page.url)

    def navigate(self, app: AppSpec, url: str) -> str:
        if not app.is_url_allowed(url):
            raise ValueError(f"URL blocked by allowed_domains: {url}")

        def _do(page: Page) -> str:
            page.goto(url, wait_until="domcontentloaded", timeout=15000)
            return page.url

        return self._with_page(app, _do)

    def list_sidebar_links(self, app: AppSpec) -> list[dict]:
        def _do(page: Page) -> list[dict]:
            return page.evaluate(
                """() => {
                    const out = [];
                    const seen = new Set();
                    const nodes = document.querySelectorAll("nav a, aside a, [role='navigation'] a, [role='listitem'], a[href*='/app/']");
                    for (const el of nodes) {
                        const text = (el.innerText || el.getAttribute('aria-label') || '').trim().replace(/\\s+/g, ' ');
                        if (!text || text.length > 120) continue;
                        const href = el.getAttribute('href') || '';
                        const key = text + '|' + href;
                        if (seen.has(key)) continue;
                        seen.add(key);
                        out.push({ text, href });
                    }
                    return out.slice(0, 80);
                }"""
            )

        return self._with_page(app, _do)

    def click_sidebar_match(self, app: AppSpec, query: str) -> dict | None:
        q = query.strip().lower()

        def _do(page: Page) -> dict | None:
            res = page.evaluate(
                """(q) => {
                    const nodes = Array.from(document.querySelectorAll("nav a, aside a, [role='navigation'] a, [role='listitem'], a[href*='/app/']"));
                    let best = null;
                    for (const el of nodes) {
                        const text = (el.innerText || el.getAttribute('aria-label') || '').trim().replace(/\\s+/g, ' ');
                        if (!text) continue;
                        const low = text.toLowerCase();
                        if (low === q) { best = { el, text, score: 100 }; break; }
                        if (low.includes(q)) {
                            if (!best || best.score < 60) best = { el, text, score: 60 };
                        }
                    }
                    if (!best) return null;
                    best.el.click();
                    return { text: best.text, score: best.score, href: best.el.getAttribute('href') || '' };
                }""",
                q,
            )
            if not res:
                return None
            page.wait_for_timeout(400)
            res["url"] = page.url
            return res

        return self._with_page(app, _do)

    def fill_and_send(self, app: AppSpec, text: str, auto_submit: bool, image_paths: list[str] | None = None) -> dict:
        images = list(image_paths or [])

        def _do(page: Page) -> dict:
            if not app.is_url_allowed(page.url):
                raise ValueError(f"Current URL outside allowed_domains: {page.url}")

            think_result = None
            if app.interaction.auto_enable_think:
                think_result = self._ensure_think_on_page(page, app, wait_s=4.0)
                if auto_submit and not think_result.get("enabled"):
                    page.wait_for_timeout(600)
                    think_result = self._ensure_think_on_page(page, app, wait_s=3.0)
                if auto_submit and think_result.get("clicked"):
                    # Let ChatGPT finish toggling Thinking mode before typing/sending
                    page.wait_for_timeout(400)

            if images:
                file_loc = page.locator(app.interaction.file_input_hint).first
                if file_loc.count() == 0:
                    raise RuntimeError(
                        f"No file input matched file_input_hint ({app.interaction.file_input_hint}) on {page.url}"
                    )
                file_loc.set_input_files(images, timeout=8000)
                page.wait_for_timeout(1200)

            loc = page.locator(app.interaction.input_hint).first
            loc.wait_for(state="visible", timeout=8000)
            if text:
                loc.click(timeout=3000)
                try:
                    loc.fill(text, timeout=4000)
                except Exception:
                    # Fallback for rich contenteditable editors (e.g. Quill / Gemini rich-textarea)
                    page.keyboard.press("Control+A")
                    page.keyboard.insert_text(text)

            submitted = False
            if auto_submit:
                btn = page.locator(app.interaction.submit_hint).first
                # When images are attached, wait briefly for thumbnail upload to finish enabling Send.
                wait_deadline = time.time() + (12.0 if images else 2.0)
                clicked = False
                while time.time() < wait_deadline:
                    try:
                        if btn.count() > 0 and btn.is_visible() and btn.is_enabled():
                            btn.click(timeout=4000)
                            clicked = True
                            break
                    except Exception:
                        pass
                    page.wait_for_timeout(300)
                if not clicked:
                    loc.click(timeout=3000)
                    page.keyboard.press("Enter")
                submitted = True
            return {
                "submitted": submitted,
                "char_count": len(text),
                "image_count": len(images),
                "attached_images": images,
                "think": think_result,
                "url": page.url,
            }

        return self._with_page(app, _do)

    @staticmethod
    def _read_page_reply(page: Page, app: AppSpec) -> dict:
        if not app.is_url_allowed(page.url):
            raise ValueError(f"Current URL outside allowed_domains: {page.url}")
        gen_loc = page.locator(app.interaction.generating_hint)
        is_gen = False
        try:
            is_gen = gen_loc.count() > 0 and gen_loc.first.is_visible()
        except Exception:
            is_gen = False

        replies = page.locator(app.interaction.reply_hint)
        cnt = replies.count()
        if cnt == 0:
            return {"is_generating": is_gen, "reply_text": "", "count": 0, "url": page.url}
        txt = replies.nth(cnt - 1).evaluate(
            """(el) => {
                // Avoid detached cloneNode(true).innerText (which drops block newlines and slows on rich image cards).
                const raw = (el.innerText || el.textContent || '').trim();
                const skipTexts = new Set();
                el.querySelectorAll("[role='toolbar'], button, mat-icon").forEach(n => {
                    const s = (n.innerText || '').trim();
                    if (s && s.length <= 24) skipTexts.add(s);
                });
                const lines = raw.split(/\\r?\\n/).map(l => l.trimEnd()).filter(l => {
                    const t = l.trim();
                    return t && !skipTexts.has(t);
                });
                return lines.join('\\n').replace(/\\n{3,}/g, '\\n\\n').trim();
            }"""
        )
        return {"is_generating": is_gen, "reply_text": txt, "count": cnt, "char_count": len(txt), "url": page.url}

    @staticmethod
    def _click_stop_on_page(page: Page, app: AppSpec) -> dict:
        if not app.is_url_allowed(page.url):
            raise ValueError(f"Current URL outside allowed_domains: {page.url}")
        gen_loc = page.locator(app.interaction.generating_hint)
        cnt = gen_loc.count()
        for i in range(cnt):
            btn = gen_loc.nth(i)
            try:
                if btn.is_visible():
                    btn.click(timeout=3000)
                    page.wait_for_timeout(400)
                    return {"stopped": True, "url": page.url}
            except Exception:
                continue
        return {"stopped": False, "url": page.url, "note": "No visible stop button"}

    @staticmethod
    def _ensure_think_on_page(page: Page, app: AppSpec, wait_s: float = 4.0) -> dict:
        """Wait for the Thinking/思考 button, click it if off, and verify aria-pressed=true (never turns it off)."""
        if not app.is_url_allowed(page.url):
            raise ValueError(f"Current URL outside allowed_domains: {page.url}")
        hint = (app.interaction.think_toggle_hint or "").strip()
        deadline = time.time() + max(0.5, float(wait_s))
        try:
            def _probe() -> dict:
                return page.evaluate(
                    """(hint) => {
                        const isVisible = (el) => {
                            const r = el.getBoundingClientRect();
                            return r.width > 0 && r.height > 0;
                        };
                        let btn = null;
                        if (hint) {
                            try {
                                for (const el of document.querySelectorAll(hint)) {
                                    if (isVisible(el)) { btn = el; break; }
                                }
                            } catch (_) {}
                        }
                        if (!btn) {
                            const re = /^(思考|深度思考|think|thinking|reason|reasoning)$/i;
                            for (const el of document.querySelectorAll('button, [role="button"], [role="switch"]')) {
                                if (!isVisible(el)) continue;
                                const txt = (el.innerText || el.textContent || '').trim().replace(/\\s+/g, ' ');
                                const aria = (el.getAttribute('aria-label') || '').trim();
                                if (re.test(txt) || re.test(aria)) { btn = el; break; }
                            }
                        }
                        if (!btn) return { found: false, enabled: false };
                        const pressed = btn.getAttribute('aria-pressed');
                        const checked = btn.getAttribute('aria-checked');
                        const already = pressed === 'true' || checked === 'true';
                        return {
                            found: true,
                            enabled: already,
                            text: (btn.innerText || '').trim(),
                            aria_pressed: pressed,
                            aria_checked: checked,
                        };
                    }""",
                    hint,
                )

            def _click() -> bool:
                return bool(page.evaluate(
                    """(hint) => {
                        const isVisible = (el) => {
                            const r = el.getBoundingClientRect();
                            return r.width > 0 && r.height > 0;
                        };
                        let btn = null;
                        if (hint) {
                            try {
                                for (const el of document.querySelectorAll(hint)) {
                                    if (isVisible(el)) { btn = el; break; }
                                }
                            } catch (_) {}
                        }
                        if (!btn) {
                            const re = /^(思考|深度思考|think|thinking|reason|reasoning)$/i;
                            for (const el of document.querySelectorAll('button, [role="button"], [role="switch"]')) {
                                if (!isVisible(el)) continue;
                                const txt = (el.innerText || el.textContent || '').trim().replace(/\\s+/g, ' ');
                                const aria = (el.getAttribute('aria-label') || '').trim();
                                if (re.test(txt) || re.test(aria)) { btn = el; break; }
                            }
                        }
                        if (!btn) return false;
                        btn.click();
                        return true;
                    }""",
                    hint,
                ))

            state = _probe()
            while not state.get("found") and time.time() < deadline:
                page.wait_for_timeout(300)
                state = _probe()
            if not state.get("found"):
                return {"found": False, "enabled": False, "clicked": False}
            if state.get("enabled"):
                return {**state, "clicked": False}

            clicked = _click()
            verify_deadline = time.time() + 2.0
            while time.time() < verify_deadline:
                page.wait_for_timeout(250)
                state = _probe()
                if state.get("enabled"):
                    return {**state, "clicked": clicked}
            return {**state, "clicked": clicked}
        except Exception as exc:
            return {"found": False, "enabled": False, "error": str(exc)}

    @staticmethod
    def _switch_model_on_page(page: Page, app: AppSpec, target_index: int | None = None) -> dict:
        """Open the model picker dropdown and pick the target model.

        Default rule when target_index is None:
          - 3 options available -> pick index 1 (middle)
          - 4 options available -> pick index 1 (2nd item)
          - otherwise -> min(1, count - 1)
        """
        if not app.is_url_allowed(page.url):
            raise ValueError(f"Current URL outside allowed_domains: {page.url}")
        picker_hint = (app.interaction.model_picker_hint or "").strip() or (
            "button[data-test-id*='bard-mode-menu'], "
            "button[aria-label*='mode picker'], "
            "button[aria-label*='model'], "
            "button[aria-label*='模型'], "
            "[data-test-id='model-switcher-button'], "
            "button[aria-haspopup='menu']"
        )
        option_hint = (app.interaction.model_option_hint or "").strip() or (
            "[role='menuitemradio'], [role='menuitem'], [role='option'], "
            ".mat-mdc-menu-content button, .mat-mdc-menu-panel button, [data-test-id*='mode-option']"
        )
        try:
            opened = page.evaluate(
                """(pickerHint) => {
                    const isVisible = (el) => {
                        const r = el.getBoundingClientRect();
                        return r.width > 0 && r.height > 0;
                    };
                    const candidates = [];
                    for (const el of document.querySelectorAll(pickerHint)) {
                        if (!isVisible(el)) continue;
                        const r = el.getBoundingClientRect();
                        const txt = (el.innerText || el.getAttribute('aria-label') || '').trim().replace(/\\s+/g, ' ');
                        if (!txt || txt.length > 60) continue;
                        // Prefer buttons near the top bar (model picker sits in the header)
                        candidates.push({ el, txt, top: r.top });
                    }
                    if (!candidates.length) return { opened: false, reason: 'no_picker_button' };
                    candidates.sort((a, b) => a.top - b.top);
                    const picked = candidates[0];
                    picked.el.click();
                    return { opened: true, picker_text: picked.txt, top: Math.round(picked.top) };
                }""",
                picker_hint,
            )
            if not opened.get("opened"):
                return {"ok": False, **opened}
            page.wait_for_timeout(450)
            chosen = page.evaluate(
                """([optionHint, reqIdx]) => {
                    const isVisible = (el) => {
                        const r = el.getBoundingClientRect();
                        return r.width > 0 && r.height > 0;
                    };
                    const items = [];
                    const seen = new Set();
                    for (const el of document.querySelectorAll(optionHint)) {
                        if (!isVisible(el)) continue;
                        if (el.disabled || el.getAttribute('aria-disabled') === 'true') continue;
                        const txt = (el.innerText || el.getAttribute('aria-label') || '').trim().replace(/\\s+/g, ' ');
                        if (!txt || txt.length > 100 || seen.has(txt)) continue;
                        seen.add(txt);
                        items.push({ el, txt });
                    }
                    const count = items.length;
                    if (count === 0) return { ok: false, reason: 'no_menu_options', count: 0 };
                    let idx;
                    if (reqIdx !== null && reqIdx !== undefined) {
                        idx = Math.max(0, Math.min(count - 1, reqIdx));
                    } else if (count === 3 || count === 4) {
                        idx = 1;
                    } else {
                        idx = Math.min(1, count - 1);
                    }
                    const target = items[idx];
                    target.el.click();
                    return {
                        ok: true,
                        count,
                        chosen_index: idx,
                        chosen_text: target.txt,
                        all_options: items.map(x => x.txt),
                    };
                }""",
                [option_hint, target_index],
            )
            page.wait_for_timeout(300)
            return {**opened, **chosen}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def read_latest_reply(self, app: AppSpec) -> dict:
        return self._with_page(app, lambda page: self._read_page_reply(page, app))

    def stop_generation(self, app: AppSpec) -> dict:
        return self._with_page(app, lambda page: self._click_stop_on_page(page, app))

    def ensure_think_enabled(self, app: AppSpec) -> dict:
        return self._with_page(app, lambda page: self._ensure_think_on_page(page, app))

    def switch_model(self, app: AppSpec, target_index: int | None = None) -> dict:
        return self._with_page(app, lambda page: self._switch_model_on_page(page, app, target_index))

    def wait_for_reply(
        self,
        app: AppSpec,
        *,
        baseline_count: int = -1,
        baseline_text: str = "",
        stall_timeout_s: float = 120.0,
        max_nudges: int = 2,
        nudge_text: str = "Still there? Please continue.",
        poll_interval_s: float = 3.0,
        max_wait_s: float = 360.0,
    ) -> dict:
        """Reuse a single CDP session while polling so we never respawn Playwright per poll."""

        def _do(page: Page) -> dict:
            start_ts = time.time()
            last_change_ts = start_ts
            last_text = baseline_text
            last_count = baseline_count
            saw_generating = False
            saw_new_content = False
            nudges = 0
            stop_results: list[dict] = []
            model_switches: list[dict] = []
            poll_ms = int(max(1.0, float(poll_interval_s)) * 1000)
            stall_s = max(10.0, float(stall_timeout_s))
            deadline = start_ts + max(stall_s, float(max_wait_s))

            while time.time() < deadline:
                cur = self._read_page_reply(page, app)
                txt = cur.get("reply_text") or ""
                cnt = int(cur.get("count") or 0)
                is_gen = bool(cur.get("is_generating"))

                if is_gen:
                    saw_generating = True
                if baseline_count >= 0:
                    if cnt > baseline_count or (txt and txt != baseline_text):
                        saw_new_content = True
                elif txt or cnt > 0:
                    saw_new_content = True

                if txt != last_text or cnt != last_count:
                    last_text = txt
                    last_count = cnt
                    last_change_ts = time.time()

                # Never return a stale previous-turn reply right after send_message
                if not is_gen and (saw_new_content or saw_generating) and (txt or cnt > 0):
                    return {
                        "ok": True,
                        "reply_text": txt,
                        "count": cnt,
                        "is_generating": False,
                        "nudges": nudges,
                        "elapsed_s": round(time.time() - start_ts, 1),
                        "url": cur.get("url", ""),
                    }

                stalled_for = time.time() - last_change_ts
                if (is_gen or not saw_new_content) and stalled_for >= stall_s and nudges < int(max_nudges):
                    if is_gen:
                        st_res = self._click_stop_on_page(page, app)
                        stop_results.append(st_res)
                        page.wait_for_timeout(1200)
                    # Auto-fallback to middle/2nd model on first stall (e.g. Gemini Neon stuck)
                    if app.interaction.fallback_on_stall and not model_switches:
                        sw_res = self._switch_model_on_page(page, app, target_index=None)
                        model_switches.append(sw_res)
                        page.wait_for_timeout(600)
                    if app.interaction.auto_enable_think:
                        self._ensure_think_on_page(page, app)
                    loc = page.locator(app.interaction.input_hint).first
                    loc.wait_for(state="visible", timeout=6000)
                    loc.click(timeout=3000)
                    try:
                        loc.fill(nudge_text, timeout=4000)
                    except Exception:
                        page.keyboard.press("Control+A")
                        page.keyboard.insert_text(nudge_text)
                    btn = page.locator(app.interaction.submit_hint).first
                    if btn.count() > 0 and btn.is_visible() and btn.is_enabled():
                        btn.click(timeout=4000)
                    else:
                        page.keyboard.press("Enter")
                    nudges += 1
                    last_change_ts = time.time()
                    continue

                page.wait_for_timeout(poll_ms)

            final = self._read_page_reply(page, app)
            return {
                "ok": False,
                "error": "wait_for_reply timed out",
                "reply_text": final.get("reply_text", ""),
                "is_generating": bool(final.get("is_generating")),
                "nudges": nudges,
                "stop_results": stop_results,
                "model_switches": model_switches,
                "elapsed_s": round(time.time() - start_ts, 1),
                "url": final.get("url", ""),
            }

        return self._with_page(app, _do)


def build_driver(backend: str, cua_endpoint: str = "") -> PlaywrightCdpDriver:
    if backend == "cdp":
        return PlaywrightCdpDriver()
    raise NotImplementedError(
        f"Driver backend '{backend}' is reserved for V2 (endpoint={cua_endpoint}). Use driver_backend: 'cdp' in apps.yaml."
    )
