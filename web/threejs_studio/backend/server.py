"""Three.js Studio FastAPI 服务：物理玩具沙盒 + AI 3D 导演 + 场景画廊。"""
from __future__ import annotations

import base64
import binascii
import json
import re
import shutil
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import ai_director, presets

app = FastAPI(title="Three.js Physics & AI 3D Studio", docs_url="/api/docs")

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
REPO_ROOT = Path(__file__).resolve().parents[3]
SCENES_DIR = REPO_ROOT / "outputs" / "29_3D物理AI工作室" / "scenes"
SCENES_DIR.mkdir(parents=True, exist_ok=True)
RECORDINGS_DIR = REPO_ROOT / "outputs" / "29_3D物理AI工作室" / "recordings"
RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)


@app.middleware("http")
async def _no_cache_static(request, call_next):
    resp = await call_next(request)
    if request.url.path == "/" or request.url.path.endswith((".html", ".js", ".css")):
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@app.get("/api/health")
def health():
    return {"ok": True, "studio": "threejs_studio"}


@app.get("/api/presets")
def get_presets():
    return {"presets": presets.PRESETS, "ideas": presets.AI_PROMPT_IDEAS}


class AISceneBody(BaseModel):
    prompt: str


class AICommandBody(BaseModel):
    prompt: str
    scene_summary: str = ""


@app.post("/api/ai/scene")
def api_ai_scene(body: AISceneBody):
    try:
        scene = ai_director.generate_scene(body.prompt)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"AI 场景生成失败：{e}") from e
    return {"ok": True, "scene": scene}


@app.post("/api/ai/command")
def api_ai_command(body: AICommandBody):
    try:
        result = ai_director.interpret_command(body.prompt, body.scene_summary)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"AI 指令解析失败：{e}") from e
    return {"ok": True, **result}


# ── 场景画廊（保存在 outputs/29_3D物理AI工作室/scenes）──
_ID_RE = re.compile(r"^[a-zA-Z0-9_\-]+$")


def _scene_dir(scene_id: str) -> Path:
    if not _ID_RE.match(scene_id):
        raise HTTPException(400, "非法的场景 ID")
    p = (SCENES_DIR / scene_id).resolve()
    if SCENES_DIR.resolve() not in p.parents:
        raise HTTPException(400, "非法路径")
    return p


class SaveSceneBody(BaseModel):
    scene: dict[str, Any]
    thumbnail: str = ""


@app.post("/api/scenes")
def save_scene(body: SaveSceneBody):
    try:
        scene = ai_director.validate_scene(dict(body.scene))
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    item_id = time.strftime("%Y%m%d_%H%M%S")
    d = SCENES_DIR / item_id
    n = 1
    while d.exists():
        d = SCENES_DIR / f"{item_id}_{n}"
        n += 1
    d.mkdir(parents=True)
    (d / "scene.json").write_text(json.dumps(scene, ensure_ascii=False, indent=2), encoding="utf-8")
    thumb_ok = False
    if body.thumbnail.startswith("data:image/"):
        try:
            raw = base64.b64decode(body.thumbnail.split(",", 1)[1])
            if 100 < len(raw) < 8 * 1024 * 1024:
                (d / "thumb.png").write_bytes(raw)
                thumb_ok = True
        except (binascii.Error, IndexError):
            thumb_ok = False
    return {"ok": True, "id": d.name, "thumbnail": thumb_ok}


@app.get("/api/scenes")
def list_scenes():
    items = []
    for d in sorted(SCENES_DIR.iterdir(), reverse=True):
        f = d / "scene.json"
        if not d.is_dir() or not f.exists():
            continue
        try:
            spec = json.loads(f.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        items.append({
            "id": d.name,
            "title": spec.get("title", "未命名 3D 场景"),
            "theme": spec.get("theme", "studio_dark"),
            "count": len(spec.get("objects") or []),
            "created_at": d.stat().st_mtime,
            "has_thumb": (d / "thumb.png").exists(),
        })
    return {"scenes": items}


@app.get("/api/scenes/{scene_id}")
def get_scene(scene_id: str):
    d = _scene_dir(scene_id)
    f = d / "scene.json"
    if not f.exists():
        raise HTTPException(404, "场景不存在")
    return {"ok": True, "scene": json.loads(f.read_text(encoding="utf-8"))}


@app.get("/api/scenes/{scene_id}/thumb")
def get_scene_thumb(scene_id: str):
    d = _scene_dir(scene_id)
    f = d / "thumb.png"
    if not f.exists():
        raise HTTPException(404, "无缩略图")
    return FileResponse(f, media_type="image/png")


@app.delete("/api/scenes/{scene_id}")
def delete_scene(scene_id: str):
    d = _scene_dir(scene_id)
    if not d.exists():
        raise HTTPException(404, "场景不存在")
    shutil.rmtree(d)
    return {"ok": True}


@app.post("/api/recordings")
async def save_recording(request: Request):
    data = await request.body()
    if not data or len(data) > 60 * 1024 * 1024:
        raise HTTPException(400, "录屏数据为空或超出 60MB 限制")
    fname = f"threejs_{time.strftime('%Y%m%d_%H%M%S')}.webm"
    out = RECORDINGS_DIR / fname
    out.write_bytes(data)
    return {"ok": True, "filename": fname, "path": str(out.relative_to(REPO_ROOT))}


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
