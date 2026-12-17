"""3D 虚拟美术馆 FastAPI 服务：扫描 outputs/ 中的真实图片作品并提供 3D 展厅。"""
from __future__ import annotations

from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

app = FastAPI(title="3D Virtual Art Gallery")
STATIC_DIR = Path(__file__).resolve().parent / "static"
REPO_ROOT = Path(__file__).resolve().parents[2]
OUTPUTS_DIR = REPO_ROOT / "outputs"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


@app.get("/api/health")
def health():
    return {"ok": True, "studio": "gallery3d_studio"}


@app.get("/api/artworks")
def list_artworks(limit: int = 24):
    items = []
    if OUTPUTS_DIR.exists():
        files = []
        for p in OUTPUTS_DIR.rglob("*"):
            if p.is_file() and p.suffix.lower() in IMAGE_EXTS and not p.name.startswith("."):
                try:
                    st = p.stat()
                    if st.st_size > 2048:
                        files.append((st.st_mtime, p))
                except OSError:
                    continue
        files.sort(key=lambda x: x[0], reverse=True)
        for mtime, p in files[: max(1, min(40, limit))]:
            rel = p.relative_to(OUTPUTS_DIR).as_posix()
            folder = rel.split("/")[0] if "/" in rel else "根目录"
            items.append({
                "name": p.stem,
                "folder": folder,
                "rel_path": rel,
                "url": f"/api/art-file/{rel}",
                "mtime": mtime,
            })
    return {"ok": True, "artworks": items, "total": len(items)}


@app.get("/api/art-file/{rel_path:path}")
def get_art_file(rel_path: str):
    target = (OUTPUTS_DIR / rel_path).resolve()
    if OUTPUTS_DIR.resolve() not in target.parents or not target.is_file():
        raise HTTPException(404, "作品文件不存在")
    return FileResponse(target)


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
