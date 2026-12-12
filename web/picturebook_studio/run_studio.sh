#!/usr/bin/env bash
set -e
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR/../.."
PORT="${1:-8906}"
echo "📖 Picture Book Studio → http://127.0.0.1:${PORT}"
exec .venv/bin/python -m uvicorn web.picturebook_studio.backend.server:app \
  --host 127.0.0.1 --port "${PORT}"
