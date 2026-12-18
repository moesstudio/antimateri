#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

uv sync --python 3.12
exec uv run python -m antimateri.cli "$@"
