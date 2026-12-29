#!/usr/bin/env python3
"""Seedream 5.0 pro/flash 图层拆分。

把一张图片拆解为「1 张底图 + 最多 16 个带透明通道的独立图层」，
每个图层附带坐标、层级顺序与内容说明，便于在设计工具里二次编辑。

用法：
  # 自动全拆（不传 prompt，模型自动识别主要元素）
  .venv/bin/python skills/image-generator/scripts/layer_decompose.py --image inputs/poster.png

  # 指定要拆哪些元素
  .venv/bin/python skills/image-generator/scripts/layer_decompose.py \
    --image inputs/poster.png --prompt "拆出主体、文字和背景"

输出：<out-dir>/z{index}_{name}.{fmt} 与 manifest.json（含坐标、层级、描述）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv
from openai import OpenAI
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from generator import pil_to_base64_with_prefix  # noqa: E402

SKILL_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SKILL_DIR.parents[1]
load_dotenv(REPO_ROOT / ".env")


def image_to_payload(source: str) -> str:
    if source.startswith(("http://", "https://")):
        return source
    if os.path.exists(source):
        return pil_to_base64_with_prefix(Image.open(source).convert("RGB"))
    raise ValueError(f"图片不存在或不是有效 URL: {source}")


def decompose(image: str, prompt: str | None, out_dir: Path, size: str | None) -> Path:
    client = OpenAI(
        base_url=os.getenv("IMAGE_GEN_BASE_URL"),
        api_key=os.getenv("IMAGE_GEN_API_KEY"),
        timeout=180.0,
    )
    model = os.getenv("IMAGE_GEN_MODEL")
    extra: dict = {"layer_decomposition": True, "image": image_to_payload(image)}
    kwargs: dict = {"model": model, "extra_body": extra}
    if prompt:
        kwargs["prompt"] = prompt
    if size:
        kwargs["size"] = size

    resp = client.images.generate(**kwargs)

    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[dict] = []
    for item in resp.model_dump()["data"]:
        z = item.get("z_index", 0)
        name = item.get("name") or ("底图" if z == 0 else f"图层{z}")
        fmt = item.get("output_format", "png")
        url = item["url"]
        data = requests.get(url, timeout=180).content
        fpath = out_dir / f"z{z}_{name}.{fmt}"
        fpath.write_bytes(data)
        entry: dict = {
            "z_index": z,
            "name": name,
            "format": fmt,
            "size": item.get("size"),
            "background": item.get("background"),
            "path": str(fpath),
        }
        if item.get("bounding_box"):
            entry["bounding_box"] = item["bounding_box"]
        if item.get("description"):
            entry["description"] = item["description"]
        saved.append(entry)

    manifest = out_dir / "manifest.json"
    manifest.write_text(
        json.dumps({"input": image, "layers": saved}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    for e in saved:
        desc = f"  | {e['description']}" if e.get("description") else ""
        print(f"z{e['z_index']}  {e['name']:12s}  {e['format']:5s}  {e['size']}{desc}")
    print(f"\n共 {len(saved)} 个图层，清单见 {manifest}")
    return manifest


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Seedream 图层拆分：一张图 → 底图 + 多个透明图层")
    p.add_argument("--image", required=True, help="待拆分图片路径或 URL（仅支持 1 张）")
    p.add_argument("--prompt", default=None, help="描述要拆哪些元素；不传则自动全拆")
    p.add_argument("--size", default=None, choices=["1K", "1.5K", "2K"],
                   help="输出尺寸，默认由模型自动决定")
    p.add_argument("--out-dir", type=Path, default=None,
                   help="输出目录，默认 outputs/image-generator/layers_demo")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    out_dir = args.out_dir or (REPO_ROOT / "outputs" / "image-generator" / "layers_demo")
    decompose(args.image, args.prompt, out_dir, args.size)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
