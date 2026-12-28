"""Pydantic schema and loader for apps.yaml."""
from __future__ import annotations

import os
import pathlib
from typing import Literal
from urllib.parse import urlparse

import yaml
from pydantic import BaseModel, Field


def _default_sandbox_root() -> str:
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        return str(pathlib.Path(local_app) / "EarthDive" / "profiles")
    return str(pathlib.Path.home() / ".earthdive" / "profiles")


def _expand_path(value: str) -> str:
    return os.path.expandvars(os.path.expanduser(value))


class WindowSpec(BaseModel):
    monitor: int = 1
    rect: tuple[int, int, int, int] = (1120, 0, 800, 1040)
    always_on_top: bool = False


class InteractionSpec(BaseModel):
    default_auto_submit: bool = False
    language_policy: Literal["any", "en"] = "any"
    input_hint: str = "rich-textarea [contenteditable='true'], [contenteditable='true'], textarea"
    file_input_hint: str = "input[type='file'][multiple]:not([webkitdirectory]):not([capture]), input[type='file']:not([webkitdirectory]):not([capture])"
    submit_hint: str = "button[aria-label*='Send'], button[aria-label*='发送'], button.send-button"
    reply_hint: str = "section[data-test-id='model-response'], model-response, message-content, [data-message-author-role='model']"
    generating_hint: str = "button[aria-label*='Stop'], button[aria-label*='停止'], [data-test-id='stop-button']"
    auto_enable_think: bool = False
    think_toggle_hint: str = ""
    fallback_on_stall: bool = False
    model_picker_hint: str = ""
    model_option_hint: str = ""


class AppSpec(BaseModel):
    type: Literal["chromium_app"] = "chromium_app"
    profile_dir: str
    cdp_port: int = 9222
    entry_url: str
    allowed_domains: list[str] = Field(default_factory=list)
    window: WindowSpec = Field(default_factory=WindowSpec)
    bookmarks: dict[str, str] = Field(default_factory=dict)
    interaction: InteractionSpec = Field(default_factory=InteractionSpec)

    def resolved_profile_dir(self) -> str:
        return _expand_path(self.profile_dir)

    def is_url_allowed(self, url: str) -> bool:
        if not self.allowed_domains:
            return True
        host = (urlparse(url).hostname or "").lower()
        return any(host == d.lower() or host.endswith("." + d.lower()) for d in self.allowed_domains)


class GlobalSpec(BaseModel):
    default_browser_bin: str = ""
    sandbox_root: str = Field(default_factory=_default_sandbox_root)
    driver_backend: Literal["cdp", "cua_driver"] = "cdp"
    cua_driver_endpoint: str = "http://127.0.0.1:8000"
    http_host: str = "127.0.0.1"
    http_port: int = 8795


class EarthDiveConfig(BaseModel):
    version: int = 1
    global_: GlobalSpec = Field(alias="global")
    apps: dict[str, AppSpec]

    model_config = {"populate_by_name": True}

    def require_app(self, name: str) -> AppSpec:
        if name not in self.apps:
            allowed = ", ".join(sorted(self.apps.keys()))
            raise ValueError(f"App '{name}' is not in apps.yaml allowlist (allowed: {allowed})")
        return self.apps[name]


def default_config_path() -> pathlib.Path:
    root = pathlib.Path(__file__).resolve().parents[2]
    local_cfg = root / "apps.yaml"
    if local_cfg.is_file():
        return local_cfg
    return root / "apps.example.yaml"


def load_config(path: str | pathlib.Path | None = None) -> EarthDiveConfig:
    cfg_path = pathlib.Path(path) if path else default_config_path()
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    return EarthDiveConfig.model_validate(raw)
