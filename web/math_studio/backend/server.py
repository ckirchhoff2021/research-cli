"""Math Studio FastAPI 服务：AI 文本转图形 / 画廊保存与读取 / 静态资源。"""
from __future__ import annotations

import base64
import binascii
import json
import re
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import ai, presets

app = FastAPI(title="Math Studio API", docs_url="/api/docs")
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
REPO_ROOT = Path(__file__).resolve().parents[3]
GALLERY_DIR = REPO_ROOT / "outputs" / "22_数学曲线工作室" / "gallery"
GALLERY_DIR.mkdir(parents=True, exist_ok=True)


@app.middleware("http")
async def _no_cache_html(request, call_next):
    resp = await call_next(request)
    if request.url.path == "/" or request.url.path.endswith((".html", ".js", ".css")):
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/presets")
def get_presets():
    return presets.PRESETS


# ── AI 文本转图形 ────────────────────────────────────
class AIBody(BaseModel):
    text: str


@app.post("/api/ai-graph")
def ai_graph(body: AIBody):
    try:
        spec = ai.text_to_graph(body.text, log=print)
    except (ValueError, json.JSONDecodeError) as e:
        raise HTTPException(400, f"AI 结果解析失败：{e}") from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"AI 调用失败：{e}") from e
    return {"ok": True, "spec": spec}


# ── 画廊 ─────────────────────────────────────────────
_ID_RE = re.compile(r"^[a-zA-Z0-9_\-]+$")


def _item_dir(item_id: str) -> Path:
    if not _ID_RE.match(item_id):
        raise HTTPException(400, "非法的作品 ID")
    p = (GALLERY_DIR / item_id).resolve()
    if GALLERY_DIR.resolve() not in p.parents:
        raise HTTPException(400, "非法路径")
    return p


class SaveBody(BaseModel):
    spec: dict
    thumbnail: str = ""  # data:image/png;base64,...


@app.post("/api/gallery")
def save_artwork(body: SaveBody):
    spec = ai.validate_spec(dict(body.spec))
    item_id = time.strftime("%Y%m%d_%H%M%S")
    d = GALLERY_DIR / item_id
    n = 1
    while d.exists():
        d = GALLERY_DIR / f"{item_id}_{n}"
        n += 1
    d.mkdir(parents=True)
    (d / "spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2),
                                 encoding="utf-8")
    thumb_ok = False
    if body.thumbnail.startswith("data:image/"):
        try:
            b64 = body.thumbnail.split(",", 1)[1]
            raw = base64.b64decode(b64)
            if 100 < len(raw) < 8 * 1024 * 1024:
                (d / "thumb.png").write_bytes(raw)
                thumb_ok = True
        except (binascii.Error, IndexError):
            thumb_ok = False
    return {"ok": True, "id": d.name, "thumbnail": thumb_ok}


@app.get("/api/gallery")
def list_gallery():
    items = []
    for d in sorted(GALLERY_DIR.iterdir(), reverse=True):
        spec_f = d / "spec.json"
        if not d.is_dir() or not spec_f.exists():
            continue
        try:
            spec = json.loads(spec_f.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        items.append({
            "id": d.name,
            "title": spec.get("title", "未命名"),
            "mode": spec.get("mode", ""),
            "explanation": spec.get("explanation", ""),
            "created_at": d.stat().st_mtime,
            "has_thumb": (d / "thumb.png").exists(),
        })
    return {"items": items}


@app.get("/api/gallery/{item_id}")
def get_artwork(item_id: str):
    d = _item_dir(item_id)
    if not d.exists():
        raise HTTPException(404, "作品不存在")
    return json.loads((d / "spec.json").read_text(encoding="utf-8"))


@app.delete("/api/gallery/{item_id}")
def delete_artwork(item_id: str):
    d = _item_dir(item_id)
    if not d.exists():
        raise HTTPException(404, "作品不存在")
    for f in d.iterdir():
        f.unlink()
    d.rmdir()
    return {"ok": True}


@app.get("/media/gallery/{item_id}/thumb.png")
def gallery_thumb(item_id: str):
    p = _item_dir(item_id) / "thumb.png"
    if not p.exists():
        raise HTTPException(404, "无缩略图")
    return FileResponse(p)


# ── 静态资源 ─────────────────────────────────────────
@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
