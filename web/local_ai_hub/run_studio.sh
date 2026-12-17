#!/usr/bin/env bash
set -e
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR/../.."
PORT="${1:-8909}"
echo "⚡ LocalMind 全栈本地 AI 工作台 → http://127.0.0.1:${PORT}"
exec .venv/bin/python -m uvicorn web.local_ai_hub.backend.server:app \
  --host 127.0.0.1 --port "${PORT}"
