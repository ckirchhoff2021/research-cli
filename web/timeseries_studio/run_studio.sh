#!/usr/bin/env bash
# TimesFM Studio 启动脚本（使用项目自带 venv）
set -e
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR/../.."
PORT="${1:-8905}"
echo "📈 TimesFM Studio → http://127.0.0.1:${PORT}  (上游 TimesFM: ${TIMESFM_URL:-http://127.0.0.1:8000})"
exec .venv/bin/python -m uvicorn web.timeseries_studio.backend.server:app \
  --host 127.0.0.1 --port "${PORT}"
