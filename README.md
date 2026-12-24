<p align="center">
  <img src="assets/logo.png" alt="EarthDive Logo" width="112" />
</p>

<h1 align="center">EarthDive</h1>

<p align="center">
  Lightweight, standalone <strong>MCP bridge</strong> for sandboxed, zero-focus-steal collaboration with web-based AI assistants.
</p>

<p align="center">
  <a href="README.zh-CN.md">中文文档</a> · <a href="LICENSE">License: Apache-2.0</a> · <a href="SECURITY.md">Security</a>
</p>

EarthDive lets any local MCP client (**OpenCode**, **Claude Desktop**, **Cursor**, **Cline**, etc.) collaborate with a lightweight web app running inside an **isolated browser profile** via a local control port — **without stealing mouse/keyboard focus, without screenshots of your desktop, and without mixing cookies with your daily browser**.

## What It Is (and Is Not)

- **It is**: A small (~750 LOC) Python **FastMCP** server (plus optional loopback HTTP proxy) exposing **7 bounded tools** for interactive, human-in-the-loop consultation (send text + local images, read/wait for reply with stall auto-nudge, stop generation, dock/minimize window).
- **It is not**: Model distillation, bulk scraping, or a bloated desktop IDE launcher. It stays intentionally minimal so you can plug it into any agent workflow in minutes.

## Showcase

Local models iterating on Blender / Three.js 3D scenes through EarthDive's visual feedback loop (left: initial output, right: after iterative review):

### Mistral 5 Nano — Before vs. After
![Mistral 5 Nano Before vs After](assets/mistral_compare.gif)

### Qwen4 35B — Before vs. After
![Qwen4 35B Before vs After](assets/qwen_compare.gif)

### Qwen4 35B — Blender Dip-Glaze Ceramic Mug (30,822 Triangles Wireframe)
<p align="center">
  <img src="assets/qwen4_35b_mug_wireframe.gif" alt="Qwen4 35B Blender Ceramic Mug Wireframe" width="460" />
</p>

## Features

- **Isolated browser sandbox**: Launches a lightweight `--app` window with its own dedicated `--user-data-dir` profile and local control port (configurable in `apps.yaml`).
- **7 strictly bounded MCP tools**:
  1. `focus_workspace(app)` — Launch (if needed), dock to configured coordinates, and bind the allowlisted app.
  2. `switch_chat(app, alias_or_query)` — Jump via saved bookmark alias or sidebar text match (stays in current chat unless `"new"` is passed).
  3. `send_message(app, text, auto_submit=False, image_paths=None)` — Fill text and optionally attach local images (`.png`, `.jpg`, `.jpeg`, `.webp`, `.gif`, `.bmp`) directly through the browser file input without uploading to external image hosts.
  4. `read_latest_reply(app)` — Extract clean text of the latest assistant reply (action toolbars stripped).
  5. `stop_generation(app)` — Click the Stop/Pause button silently if the web assistant is stuck generating.
  6. `wait_for_reply(app, stall_timeout_s=60, max_nudges=2, nudge_text=...)` — Poll over a single CDP session with baseline stale-reply protection; if stuck thinking with zero output change for `stall_timeout_s`, automatically clicks Stop and nudges to continue.
  7. `dock_window(app, state)` — `show`, `minimize`, or `reset_pos`. Works silently while minimized.
- **Built-in safety guards**:
  - Domain allowlist (`allowed_domains`)
  - Single-instance lock + launch cooldown (prevents duplicate window storms)
  - Image extension & existence validation
  - Optional `language_policy: "en"` hint in `apps.yaml` (default `"any"`)
  - Loopback-only local binding (`127.0.0.1`)

## Quick Start

### 1. Install Dependencies

Requires **Python 3.11+** and Microsoft Edge or Google Chrome on Windows.

```powershell
git clone https://github.com/dongzn2017/EarthDive.git
cd EarthDive
pip install -e .
```

### 2. Configure

Copy the clean template and edit it to match your display coordinates, browser profile path, and optional conversation bookmarks:

```powershell
copy apps.example.yaml apps.yaml
```

`apps.yaml` is listed in `.gitignore` so your local paths and private URLs are never committed.

### 3. One-Time Manual Sign-In

Run `login_gemini.cmd` to open the isolated browser profile **without** a control port, sign in manually, and then **close that window completely** before using the MCP server.

### 4. Attach to Your MCP Client

Example for **OpenCode** (`opencode.json`):

```json
{
  "mcp": {
    "earthdive": {
      "type": "local",
      "command": ["<PATH_TO_EARTHDIVE>\\start_mcp.cmd"],
      "enabled": true
    }
  }
}
```

Or run the optional loopback HTTP proxy:

```bat
start_server.cmd
```

## Offline Smoke Test

```powershell
python test_smoke.py
```

## Responsible Use & Disclaimer

EarthDive does not bundle any API keys, credentials, or model-training pipelines. It is designed for personal, single-window, interactive assistance. When connecting to any third-party web application, ensure your usage complies with that service's Terms of Service.

## License

Licensed under the [Apache License, Version 2.0](LICENSE). See [NOTICE](NOTICE) for attribution.
