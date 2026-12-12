"""统一内置 ffmpeg 运行时封装。

优先查找系统 PATH 中的 ffmpeg；若未安装，则回退到 imageio-ffmpeg 内置二进制，
并将其所在目录注入当前进程 PATH，确保各工坊子进程均可直接调用 ffmpeg。
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path


def get_ffmpeg_path() -> str | None:
    """返回可用的 ffmpeg 可执行文件绝对路径。"""
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return str(Path(exe).resolve())
    except Exception:
        pass
    return None


def ensure_ffmpeg_in_path() -> dict:
    """确保 ffmpeg 可用并注入环境变量（如需要）。"""
    exe = get_ffmpeg_path()
    if not exe:
        return {"available": False, "path": None, "source": None}

    source = "system" if shutil.which("ffmpeg") else "imageio-ffmpeg"
    parent = str(Path(exe).parent)
    current_path = os.environ.get("PATH", "")
    if parent not in current_path.split(os.pathsep):
        os.environ["PATH"] = f"{parent}{os.pathsep}{current_path}" if current_path else parent
    os.environ.setdefault("IMAGEIO_FFMPEG_EXE", exe)
    return {"available": True, "path": exe, "source": source}
