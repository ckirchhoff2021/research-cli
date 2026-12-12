"""统一资产中心 (Asset Hub)：扫描 outputs/、跨工坊素材转发、本地 Finder 定位。"""
from __future__ import annotations

import mimetypes
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
OUTPUTS_DIR = REPO_ROOT / "outputs"
IMAGE_STUDIO_UPLOADS = OUTPUTS_DIR / "17_AI图像工作室" / "uploads"
PICTUREBOOK_REFS_DIR = OUTPUTS_DIR / "24_绘本工作室" / "refs"

EXT_CATEGORY = {
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".webp": "image",
    ".gif": "image",
    ".mp4": "video",
    ".mov": "video",
    ".webm": "video",
    ".mp3": "audio",
    ".wav": "audio",
    ".m4a": "audio",
    ".flac": "audio",
    ".md": "document",
    ".html": "document",
    ".htm": "document",
}

SKIP_NAMES = {".DS_Store", ".dashboard-cache.json", ".medialab.db", "prompts.md"}
SKIP_DIRS = {"__pycache__", "batch_runs", "tmp", "cache"}


def resolve_output_path(rel_path: str) -> Path:
    """安全解析 outputs/ 下的相对路径，防止路径穿越。"""
    clean = rel_path.lstrip("/")
    target = (OUTPUTS_DIR / clean).resolve()
    root = OUTPUTS_DIR.resolve()
    if not str(target).startswith(str(root)):
        raise ValueError("非法路径：不允许访问 outputs 目录之外的文件")
    if not target.exists():
        raise FileNotFoundError(f"文件不存在: {rel_path}")
    return target


def list_assets(
    category: str = "all",
    folder: str = "all",
    query: str = "",
    limit: int = 120,
) -> dict[str, Any]:
    """扫描 outputs/ 目录返回按修改时间倒序排列的媒体资产。"""
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    q = query.strip().lower()
    items: list[dict[str, Any]] = []
    counts: dict[str, int] = {"all": 0, "image": 0, "video": 0, "audio": 0, "document": 0}
    folders: set[str] = set()

    for dirpath, dirnames, filenames in os.walk(OUTPUTS_DIR):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in SKIP_DIRS]
        for fname in filenames:
            if fname.startswith(".") or fname in SKIP_NAMES:
                continue
            full = Path(dirpath) / fname
            rel = full.relative_to(OUTPUTS_DIR).as_posix()
            # 跳过 outputs 根目录生成的画廊首页文件
            if rel == "index.html":
                continue
            ext = full.suffix.lower()
            cat = EXT_CATEGORY.get(ext)
            if not cat:
                continue
            top_folder = rel.split("/", 1)[0] if "/" in rel else "(根目录)"
            folders.add(top_folder)
            counts["all"] += 1
            counts[cat] = counts.get(cat, 0) + 1

            if category != "all" and cat != category:
                continue
            if folder != "all" and top_folder != folder:
                continue
            if q and q not in rel.lower():
                continue

            try:
                st = full.stat()
            except OSError:
                continue

            mime, _ = mimetypes.guess_type(fname)
            items.append({
                "rel_path": rel,
                "name": fname,
                "folder": top_folder,
                "category": cat,
                "ext": ext,
                "mime": mime or "application/octet-stream",
                "size": st.st_size,
                "mtime": st.st_mtime,
                "url": f"/api/assets/file/{rel}",
            })

    items.sort(key=lambda x: x["mtime"], reverse=True)
    return {
        "total_matched": len(items),
        "counts": counts,
        "folders": sorted(folders),
        "items": items[:limit],
    }


def send_asset_to_studio(rel_path: str, target_studio: str) -> dict[str, Any]:
    """跨工坊转发素材：复制到目标工坊工作区并返回可用路径。"""
    src = resolve_output_path(rel_path)
    ts = time.strftime("%Y%m%d_%H%M%S")
    dest_name = f"{ts}_{src.name}"

    if target_studio == "image":
        IMAGE_STUDIO_UPLOADS.mkdir(parents=True, exist_ok=True)
        dest = IMAGE_STUDIO_UPLOADS / dest_name
        shutil.copy2(src, dest)
        return {
            "ok": True,
            "target": "image",
            "dest_rel": dest.relative_to(OUTPUTS_DIR).as_posix(),
            "message": f"已发送到 Image Studio 上传库：{dest.name}",
        }

    if target_studio == "picturebook":
        PICTUREBOOK_REFS_DIR.mkdir(parents=True, exist_ok=True)
        dest = PICTUREBOOK_REFS_DIR / dest_name
        shutil.copy2(src, dest)
        return {
            "ok": True,
            "target": "picturebook",
            "dest_rel": dest.relative_to(OUTPUTS_DIR).as_posix(),
            "message": f"已发送到绘本工坊参考图库：{dest.name}",
        }

    raise ValueError(f"暂不支持的目标工坊: {target_studio}")


def reveal_in_finder(rel_path: str) -> dict[str, Any]:
    """在 macOS Finder 中定位该文件。"""
    target = resolve_output_path(rel_path)
    try:
        subprocess.Popen(["open", "-R", str(target)])
        return {"ok": True, "path": str(target)}
    except Exception as e:
        return {"ok": False, "error": str(e)}
