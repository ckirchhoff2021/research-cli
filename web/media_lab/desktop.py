"""Media Lab 桌面化启动器（含进程彻底回收机制）。

启动本地 FastAPI 统一网关并在独立桌面窗口中打开：
- 优先使用 pywebview (macOS 原生 WKWebView)
- 若未安装 pywebview，使用带独立 --user-data-dir 的 Chrome/Edge --app 窗口，
  精准监听窗口关闭事件，关闭窗口即彻底回收 uvicorn 与 TimesFM 子进程，不留僵尸进程。
"""
from __future__ import annotations

import argparse
import os
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from web.media_lab.core.service_manager import timesfm_manager


def _find_free_port(preferred: int = 8888) -> int:
    for port in (preferred, *range(preferred + 1, preferred + 30)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    return preferred


def _wait_ready(url: str, timeout: float = 15.0) -> bool:
    deadline = time.time() + timeout
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    while time.time() < deadline:
        try:
            with opener.open(f"{url}/api/health", timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.25)
    return False


def _launch_isolated_app_window(url: str) -> tuple[subprocess.Popen | None, str | None]:
    """用独立 user-data-dir 启动 Chrome/Edge --app 窗口，确保关闭窗口时子进程随之退出。"""
    chrome_candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        shutil.which("google-chrome"),
    ]
    for bin_path in chrome_candidates:
        if bin_path and os.path.exists(bin_path):
            profile_dir = tempfile.mkdtemp(prefix="medialab_app_")
            proc = subprocess.Popen(
                [
                    bin_path,
                    f"--app={url}",
                    f"--user-data-dir={profile_dir}",
                    "--window-size=1440,920",
                    "--no-first-run",
                    "--no-default-browser-check",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return proc, profile_dir
    webbrowser.open(url)
    return None, None


def main() -> None:
    parser = argparse.ArgumentParser(description="Media Lab Desktop Launcher")
    parser.add_argument("--port", type=int, default=8888)
    parser.add_argument("--web-only", action="store_true", help="仅启动 Web 服务不拉起桌面壳")
    args = parser.parse_args()

    port = _find_free_port(args.port)
    url = f"http://127.0.0.1:{port}"

    config = uvicorn.Config("web.media_lab.app:app", host="127.0.0.1", port=port, log_level="info")
    server = uvicorn.Server(config)

    cleaned = threading.Event()
    profile_to_remove: list[str] = []

    def _shutdown_all() -> None:
        if cleaned.is_set():
            return
        cleaned.set()
        print("\n✦ 正在关闭 Media Lab 并回收后台资源...")
        try:
            timesfm_manager.stop()
        except Exception:
            pass
        server.should_exit = True
        server.force_exit = True
        for d in profile_to_remove:
            shutil.rmtree(d, ignore_errors=True)

    def _handle_sig(_signum, _frame) -> None:
        _shutdown_all()
        os._exit(0)

    signal.signal(signal.SIGINT, _handle_sig)
    signal.signal(signal.SIGTERM, _handle_sig)

    if args.web_only:
        print(f"✦ Media Lab (Web) → {url}")
        try:
            server.run()
        finally:
            _shutdown_all()
        return

    t = threading.Thread(target=server.run, daemon=True)
    t.start()

    if not _wait_ready(url):
        print("Media Lab 启动超时，请检查端口或日志。")
        _shutdown_all()
        os._exit(1)

    print(f"✦ Media Lab 已就绪 → {url}")

    try:
        import webview  # type: ignore

        webview.create_window(
            "Media Lab · 本地多媒体与智能实验室",
            url,
            width=1440,
            height=920,
            min_size=(1080, 700),
        )
        webview.start()
    except ImportError:
        print("提示：未安装 pywebview，已使用独立应用窗口模式（关闭窗口将自动回收全部后台进程）。")
        proc, profile_dir = _launch_isolated_app_window(url)
        if profile_dir:
            profile_to_remove.append(profile_dir)
        try:
            if proc is not None:
                proc.wait()
            else:
                while t.is_alive():
                    time.sleep(0.5)
        except KeyboardInterrupt:
            pass
    finally:
        _shutdown_all()
        t.join(timeout=1.5)
        # 强制退出，避免 SSE 长连接阻止 Python 进程释放端口
        os._exit(0)


if __name__ == "__main__":
    main()
