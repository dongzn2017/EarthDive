<p align="center">
  <img src="assets/logo.png" alt="EarthDive Logo" width="112" />
</p>

<h1 align="center">EarthDive</h1>

<p align="center">
  轻量级、独立的 <strong>纯 MCP 桥接工具</strong>，让本地 Agent 在沙盒网页窗口中与云端 AI 顾问零抢焦点协作。
</p>

<p align="center">
  <a href="README.md">English README</a> · <a href="LICENSE">Apache-2.0 协议</a> · <a href="SECURITY.md">安全与使用说明</a>
</p>

EarthDive 通过**本地控制端口启动轻量隔离网页窗口**，让任意 MCP 客户端（**OpenCode**、**Claude Desktop**、**Cursor**、**Cline** 等）都能在不抢占鼠标键盘焦点、不截全屏、不污染日常浏览器 Cookie 的前提下，与网页版 AI 顾问收发文字、直传本地图片并读取纯文本回复。

## 定位说明（它是什么 / 不是什么）

- **它是**：约 750 行代码的超轻量 **FastMCP** 服务（附带可选本地 HTTP 代理），仅暴露 **7 个边界清晰的工具**，用于推理时的人机协同顾问回路（支持卡顿自动打断并追问继续）。
- **它不是**：模型蒸馏工具、批量爬虫，也不捆绑语音、分屏启动器或显卡监控面板——保持极简，方便直接插进任何 Agent 工作流。

## 实测效果展示

通过 EarthDive 把本地 Agent 的 Blender / Three.js 渲染图传给网页端顾问多轮把关前后的对比（左为初版 `BEFORE`，右为迭代提升后 `AFTER`）：

### Mistral 5 Nano — 前后对比
![Mistral 5 Nano Before vs After](assets/mistral_compare.gif)

### Qwen4 35B — 前后对比
![Qwen4 35B Before vs After](assets/qwen_compare.gif)

### Qwen4 35B — Blender 陶瓷马克杯（30,822 三角面线框）
<p align="center">
  <img src="assets/qwen4_35b_mug_wireframe.gif" alt="Qwen4 35B Blender Ceramic Mug Wireframe" width="460" />
</p>

## 核心特性

- **独立沙盒浏览器窗口**：使用专用 `--user-data-dir` 与本地控制端口拉起轻量 `--app` 网页窗口（端口与坐标均在 `apps.yaml` 中自由配置）。
- **7 个受限 MCP 工具**：
  1. `focus_workspace(app)` — 启动（如未运行）并归位到配置坐标、绑定白名单应用。
  2. `switch_chat(app, alias_or_query)` — 支持书签别名直达与侧边栏文本匹配（默认留在当前对话，仅显式传 `"new"` 才新开对话）。
  3. `send_message(app, text, auto_submit=False, image_paths=None)` — 填入文本并支持直接附加本地图片（`.png` / `.jpg` / `.jpeg` / `.webp` / `.gif` / `.bmp`），**无需外网图床**。
  4. `read_latest_reply(app)` — 读取最新回复的纯文本（自动剔除操作按钮栏噪声）。
  5. `stop_generation(app)` — 网页端卡在思考时，静默点击暂停/停止按钮。
  6. `wait_for_reply(app, stall_timeout_s=60, max_nudges=2, nudge_text=...)` — 复用单条 CDP 连接等待新回答（自带防旧回复误判基线）；若连续 `stall_timeout_s` 秒无任何输出变化，自动点暂停并追问继续。
  7. `dock_window(app, state)` — `show` / `minimize` / `reset_pos`；日常最小化到任务栏后仍可在后台静默工作。
- **内置安全护栏**：
  - 域名白名单（`allowed_domains`）
  - 单实例锁与启动冷却（防止重复弹窗风暴）
  - 附件图片扩展名与存在性校验
  - 可选 `language_policy: "en"` 提示（默认 `"any"`，不写死任何语言偏好）
  - 本地代理默认仅监听回环地址（`127.0.0.1`）

## 快速开始

### 1. 安装依赖

需要 **Python 3.11+** 以及 Microsoft Edge 或 Google Chrome（Windows）。

```powershell
git clone https://github.com/dongzn2017/EarthDive.git
cd EarthDive
pip install -e .
```

### 2. 创建本地配置

复制示例配置，按需调整窗口坐标、浏览器路径、端口与书签 URL：

```powershell
copy apps.example.yaml apps.yaml
```

`apps.yaml` 已加入 `.gitignore`，不会把你的本地路径或私密对话链接提交到仓库。

### 3. 首次手动登录

双击或运行 `login_gemini.cmd`，在独立沙盒窗口内手动登录账号，然后**彻底关闭该窗口**后再调用 EarthDive MCP。

### 4. 挂载到 MCP 客户端

以 **OpenCode**（`opencode.json`）为例：

```json
{
  "mcp": {
    "earthdive": {
      "type": "local",
      "command": ["<EarthDive目录>\\start_mcp.cmd"],
      "enabled": true
    }
  }
}
```

也可以单独启动本地 HTTP 代理模式：

```bat
start_server.cmd
```

## 离线冒烟测试

```powershell
python test_smoke.py
```

## 合规与免责声明

EarthDive 不包含任何 API Key、账号凭证或模型训练/蒸馏逻辑，定位为个人单窗口、低频、可视化协作桥接。连接任何第三方网页服务时，请自行遵守对应平台的服务条款。

## 开源协议

基于 [Apache License, Version 2.0](LICENSE) 发布，版权声明见 [NOTICE](NOTICE)。
