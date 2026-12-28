"""The 7 bounded EarthDive V1 business actions (with baseline anti-stale-reply & stall auto-nudge)."""
from __future__ import annotations

import os
import pathlib
import shutil
import threading
import time
from typing import Literal

_ALLOWED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}


def _detect_browser_bin(configured: str) -> str:
    if configured and pathlib.Path(configured).is_file():
        return configured
    candidates = [
        pathlib.Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / r"Microsoft\Edge\Application\msedge.exe",
        pathlib.Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / r"Microsoft\Edge\Application\msedge.exe",
        pathlib.Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / r"Google\Chrome\Application\chrome.exe",
        pathlib.Path(os.environ.get("LOCALAPPDATA", ""))
        / r"Google\Chrome\Application\chrome.exe",
    ]
    for c in candidates:
        if c and c.is_file():
            return str(c)
    for exe in ("msedge.exe", "chrome.exe", "chromium"):
        found = shutil.which(exe)
        if found:
            return found
    raise RuntimeError(
        "No Chromium-based browser found. Install Microsoft Edge or Google Chrome, "
        "or set global.default_browser_bin in apps.yaml."
    )

from .config import EarthDiveConfig
from .cua_bridge import BrowserDriver, build_driver, wait_for_cdp
from .state import CockpitState
from .win32_dock import dock_hwnd, find_browser_pids_by_profile, find_hwnd_for_pids, launch_sandbox_app, wait_for_hwnd


