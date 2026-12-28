"""EarthDive Server — exposes 5 strictly bounded actions via FastMCP or local HTTP."""
from __future__ import annotations

import argparse
from typing import Literal

import uvicorn
from fastapi import FastAPI, HTTPException
from fastmcp import FastMCP
from pydantic import BaseModel

from .actions import EarthDiveActions
from .config import load_config


def build_actions(config_path: str | None = None) -> EarthDiveActions:
    return EarthDiveActions(load_config(config_path))


def build_mcp(actions: EarthDiveActions) -> FastMCP:
    mcp = FastMCP("EarthDive")

    any_en = any(sp.interaction.language_policy == "en" for sp in actions.cfg.apps.values())
    send_doc = (
        "Write text in English only (translate non-English prompts into clear English first, keeping exact file paths), "
        "plus optional local image_paths, into the sandboxed web app input without stealing focus; submit if auto_submit=true."
        if any_en
        else "Write text (and optional local image_paths) into the sandboxed web app input without stealing focus; submit if auto_submit=true."
    )

    @mcp.tool()
    def focus_workspace(app: str) -> dict:
        """Ensure an allowlisted sandbox app is running, dock it to its configured rect, and bind."""
        return actions.focus_workspace(app)

    @mcp.tool()
    def switch_chat(app: str, alias_or_query: str) -> dict:
        """Switch to a chat by bookmark alias or sidebar text match; pass 'new' only to open a fresh chat."""
        return actions.switch_chat(app, alias_or_query)

    @mcp.tool(description=send_doc)
    def send_message(
        app: str,
        text: str,
        auto_submit: bool = False,
        image_paths: list[str] | None = None,
    ) -> dict:
        return actions.send_message(app, text, auto_submit, image_paths)

    @mcp.tool()
    def read_latest_reply(app: str) -> dict:
        """Read clean text of the latest assistant reply from the bound sandbox window."""
        return actions.read_latest_reply(app)

    @mcp.tool()
    def stop_generation(app: str) -> dict:
        """Click the Stop/Pause button on the sandbox web page if it is stuck generating."""
        return actions.stop_generation(app)

    @mcp.tool()
    def switch_model(app: str, target_index: int | None = None) -> dict:
        """Switch model via the top dropdown picker (default: if 3 options pick middle/idx 1; if 4 options pick 2nd/idx 1)."""
        return actions.switch_model(app, target_index)

    @mcp.tool()
    def ensure_think(app: str) -> dict:
        """Ensure the Thinking/思考 toggle button is enabled on the sandbox web page (e.g. ChatGPT)."""
        return actions.ensure_think(app)

    @mcp.tool()
    def wait_for_reply(
        app: str,
        stall_timeout_s: float = 120.0,
        max_nudges: int = 2,
        nudge_text: str = "Still there? Please continue.",
        poll_interval_s: float = 3.0,
        max_wait_s: float = 360.0,
    ) -> dict:
        """Wait for a new reply in a single CDP session; if stuck thinking with zero change for stall_timeout_s (default 120s), stop (and switch model if enabled) then send nudge_text automatically."""
        return actions.wait_for_reply(app, stall_timeout_s, max_nudges, nudge_text, poll_interval_s, max_wait_s)

    @mcp.tool()
    def dock_window(app: str, state: Literal["show", "minimize", "reset_pos"]) -> dict:
        """Show, minimize, or reset position of the sandbox window."""
        return actions.dock_window(app, state)

    return mcp


class FocusBody(BaseModel):
    app: str


class SwitchBody(BaseModel):
    app: str
    alias_or_query: str


class SendBody(BaseModel):
    app: str
    text: str = ""
    auto_submit: bool | None = None
    image_paths: list[str] | None = None


class DockBody(BaseModel):
    app: str
    state: Literal["show", "minimize", "reset_pos"]


class WaitReplyBody(BaseModel):
    app: str
    stall_timeout_s: float = 60.0
    max_nudges: int = 2
    nudge_text: str = "Still there? Please continue."
    poll_interval_s: float = 3.0


def build_http(actions: EarthDiveActions) -> FastAPI:
    app = FastAPI(title="EarthDive Local Proxy")

    @app.get("/health")
    def health():
        return {"status": "ok", "version": "0.1.3", "backend": actions.cfg.global_.driver_backend}

    @app.get("/api/apps")
    def api_apps():
        return {
            name: {
                "entry_url": spec.entry_url,
                "rect": list(spec.window.rect),
                "cdp_port": spec.cdp_port,
                "bookmarks": list(spec.bookmarks.keys()),
                "language_policy": spec.interaction.language_policy,
            }
            for name, spec in actions.cfg.apps.items()
        }

    @app.get("/api/state")
    def api_state():
        return actions.state.snapshot()

    def _run(fn):
        try:
            return fn()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc))

    @app.post("/api/actions/focus_workspace")
    def http_focus(body: FocusBody):
        return _run(lambda: actions.focus_workspace(body.app))

    @app.post("/api/actions/switch_chat")
    def http_switch(body: SwitchBody):
        return _run(lambda: actions.switch_chat(body.app, body.alias_or_query))

    @app.post("/api/actions/send_message")
    def http_send(body: SendBody):
        return _run(lambda: actions.send_message(body.app, body.text, body.auto_submit, body.image_paths))

    @app.post("/api/actions/read_latest_reply")
    def http_read(body: FocusBody):
        return _run(lambda: actions.read_latest_reply(body.app))

    @app.post("/api/actions/stop_generation")
    def http_stop(body: FocusBody):
        return _run(lambda: actions.stop_generation(body.app))

    @app.post("/api/actions/wait_for_reply")
    def http_wait(body: WaitReplyBody):
        return _run(
            lambda: actions.wait_for_reply(
                body.app,
                body.stall_timeout_s,
                body.max_nudges,
                body.nudge_text,
                body.poll_interval_s,
            )
        )

    @app.post("/api/actions/dock_window")
    def http_dock(body: DockBody):
        return _run(lambda: actions.dock_window(body.app, body.state))

    return app


def main() -> int:
    ap = argparse.ArgumentParser(description="EarthDive Sandboxed Web App MCP Bridge")
    ap.add_argument("--config", default=None, help="Path to apps.yaml (defaults to apps.yaml or apps.example.yaml)")
    ap.add_argument("--mode", choices=["http", "mcp"], default="mcp")
    ap.add_argument("--host", default=None)
    ap.add_argument("--port", type=int, default=None)
    args = ap.parse_args()

    actions = build_actions(args.config)
    if args.mode == "mcp":
        build_mcp(actions).run()
        return 0

    host = args.host or actions.cfg.global_.http_host
    port = args.port or actions.cfg.global_.http_port
    print(f"[earthdive] HTTP proxy ready at http://{host}:{port} (backend={actions.cfg.global_.driver_backend})", flush=True)
    uvicorn.run(build_http(actions), host=host, port=port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
