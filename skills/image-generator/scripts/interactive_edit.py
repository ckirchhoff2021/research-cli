#!/usr/bin/env python3
"""Seedream 5.0 pro/flash 交互编辑。

通过坐标或自然语言精准定位编辑区域，实现局部元素替换、物品定位、区域重绘。

三种用法：
  1. 坐标定位（脚本自动把像素坐标归一化到 0-999）：
     .venv/bin/python skills/image-generator/scripts/interactive_edit.py \
       --image ref.png --bbox 120 180 640 760 --action "区域替换成花园"
     .venv/bin/python skills/image-generator/scripts/interactive_edit.py \
       --image ref.png --point 520 460 --action "位置换成皇冠"

  2. 任意标记（自然语言）：给一张已画草图/圈选的图，用自然语言描述
     .venv/bin/python skills/image-generator/scripts/interactive_edit.py \
       --image marked.png --prompt "在左下角标记区域添加一叠杂志，移除草图线条"

  3. 直接写坐标标签（高级，支持跨图，坐标需自行归一化到 0-999）：
     .venv/bin/python skills/image-generator/scripts/interactive_edit.py \
       --image a.png --image b.png \
       --prompt "将图1<bbox>179 283 796 986</bbox>的主体放到图2<bbox>118 331 933 871</bbox>位置"

坐标归一化规则：像素坐标 → 0-999（左上角 0,0，右下角 999,999）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from io import BytesIO
from pathlib import Path

import requests
from dotenv import load_dotenv
from openai import OpenAI
from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parent))
from generator import pil_to_base64_with_prefix  # noqa: E402

SKILL_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SKILL_DIR.parents[1]
load_dotenv(REPO_ROOT / ".env")


def image_to_payload(source: str) -> str:
    if source.startswith(("http://", "https://")):
        return source
    if os.path.exists(source):
        return pil_to_base64_with_prefix(ImageOps.exif_transpose(Image.open(source)).convert("RGB"))
    raise ValueError(f"图片不存在或不是有效 URL: {source}")


def read_image_size(source: str) -> tuple[int, int]:
    """返回 (width, height)。本地路径直接读，URL 需配合 --width/--height。"""
    if source.startswith(("http://", "https://")):
        raise ValueError("URL 图片无法自动读尺寸，请用 --width/--height 指定原图像素宽高")
    with Image.open(source) as im:
        im = ImageOps.exif_transpose(im)
        return im.width, im.height


def normalize(px: int, total: int) -> int:
    return max(0, min(999, round(px / total * 1000)))


def build_prompt(args: argparse.Namespace, size_wh: tuple[int, int] | None) -> str:
    if args.point is not None or args.bbox is not None:
        if size_wh is None:
            raise ValueError("使用 --point/--bbox 需要知道图片尺寸：本地图片自动读取，URL 请用 --width/--height")
        w, h = size_wh
        if args.point is not None:
            x, y = args.point
            tag = f"<point>{normalize(x, w)} {normalize(y, h)}</point>"
        else:
            x1, y1, x2, y2 = args.bbox
            tag = (f"<bbox>{normalize(x1, w)} {normalize(y1, h)} "
                   f"{normalize(x2, w)} {normalize(y2, h)}</bbox>")
        action = args.action or ""
        prompt = f"把图1{tag}{action}"
        if args.prompt:
            prompt += f"。{args.prompt}"
        return prompt
    if not args.prompt:
        raise ValueError("需要 --prompt（或 --point/--bbox + --action）")
    return args.prompt


def edit(images: list[str], prompt: str, size: str, out_dir: Path) -> Path:
    client = OpenAI(
        base_url=os.getenv("IMAGE_GEN_BASE_URL"),
        api_key=os.getenv("IMAGE_GEN_API_KEY"),
        timeout=180.0,
    )
    model = os.getenv("IMAGE_GEN_MODEL")
    payloads = [image_to_payload(i) for i in images]
    extra: dict = {"image": payloads[0] if len(payloads) == 1 else payloads}

    resp = client.images.generate(
        model=model,
        prompt=prompt,
        size=size,
        response_format="url",
        extra_body=extra,
    )
    data_items = resp.data
    if not data_items:
        raise RuntimeError("生成返回空结果")
    item = data_items[0]
    url = item.url
    if not url:
        raise RuntimeError("生成结果没有返回图片 URL")
    data = requests.get(url, timeout=180).content
    out_dir.mkdir(parents=True, exist_ok=True)
    import time
    fpath = out_dir / f"edit_{int(time.time() * 1000)}.png"
    fpath.write_bytes(data)
    print(f"Prompt: {prompt}")
    print(f"Image URL: {url}")
    print(f"Saved to: {fpath}")
    return fpath


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Seedream 交互编辑：坐标/标记精准局部改图")
    p.add_argument("--image", action="append", required=True,
                   help="参考图路径或 URL；可重复传入多张（图1/图2…）")
    p.add_argument("--prompt", default=None,
                   help="编辑指令；无坐标时作为完整 prompt 透传（可含 <point>/<bbox> 标签）")
    p.add_argument("--point", type=int, nargs=2, default=None, metavar=("X", "Y"),
                   help="点选像素坐标 x y（脚本自动归一化）")
    p.add_argument("--bbox", type=int, nargs=4, default=None, metavar=("X1", "Y1", "X2", "Y2"),
                   help="框选像素坐标 x1 y1 x2 y2（脚本自动归一化）")
    p.add_argument("--action", default=None,
                   help="配合 --point/--bbox 的编辑动作，如“区域替换成花园”")
    p.add_argument("--width", type=int, default=None, help="URL 图片原图宽（像素）")
    p.add_argument("--height", type=int, default=None, help="URL 图片原图高（像素）")
    p.add_argument("--size", default="2K", choices=["1K", "1.5K", "2K"])
    p.add_argument("--out-dir", type=Path, default=None,
                   help="输出目录，默认 outputs/image-generator/interactive_edit")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    images = [s.strip() for s in args.image if s.strip()]
    if not images:
        raise SystemExit("至少需要一张 --image")

    size_wh = None
    if args.point is not None or args.bbox is not None:
        if args.width and args.height:
            size_wh = (args.width, args.height)
        else:
            size_wh = read_image_size(images[0])

    prompt = build_prompt(args, size_wh)
    out_dir = args.out_dir or (REPO_ROOT / "outputs" / "image-generator" / "interactive_edit")
    edit(images, prompt, args.size, out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
