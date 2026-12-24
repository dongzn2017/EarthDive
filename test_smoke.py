"""Offline smoke test for EarthDive (config, allowlist, state, image validation, FastMCP, HTTP)."""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from fastapi.testclient import TestClient

from earthdive.actions import EarthDiveActions
from earthdive.config import load_config
from earthdive.server import build_http, build_mcp


def main() -> int:
    cfg = load_config(ROOT / "apps.example.yaml")
    assert "gemini" in cfg.apps
    g = cfg.apps["gemini"]
    assert g.is_url_allowed("https://gemini.google.com/app/example") is True
    assert g.is_url_allowed("https://evil.example.com/") is False
    assert g.interaction.language_policy == "any"

    actions = EarthDiveActions(cfg)

    # Allowlist rejection check
    try:
        actions.focus_workspace("unknown_app")
        raise AssertionError("Should have rejected unknown_app")
    except ValueError as e:
        print("ALLOWLIST_GUARD_OK:", e)

    # Image extension / existence guard check
    try:
        actions.send_message("gemini", "test", image_paths=[str(ROOT / "README.md")])
        raise AssertionError("Should have rejected non-image attachment")
    except ValueError as e:
        print("IMAGE_GUARD_OK:", e)

    # FastMCP exposes the 7 bounded tools
    mcp = build_mcp(actions)
    print("MCP_OK:", mcp.name)

    # Baseline anti-stale-reply & wait_for_reply delegation check with mock driver
    class _FakeDriver:
        def __init__(self):
            self.calls = []
        def is_ready(self, app): return True
        def read_latest_reply(self, app): return {"is_generating": False, "reply_text": "old reply", "count": 1, "url": app.entry_url}
        def fill_and_send(self, app, text, submit, imgs): return {"submitted": submit, "char_count": len(text), "image_count": 0, "attached_images": [], "url": app.entry_url}
        def stop_generation(self, app): return {"stopped": True, "url": app.entry_url}
        def wait_for_reply(self, app, **kw):
            self.calls.append(kw)
            return {"ok": True, "reply_text": "new reply", "count": 2, "is_generating": False, "nudges": 1, "elapsed_s": 5.0, "url": app.entry_url}

    fake = _FakeDriver()
    a2 = EarthDiveActions(cfg, driver=fake)
    a2._ensure_running = lambda app_name: (1234, 5678)
    a2.send_message("gemini", "hello", auto_submit=True)
    assert a2.state.get_reply_baseline() == (1, "old reply")
    wr = a2.wait_for_reply("gemini", stall_timeout_s=30.0)
    assert wr["ok"] is True and wr["reply_text"] == "new reply"
    assert fake.calls[0]["baseline_count"] == 1 and fake.calls[0]["baseline_text"] == "old reply"
    assert a2.stop_generation("gemini")["stopped"] is True
    print("WAIT_AND_STOP_OK:", wr)

    # FastAPI HTTP surface check
    client = TestClient(build_http(actions))
    h = client.get("/health").json()
    assert h["status"] == "ok" and h["version"] == "0.1.2"
    apps_resp = client.get("/api/apps").json()
    assert "gemini" in apps_resp
    assert apps_resp["gemini"]["rect"] == list(g.window.rect)
    st = client.get("/api/state").json()
    assert st["mode"] == "IDLE"
    r_bad = client.post("/api/actions/focus_workspace", json={"app": "not_allowed"})
    assert r_bad.status_code == 400
    print("HTTP_SMOKE_OK:", apps_resp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
