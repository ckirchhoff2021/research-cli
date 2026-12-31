"""本地离线图像生成 CLI（基于 Apple Silicon MLX / mflux + Qwen-Image-2.1-mflux-q4）。

子命令：
  status    — 检查 .venv-mflux 环境、本地 checkpoints 权重完整性与输出归档目录
  generate  — 单张或多随机种子离线生成（支持文生图与图生图 img2img）
  batch     — 从文本/JSON 提示词清单批量离线出图（支持断点续跑）

说明：
  本脚本仅依赖 Python 标准库，可通过 `.venv/bin/python` 或 `.venv-mflux/bin/python` 调用；
  实际 GPU 推理会自动调度 `.venv-mflux/bin/mflux-generate-qwen-2.1`，并强制注入
  `HF_HUB_OFFLINE=1` 与 `TRANSFORMERS_OFFLINE=1` 确保 100% 离线运行。
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import struct
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
MFLUX_VENV_DIR = REPO_ROOT / ".venv-mflux"
MFLUX_PYTHON = MFLUX_VENV_DIR / "bin" / "python"
MFLUX_QWEN21_BIN = MFLUX_VENV_DIR / "bin" / "mflux-generate-qwen-2.1"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "outputs" / "17_AI图像工作室" / "generated"

MODEL_ALIASES: dict[str, Path] = {
    "qwen-2.1-q4": REPO_ROOT / "checkpoints" / "Qwen-Image-2.1-mflux-q4",
    "qwen-image-2.1-q4": REPO_ROOT / "checkpoints" / "Qwen-Image-2.1-mflux-q4",
    "qwen21": REPO_ROOT / "checkpoints" / "Qwen-Image-2.1-mflux-q4",
    "default": REPO_ROOT / "checkpoints" / "Qwen-Image-2.1-mflux-q4",
}

# (base_edge, steps)
PRESETS: dict[str, tuple[int, int]] = {
    "fast": (512, 16),
    "balanced": (768, 24),
    "hq": (1024, 30),
    "ultra": (1024, 40),
}

# Aspect ratio -> (w_ratio, h_ratio)
ASPECT_RATIOS: dict[str, tuple[int, int]] = {
    "1:1": (1, 1),
    "16:9": (16, 9),
    "9:16": (9, 16),
    "4:3": (4, 3),
    "3:4": (3, 4),
    "3:2": (3, 2),
    "2:3": (2, 3),
}


def _round_to_16(value: float) -> int:
    return max(256, int(round(value / 16.0)) * 16)


def resolve_dimensions(
    preset: str,
    aspect: str | None,
    width: int | None,
    height: int | None,
) -> tuple[int, int]:
    """根据预设、画幅比例与显式宽高计算 16 像素对齐的最终尺寸。"""
    base_edge, _ = PRESETS[preset]
    if width is not None and height is not None:
        return _round_to_16(width), _round_to_16(height)

    if aspect:
        if aspect not in ASPECT_RATIOS:
            valid = ", ".join(ASPECT_RATIOS.keys())
            raise SystemExit(f"不支持的画幅比例 {aspect!r}，可选：{valid}")
        rw, rh = ASPECT_RATIOS[aspect]
        if rw >= rh:
            calc_w = width if width is not None else base_edge
            calc_h = height if height is not None else _round_to_16(calc_w * rh / rw)
        else:
            calc_h = height if height is not None else base_edge
            calc_w = width if width is not None else _round_to_16(calc_h * rw / rh)
        return _round_to_16(calc_w), _round_to_16(calc_h)

    return _round_to_16(width or base_edge), _round_to_16(height or base_edge)


def resolve_model_path(model_arg: str) -> Path:
    key = model_arg.strip().lower()
    if key in MODEL_ALIASES:
        path = MODEL_ALIASES[key]
    else:
        path = Path(model_arg).expanduser()
        if not path.is_absolute():
            path = (REPO_ROOT / path).resolve()
    return path


def _read_safetensors_metadata(file_path: Path) -> dict[str, str]:
    if not file_path.is_file():
        return {}
    try:
        with file_path.open("rb") as f:
            header_len = struct.unpack("<Q", f.read(8))[0]
            header = json.loads(f.read(header_len))
            meta = header.get("__metadata__")
            return meta if isinstance(meta, dict) else {}
    except Exception:
        return {}


def _venv_pkg_version(py_bin: Path, pkg: str) -> str:
    if not py_bin.exists():
        return "环境不存在"
    proc = subprocess.run(
        [str(py_bin), "-c", f"import importlib.metadata as m; print(m.version({pkg!r}))"],
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip() if proc.returncode == 0 else "未安装"


def _dir_size_gb(path: Path) -> float:
    total = sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    return total / (1024**3)


def _slugify(text: str, max_len: int = 24) -> str:
    cleaned = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", text.strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return (cleaned[:max_len] or "image").strip("_")


def build_mflux_command(
    *,
    model_path: Path,
    base_model: str,
    prompt: str,
    output_path: Path,
    width: int,
    height: int,
    steps: int,
    seed: int,
    guidance: float,
    negative_prompt: str = "",
    image_path: Path | None = None,
    image_strength: float = 0.6,
    low_ram: bool = True,
    compute_precision: str | None = None,
    step_cache_ratio: float | None = None,
    vae_tiling: bool = False,
    metadata: bool = False,
    mflux_bin: Path = MFLUX_QWEN21_BIN,
) -> list[str]:
    """构造 mflux-generate-qwen-2.1 完整命令行参数列表。"""
    cmd: list[str] = [
        str(mflux_bin),
        "--model",
        str(model_path),
        "--base-model",
        base_model,
        "--prompt",
        prompt,
        "--width",
        str(width),
        "--height",
        str(height),
        "--steps",
        str(steps),
        "--seed",
        str(seed),
        "--guidance",
        str(guidance),
        "--output",
        str(output_path),
    ]
    if negative_prompt:
        cmd.extend(["--negative-prompt", negative_prompt])
    if image_path is not None:
        cmd.extend(["--image", str(image_path), str(image_strength)])
    if low_ram:
        cmd.append("--low-ram")
    elif vae_tiling:
        cmd.append("--vae-tiling")
    if compute_precision:
        cmd.extend(["--compute-precision", compute_precision])
    if step_cache_ratio is not None:
        cmd.extend(["--step-cache-ratio", str(step_cache_ratio)])
    if metadata:
        cmd.append("--metadata")
    return cmd


def build_offline_env() -> dict[str, str]:
    env = os.environ.copy()
    env["HF_HUB_OFFLINE"] = "1"
    env["TRANSFORMERS_OFFLINE"] = "1"
    env.setdefault("TOKENIZERS_PARALLELISM", "false")
    return env


def _ensure_ready(model_path: Path, dry_run: bool) -> None:
    if not dry_run and not MFLUX_QWEN21_BIN.exists():
        raise SystemExit(
            f"未找到 {MFLUX_QWEN21_BIN}。请先创建隔离环境：\n"
            "  uv venv .venv-mflux --python 3.12\n"
            "  uv pip install --python .venv-mflux/bin/python mflux"
        )
    if not model_path.exists():
        raise SystemExit(f"本地模型目录不存在：{model_path}")
    for sub in ("processor", "text_encoder", "transformer", "vae"):
        if not (model_path / sub).is_dir():
            raise SystemExit(f"模型目录缺少子目录 `{sub}`：{model_path / sub}")


def cmd_status(args: argparse.Namespace) -> None:
    model_path = resolve_model_path(args.model)
    print("=== 本地离线图像生成环境（.venv-mflux）===")
    print(f"Venv 路径    : {MFLUX_VENV_DIR} ({'存在' if MFLUX_VENV_DIR.exists() else '缺失'})")
    print(f"mflux CLI    : {MFLUX_QWEN21_BIN} ({'就绪' if MFLUX_QWEN21_BIN.exists() else '缺失'})")
    print(f"mflux 版本   : {_venv_pkg_version(MFLUX_PYTHON, 'mflux')} (需 >= 0.25.0 以原生加载 4-bit text_encoder)")
    print(f"mlx 版本     : {_venv_pkg_version(MFLUX_PYTHON, 'mlx')}")
    print(f"默认输出目录 : {DEFAULT_OUTPUT_DIR}")

    print("\n=== 本地模型权重检查 ===")
    if not model_path.exists():
        print(f"状态         : 缺失 ({model_path})")
        return

    size_gb = _dir_size_gb(model_path)
    print(f"模型目录     : {model_path} ({size_gb:.2f} GB)")
    for comp in ("processor", "text_encoder", "transformer", "vae"):
        comp_dir = model_path / comp
        if not comp_dir.is_dir():
            print(f"  - {comp:12s}: MISSING")
            continue
        if comp == "processor":
            has_tok = (comp_dir / "tokenizer.json").is_file()
            print(f"  - {comp:12s}: OK (tokenizer={'OK' if has_tok else 'MISSING'})")
        else:
            shards = sorted(comp_dir.glob("*.safetensors"))
            meta = _read_safetensors_metadata(shards[0]) if shards else {}
            q_lvl = meta.get("quantization_level", "unknown")
            mv = meta.get("mflux_version", "unknown")
            print(f"  - {comp:12s}: OK ({len(shards)} shard(s), q={q_lvl}, saved_by=mflux {mv})")


def _resolve_seeds(seed_args: list[int] | None, num_images: int) -> list[int]:
    if seed_args:
        seeds = list(seed_args)
        while len(seeds) < num_images:
            seeds.append(seeds[-1] + 1)
        return seeds
    base_seed = random.randint(1, 999_999_999)
    return [base_seed + i for i in range(max(1, num_images))]


def cmd_generate(args: argparse.Namespace) -> None:
    prompt = args.prompt
    if args.prompt_file:
        prompt = Path(args.prompt_file).read_text(encoding="utf-8").strip()
    if not prompt:
        raise SystemExit("请通过 --prompt 或 --prompt-file 提供提示词。")

    model_path = resolve_model_path(args.model)
    _ensure_ready(model_path, dry_run=args.dry_run)

    image_path: Path | None = None
    if args.image:
        image_path = Path(args.image).expanduser()
        if not image_path.is_absolute():
            image_path = (REPO_ROOT / image_path).resolve()
        if not args.dry_run and not image_path.is_file():
            raise SystemExit(f"参考图不存在：{image_path}")

    _, preset_steps = PRESETS[args.preset]
    width, height = resolve_dimensions(args.preset, args.aspect, args.width, args.height)
    steps = args.steps if args.steps is not None else preset_steps
    guidance = args.guidance
    if guidance is None:
        guidance = 3.5 if args.negative_prompt else 1.0
        if args.negative_prompt:
            print("[提示] 检测到 --negative-prompt 且未显式指定 --guidance，已自动设为 3.5 以启用 True CFG。")

    seeds = _resolve_seeds(args.seed, args.num_images)
    out_dir = Path(args.out_dir).expanduser() if args.out_dir else DEFAULT_OUTPUT_DIR
    if not out_dir.is_absolute():
        out_dir = (REPO_ROOT / out_dir).resolve()

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    slug = _slugify(prompt)
    results: list[dict] = []

    for idx, seed in enumerate(seeds):
        if args.output:
            raw_out = Path(args.output).expanduser()
            if not raw_out.is_absolute():
                raw_out = (REPO_ROOT / raw_out).resolve()
            if len(seeds) > 1:
                output_path = raw_out.with_name(f"{raw_out.stem}_s{seed}{raw_out.suffix or '.png'}")
            else:
                output_path = raw_out
        else:
            output_path = out_dir / f"local_qwen21_{ts}_{slug}_s{seed}.png"

        if not args.dry_run:
            output_path.parent.mkdir(parents=True, exist_ok=True)

        cmd = build_mflux_command(
            model_path=model_path,
            base_model=args.base_model,
            prompt=prompt,
            output_path=output_path,
            width=width,
            height=height,
            steps=steps,
            seed=seed,
            guidance=guidance,
            negative_prompt=args.negative_prompt or "",
            image_path=image_path,
            image_strength=args.image_strength,
            low_ram=args.low_ram,
            compute_precision=args.compute_precision,
            step_cache_ratio=args.step_cache_ratio,
            vae_tiling=args.vae_tiling,
            metadata=args.metadata,
        )

        print(f"\n[{idx + 1}/{len(seeds)}] {width}x{height} | steps={steps} | seed={seed} | guidance={guidance}")
        print(f"输出路径: {output_path}")
        if args.dry_run:
            print("DRY-RUN 命令:", " ".join(cmd))
            results.append({"seed": seed, "output": str(output_path), "dry_run": True})
            continue

        t0 = time.perf_counter()
        proc = subprocess.run(cmd, env=build_offline_env())
        elapsed = time.perf_counter() - t0
        if proc.returncode != 0:
            raise SystemExit(f"生成失败（退出码 {proc.returncode}）。如在受限沙箱内遇到 Metal GPU 不可用，请放开沙箱后重试。")
        print(f"完成耗时: {elapsed:.1f}s -> {output_path}")
        results.append({"seed": seed, "output": str(output_path), "elapsed_sec": round(elapsed, 2)})

    if args.json:
        print(json.dumps({"model": str(model_path), "results": results}, ensure_ascii=False, indent=2))


def _load_batch_items(prompts_file: Path) -> list[dict]:
    raw = prompts_file.read_text(encoding="utf-8").strip()
    if not raw:
        return []
    if prompts_file.suffix.lower() == ".json":
        data = json.loads(raw)
        if not isinstance(data, list):
            raise SystemExit("JSON 批量文件必须为数组格式。")
        items = []
        for i, entry in enumerate(data, start=1):
            if isinstance(entry, str):
                items.append({"name": f"{i:02d}_{_slugify(entry)}", "prompt": entry})
            elif isinstance(entry, dict) and entry.get("prompt"):
                items.append(entry)
        return items
    if prompts_file.suffix.lower() == ".jsonl":
        items = []
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            items.append(json.loads(line))
        return items
    # Plain text: one prompt per non-empty, non-comment line
    items = []
    for i, line in enumerate(raw.splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        items.append({"name": f"{i:02d}_{_slugify(line)}", "prompt": line})
    return items


def cmd_batch(args: argparse.Namespace) -> None:
    prompts_file = Path(args.prompts_file).expanduser()
    if not prompts_file.is_absolute():
        prompts_file = (REPO_ROOT / prompts_file).resolve()
    if not prompts_file.is_file():
        raise SystemExit(f"提示词清单文件不存在：{prompts_file}")

    items = _load_batch_items(prompts_file)
    if not items:
        raise SystemExit("提示词清单为空。")

    model_path = resolve_model_path(args.model)
    _ensure_ready(model_path, dry_run=args.dry_run)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = (
        Path(args.out_dir).expanduser()
        if args.out_dir
        else DEFAULT_OUTPUT_DIR / f"local_batch_{ts}"
    )
    if not out_dir.is_absolute():
        out_dir = (REPO_ROOT / out_dir).resolve()
    if not args.dry_run:
        out_dir.mkdir(parents=True, exist_ok=True)

    _, default_steps = PRESETS[args.preset]
    manifest: list[dict] = []

    for idx, item in enumerate(items, start=1):
        prompt = item["prompt"]
        name = item.get("name") or f"{idx:02d}_{_slugify(prompt)}"
        filename = item.get("filename") or f"{name}.png"
        output_path = out_dir / filename

        if args.resume and output_path.is_file() and output_path.stat().st_size > 10_000:
            print(f"[{idx}/{len(items)}] 跳过已存在: {output_path.name}")
            manifest.append({"index": idx, "prompt": prompt, "output": str(output_path), "skipped": True})
            continue

        item_preset = item.get("preset", args.preset)
        width, height = resolve_dimensions(
            item_preset,
            item.get("aspect", args.aspect),
            item.get("width", args.width),
            item.get("height", args.height),
        )
        steps = item.get("steps", args.steps if args.steps is not None else default_steps)
        seed = item.get("seed", args.base_seed + idx - 1)
        neg = item.get("negative_prompt", args.negative_prompt or "")
        guidance = item.get("guidance", args.guidance if args.guidance is not None else (3.5 if neg else 1.0))
        img_ref = item.get("image")
        image_path = Path(img_ref).expanduser() if img_ref else None
        if image_path and not image_path.is_absolute():
            image_path = (REPO_ROOT / image_path).resolve()

        cmd = build_mflux_command(
            model_path=model_path,
            base_model=args.base_model,
            prompt=prompt,
            output_path=output_path,
            width=width,
            height=height,
            steps=steps,
            seed=seed,
            guidance=guidance,
            negative_prompt=neg,
            image_path=image_path,
            image_strength=item.get("image_strength", args.image_strength),
            low_ram=args.low_ram,
            compute_precision=args.compute_precision,
            step_cache_ratio=args.step_cache_ratio,
            metadata=args.metadata,
        )

        print(f"\n[{idx}/{len(items)}] {output_path.name} ({width}x{height}, steps={steps}, seed={seed})")
        if args.dry_run:
            print("DRY-RUN 命令:", " ".join(cmd))
            manifest.append({"index": idx, "prompt": prompt, "output": str(output_path), "seed": seed, "dry_run": True})
            continue

        t0 = time.perf_counter()
        proc = subprocess.run(cmd, env=build_offline_env())
        elapsed = time.perf_counter() - t0
        if proc.returncode != 0:
            raise SystemExit(f"第 {idx} 项生成失败（退出码 {proc.returncode}）。")
        manifest.append(
            {
                "index": idx,
                "prompt": prompt,
                "output": str(output_path),
                "width": width,
                "height": height,
                "steps": steps,
                "seed": seed,
                "elapsed_sec": round(elapsed, 2),
            }
        )

    if not args.dry_run:
        manifest_path = out_dir / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n批量任务完成，共 {len(manifest)} 项，清单已保存：{manifest_path}")


def _add_common_gen_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--model", default="qwen-2.1-q4", help="模型别名（qwen-2.1-q4）或本地 mflux 权重目录")
    parser.add_argument("--base-model", default="qwen-image-2.1", help="mflux 基础架构名称（默认 qwen-image-2.1）")
    parser.add_argument("--preset", choices=list(PRESETS.keys()), default="balanced", help="速度/画质预设：fast(512/16步), balanced(768/24步), hq(1024/30步), ultra(1024/40步)")
    parser.add_argument("--aspect", choices=list(ASPECT_RATIOS.keys()), default=None, help="快捷画幅比例（如 16:9、3:4）")
    parser.add_argument("--width", type=int, default=None, help="显式宽度（自动对齐 16 的倍数）")
    parser.add_argument("--height", type=int, default=None, help="显式高度（自动对齐 16 的倍数）")
    parser.add_argument("--steps", type=int, default=None, help="显式推理步数（覆盖 preset 默认值）")
    parser.add_argument("--guidance", type=float, default=None, help="CFG 引导系数（无负向提示词默认 1.0；有负向提示词默认 3.5）")
    parser.add_argument("--negative-prompt", default="", help="负向提示词（启用 True CFG，耗时约为无负向提示词的 2 倍）")
    parser.add_argument("--image-strength", type=float, default=0.6, help="图生图重绘强度 0.0~1.0（默认 0.6，越高变化越大）")
    parser.add_argument("--low-ram", action=argparse.BooleanOptionalAction, default=True, help="启用低显存模式（默认开启，峰值约 5.3GB，自动释放文本编码器并启用分块 VAE）")
    parser.add_argument("--vae-tiling", action="store_true", help="仅在 --no-low-ram 时手动开启分块 VAE 解码")
    parser.add_argument("--compute-precision", choices=["float16", "bfloat16"], default=None, help="可选计算精度；M1/M2 可用 float16 提速")
    parser.add_argument("--step-cache-ratio", type=float, default=None, help="可选 TeaCache 加速阈值（如 0.08~0.12，略微加速但可能轻微影响细节）")
    parser.add_argument("--metadata", action="store_true", help="额外导出同名 .json 生成参数文件")
    parser.add_argument("--dry-run", action="store_true", help="仅打印参数与完整命令，不执行 GPU 推理")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="本地离线图像生成 CLI（Apple MLX / mflux + Qwen-Image-2.1-mflux-q4）")
    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status", help="检查 .venv-mflux 与本地权重状态")
    p_status.add_argument("--model", default="qwen-2.1-q4", help="要检查的模型别名或本地路径")
    p_status.set_defaults(func=cmd_status)

    p_gen = sub.add_parser("generate", help="单张/多张离线生图（文生图或图生图）")
    p_gen.add_argument("--prompt", default="", help="中文或英文图像提示词")
    p_gen.add_argument("--prompt-file", default=None, help="从文本文件读取提示词")
    p_gen.add_argument("--image", default=None, help="图生图参考图路径（可选，不传则为纯文生图）")
    p_gen.add_argument("--seed", type=int, nargs="+", default=None, help="指定一个或多个随机种子")
    p_gen.add_argument("--num-images", "-n", type=int, default=1, help="生成张数（默认 1）")
    p_gen.add_argument("--output", "-o", default=None, help="显式输出文件路径（默认自动归档到 outputs/17_AI图像工作室/generated/）")
    p_gen.add_argument("--out-dir", default=None, help="自定义输出目录")
    p_gen.add_argument("--json", action="store_true", help="额外以 JSON 格式输出结果摘要")
    _add_common_gen_args(p_gen)
    p_gen.set_defaults(func=cmd_generate)

    p_batch = sub.add_parser("batch", help="批量离线生图（支持 .txt/.json/.jsonl 与断点续跑）")
    p_batch.add_argument("--prompts-file", required=True, help="提示词清单文件路径（.txt 每行一条，或 .json/.jsonl）")
    p_batch.add_argument("--out-dir", default=None, help="批量输出目录（默认 outputs/17_AI图像工作室/generated/local_batch_<时间戳>）")
    p_batch.add_argument("--base-seed", type=int, default=42, help="未指定单条 seed 时的起始随机种子（默认 42）")
    p_batch.add_argument("--resume", action=argparse.BooleanOptionalAction, default=True, help="跳过已生成且 >10KB 的图片（默认开启）")
    _add_common_gen_args(p_batch)
    p_batch.set_defaults(func=cmd_batch)

    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
