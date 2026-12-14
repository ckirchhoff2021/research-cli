#!/usr/bin/env bash
# Media Lab 一键启动 / 停止脚本
# 用法：
#   bash web/media_lab/run_lab.sh              # 默认 Web 模式 (http://127.0.0.1:8888)
#   bash web/media_lab/run_lab.sh --desktop    # 桌面应用模式（关闭窗口自动回收后台进程）
#   bash web/media_lab/run_lab.sh --stop       # 彻底清理所有残留的 Media Lab 与 TimesFM 进程
#   bash web/media_lab/run_lab.sh --port 9000  # 指定端口
set -e
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR/../.."

MODE="web"
PORT="8888"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --desktop) MODE="desktop"; shift ;;
    --web) MODE="web"; shift ;;
    --stop) MODE="stop"; shift ;;
    --port) PORT="$2"; shift 2 ;;
    *) shift ;;
  esac
done

cleanup_stale() {
  pkill -f "Media Lab\.app/Contents/MacOS/Media Lab" 2>/dev/null || true
  pkill -f "web\.media_lab\.desktop" 2>/dev/null || true
  pkill -f "web\.media_lab\.app:app" 2>/dev/null || true
  pkill -f "servers\.main" 2>/dev/null || true
  pkill -f "servers\.stt_server" 2>/dev/null || true
  pkill -f "servers\.tts_server" 2>/dev/null || true
}

if [[ "$MODE" == "stop" ]]; then
  echo "🧹 正在清理所有 Media Lab 与 TimesFM 后台进程..."
  cleanup_stale
  echo "✅ 清理完成"
  exit 0
fi

if [[ "$MODE" == "desktop" ]]; then
  echo "✦ 启动 Media Lab 桌面工作台..."
  APP_BIN="web/media_lab/Media Lab.app/Contents/MacOS/Media Lab"
  if [[ -x "$APP_BIN" ]]; then
    exec "$APP_BIN" --port "${PORT}"
  else
    exec .venv/bin/python -m web.media_lab.desktop --port "${PORT}"
  fi
else
  echo "✦ Media Lab → http://127.0.0.1:${PORT}"
  exec .venv/bin/python -m uvicorn web.media_lab.app:app --host 127.0.0.1 --port "${PORT}"
fi