class EarthDiveActions:
    """All safety guards and allowlist checks live here in Python, not in prompts."""

    def __init__(self, cfg: EarthDiveConfig, state: CockpitState | None = None, driver: BrowserDriver | None = None):
        self.cfg = cfg
        self.state = state or CockpitState()
        self.driver = driver or build_driver(cfg.global_.driver_backend, cfg.global_.cua_driver_endpoint)
        self._launch_lock = threading.Lock()
        self._last_launch: dict[str, float] = {}

    def _ensure_running(self, app_name: str) -> tuple[int, int]:
        spec = self.cfg.require_app(app_name)
        profile_dir = spec.resolved_profile_dir()
        with self._launch_lock:
            pids = find_browser_pids_by_profile(profile_dir)
            hwnd = find_hwnd_for_pids(pids)
            cdp_ok = self.driver.is_ready(spec)

            # Fast path: already running with live CDP
            if pids and cdp_ok and hwnd:
                return pids[0], hwnd

            # Hard single-instance guard: NEVER spawn a duplicate window if profile is occupied without CDP
            if pids and not cdp_ok:
                raise RuntimeError(
                    f"BLOCKED (do not retry): '{app_name}' profile is already open by non-CDP PID {pids[0]} "
                    f"without the configured local debug port. Close that window first, then reopen via EarthDive."
                )

            # Cooldown guard: prevent rapid retry storms from spawning multiple windows
            now = time.time()
            last = self._last_launch.get(app_name, 0.0)
            if now - last < 15.0:
                if wait_for_cdp(spec.cdp_port, timeout_s=8.0):
                    pid, hwnd = wait_for_hwnd(profile_dir, timeout_s=6.0)
                    if pid and hwnd:
                        return pid, hwnd
                raise RuntimeError(
                    f"BLOCKED (cooldown): '{app_name}' was launched {now - last:.1f}s ago and is still starting. "
                    "Wait briefly before calling again."
                )

            self._last_launch[app_name] = now
            browser_bin = _detect_browser_bin(self.cfg.global_.default_browser_bin)
            launch_sandbox_app(
                browser_bin=browser_bin,
                profile_dir=profile_dir,
                entry_url=spec.entry_url,
                rect=spec.window.rect,
                cdp_port=spec.cdp_port,
            )
            wait_for_cdp(spec.cdp_port, timeout_s=15.0)
            pid, hwnd = wait_for_hwnd(profile_dir, timeout_s=12.0)
            if not pid or not hwnd:
                raise RuntimeError(
                    f"Could not bind sandbox window for '{app_name}'. "
                    "Do not retry blindly; check whether the browser exited or the profile is locked."
                )
            return pid, hwnd

    def focus_workspace(self, app: str) -> dict:
        """Action 1: Ensure allowlisted sandbox app is running, dock to fixed rect, and bind."""
        spec = self.cfg.require_app(app)
        pid, hwnd = self._ensure_running(app)
        dock_hwnd(hwnd, "reset_pos", spec.window.rect, spec.window.always_on_top, focus=True)
        self.state.lock(app, pid=pid, hwnd=hwnd)
        out: dict = {
            "ok": True,
            "app": app,
            "pid": pid,
            "hwnd": hwnd,
            "status": "focused",
            "rect": list(spec.window.rect),
        }
        if spec.interaction.auto_enable_think:
            try:
                out["think"] = self.driver.ensure_think_enabled(spec)
            except Exception as exc:
                out["think"] = {"found": False, "enabled": False, "error": str(exc)}
        return out

    def switch_chat(self, app: str, alias_or_query: str) -> dict:
        """Action 2: Stay in current chat by default; avoid opening blank /app chats unless asked."""
        spec = self.cfg.require_app(app)
        pid, hwnd = self._ensure_running(app)
        dock_hwnd(hwnd, "show", spec.window.rect, spec.window.always_on_top, focus=False)

        key = (alias_or_query or "").strip()
        cur_url = self.driver.get_current_url(spec)
        entry_base = spec.entry_url.rstrip("/")

        # Explicit request to stay in current chat
        if not key or key.lower() in ("current", "stay", "当前", "继续"):
            self.state.lock(app, pid=pid, hwnd=hwnd, chat=key or "current")
            return {"ok": True, "app": app, "target": key or "current", "method": "stay_current", "url": cur_url}

        # Explicit request to open a brand new chat
        if key.lower() in ("new", "new_chat", "新对话", "新建对话"):
            final_url = self.driver.navigate(spec, spec.entry_url)
            self.state.lock(app, pid=pid, hwnd=hwnd, chat="new")
            out: dict = {"ok": True, "app": app, "target": "new", "method": "new_chat", "url": final_url}
            if spec.interaction.auto_enable_think:
                try:
                    out["think"] = self.driver.ensure_think_enabled(spec)
                except Exception as exc:
                    out["think"] = {"found": False, "enabled": False, "error": str(exc)}
            return out

        if key in spec.bookmarks:
            url = spec.bookmarks[key]
            # Already on exact target bookmark URL -> skip reload
            if url.rstrip("/") == cur_url.rstrip("/"):
                self.state.lock(app, pid=pid, hwnd=hwnd, chat=key)
                return {"ok": True, "app": app, "target": key, "method": "already_on_bookmark", "url": cur_url}
            # Guard: bookmark points to bare entry_url (/app) while we are already inside an active chat (/app/<id>)
            if url.rstrip("/") == entry_base and cur_url.startswith(entry_base + "/"):
                self.state.lock(app, pid=pid, hwnd=hwnd, chat=key)
                return {
                    "ok": True,
                    "app": app,
                    "target": key,
                    "method": "stay_current_no_new_chat",
                    "url": cur_url,
                    "note": "Bookmark only points to bare entry_url; stayed in current conversation. Pass 'new' to force a new chat.",
                }
            final_url = self.driver.navigate(spec, url)
            self.state.lock(app, pid=pid, hwnd=hwnd, chat=key)
            return {"ok": True, "app": app, "target": key, "method": "bookmark_url", "url": final_url}

        matched = self.driver.click_sidebar_match(spec, key)
        if not matched:
            return {
                "ok": False,
                "app": app,
                "target": key,
                "error": "No bookmark or sidebar item matched",
                "available_bookmarks": list(spec.bookmarks.keys()),
            }
        if not spec.is_url_allowed(matched.get("url", "")):
            raise ValueError(f"Navigation escaped allowed_domains: {matched.get('url')}")
        self.state.lock(app, pid=pid, hwnd=hwnd, chat=matched["text"])
        return {"ok": True, "app": app, "target": matched["text"], "method": "dom_match", "url": matched.get("url", "")}

    def send_message(
        self,
        app: str,
        text: str,
        auto_submit: bool | None = None,
        image_paths: list[str] | None = None,
    ) -> dict:
        """Action 3: Attach optional local images and fill text without stealing focus; submit if requested."""
        spec = self.cfg.require_app(app)
        msg = (text or "").strip()
        resolved_images: list[str] = []
        for raw_path in image_paths or []:
            p = pathlib.Path(raw_path).expanduser().resolve()
            if not p.is_file():
                raise ValueError(f"Image file not found: {raw_path}")
            if p.suffix.lower() not in _ALLOWED_IMAGE_EXTS:
                raise ValueError(
                    f"Unsupported image extension '{p.suffix}' for {p.name} "
                    f"(allowed: {', '.join(sorted(_ALLOWED_IMAGE_EXTS))})"
                )
            resolved_images.append(str(p))

        if not msg and not resolved_images:
            return {"ok": False, "app": app, "error": "Empty text and no image_paths"}
        pid, hwnd = self._ensure_running(app)
        submit = spec.interaction.default_auto_submit if auto_submit is None else bool(auto_submit)
        if submit:
            try:
                before = self.driver.read_latest_reply(spec)
                self.state.note_reply_baseline(int(before.get("count") or 0), before.get("reply_text") or "")
            except Exception:
                pass
        res = self.driver.fill_and_send(spec, msg, submit, resolved_images)
        self.state.lock(app, pid=pid, hwnd=hwnd)
        return {"ok": True, "app": app, **res}

    def read_latest_reply(self, app: str) -> dict:
        """Action 4: Read pure text of the latest assistant reply (no screenshot)."""
        spec = self.cfg.require_app(app)
        self._ensure_running(app)
        res = self.driver.read_latest_reply(spec)
        return {"ok": True, "app": app, **res}

    def stop_generation(self, app: str) -> dict:
        """Click the Stop/Pause button on the sandbox web page if currently generating."""
        spec = self.cfg.require_app(app)
        self._ensure_running(app)
        res = self.driver.stop_generation(spec)
        return {"ok": True, "app": app, **res}

    def switch_model(self, app: str, target_index: int | None = None) -> dict:
        """Open the model picker dropdown and select a model (3 options -> middle/idx 1; 4 options -> 2nd/idx 1)."""
        spec = self.cfg.require_app(app)
        self._ensure_running(app)
        res = self.driver.switch_model(spec, target_index=target_index)
        return {"app": app, **res}

    def ensure_think(self, app: str) -> dict:
        """Ensure the Thinking/思考 toggle button is enabled on the sandbox web page."""
        spec = self.cfg.require_app(app)
        self._ensure_running(app)
        res = self.driver.ensure_think_enabled(spec)
        return {"ok": True, "app": app, **res}

    def wait_for_reply(
        self,
        app: str,
        stall_timeout_s: float = 120.0,
        max_nudges: int = 2,
        nudge_text: str = "Still there? Please continue.",
        poll_interval_s: float = 3.0,
        max_wait_s: float = 360.0,
    ) -> dict:
        """Poll for a completed new reply; if stuck generating with zero change for stall_timeout_s, stop and nudge."""
        spec = self.cfg.require_app(app)
        self._ensure_running(app)
        base_cnt, base_txt = self.state.get_reply_baseline()
        res = self.driver.wait_for_reply(
            spec,
            baseline_count=base_cnt,
            baseline_text=base_txt,
            stall_timeout_s=stall_timeout_s,
            max_nudges=max_nudges,
            nudge_text=nudge_text,
            poll_interval_s=poll_interval_s,
            max_wait_s=max_wait_s,
        )
        if res.get("ok"):
            self.state.note_reply_baseline(int(res.get("count") or 0), res.get("reply_text") or "")
        return {"app": app, **res}

    def dock_window(self, app: str, state: Literal["show", "minimize", "reset_pos"]) -> dict:
        """Action 5: Show, minimize, or reset position of the sandbox window."""
        spec = self.cfg.require_app(app)
        pids = find_browser_pids_by_profile(spec.resolved_profile_dir())
        hwnd = find_hwnd_for_pids(pids)
        if not hwnd:
            if state == "minimize":
                self.state.release()
                return {"ok": True, "app": app, "state": "minimize", "note": "already closed"}
            pid, hwnd = self._ensure_running(app)
        dock_hwnd(hwnd, state, spec.window.rect, spec.window.always_on_top, focus=(state != "minimize"))
        if state == "minimize":
            self.state.release()
        else:
            self.state.lock(app, hwnd=hwnd)
        return {"ok": True, "app": app, "state": state, "rect": list(spec.window.rect)}
