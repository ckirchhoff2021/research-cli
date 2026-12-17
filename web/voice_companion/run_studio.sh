#!/usr/bin/env bash
set -e
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR/../.."
PORT="${1:-8908}"
echo "🎙️ EchoMate 本地离线语音伙伴 → http://127.0.0.1:${PORT}"
exec .venv/bin/python -m uvicorn web.voice_companion.backend.server:app \
  --host 127.0.0.1 --port "${PORT}"
