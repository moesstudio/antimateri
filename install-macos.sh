#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

uv sync --python 3.12

if [ ! -d "dist/Antimateri.app" ]; then
  ./packaging/build_macos_installer.sh
fi

rm -rf "/Applications/Antimateri.app"
cp -R "dist/Antimateri.app" "/Applications/Antimateri.app"

echo "Installed /Applications/Antimateri.app"
echo "You can now double-click Antimateri in Applications (or Spotlight) to start and open the dashboard."
