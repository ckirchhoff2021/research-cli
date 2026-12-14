"""构建轻量级 macOS 原生应用包：web/media_lab/Media Lab.app

直接链接本机 libpython3.15.dylib 编译原生 Mach-O 启动器（~50KB），复用项目 .venv，
使 macOS 程序坞（Dock）图标、Dock 名称、顶部菜单栏和 Cmd+Tab 全部显示为「Media Lab」。
"""
from __future__ import annotations

import os
import plistlib
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parents[1]
APP_DIR = SCRIPT_DIR / "Media Lab.app"
ICON_PNG = SCRIPT_DIR / "static" / "icon.png"


def generate_icon_png(dest: Path, size: int = 1024) -> None:
    """绘制深色圆角渐变 Media Lab 图标 PNG。"""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 1. 圆角底板（深空渐变）
    pad = int(size * 0.06)
    radius = int(size * 0.22)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([pad, pad, size - pad, size - pad], radius=radius, fill=255)

    grad = Image.new("RGBA", (size, size), (14, 16, 23, 255))
    gdraw = ImageDraw.Draw(grad)
    for y in range(pad, size - pad):
        t = (y - pad) / max(1, size - 2 * pad)
        r = int(20 + 26 * t)
        g = int(26 + 34 * t)
        b = int(46 + 52 * t)
        gdraw.line([(pad, y), (size - pad, y)], fill=(r, g, b, 255))

    # 柔和光晕
    cx, cy = size // 2, size // 2
    for rad, alpha in [(int(size * 0.36), 34), (int(size * 0.27), 48), (int(size * 0.19), 62)]:
        glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        ImageDraw.Draw(glow).ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=(110, 168, 254, alpha))
        grad = Image.alpha_composite(grad, glow)

    img.paste(grad, (0, 0), mask)

    # 2. 外框细描边
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(
        [pad + 2, pad + 2, size - pad - 2, size - pad - 2],
        radius=radius,
        outline=(110, 168, 254, 120),
        width=max(4, size // 128),
    )

    # 3. 中央四角星 ✦（蓝紫渐变高亮）
    outer = int(size * 0.30)
    inner = int(size * 0.095)
    pts = [
        (cx, cy - outer),
        (cx + inner, cy - inner),
        (cx + outer, cy),
        (cx + inner, cy + inner),
        (cx, cy + outer),
        (cx - inner, cy + inner),
        (cx - outer, cy),
        (cx - inner, cy - inner),
    ]
    star_mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(star_mask).polygon(pts, fill=255)
    star_grad = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(star_grad)
    for y in range(cy - outer, cy + outer + 1):
        t = (y - (cy - outer)) / max(1, 2 * outer)
        r = int(110 + (192 - 110) * t)
        g = int(168 + (132 - 168) * t)
        b = int(254 + (252 - 254) * t)
        sdraw.line([(cx - outer, y), (cx + outer, y)], fill=(r, g, b, 255))
    img.paste(star_grad, (0, 0), star_mask)

    # 4. 右上角小星点
    sx, sy, sr = int(size * 0.72), int(size * 0.28), int(size * 0.055)
    spts = [(sx, sy - sr), (sx + sr // 3, sy - sr // 3), (sx + sr, sy), (sx + sr // 3, sy + sr // 3),
            (sx, sy + sr), (sx - sr // 3, sy + sr // 3), (sx - sr, sy), (sx - sr // 3, sy - sr // 3)]
    draw.polygon(spts, fill=(229, 169, 92, 235))

    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest, "PNG")


def build_icns(png_path: Path, icns_dest: Path) -> None:
    """用 Pillow 生成标准 macOS .icns 图标文件。"""
    src = Image.open(png_path).convert("RGBA")
    src.save(icns_dest, format="ICNS", sizes=[(16, 16), (32, 32), (64, 64), (128, 128), (256, 256), (512, 512), (1024, 1024)])


def build_app() -> Path:
    generate_icon_png(ICON_PNG, 1024)

    macos_dir = APP_DIR / "Contents" / "MacOS"
    res_dir = APP_DIR / "Contents" / "Resources"
    if APP_DIR.exists():
        shutil.rmtree(APP_DIR)
    macos_dir.mkdir(parents=True, exist_ok=True)
    res_dir.mkdir(parents=True, exist_ok=True)

    build_icns(ICON_PNG, res_dir / "MediaLab.icns")

    # 写入标准 Info.plist
    plist = {
        "CFBundleName": "Media Lab",
        "CFBundleDisplayName": "Media Lab",
        "CFBundleIdentifier": "com.local.medialab",
        "CFBundleVersion": "1.0.0",
        "CFBundleShortVersionString": "1.0.0",
        "CFBundleExecutable": "Media Lab",
        "CFBundlePackageType": "APPL",
        "CFBundleIconFile": "MediaLab",
        "LSMinimumSystemVersion": "12.0",
        "NSHighResolutionCapable": True,
        "NSMicrophoneUsageDescription": "Media Lab 需要访问麦克风以支持语音转写与声音复刻录音。",
    }
    with (APP_DIR / "Contents" / "Info.plist").open("wb") as f:
        plistlib.dump(plist, f)

    # 编译原生 Mach-O 启动器（直接内嵌调用 libpython，确保 Dock 显示 Media Lab 而非 python3.15）
    inc_dir = sysconfig.get_path("include")
    lib_dir = sysconfig.get_config_var("LIBDIR")
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}"
    venv_dir = str(REPO_ROOT / ".venv")
    venv_site = sysconfig.get_path("purelib")
    base_prefix = sys.base_prefix

    c_src = rf'''
#include <Python.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int main(int argc, char **argv) {{
    chdir("{str(REPO_ROOT)}");
    setenv("PYTHONHOME", "{base_prefix}", 1);
    setenv("VIRTUAL_ENV", "{venv_dir}", 1);

    const char *old_pp = getenv("PYTHONPATH");
    char pp[4096];
    if (old_pp && old_pp[0]) {{
        snprintf(pp, sizeof(pp), "{str(REPO_ROOT)}:{venv_site}:%s", old_pp);
    }} else {{
        snprintf(pp, sizeof(pp), "{str(REPO_ROOT)}:{venv_site}");
    }}
    setenv("PYTHONPATH", pp, 1);

    const char *old_path = getenv("PATH");
    char new_path[4096];
    snprintf(new_path, sizeof(new_path), "{venv_dir}/bin:%s", old_path ? old_path : "/usr/bin:/bin");
    setenv("PATH", new_path, 1);

    // 过滤 macOS Finder 传入的 -psn_* 参数
    char *py_argv[32];
    int n = 0;
    py_argv[n++] = argv[0];
    py_argv[n++] = "-m";
    py_argv[n++] = "web.media_lab.desktop";
    for (int i = 1; i < argc && n < 30; i++) {{
        if (strncmp(argv[i], "-psn_", 5) == 0) continue;
        py_argv[n++] = argv[i];
    }}
    py_argv[n] = NULL;
    return Py_BytesMain(n, py_argv);
}}
'''
    bin_out = macos_dir / "Media Lab"
    with tempfile.NamedTemporaryFile("w", suffix=".c", delete=False) as tf:
        tf.write(c_src)
        c_path = tf.name
    try:
        cmd = [
            "clang",
            "-O2",
            c_path,
            f"-I{inc_dir}",
            f"-L{lib_dir}",
            f"-lpython{py_ver}",
            f"-Wl,-rpath,{lib_dir}",
            "-o",
            str(bin_out),
        ]
        subprocess.run(cmd, check=True)
    finally:
        os.unlink(c_path)

    bin_out.chmod(0o755)
    return APP_DIR


if __name__ == "__main__":
    out = build_app()
    print(f"✅ 已构建原生 macOS 应用包: {out}")
