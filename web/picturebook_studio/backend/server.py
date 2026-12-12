"""Picture Book Studio FastAPI 服务（增强版）。"""
from __future__ import annotations

import asyncio
import json
import shutil
import time
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import jobs, pipeline

app = FastAPI(title="Picture Book Studio API", docs_url="/api/docs")
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@app.middleware("http")
async def _no_cache_html(request, call_next):
    resp = await call_next(request)
    p = request.url.path
    if p == "/" or p.endswith((".html", ".js", ".css")):
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/presets")
def presets():
    return {
        "styles": pipeline.STYLE_PRESETS,
        "aspects": pipeline.ASPECT_PRESETS,
        "templates": pipeline.IDEA_TEMPLATES,
        "shared_refs": pipeline.list_shared_refs(),
        "drama_projects": pipeline.list_drama_projects(),
    }


@app.get("/api/drama/{project_id}")
def get_drama_script(project_id: str):
    try:
        return pipeline.get_drama_script_text(project_id)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e)) from e


@app.get("/api/books")
def list_books():
    return {"books": pipeline.list_books()}


@app.get("/api/books/{book_id}")
def get_book(book_id: str):
    try:
        return pipeline.load_book(book_id)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e)) from e


@app.delete("/api/books/{book_id}")
def delete_book(book_id: str):
    try:
        return pipeline.delete_book(book_id)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e)) from e


class CreateBookBody(BaseModel):
    idea: str
    title: str = ""
    mode: str = "story"
    audience: str = "儿童（4-8岁）"
    style_id: str = "watercolor"
    aspect: str = "16:9"
    page_count: int = 8


@app.post("/api/books/create")
def create_book(body: CreateBookBody):
    if len(body.idea.strip()) < 4:
        raise HTTPException(400, "请输入至少 4 个字的故事创意或素材")
    page_count = max(3, min(16, body.page_count))
    job = jobs.submit_job(
        kind="outline",
        book_id="new",
        label=f"策划绘本：{body.title or body.idea[:14]}",
        fn=lambda log: pipeline.create_book_from_idea(
            idea=body.idea.strip(),
            title=body.title.strip(),
            mode=body.mode,
            audience=body.audience,
            style_id=body.style_id,
            aspect=body.aspect,
            page_count=page_count,
            log=log,
        ),
    )
    return {"ok": True, "job": jobs.job_snapshot(job)}


@app.put("/api/books/{book_id}")
def update_book(book_id: str, payload: dict):
    try:
        current = pipeline.load_book(book_id)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e)) from e
    for field in ("title", "summary", "mode", "audience", "style_id", "style_name", "style_prompt", "aspect", "aspect_hint", "size", "characters", "pages"):
        if field in payload:
            current[field] = payload[field]
    return pipeline.save_book(current)


class GenCharBody(BaseModel):
    feedback: str = ""


@app.post("/api/books/{book_id}/characters/{char_id}/generate")
def gen_character(book_id: str, char_id: str, body: GenCharBody):
    job = jobs.submit_job(
        kind="character",
        book_id=book_id,
        label=f"生成角色参考图 ({char_id})",
        fn=lambda log: pipeline.generate_character_ref(book_id, char_id, body.feedback, log=log),
    )
    return {"ok": True, "job": jobs.job_snapshot(job)}


class BindRefBody(BaseModel):
    ref_rel: str


@app.post("/api/books/{book_id}/characters/{char_id}/bind-ref")
def bind_character_ref(book_id: str, char_id: str, body: BindRefBody):
    book = pipeline.load_book(book_id)
    ch = next((c for c in book.get("characters", []) if c["id"] == char_id), None)
    if not ch:
        raise HTTPException(404, "角色不存在")
    ch["ref_rel"] = body.ref_rel
    return pipeline.save_book(book)


@app.post("/api/refs/upload")
async def upload_ref(file: UploadFile = File(...)):
    pipeline.REFS_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = f"{int(time.time())}_{Path(file.filename or 'ref.jpg').name}"
    dest = pipeline.REFS_DIR / safe_name
    with dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)
    rel = dest.relative_to(pipeline.WORKSPACE).as_posix()
    return {"ok": True, "rel": rel, "name": safe_name, "url": f"/media/{rel}"}


class GenPageBody(BaseModel):
    feedback: str = ""


@app.post("/api/books/{book_id}/pages/{page_no}/generate")
def gen_page(book_id: str, page_no: int, body: GenPageBody):
    job = jobs.submit_job(
        kind="page",
        book_id=book_id,
        label=f"绘制第 {page_no} 页插图",
        fn=lambda log: pipeline.generate_page_image(book_id, page_no, body.feedback, log=log),
    )
    return {"ok": True, "job": jobs.job_snapshot(job)}


class PolishPageBody(BaseModel):
    instruction: str = ""


@app.post("/api/books/{book_id}/pages/{page_no}/polish")
def polish_page(book_id: str, page_no: int, body: PolishPageBody):
    try:
        return pipeline.polish_page_text(book_id, page_no, body.instruction)
    except Exception as e:
        raise HTTPException(500, str(e)) from e


class RollbackBody(BaseModel):
    target_rel: str


@app.post("/api/books/{book_id}/pages/{page_no}/rollback")
def rollback_page(book_id: str, page_no: int, body: RollbackBody):
    try:
        return pipeline.rollback_page_image(book_id, page_no, body.target_rel)
    except Exception as e:
        raise HTTPException(400, str(e)) from e


class BatchGenBody(BaseModel):
    only_missing: bool = True


@app.post("/api/books/{book_id}/generate-all")
def gen_all(book_id: str, body: BatchGenBody):
    job = jobs.submit_job(
        kind="batch",
        book_id=book_id,
        label="批量生成全书插图",
        fn=lambda log: pipeline.generate_all_pages(book_id, body.only_missing, log=log),
    )
    return {"ok": True, "job": jobs.job_snapshot(job)}


@app.post("/api/books/{book_id}/export")
def export_book(book_id: str):
    try:
        return {"ok": True, **pipeline.export_book(book_id)}
    except Exception as e:
        raise HTTPException(500, str(e)) from e


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    j = jobs.JOBS.get(job_id)
    if not j:
        raise HTTPException(404, "任务不存在")
    snap = jobs.job_snapshot(j)
    snap["logs"] = j.logs[-100:]
    return snap


@app.get("/api/events")
async def events():
    async def stream():
        q: asyncio.Queue = asyncio.Queue()
        jobs.bus.subscribers.add(q)
        try:
            hello = {"type": "hello", "jobs": [jobs.job_snapshot(j) for j in jobs.JOBS.values()]}
            yield f"data: {json.dumps(hello, ensure_ascii=False)}\n\n"
            while True:
                ev = await q.get()
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
        finally:
            jobs.bus.subscribers.discard(q)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.on_event("startup")
async def _startup():
    jobs.bus.bind_loop(asyncio.get_running_loop())


app.mount("/media", StaticFiles(directory=str(pipeline.WORKSPACE)), name="media")
app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
