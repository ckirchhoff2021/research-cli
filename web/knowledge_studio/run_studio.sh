#!/usr/bin/env bash
set -e
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR/../.."
PORT="${1:-8909}"
echo "📚 Knowledge Studio 私人知识库 → http://127.0.0.1:${PORT}"
exec .venv/bin/python -m uvicorn web.knowledge_studio.backend.server:app \
  --host 127.0.0.1 --port "${PORT}"
