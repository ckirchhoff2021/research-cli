"""常驻 MLX 语音推理服务托管器（管理 SenseVoice STT @8101 与 CosyVoice2/3 TTS @8102）。"""
from __future__ import annotations

import atexit
import collections
import json
import os
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]


class ResidentService:
    def __init__(self, key: str, title: str, venv_name: str, module: str, port: int, default_args: list[str]) -> None:
        self.key = key
        self.title = title
        self.venv_name = venv_name
        self.module = module
        self.port = port
        self.default_args = default_args
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._started_at: float | None = None
        self._logs: collections.deque[str] = collections.deque(maxlen=150)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def python_exe(self) -> Path:
        return REPO_ROOT / self.venv_name / "bin" / "python"

    def _http_json(self, method: str, path: str, payload: dict | None = None, timeout: float = 1.5) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))

    def probe_health(self, timeout: float = 1.0) -> dict[str, Any]:
        try:
            payload = self._http_json("GET", "/health", timeout=timeout)
            return {"reachable": True, "payload": payload}
        except Exception as e:
            return {"reachable": False, "error": str(e)}

    def status(self) -> dict[str, Any]:
        with self._lock:
            alive = self._proc is not None and self._proc.poll() is None
            pid = self._proc.pid if alive and self._proc else None
            started_at = self._started_at if alive else None
            logs = list(self._logs)[-40:]

        health = self.probe_health()
        state = "running" if health["reachable"] else ("starting" if alive else "stopped")
        return {
            "key": self.key,
            "title": self.title,
            "venv": self.venv_name,
            "venv_exists": self.python_exe.exists(),
            "url": self.base_url,
            "state": state,
            "managed": alive,
            "pid": pid,
            "started_at": started_at,
            "health": health,
            "logs": logs,
        }

    def start(self, extra_args: list[str] | None = None) -> dict[str, Any]:
        if not self.python_exe.exists():
            raise RuntimeError(f"虚拟环境不存在: {self.python_exe}")

        if self.probe_health(timeout=0.8)["reachable"]:
            return self.status()

        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return self.status()

            self._logs.clear()
            args = extra_args if extra_args is not None else self.default_args
            cmd = [str(self.python_exe), "-m", self.module, "--host", "127.0.0.1", "--port", str(self.port), *args]
            # 清除从 Media Lab.app (Python 3.15) 继承的环境变量，避免污染 Python 3.12 子环境
            child_env = os.environ.copy()
            for k in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "__PYVENV_LAUNCHER__"):
                child_env.pop(k, None)
            child_env["PYTHONPATH"] = str(REPO_ROOT)
            child_env["PATH"] = f"{self.python_exe.parent}{os.pathsep}{child_env.get('PATH', '')}"

            self._logs.append(f"[SpeechStudio] 启动: {' '.join(cmd)}")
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
            threading.Thread(target=self._drain, args=(self._proc,), daemon=True).start()

        return self.status()

    def _drain(self, proc: subprocess.Popen[str]) -> None:
        if not proc.stdout:
            return
        try:
            for line in proc.stdout:
                txt = line.rstrip()
                if txt:
                    with self._lock:
                        self._logs.append(txt)
        except Exception:
            pass

    def stop(self) -> dict[str, Any]:
        with self._lock:
            proc = self._proc
            self._proc = None
            self._started_at = None
            if proc is not None and proc.poll() is None:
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
                        pass
            self._logs.append(f"[SpeechStudio] 已停止 {self.title}")
        return self.status()


stt_service = ResidentService(
    key="stt",
    title="SenseVoiceSmall 语音识别服务",
    venv_name=".venv-tts",
    module="servers.stt_server",
    port=int(os.getenv("SPEECH_STT_PORT", "8101")),
    default_args=["--preload"],
)

tts_service = ResidentService(
    key="tts",
    title="CosyVoice2/3 声音复刻服务",
    venv_name=".venv-cosyvoice",
    module="servers.tts_server",
    port=int(os.getenv("SPEECH_TTS_PORT", "8102")),
    default_args=["--preload", "cosyvoice3"],
)


def stop_all_speech_services() -> None:
    stt_service.stop()
    tts_service.stop()


atexit.register(stop_all_speech_services)
