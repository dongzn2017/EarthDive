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

    # FastMCP exposes the 5 bounded tools
    mcp = build_mcp(actions)
    print("MCP_OK:", mcp.name)

    # FastAPI HTTP surface check
    client = TestClient(build_http(actions))
    assert client.get("/health").json()["status"] == "ok"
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
