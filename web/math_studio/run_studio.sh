#!/usr/bin/env bash
# Math Studio 启动脚本
set -e
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR/../.."
PORT="${1:-8903}"
echo "∮ Math Studio → http://127.0.0.1:${PORT}"
exec .venv/bin/python -m uvicorn web.math_studio.backend.server:app \
  --host 127.0.0.1 --port "${PORT}"
