# Antimateri

A **macOS-first MCP (Model Context Protocol) Server + Split-View Tauri v2 Desktop App** inspired by [`AmajinXLab/gemini-pc-agent`](https://github.com/AmajinXLab/gemini-pc-agent), letting **Gemini Web** (`gemini.google.com`) safely interact with your Mac through OAuth 2.1, granular security guardrails, human-in-the-loop approvals, permanent skills (`SKILL.md`), and live MCP token monitoring.

## Architecture

```
+-------------------------------------------------------------------+
|  Antimateri Desktop (Tauri v2 Native macOS Window)                |
|  +-----------------------------+  +----------------------------+  |
|  | Gemini Web (gemini.google.com) | Control Center (localhost) |  |
|  | Persistent Google Session   |  | Approve/Deny, Tokens, Logs |  |
|  +--------------+--------------+  +-------------+--------------+  |
+-----------------|-------------------------------|-----------------+
                  | HTTPS (Cloudflare / Tailscale)| localhost:8768
                  v                               v
       Antimateri MCP Server (127.0.0.1:8767, OAuth 2.1 + 35 Tools)
```

## Features

- **35 MCP Tools**:
  - **Files**: `list_dir`, `read_file`, `write_file`, `edit_file`, `search_files`
  - **Shell & Background Tasks**: `run_shell`, `start_task`, `list_tasks`, `read_task_log`, `stop_task`
  - **Git**: `git_status`, `git_diff`, `git_log`, `git_branch`, `git_commit`
  - **macOS Native & GUI**: `system_info`, `clipboard_get`, `clipboard_set`, `open_app`, `list_windows`, `focus_app`, `capture_screen`
  - **Interactive Browser (Playwright)**: `browser_open`, `browser_read_page`, `browser_click`, `browser_type`, `browser_screenshot`
  - **Memory, Rules & Permanent Skills**: `read_memory`, `update_memory`, `read_rules`, `update_rules`, `list_skills`, `read_skill`, `save_skill`, `delete_skill`
- **Security Guardrails**:
  - OAuth 2.1 (PKCE `S256` + Dynamic Client Registration) with per-IP rate limiting
  - `PathGuard` (symlink-safe containment), `CommandGuard`, SSRF-protected `browser_open`, and live `ApprovalQueue`
- **Control Center Dashboard**:
  - Live **Pending Approvals**, **MCP Token Usage Monitor**, **Permanent Skills (`SKILL.md`)** editor, **Scheduled Tasks**, **External MCP Bridges**, and **macOS Autostart (`launchd`)** toggle
- **Tauri v2 Split-View Desktop App**:
  - Embeds Gemini Web and the Control Center side-by-side in one native macOS window

## Quick Start (Python Backend)

```bash
uv sync --python 3.12
uv run playwright install chromium
./start.sh --mode cloudflare
```

Open `http://127.0.0.1:8768` using the token in `admin-token.txt`, or connect Gemini Web to the URL saved in `public-url.txt` using the OAuth secret in `secret-token.txt`.

## Supported Platforms (Standalone Installers)

Every GitHub Release tag (`v*`) automatically builds standalone Tauri v2 installers with bundled Python backend (`PyInstaller`) and `cloudflared` sidecar via [`.github/workflows/release.yml`](.github/workflows/release.yml):

| OS | Architecture | Installers |
| :--- | :--- | :--- |
| **macOS** | ARM64 (Apple Silicon) | `.dmg`, `.app` |
| **macOS** | x86_64 (Intel) | `.dmg`, `.app` |
| **Windows** | x86_64 | `.msi`, `.exe` (NSIS) |
| **Linux** | x86_64 | `.AppImage`, `.deb` |
| **Linux** | ARM64 | `.AppImage`, `.deb` |

To publish a new multi-platform release:

```bash
git tag v0.1.0
git push origin v0.1.0
```

## Building Locally (macOS Standalone)

```bash
./packaging/build_standalone.sh
```

## Running Tests

```bash
uv run pytest -v
```

## Security

See [SECURITY.md](SECURITY.md). Never commit `config.json`, `secret-token.txt`, `admin-token.txt`, `public-url.txt`, or `logs/`.

## License

[MIT](LICENSE)
