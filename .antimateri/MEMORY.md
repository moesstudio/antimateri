# Project Memory — Antimateri

Updated: 2026-12-31 13:25 UTC | Branch: `main` | Remote: https://github.com/moesstudio/antimateri.git

## Summary
- **Stack**: Python (MCP Server + FastAPI Admin UI) + Rust/Tauri v2 Desktop App
- **Status**: Active workspace on `v0.2.4` (note: `.venv/`, `.pytest_cache/`, and `desktop/src-tauri/target/` are currently present locally and regenerable if cleaning before moving).
- **Notes**: `v0.2.4` includes Portable Project Memory (`.antimateri/MEMORY.md`), persistent Brave/Chrome/Edge browser + CDP attach + native Browser Login (`v0.1.7`–`v0.1.8`), Antimateri IDE mode (Monaco, Explorer, Git, auto-reload) & MCP connector icons (`v0.2.0`), certifi SSL CA bundling & Windows silent auto-update fixes (`v0.2.1`–`v0.2.2`), localhost/Tailscale auto-unlock & Linux/Debian fixes (`v0.2.3`), and enriched `system_info` (CPU/disks/mounts) + Linux `allowed_paths` auto-heal (`v0.2.4`).

## Recent Commits
- `afb6357 feat: enrich system_info with CPU/disks/mounts and auto-heal Linux allowed_paths (v0.2.4)`
- `d608f97 fix: auto-unlock admin UI on localhost/Tailscale and fix Linux/Debian server bugs (v0.2.3)`
- `f69a42e chore: polish repository branding, MoesStudio license, bilingual README v0.2.2, and root layout`
- `4d26813 fix: Windows silent auto-update Win32 flags, antimateri-desktop process stop/relaunch, and update.log (v0.2.2)`
- `b59fc9b feat: add Antimateri IDE mode (Monaco, Explorer, Git, auto-reload) and MCP connector icons (v0.2.0)`

## Preserved Local Data & Structure
- **Important preserved items**: `config.json`, `admin-token.txt`, `secret-token.txt`, `public-url.txt`, `skills/`, `web/`, `.git/`
- **Top-level entries**: `.antimateri`, `.git`, `.github`, `.gitignore`, `.pytest_cache`, `.venv`, `AGENT_RULES.md`, `LICENSE`, `README.md`, `SECURITY.md`, `admin-token.txt`, `antimateri`, `antimateri-backend.spec`, `config.example.json`, `config.json`, `desktop`, `install-macos.sh`, `logs`, `memory.md`, `packaging`, `public-url.txt`, `pyproject.toml`, `secret-token.txt`, `skills`, `start.sh`, `tests`, `uv.lock`, `web`

## Restore / Rebuild Commands After Moving
- `uv sync`
- `cd desktop/src-tauri && cargo check`
- `uv run pytest -v`

## Next Steps
- Add the new parent folder path to Antimateri **Allowed Paths**, then resume work directly from this `.antimateri/MEMORY.md` without rescanning the full repository.
