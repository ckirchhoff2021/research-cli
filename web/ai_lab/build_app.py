"""构建轻量级 macOS 原生应用包：web/ai_lab/AI Lab.app

直接链接本机 libpython 编译原生 Mach-O 启动器，复用项目 .venv，
使 macOS Dock 图标、名称、顶部菜单栏和 Cmd+Tab 均显示为「AI Lab」。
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
APP_DIR = SCRIPT_DIR / "AI Lab.app"
ICON_PNG = SCRIPT_DIR / "static" / "icon.png"


def generate_icon_png(dest: Path, size: int = 1024) -> None:
    """绘制深色圆角渐变闪电图标 PNG（靛蓝 + 青色科技风格）。"""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    pad = int(size * 0.06)
    radius = int(size * 0.22)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([pad, pad, size - pad, size - pad], radius=radius, fill=255)

    grad = Image.new("RGBA", (size, size), (11, 17, 32, 255))
    gdraw = ImageDraw.Draw(grad)
    for y in range(pad, size - pad):
        t = (y - pad) / max(1, size - 2 * pad)
        r = int(15 + 28 * t)
        g = int(23 + 30 * t)
        b = int(42 + 64 * t)
        gdraw.line([(pad, y), (size - pad, y)], fill=(r, g, b, 255))

    cx, cy = size // 2, size // 2
    for rad, alpha in [(int(size * 0.36), 36), (int(size * 0.26), 54)]:
        glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        ImageDraw.Draw(glow).ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=(99, 102, 241, alpha))
        grad = Image.alpha_composite(grad, glow)

    img.paste(grad, (0, 0), mask)
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(
        [pad + 2, pad + 2, size - pad - 2, size - pad - 2],
        radius=radius,
        outline=(56, 189, 248, 130),
        width=max(4, size // 128),
    )

    # 中央闪电图标 ⚡
    s = size
    bolt_pts = [
        (int(s * 0.56), int(s * 0.20)),
        (int(s * 0.32), int(s * 0.53)),
        (int(s * 0.49), int(s * 0.53)),
        (int(s * 0.43), int(s * 0.80)),
        (int(s * 0.69), int(s * 0.46)),
        (int(s * 0.51), int(s * 0.46)),
    ]
    bolt_mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(bolt_mask).polygon(bolt_pts, fill=255)
    bolt_grad = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    bdraw = ImageDraw.Draw(bolt_grad)
    y0, y1 = int(s * 0.20), int(s * 0.80)
    for y in range(y0, y1 + 1):
        t = (y - y0) / max(1, y1 - y0)
        r = int(56 + (129 - 56) * t)
        g = int(189 + (140 - 189) * t)
        b = int(248 + (248 - 248) * t)
        bdraw.line([(int(s * 0.3), y), (int(s * 0.7), y)], fill=(r, g, b, 255))
    img.paste(bolt_grad, (0, 0), bolt_mask)

    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest, "PNG")


def build_icns(png_path: Path, icns_dest: Path) -> None:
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

    build_icns(ICON_PNG, res_dir / "AILab.icns")

    plist = {
        "CFBundleName": "AI Lab",
        "CFBundleDisplayName": "AI Lab",
        "CFBundleIdentifier": "com.local.ailab",
        "CFBundleVersion": "1.0.0",
        "CFBundleShortVersionString": "1.0.0",
        "CFBundleExecutable": "AI Lab",
        "CFBundlePackageType": "APPL",
        "CFBundleIconFile": "AILab",
        "LSMinimumSystemVersion": "12.0",
        "NSHighResolutionCapable": True,
        "NSMicrophoneUsageDescription": "AI Lab 需要访问麦克风以支持 EchoMate 语音对话与录音。",
    }
    with (APP_DIR / "Contents" / "Info.plist").open("wb") as f:
        plistlib.dump(plist, f)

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

    char *py_argv[32];
    int n = 0;
    py_argv[n++] = argv[0];
    py_argv[n++] = "-m";
    py_argv[n++] = "web.ai_lab.desktop";
    for (int i = 1; i < argc && n < 30; i++) {{
        if (strncmp(argv[i], "-psn_", 5) == 0) continue;
        py_argv[n++] = argv[i];
    }}
    py_argv[n] = NULL;
    return Py_BytesMain(n, py_argv);
}}
'''
    bin_out = macos_dir / "AI Lab"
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
