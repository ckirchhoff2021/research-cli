#!/usr/bin/env bash
# AI Lab 一键启动 / 停止脚本（聚合 LocalMind / 知识库 / EchoMate / Math / English）
# 用法：
#   bash web/ai_lab/run_lab.sh              # 默认 Web 模式 (http://127.0.0.1:8889)
#   bash web/ai_lab/run_lab.sh --desktop    # 原生桌面应用模式
#   bash web/ai_lab/run_lab.sh --stop       # 清理残留进程
#   bash web/ai_lab/run_lab.sh --port 9001  # 指定端口
set -e
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR/../.."

MODE="web"
PORT="8889"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --desktop) MODE="desktop"; shift ;;
    --web) MODE="web"; shift ;;
    --stop) MODE="stop"; shift ;;
    --port) PORT="$2"; shift 2 ;;
    *) shift ;;
  esac
done

if [[ "$MODE" == "stop" ]]; then
  echo "🧹 正在清理 AI Lab 及本地 MLX 引擎进程..."
  pkill -f "AI Lab\.app/Contents/MacOS/AI Lab" 2>/dev/null || true
  pkill -f "web\.ai_lab\.desktop" 2>/dev/null || true
  pkill -f "web\.ai_lab\.app:app" 2>/dev/null || true
  pkill -f "servers\.qwen_server" 2>/dev/null || true
  pkill -f "servers\.embedding_server" 2>/dev/null || true
  pkill -f "servers\.stt_server" 2>/dev/null || true
  pkill -f "servers\.tts_server" 2>/dev/null || true
  echo "✅ 清理完成"
  exit 0
fi

if [[ "$MODE" == "desktop" ]]; then
  echo "⚡ 启动 AI Lab 桌面应用..."
  APP_BIN="web/ai_lab/AI Lab.app/Contents/MacOS/AI Lab"
  if [[ -x "$APP_BIN" ]]; then
    exec "$APP_BIN" --port "${PORT}"
  else
    exec .venv/bin/python -m web.ai_lab.desktop --port "${PORT}"
  fi
else
  echo "⚡ AI Lab → http://127.0.0.1:${PORT}"
  exec .venv/bin/python -m uvicorn web.ai_lab.app:app --host 127.0.0.1 --port "${PORT}"
fi
