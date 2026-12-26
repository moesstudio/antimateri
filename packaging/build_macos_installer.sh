#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
DIST_DIR="$ROOT_DIR/dist"
APP_NAME="Antimateri"
VERSION="$(grep -E '^version = ' "$ROOT_DIR/pyproject.toml" | head -n1 | cut -d'"' -f2 || true)"
VERSION="${VERSION:-0.2.2}"
APP_BUNDLE="$DIST_DIR/${APP_NAME}.app"
DMG_PATH="$DIST_DIR/${APP_NAME}-${VERSION}-macOS.dmg"
STAGING_DIR="$DIST_DIR/.dmg_staging"

rm -rf "$APP_BUNDLE" "$STAGING_DIR" "$DMG_PATH"
mkdir -p "$APP_BUNDLE/Contents/MacOS" "$APP_BUNDLE/Contents/Resources" "$STAGING_DIR"

ICON_SRC="$ROOT_DIR/packaging/icon-source.jpeg"
ICON_PLIST=""
if [ -f "$ICON_SRC" ]; then
  ICONSET_DIR="$DIST_DIR/AppIcon.iconset"
  rm -rf "$ICONSET_DIR"
  mkdir -p "$ICONSET_DIR"
  sips -s format png -z 16 16     "$ICON_SRC" --out "$ICONSET_DIR/icon_16x16.png" >/dev/null
  sips -s format png -z 32 32     "$ICON_SRC" --out "$ICONSET_DIR/icon_16x16@2x.png" >/dev/null
  sips -s format png -z 32 32     "$ICON_SRC" --out "$ICONSET_DIR/icon_32x32.png" >/dev/null
  sips -s format png -z 64 64     "$ICON_SRC" --out "$ICONSET_DIR/icon_32x32@2x.png" >/dev/null
  sips -s format png -z 128 128   "$ICON_SRC" --out "$ICONSET_DIR/icon_128x128.png" >/dev/null
  sips -s format png -z 256 256   "$ICON_SRC" --out "$ICONSET_DIR/icon_128x128@2x.png" >/dev/null
  sips -s format png -z 256 256   "$ICON_SRC" --out "$ICONSET_DIR/icon_256x256.png" >/dev/null
  sips -s format png -z 512 512   "$ICON_SRC" --out "$ICONSET_DIR/icon_256x256@2x.png" >/dev/null
  sips -s format png -z 512 512   "$ICON_SRC" --out "$ICONSET_DIR/icon_512x512.png" >/dev/null
  sips -s format png -z 1024 1024 "$ICON_SRC" --out "$ICONSET_DIR/icon_512x512@2x.png" >/dev/null
  iconutil -c icns "$ICONSET_DIR" -o "$APP_BUNDLE/Contents/Resources/AppIcon.icns"
  rm -rf "$ICONSET_DIR"
  sips -s format png -z 64 64 "$ICON_SRC" --out "$ROOT_DIR/web/favicon.png" >/dev/null
  ICON_PLIST=$'  <key>CFBundleIconFile</key>\n  <string>AppIcon</string>'
fi

cat > "$APP_BUNDLE/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>${APP_NAME}</string>
  <key>CFBundleDisplayName</key>
  <string>${APP_NAME}</string>
  <key>CFBundleIdentifier</key>
  <string>com.antimateri.app</string>
  <key>CFBundleVersion</key>
  <string>${VERSION}</string>
  <key>CFBundleShortVersionString</key>
  <string>${VERSION}</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleExecutable</key>
  <string>${APP_NAME}</string>
${ICON_PLIST}
  <key>LSUIElement</key>
  <false/>
</dict>
</plist>
EOF

cat > "$APP_BUNDLE/Contents/MacOS/${APP_NAME}" <<EOF
#!/usr/bin/env bash
set -euo pipefail

export PATH="\$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
APP_HOME="\${ANTIMATERI_HOME:-${ROOT_DIR}}"
cd "\$APP_HOME"
mkdir -p "\$APP_HOME/logs"

if ! curl -sf http://127.0.0.1:8768/api/health >/dev/null 2>&1; then
  nohup "\$APP_HOME/.venv/bin/python" -m antimateri.cli --mode cloudflare > "\$APP_HOME/logs/app.log" 2>&1 &
  for _ in \$(seq 1 60); do
    if curl -sf http://127.0.0.1:8768/api/health >/dev/null 2>&1; then
      break
    fi
    sleep 0.25
  done
fi

ADMIN_TOKEN=""
if [ -f "\$APP_HOME/admin-token.txt" ]; then
  ADMIN_TOKEN="\$(tr -d '\r\n' < "\$APP_HOME/admin-token.txt")"
fi

if [ -n "\$ADMIN_TOKEN" ]; then
  open "http://127.0.0.1:8768/#token=\${ADMIN_TOKEN}"
else
  open "http://127.0.0.1:8768/"
fi
EOF

chmod +x "$APP_BUNDLE/Contents/MacOS/${APP_NAME}"

cp -R "$APP_BUNDLE" "$STAGING_DIR/${APP_NAME}.app"
ln -s /Applications "$STAGING_DIR/Applications"

hdiutil create -volname "${APP_NAME}" -srcfolder "$STAGING_DIR" -ov -format UDZO "$DMG_PATH" >/dev/null
rm -rf "$STAGING_DIR"

echo "Built app bundle : $APP_BUNDLE"
echo "Built DMG        : $DMG_PATH"
