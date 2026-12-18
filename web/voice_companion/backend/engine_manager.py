"""本地三引擎统一托管器：SenseVoice STT (@8101) + CosyVoice TTS (@8102) + Qwen3.5-MLX LLM (@8103)。"""
from __future__ import annotations

import atexit
import collections
import json
import os
import signal
import subprocess
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]


class ManagedLocalService:
    """托管单个本地 Python/MLX 推理子进程，支持健康探测、启停、热切换启动参数与日志收集。"""

    def __init__(
        self,
        key: str,
        title: str,
        subtitle: str,
        venv_name: str,
        module: str,
        port: int,
        health_path: str,
        default_args: list[str],
    ) -> None:
        self.key = key
        self.title = title
        self.subtitle = subtitle
        self.venv_name = venv_name
        self.module = module
        self.port = port
        self.health_path = health_path
        self.default_args = list(default_args)
        self._active_args = list(default_args)
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._started_at: float | None = None
        self._logs: collections.deque[str] = collections.deque(maxlen=200)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def python_exe(self) -> Path:
        return REPO_ROOT / self.venv_name / "bin" / "python"

    def _http_get(self, path: str, timeout: float = 1.0) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        req = urllib.request.Request(url, method="GET")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                return json.loads(raw)
            except Exception:
                return {"raw": raw[:300]}

    def probe_health(self, timeout: float = 0.9) -> dict[str, Any]:
        try:
            payload = self._http_get(self.health_path, timeout=timeout)
            return {"reachable": True, "payload": payload}
        except Exception as exc:
            return {"reachable": False, "error": str(exc)}

    def status(self) -> dict[str, Any]:
        with self._lock:
            alive = self._proc is not None and self._proc.poll() is None
            pid = self._proc.pid if alive and self._proc else None
            started_at = self._started_at if alive else None
            logs = list(self._logs)[-50:]
            active_args = list(self._active_args)

        health = self.probe_health()
        if health["reachable"]:
            state = "running"
        elif alive:
            state = "starting"
        else:
            state = "stopped"

        return {
            "key": self.key,
            "title": self.title,
            "subtitle": self.subtitle,
            "venv": self.venv_name,
            "venv_exists": self.python_exe.exists(),
            "url": self.base_url,
            "port": self.port,
            "state": state,
            "managed": alive,
            "pid": pid,
            "started_at": started_at,
            "active_args": active_args,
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
            args = list(extra_args) if extra_args is not None else list(self.default_args)
            self._active_args = args
            cmd = [
                str(self.python_exe),
                "-m",
                self.module,
                "--host",
                "127.0.0.1",
                "--port",
                str(self.port),
                *args,
            ]
            child_env = os.environ.copy()
            for k in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "__PYVENV_LAUNCHER__"):
                child_env.pop(k, None)
            child_env["PYTHONPATH"] = str(REPO_ROOT)
            child_env["PATH"] = f"{self.python_exe.parent}{os.pathsep}{child_env.get('PATH', '')}"

            self._logs.append(f"[EchoMate] 启动命令: {' '.join(cmd)}")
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
            self._logs.append(f"[EchoMate] 已停止 {self.title}")
        return self.status()


def _default_qwen_args() -> list[str]:
    """优先检测 .venv-optiq + 4b（低延迟语音交互体验最好），否则回退 mlx-lm。"""
    optiq_bin = REPO_ROOT / ".venv-optiq" / "bin" / "optiq"
    model_4b = REPO_ROOT / "checkpoints" / "Qwen3.5-4B-OptiQ-4bit"
    model_alias = "4b" if model_4b.exists() else "9b"
    if optiq_bin.exists():
        return ["--backend", "optiq", "--model", model_alias, "--mtp", "--no-thinking"]
    return ["--backend", "mlx-lm", "--model", model_alias, "--no-thinking"]


stt_engine = ManagedLocalService(
    key="stt",
    title="SenseVoice 语音识别",
    subtitle="MLX 离线听觉 · 多语种 + 情绪检测",
    venv_name=".venv-tts",
    module="servers.stt_server",
    port=int(os.getenv("ECHOMATE_STT_PORT", "8101")),
    health_path="/health",
    default_args=["--preload"],
)

tts_engine = ManagedLocalService(
    key="tts",
    title="CosyVoice 声音复刻",
    subtitle="MLX 离线发声 · 零样本音色克隆",
    venv_name=".venv-cosyvoice",
    module="servers.tts_server",
    port=int(os.getenv("ECHOMATE_TTS_PORT", "8102")),
    health_path="/health",
    default_args=["--preload", "cosyvoice3"],
)

llm_engine = ManagedLocalService(
    key="llm",
    title="Qwen3.5 本地大模型",
    subtitle="MLX 离线大脑 · OptiQ-4bit 高速对话",
    venv_name=".venv",
    module="servers.qwen_server",
    port=int(os.getenv("ECHOMATE_LLM_PORT", "8103")),
    health_path="/v1/models",
    default_args=_default_qwen_args(),
)

embedding_engine = ManagedLocalService(
    key="embedding",
    title="Qwen3-Embedding 向量引擎",
    subtitle="MLX 离线向量化 · 语义检索与 FAISS 索引",
    venv_name=".venv",
    module="servers.embedding_server",
    port=int(os.getenv("EMBEDDING_PORT", "8104")),
    health_path="/health",
    default_args=["--preload"],
)

ALL_ENGINES: dict[str, ManagedLocalService] = {
    "stt": stt_engine,
    "llm": llm_engine,
    "tts": tts_engine,
}


def get_available_qwen_models() -> list[dict[str, Any]]:
    items = []
    for alias, folder, label in (
        ("4b", "Qwen3.5-4B-OptiQ-4bit", "Qwen3.5-4B（极速低延迟·推荐）"),
        ("9b", "Qwen3.5-9B-OptiQ-4bit", "Qwen3.5-9B（更强文采与推理）"),
    ):
        p = REPO_ROOT / "checkpoints" / folder
        items.append({"alias": alias, "name": folder, "label": label, "exists": p.exists()})
    return items


def build_qwen_args(model_alias: str = "4b", backend: str = "auto", thinking: bool = False) -> list[str]:
    optiq_exists = (REPO_ROOT / ".venv-optiq" / "bin" / "optiq").exists()
    chosen_backend = ("optiq" if optiq_exists else "mlx-lm") if backend == "auto" else backend
    args = ["--backend", chosen_backend, "--model", model_alias]
    if chosen_backend == "optiq":
        args.append("--mtp")
    if not thinking:
        args.append("--no-thinking")
    return args


def stop_all_engines() -> None:
    for svc in ALL_ENGINES.values():
        svc.stop()
    embedding_engine.stop()


atexit.register(stop_all_engines)
