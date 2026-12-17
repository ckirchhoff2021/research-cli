#!/usr/bin/env bash
# Three.js Studio 启动脚本（物理玩具沙盒 + AI+3D 实验室）
set -e
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR/../.."
PORT="${1:-8910}"
echo "🧊 Three.js Studio (物理玩具沙盒 + AI+3D) → http://127.0.0.1:${PORT}"
exec .venv/bin/python -m uvicorn web.threejs_studio.backend.server:app \
  --host 127.0.0.1 --port "${PORT}"
