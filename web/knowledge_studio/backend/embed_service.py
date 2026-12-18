"""本地 Embedding 向量服务（servers.embedding_server）一键启停托管器。"""
from __future__ import annotations

import atexit
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Optional

REPO_ROOT = Path(__file__).resolve().parents[3]
_MANAGERS: list["EmbeddingServiceManager"] = []


def stop_all_embed_services() -> None:
    for mgr in list(_MANAGERS):
        try:
            mgr.stop()
        except Exception:
            pass


class EmbeddingServiceManager:
    """托管本地 Qwen3-Embedding MLX 服务进程（默认端口 8104）。"""

    def __init__(self, log_dir: Optional[Path] = None, port: int = 8104):
        self.port = port
        self.log_dir = log_dir or (REPO_ROOT / "outputs" / "27_私人知识库")
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen[bytes]] = None
        self._log_file: Optional[Any] = None
        self._started_at: float = 0.0
        _MANAGERS.append(self)
        atexit.register(self.stop)

    def _python_bin(self) -> str:
        venv_py = REPO_ROOT / ".venv" / "bin" / "python"
        return str(venv_py) if venv_py.exists() else sys.executable

    def is_managed_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def get_meta(self) -> dict[str, Any]:
        with self._lock:
            running = self._proc is not None and self._proc.poll() is None
            return {
                "managed": running,
                "pid": self._proc.pid if running and self._proc else None,
                "starting": running and (time.time() - self._started_at < 35.0),
                "port": self.port,
            }

    def start(self) -> dict[str, Any]:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return {"ok": True, "already_running": True, "pid": self._proc.pid}

            self.log_dir.mkdir(parents=True, exist_ok=True)
            log_path = self.log_dir / "embedding_server.log"
            self._log_file = open(log_path, "ab")

            env = os.environ.copy()
            env["PYTHONUNBUFFERED"] = "1"
            cmd = [
                self._python_bin(),
                "-m",
                "servers.embedding_server",
                "--host",
                "127.0.0.1",
                "--port",
                str(self.port),
                "--preload",
            ]
            self._proc = subprocess.Popen(
                cmd,
                cwd=str(REPO_ROOT),
                env=env,
                stdout=self._log_file,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            self._started_at = time.time()
            return {"ok": True, "started": True, "pid": self._proc.pid, "log": str(log_path)}

    def stop(self) -> dict[str, Any]:
        with self._lock:
            proc = self._proc
            self._proc = None
            if proc is not None and proc.poll() is None:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                except Exception:
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                try:
                    proc.wait(timeout=3.0)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
            if self._log_file is not None:
                try:
                    self._log_file.close()
                except Exception:
                    pass
                self._log_file = None
            return {"ok": True, "stopped": True}
