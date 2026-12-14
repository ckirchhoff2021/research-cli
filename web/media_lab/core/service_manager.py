"""本地推理微服务托管器（管理 servers/main.py 的 TimesFM / Chronos 服务）。"""
from __future__ import annotations

import atexit
import collections
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
SUPPORTED_MODELS = ["timesfm3-mlx", "timesfm3", "tsfm25", "chronos2"]


class TimesFMServiceManager:
    """按需启停本地 TimesFM FastAPI 推理服务，并实时采集日志与健康状态。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._model: str = os.getenv("TIMESFM_MODEL", "timesfm3-mlx")
        self._host: str = "127.0.0.1"
        self._port: int = int(os.getenv("TIMESFM_PORT", "8000"))
        self._started_at: float | None = None
        self._logs: collections.deque[str] = collections.deque(maxlen=200)

    @property
    def base_url(self) -> str:
        return os.getenv("TIMESFM_URL", f"http://{self._host}:{self._port}").rstrip("/")

    def _probe_health(self, timeout: float = 1.2) -> dict[str, Any]:
        url = f"{self.base_url}/health"
        req = urllib.request.Request(url, method="GET")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(req, timeout=timeout) as resp:
                import json

                data = json.loads(resp.read().decode("utf-8", errors="replace"))
                return {"reachable": True, "payload": data}
        except Exception as e:
            return {"reachable": False, "error": str(e)}

    def status(self) -> dict[str, Any]:
        with self._lock:
            proc_alive = self._proc is not None and self._proc.poll() is None
            pid = self._proc.pid if proc_alive and self._proc else None
            model = self._model
            started_at = self._started_at if proc_alive else None
            logs = list(self._logs)[-40:]

        health = self._probe_health()
        state = "running" if health["reachable"] else ("starting" if proc_alive else "stopped")
        return {
            "state": state,
            "managed": proc_alive,
            "pid": pid,
            "model": model,
            "supported_models": SUPPORTED_MODELS,
            "url": self.base_url,
            "started_at": started_at,
            "health": health,
            "logs": logs,
        }

    def start(self, model: str | None = None) -> dict[str, Any]:
        chosen = model or self._model
        if chosen not in SUPPORTED_MODELS:
            raise ValueError(f"不支持的模型: {chosen}，可选: {', '.join(SUPPORTED_MODELS)}")

        # 若外部已有服务在运行且未更换模型，直接复用
        health = self._probe_health(timeout=0.8)
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                if chosen == self._model:
                    return self.status()
                self._stop_locked()
            elif health["reachable"] and chosen == self._model:
                return self.status()

            self._model = chosen
            os.environ["TIMESFM_MODEL"] = chosen
            self._logs.clear()

            venv_py = REPO_ROOT / ".venv" / "bin" / "python"
            py_exe = str(venv_py) if venv_py.exists() else sys.executable
            cmd = [
                py_exe,
                "-m",
                "servers.main",
                "--models",
                chosen,
                "--host",
                self._host,
                "--port",
                str(self._port),
            ]
            child_env = os.environ.copy()
            for k in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "__PYVENV_LAUNCHER__"):
                child_env.pop(k, None)
            child_env["PYTHONPATH"] = str(REPO_ROOT)

            self._logs.append(f"[MediaLab] 启动命令: {' '.join(cmd)}")
            self._proc = subprocess.Popen(
                cmd,
                cwd=str(REPO_ROOT),
                env=child_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                start_new_session=True,
            )
            self._started_at = time.time()
            t = threading.Thread(target=self._drain_logs, args=(self._proc,), daemon=True)
            t.start()

        return self.status()

    def _drain_logs(self, proc: subprocess.Popen[str]) -> None:
        if not proc.stdout:
            return
        try:
            for line in proc.stdout:
                text = line.rstrip()
                if text:
                    with self._lock:
                        self._logs.append(text)
        except Exception:
            pass

    def _stop_locked(self) -> None:
        proc = self._proc
        self._proc = None
        self._started_at = None
        if proc is None or proc.poll() is not None:
            return
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass
        try:
            proc.wait(timeout=3)
        except Exception:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._stop_locked()
            self._logs.append("[MediaLab] 已停止 TimesFM 本地推理服务")
        return self.status()


timesfm_manager = TimesFMServiceManager()
atexit.register(timesfm_manager.stop)
