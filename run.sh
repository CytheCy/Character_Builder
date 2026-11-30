#!/usr/bin/env bash
set -euo pipefail
APP_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"
if [[ -x "$APP_DIR/.venv/bin/python" ]]; then
    exec "$APP_DIR/.venv/bin/python" -m character_builder "$@"
fi
exec python3 -m character_builder "$@"
