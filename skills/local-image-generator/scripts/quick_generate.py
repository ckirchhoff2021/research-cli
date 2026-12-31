#!/usr/bin/env python3
"""本地离线图像生成快捷入口（无需修改代码，支持交互式输入与命令行传参）。

用法 1 — 无参数运行，进入交互式提示输入（回车即用默认值）：
    python3 skills/local-image-generator/scripts/quick_generate.py

用法 2 — 命令行直接传入提示词（一行搞定）：
    python3 skills/local-image-generator/scripts/quick_generate.py "一只在雪地里奔跑的柴犬，写实摄影"
    python3 skills/local-image-generator/scripts/quick_generate.py "云海黄山日出" --preset hq --aspect 16:9
    python3 skills/local-image-generator/scripts/quick_generate.py "吉卜力水彩风" --image outputs/.../src.png --strength 0.55

用法 3 — 预览命令不跑 GPU：
    python3 skills/local-image-generator/scripts/quick_generate.py "测试提示词" --dry-run
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
CLI_SCRIPT = Path(__file__).resolve().parent / "local_image_cli.py"
DEFAULT_OUT_DIR = REPO_ROOT / "outputs" / "17_AI图像工作室" / "generated"

VALID_PRESETS = ("fast", "balanced", "hq", "ultra")
VALID_ASPECTS = ("1:1", "2:3", "3:2", "3:4", "4:3", "9:16", "16:9")


def _ask(label: str, default: str = "") -> str:
    suffix = f" [默认 {default}]" if default else ""
    try:
        val = input(f"{label}{suffix}: ").strip()
    except EOFError:
        return default
    return val or default


def _ask_choice(label: str, choices: tuple[str, ...], default: str) -> str:
    choices_str = "/".join(choices)
    while True:
        val = _ask(f"{label} ({choices_str})", default)
        if val in choices:
            return val
        print(f"  无效选项 {val!r}，请从 {choices_str} 中选择。")


def _resolve_prompt_text(raw: str) -> str:
    text = raw.strip()
    if text.startswith("@") and len(text) > 1:
        p = Path(text[1:]).expanduser()
        if not p.is_absolute():
            p = (REPO_ROOT / p).resolve()
        if not p.is_file():
            raise SystemExit(f"提示词文件不存在：{p}")
        return p.read_text(encoding="utf-8").strip()
    return text


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="本地离线图像生成快捷脚本（不传提示词则进入交互式输入）"
    )
    parser.add_argument(
        "prompt",
        nargs="?",
        default=None,
        help="提示词文本（也可传 @提示词文件路径；省略则进入交互式输入）",
    )
    parser.add_argument("--preset", choices=VALID_PRESETS, default=None, help="速度/画质档位（默认 balanced）")
    parser.add_argument("--aspect", choices=VALID_ASPECTS, default=None, help="画幅比例（默认 2:3）")
    parser.add_argument("--negative", default=None, help="负向提示词（留空最快）")
    parser.add_argument("--seed", type=int, default=None, help="随机种子（不传则随机）")
    parser.add_argument("-n", "--num-images", type=int, default=None, help="生成张数（默认 1）")
    parser.add_argument("--image", default=None, help="图生图参考图路径（可选）")
    parser.add_argument("--strength", type=float, default=None, help="图生图重绘强度 0.0~1.0（默认 0.55）")
    parser.add_argument("--float16", action="store_true", help="启用 float16 计算精度（Apple M1/M2 可提速）")
    parser.add_argument("-o", "--output", default=None, help="自定义输出文件名或路径")
    parser.add_argument("--no-open", action="store_true", help="生成后不自动用 macOS 预览打开")
    parser.add_argument("--dry-run", action="store_true", help="仅打印最终命令，不执行 GPU 推理")
    return parser


def _interactive_collect(args: argparse.Namespace) -> dict:
    print("=== 本地离线图像生成（Qwen-Image-2.1-mflux-q4）===")
    print("提示：直接输入提示词后一路回车即可使用推荐默认参数；输入 @文件路径 可从文件读取。\n")

    prompt = ""
    while not prompt:
        prompt = _resolve_prompt_text(_ask("1. 提示词 (Prompt)"))
        if not prompt:
            print("  提示词不能为空，请重新输入。")

    preset = args.preset or _ask_choice("2. 档位", VALID_PRESETS, "balanced")
    aspect = args.aspect or _ask_choice("3. 画幅", VALID_ASPECTS, "2:3")

    image = args.image
    if image is None:
        raw_img = _ask("4. 图生图参考图路径（留空=纯文生图）")
        image = raw_img.strip("'\"") if raw_img else None

    strength = args.strength
    if image and strength is None:
        strength = float(_ask("   重绘强度 0.0~1.0", "0.55"))

    num_images = args.num_images
    if num_images is None:
        num_images = int(_ask("5. 生成张数", "1"))

    seed = args.seed
    if seed is None:
        raw_seed = _ask("6. 随机种子（留空=随机）")
        seed = int(raw_seed) if raw_seed else None

    negative = args.negative if args.negative is not None else _ask("7. 负向提示词（留空最快）")

    return {
        "prompt": prompt,
        "preset": preset,
        "aspect": aspect,
        "image": image,
        "strength": strength if strength is not None else 0.55,
        "num_images": num_images,
        "seed": seed,
        "negative": negative,
    }


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    if args.prompt is not None:
        cfg = {
            "prompt": _resolve_prompt_text(args.prompt),
            "preset": args.preset or "balanced",
            "aspect": args.aspect or "2:3",
            "image": args.image,
            "strength": args.strength if args.strength is not None else 0.55,
            "num_images": args.num_images if args.num_images is not None else 1,
            "seed": args.seed,
            "negative": args.negative or "",
        }
    elif not sys.stdin.isatty() and sys.stdin.readable():
        # 支持管道输入，例如：echo "云海日出" | python3 quick_generate.py
        piped = sys.stdin.read().strip()
        if piped:
            cfg = {
                "prompt": _resolve_prompt_text(piped),
                "preset": args.preset or "balanced",
                "aspect": args.aspect or "2:3",
                "image": args.image,
                "strength": args.strength if args.strength is not None else 0.55,
                "num_images": args.num_images if args.num_images is not None else 1,
                "seed": args.seed,
                "negative": args.negative or "",
            }
        else:
            raise SystemExit("未收到提示词输入。")
    else:
        cfg = _interactive_collect(args)

    cmd = [
        sys.executable,
        str(CLI_SCRIPT),
        "generate",
        "--prompt",
        cfg["prompt"],
        "--preset",
        cfg["preset"],
        "--aspect",
        cfg["aspect"],
        "--num-images",
        str(cfg["num_images"]),
    ]
    if cfg["negative"]:
        cmd.extend(["--negative-prompt", cfg["negative"]])
    if cfg["seed"] is not None:
        cmd.extend(["--seed", str(cfg["seed"])])
    if cfg["image"]:
        cmd.extend(["--image", cfg["image"], "--image-strength", str(cfg["strength"])])
    if args.float16:
        cmd.extend(["--compute-precision", "float16"])

    explicit_out: Path | None = None
    if args.output:
        explicit_out = Path(args.output)
        if not explicit_out.is_absolute():
            explicit_out = DEFAULT_OUT_DIR / explicit_out
        cmd.extend(["--output", str(explicit_out)])
    if args.dry_run:
        cmd.append("--dry-run")

    before_files = set(DEFAULT_OUT_DIR.glob("*.png")) if DEFAULT_OUT_DIR.exists() else set()
    proc = subprocess.run(cmd)
    if proc.returncode != 0:
        raise SystemExit(proc.returncode)

    if not args.no_open and not args.dry_run:
        if explicit_out and explicit_out.is_file():
            subprocess.run(["open", str(explicit_out)], check=False)
        elif DEFAULT_OUT_DIR.exists():
            after_files = set(DEFAULT_OUT_DIR.glob("*.png"))
            new_files = sorted(after_files - before_files, key=lambda p: p.stat().st_mtime)
            if new_files:
                subprocess.run(["open", str(new_files[-1])], check=False)


if __name__ == "__main__":
    main()
