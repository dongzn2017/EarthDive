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
                "url": page.url,
            }

        return self._with_page(app, _do)

    def read_latest_reply(self, app: AppSpec) -> dict:
        def _do(page: Page) -> dict:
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
            # Extract clean text while dropping action toolbar labels (thumb_up, content_copy, etc.)
            txt = replies.nth(cnt - 1).evaluate(
                """(el) => {
                    const clone = el.cloneNode(true);
                    clone.querySelectorAll("[role='toolbar'], button, mat-icon, [aria-hidden='true']").forEach(n => n.remove());
                    return (clone.innerText || clone.textContent || '').trim();
                }"""
            )
            return {"is_generating": is_gen, "reply_text": txt, "count": cnt, "url": page.url}

        return self._with_page(app, _do)

    def stop_generation(self, app: AppSpec) -> dict:
        def _do(page: Page) -> dict:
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

        return self._with_page(app, _do)


def build_driver(backend: str, cua_endpoint: str = "") -> PlaywrightCdpDriver:
    if backend == "cdp":
        return PlaywrightCdpDriver()
    raise NotImplementedError(
        f"Driver backend '{backend}' is reserved for V2 (endpoint={cua_endpoint}). Use driver_backend: 'cdp' in apps.yaml."
    )
