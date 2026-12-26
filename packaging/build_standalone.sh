#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

VERSION="$(grep -E '^version = ' "$ROOT_DIR/pyproject.toml" | head -n1 | cut -d'"' -f2 || true)"
VERSION="${VERSION:-0.2.2}"
TARGET_TRIPLE="${TARGET_TRIPLE:-aarch64-apple-darwin}"
BIN_DIR="$ROOT_DIR/desktop/src-tauri/binaries"
mkdir -p "$BIN_DIR" "$ROOT_DIR/dist"

echo "=== 1. Syncing Python dependencies ==="
uv sync --python 3.12

echo "=== 2. Building PyInstaller backend sidecar ==="
uv run pyinstaller \
  --noconfirm \
  --clean \
  --onefile \
  --name antimateri-backend \
  --add-data "web:web" \
  --add-data "config.example.json:." \
  --collect-submodules mcp.server \
  --collect-data mcp \
  --exclude-module mcp.cli \
  --collect-all starlette \
  --collect-all fastapi \
  --collect-all antimateri \
  --collect-submodules playwright \
  --collect-data playwright \
  --collect-data certifi \
  --hidden-import uvicorn.logging \
  --hidden-import uvicorn.loops.auto \
  --hidden-import uvicorn.protocols.http.auto \
  --hidden-import uvicorn.protocols.websockets.auto \
  --hidden-import uvicorn.lifespan.on \
  --hidden-import uvicorn.lifespan.off \
  antimateri/cli.py

cp "$ROOT_DIR/dist/antimateri-backend" "$BIN_DIR/antimateri-backend-${TARGET_TRIPLE}"
chmod +x "$BIN_DIR/antimateri-backend-${TARGET_TRIPLE}"

echo "=== 3. Copying cloudflared sidecar ==="
CF_BIN=""
if [ -x "$ROOT_DIR/.venv/bin/cloudflared" ]; then
  CF_BIN="$ROOT_DIR/.venv/bin/cloudflared"
elif command -v cloudflared >/dev/null 2>&1; then
  CF_BIN="$(command -v cloudflared)"
else
  echo "ERROR: cloudflared binary not found in .venv/bin/ or PATH." >&2
  exit 1
fi
cp "$CF_BIN" "$BIN_DIR/cloudflared-${TARGET_TRIPLE}"
chmod +x "$BIN_DIR/cloudflared-${TARGET_TRIPLE}"

echo "=== 4. Building Tauri v2 standalone app & DMG ==="
(cd "$ROOT_DIR/desktop" && npx --yes @tauri-apps/cli@2 build --bundles app,dmg)

echo "=== 5. Copying standalone bundles to dist/ ==="
rm -rf "$ROOT_DIR/dist/Antimateri.app" "$ROOT_DIR/dist/Antimateri-${VERSION}-macOS-standalone.dmg"
cp -R "$ROOT_DIR/desktop/src-tauri/target/release/bundle/macos/Antimateri.app" "$ROOT_DIR/dist/Antimateri.app"
cp "$ROOT_DIR/desktop/src-tauri/target/release/bundle/dmg/Antimateri_${VERSION}_aarch64.dmg" "$ROOT_DIR/dist/Antimateri-${VERSION}-macOS-standalone.dmg"

echo "=== Standalone Build Complete ==="
ls -lh "$ROOT_DIR/dist/Antimateri.app/Contents/MacOS/" "$ROOT_DIR/dist/Antimateri-${VERSION}-macOS-standalone.dmg"
