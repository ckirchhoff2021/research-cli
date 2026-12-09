#!/usr/bin/env bash
# English Studio 启动脚本（使用项目自带 venv）
set -e
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR/../.."
PORT="${1:-8904}"
echo "🔤 English Studio → http://127.0.0.1:${PORT}"
exec .venv/bin/python -m uvicorn web.english_studio.backend.server:app \
  --host 127.0.0.1 --port "${PORT}"
