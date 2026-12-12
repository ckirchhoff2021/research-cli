"""Picture Book Studio 异步任务队列与 SSE 事件总线。"""
from __future__ import annotations

import asyncio
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable


class EventBus:
    def __init__(self) -> None:
        self.subscribers: set[asyncio.Queue] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def publish(self, event: dict[str, Any]) -> None:
        loop = self._loop
        if not loop or loop.is_closed():
            return
        for q in list(self.subscribers):
            loop.call_soon_threadsafe(q.put_nowait, event)


@dataclass
class Job:
    id: str
    kind: str
    book_id: str
    label: str
    status: str = "queued"
    progress: float = 0.0
    logs: list[str] = field(default_factory=list)
    result: Any = None
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None


bus = EventBus()
JOBS: dict[str, Job] = {}


def job_snapshot(j: Job) -> dict[str, Any]:
    return {
        "id": j.id,
        "kind": j.kind,
        "book_id": j.book_id,
        "label": j.label,
        "status": j.status,
        "progress": j.progress,
        "error": j.error,
        "created_at": j.created_at,
        "finished_at": j.finished_at,
        "last_log": j.logs[-1] if j.logs else "",
    }


def submit_job(
    kind: str,
    book_id: str,
    label: str,
    fn: Callable[[Callable[[str, float | None], None]], Any],
) -> Job:
    job = Job(id=uuid.uuid4().hex[:10], kind=kind, book_id=book_id, label=label)
    JOBS[job.id] = job
    bus.publish({"type": "job_update", "job": job_snapshot(job)})

    def _log(msg: str, progress: float | None = None) -> None:
        job.logs.append(msg)
        if progress is not None:
            job.progress = max(0.0, min(1.0, progress))
        bus.publish({"type": "job_log", "job_id": job.id, "log": msg, "job": job_snapshot(job)})

    def _runner() -> None:
        job.status = "running"
        _log(f"开始任务：{label}", 0.05)
        try:
            res = fn(_log)
            job.result = res
            job.status = "done"
            job.progress = 1.0
            job.finished_at = time.time()
            _log(f"任务完成：{label}", 1.0)
            bus.publish({"type": "job_done", "job": job_snapshot(job), "result": res})
        except Exception as e:
            job.status = "failed"
            job.error = str(e)
            job.finished_at = time.time()
            _log(f"任务失败：{e}", None)
            bus.publish({"type": "job_failed", "job": job_snapshot(job)})

    threading.Thread(target=_runner, daemon=True).start()
    return job
