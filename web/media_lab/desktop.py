"""Media Lab 桌面化启动器（含进程彻底回收机制，不干扰系统 Chrome 配置）。

- 若已安装 pywebview：使用 macOS 原生 WKWebView 独立窗口（与 Chrome 完全隔离），关闭窗口即彻底回收后台进程；
- 若未安装 pywebview：直接使用系统默认浏览器打开（不创建空白 Chrome Profile），
  可通过页面左下角「⏻ 退出服务」或终端 Ctrl+C 一键彻底回收全部后台资源。
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import signal
import socket
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from web.media_lab.core.service_manager import timesfm_manager

ICON_PNG = Path(__file__).resolve().parent / "static" / "icon.png"


def _apply_macos_branding() -> None:
    """设置 macOS 菜单栏应用名与 Dock 图标为 Media Lab。"""
    try:
        from AppKit import NSApplication, NSImage  # type: ignore
        from Foundation import NSBundle  # type: ignore

        bundle = NSBundle.mainBundle()
        if bundle:
            info = bundle.localizedInfoDictionary() or bundle.infoDictionary()
            if info is not None:
                info["CFBundleName"] = "Media Lab"
                info["CFBundleDisplayName"] = "Media Lab"
        if ICON_PNG.exists():
            img = NSImage.alloc().initWithContentsOfFile_(str(ICON_PNG))
            if img is not None:
                NSApplication.sharedApplication().setApplicationIconImage_(img)
    except Exception:
        pass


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


def main() -> None:
    parser = argparse.ArgumentParser(description="Media Lab Desktop Launcher")
    parser.add_argument("--port", type=int, default=8888)
    parser.add_argument("--web-only", action="store_true", help="仅启动 Web 服务不自动打开窗口")
    args = parser.parse_args()

    port = _find_free_port(args.port)
    url = f"http://127.0.0.1:{port}"

    config = uvicorn.Config("web.media_lab.app:app", host="127.0.0.1", port=port, log_level="info")
    server = uvicorn.Server(config)

    cleaned = threading.Event()

    def _shutdown_all() -> None:
        if cleaned.is_set():
            return
        cleaned.set()
        print("\n✦ 正在关闭 Media Lab 并回收后台资源...")
        try:
            timesfm_manager.stop()
        except Exception:
            pass
        try:
            from web.speech_studio.backend.service_manager import stop_all_speech_services

            stop_all_speech_services()
        except Exception:
            pass
        server.should_exit = True
        server.force_exit = True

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

        _apply_macos_branding()
        webview.create_window(
            "Media Lab · 本地多媒体与智能实验室",
            url,
            width=1440,
            height=920,
            min_size=(1080, 700),
        )
        webview.start(private_mode=False)
    except ImportError:
        print("提示：未安装 pywebview（可执行 uv pip install pywebview 启用独立原生窗口）。")
        print("已使用系统默认浏览器打开；关闭时请点击页面左下角「⏻ 退出服务」或在此按 Ctrl+C。")
        webbrowser.open(url)
        try:
            while t.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
    finally:
        _shutdown_all()
        t.join(timeout=1.5)
        os._exit(0)


if __name__ == "__main__":
    main()
