"""Minimal session state machine (IDLE / LOCKED) with Sticky Target inertia."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Literal

Mode = Literal["IDLE", "LOCKED"]


@dataclass
class CockpitState:
    mode: Mode = "IDLE"
    current_app: str | None = None
    current_chat: str | None = None
    bound_pid: int | None = None
    bound_hwnd: int | None = None
    last_reply_count: int = -1
    last_reply_text: str = ""
    updated_at: float = field(default_factory=time.time)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def note_reply_baseline(self, count: int, text: str) -> None:
        with self._lock:
            self.last_reply_count = int(count)
            self.last_reply_text = text or ""
            self.updated_at = time.time()

    def get_reply_baseline(self) -> tuple[int, str]:
        with self._lock:
            return self.last_reply_count, self.last_reply_text

    def lock(self, app: str, pid: int | None = None, hwnd: int | None = None, chat: str | None = None) -> None:
        with self._lock:
            self.mode = "LOCKED"
            self.current_app = app
            if pid is not None:
                self.bound_pid = pid
            if hwnd is not None:
                self.bound_hwnd = hwnd
            if chat is not None:
                self.current_chat = chat
            self.updated_at = time.time()

    def set_chat(self, app: str, chat: str) -> None:
        with self._lock:
            self.mode = "LOCKED"
            self.current_app = app
            self.current_chat = chat
            self.updated_at = time.time()

    def release(self) -> None:
        with self._lock:
            self.mode = "IDLE"
            self.current_app = None
            self.current_chat = None
            self.updated_at = time.time()

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "mode": self.mode,
                "current_app": self.current_app,
                "current_chat": self.current_chat,
                "bound_pid": self.bound_pid,
                "bound_hwnd": self.bound_hwnd,
                "updated_at": self.updated_at,
            }
