"""Qwen3.5 OptiQ-4bit 本地 MLX 双后端推理服务启动器（mlx-lm / mlx-optiq）。

支持两种部署后端，按需通过 `--backend` 切换：
  1. `mlx-lm`（轻量默认，运行于主 `.venv`）：
     - 零额外依赖冲突，提供标准 OpenAI 兼容 API（`/v1/chat/completions`, `/v1/models`）。
  2. `optiq`（官方完整版，自动调用独立 `.venv-optiq/bin/optiq`）：
     - 支持 `--mtp` 投机解码（加载模型自带 `optiq/mtp.safetensors`）
     - 支持 `--kv-config` 混合精度 KV-Cache（默认自动使用模型自带 `kv_config.json`）
     - 同时暴露 OpenAI `/v1/chat/completions`、OpenAI `/v1/responses` 与 Anthropic `/v1/messages`
     - 内置 `:think` / `:no-think` / `:precise` / `:creative` 模型变体、结构化输出、空闲自动卸载

启动示例：
  # 方式 1：mlx-lm 轻量部署（9B，关闭思考链）
  .venv/bin/python -m servers.qwen_server --backend mlx-lm --model 9b --no-thinking --port 8103

  # 方式 2：mlx-optiq 官方部署（9B + MTP 投机解码 + 混合精度 KV-Cache）
  .venv/bin/python -m servers.qwen_server --backend optiq --model 9b --mtp --no-thinking --port 8103

  # 方式 3：mlx-optiq 4B 轻量版 + 空闲 10 分钟自动卸载释放内存
  .venv/bin/python -m servers.qwen_server --backend optiq --model 4b --mtp --idle-timeout 600
"""
from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
OPTIQ_VENV_BIN = REPO_ROOT / ".venv-optiq" / "bin" / "optiq"

MODEL_ALIASES: dict[str, Path] = {
    "4b": REPO_ROOT / "checkpoints" / "Qwen3.5-4B-OptiQ-4bit",
    "qwen3.5-4b": REPO_ROOT / "checkpoints" / "Qwen3.5-4B-OptiQ-4bit",
    "9b": REPO_ROOT / "checkpoints" / "Qwen3.5-9B-OptiQ-4bit",
    "qwen3.5-9b": REPO_ROOT / "checkpoints" / "Qwen3.5-9B-OptiQ-4bit",
}


def _parse_version(ver: str) -> tuple[int, ...]:
    parts: list[int] = []
    for token in ver.split("."):
        digits = "".join(ch for ch in token if ch.isdigit())
        if digits:
            parts.append(int(digits))
        else:
            break
    return tuple(parts)


def check_mlx_lm_environment() -> tuple[str, str]:
    """检查当前环境中的 mlx 与 mlx-lm 版本是否满足 Qwen3.5 要求。"""
    try:
        mlx_ver = importlib.metadata.version("mlx")
    except importlib.metadata.PackageNotFoundError as exc:
        raise SystemExit(
            "未检测到 mlx，请使用项目 .venv 环境运行：.venv/bin/python -m servers.qwen_server"
        ) from exc

    try:
        mlx_lm_ver = importlib.metadata.version("mlx-lm")
    except importlib.metadata.PackageNotFoundError as exc:
        raise SystemExit(
            "未检测到 mlx-lm，请先安装：uv pip install --python .venv/bin/python -U mlx-lm"
        ) from exc

    if _parse_version(mlx_lm_ver) < (0, 30, 0):
        raise SystemExit(
            f"当前 mlx-lm 版本为 {mlx_lm_ver}，不支持 qwen3_5 架构（需 >= 0.30.0）。\n"
            "请执行升级：uv pip install --python .venv/bin/python -U mlx-lm"
        )

    return mlx_ver, mlx_lm_ver


def find_optiq_executable() -> Path:
    """定位 optiq 可执行文件（优先项目独立隔离环境 .venv-optiq）。"""
    if OPTIQ_VENV_BIN.exists():
        return OPTIQ_VENV_BIN
    sibling = Path(sys.executable).parent / "optiq"
    if sibling.exists():
        return sibling
    found = shutil.which("optiq")
    if found:
        return Path(found)
    raise SystemExit(
        "未检测到 mlx-optiq。请先创建独立环境安装：\n"
        "  uv venv .venv-optiq --python 3.12\n"
        "  uv pip install --python .venv-optiq/bin/python mlx-optiq"
    )


def resolve_model_path(model_arg: str) -> Path:
    """将模型别名或路径解析为本地 checkpoint 目录。"""
    key = model_arg.strip().lower()
    if key in MODEL_ALIASES:
        path = MODEL_ALIASES[key]
    else:
        path = Path(model_arg).expanduser()
        if not path.is_absolute():
            path = (REPO_ROOT / path).resolve()

    if not path.exists():
        available = ", ".join(
            f"{k} -> {v.name}" for k, v in MODEL_ALIASES.items() if k in ("4b", "9b")
        )
        raise SystemExit(f"模型目录不存在：{path}\n可用别名：{available}")
    if not (path / "config.json").exists():
        raise SystemExit(f"模型目录缺少 config.json：{path}")
    return path


def _build_chat_template_args(args: argparse.Namespace) -> str | None:
    chat_template_args: dict[str, object] = {}
    if args.chat_template_args:
        chat_template_args.update(json.loads(args.chat_template_args))
    if args.no_thinking:
        chat_template_args["enable_thinking"] = False
    if chat_template_args:
        return json.dumps(chat_template_args, ensure_ascii=False)
    return None


def build_mlx_lm_cmd(args: argparse.Namespace, model_path: Path) -> list[str]:
    """构造 `python -m mlx_lm server` 命令。"""
    cmd = [
        sys.executable,
        "-m",
        "mlx_lm",
        "server",
        "--model",
        str(model_path),
        "--host",
        args.host,
        "--port",
        str(args.port),
        "--temp",
        str(args.temp),
        "--top-p",
        str(args.top_p),
        "--top-k",
        str(args.top_k),
        "--max-tokens",
        str(args.max_tokens),
        "--prompt-cache-size",
        str(args.prompt_cache_size),
        "--log-level",
        args.log_level,
    ]
    cta = _build_chat_template_args(args)
    if cta:
        cmd.extend(["--chat-template-args", cta])
    if args.kv_bits is not None:
        cmd.extend(["--kv-bits", str(args.kv_bits)])
    return cmd


def build_optiq_cmd(args: argparse.Namespace, model_path: Path, optiq_bin: Path) -> list[str]:
    """构造 `optiq serve` 命令。"""
    cmd = [str(optiq_bin), "serve"]

    if args.mtp:
        cmd.append("--mtp")

    # 混合精度 KV-Cache 配置（--kv-config 优先于 --kv-bits）
    kv_config_path: Path | None = None
    if args.kv_config == "auto":
        candidate = model_path / "kv_config.json"
        if candidate.exists() and args.kv_bits is None:
            kv_config_path = candidate
    elif args.kv_config and args.kv_config.lower() != "none":
        kv_config_path = Path(args.kv_config).expanduser()
        if not kv_config_path.is_absolute():
            kv_config_path = (REPO_ROOT / kv_config_path).resolve()
        if not kv_config_path.exists():
            raise SystemExit(f"指定的 kv_config 不存在：{kv_config_path}")

    if kv_config_path is not None:
        cmd.extend(["--kv-config", str(kv_config_path)])
    elif args.kv_bits is not None:
        cmd.extend(["--kv-bits", str(args.kv_bits)])

    if args.idle_timeout > 0:
        cmd.extend(["--idle-timeout", str(args.idle_timeout)])
    if args.no_anthropic:
        cmd.append("--no-anthropic")
    if args.no_responses:
        cmd.append("--no-responses")
    if args.models_dir:
        cmd.extend(["--models-dir", str(Path(args.models_dir).expanduser())])

    # 透传给底层 mlx_lm.server 的通用参数
    cmd.extend([
        "--model",
        str(model_path),
        "--host",
        args.host,
        "--port",
        str(args.port),
        "--temp",
        str(args.temp),
        "--top-p",
        str(args.top_p),
        "--top-k",
        str(args.top_k),
        "--max-tokens",
        str(args.max_tokens),
        "--prompt-cache-size",
        str(args.prompt_cache_size),
        "--log-level",
        args.log_level,
    ])
    cta = _build_chat_template_args(args)
    if cta:
        cmd.extend(["--chat-template-args", cta])
    return cmd


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="启动本地 Qwen3.5 OptiQ-4bit MLX 推理服务（支持 mlx-lm / optiq 双后端）"
    )
    parser.add_argument(
        "--backend",
        choices=["mlx-lm", "optiq"],
        default="mlx-lm",
        help="推理后端：mlx-lm（轻量默认）或 optiq（官方完整版，支持 --mtp / Anthropic API）（默认：mlx-lm）",
    )
    parser.add_argument(
        "--model",
        default="9b",
        help="模型别名（4b / 9b）或本地 checkpoint 路径（默认：9b）",
    )
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认：127.0.0.1）")
    parser.add_argument("--port", type=int, default=8103, help="监听端口（默认：8103）")
    parser.add_argument("--temp", type=float, default=0.7, help="默认采样温度（默认：0.7）")
    parser.add_argument("--top-p", type=float, default=0.8, help="默认 top-p（默认：0.8）")
    parser.add_argument("--top-k", type=int, default=20, help="默认 top-k（默认：20）")
    parser.add_argument("--max-tokens", type=int, default=2048, help="默认最大生成 token 数（默认：2048）")
    parser.add_argument(
        "--no-thinking",
        action="store_true",
        help="默认关闭 Qwen3.5 思考过程（注入 enable_thinking=false）",
    )
    parser.add_argument(
        "--chat-template-args",
        default="",
        help="额外传递给 apply_chat_template 的 JSON 参数",
    )
    parser.add_argument(
        "--kv-bits",
        type=int,
        choices=[4, 8],
        default=None,
        help="可选：启用均匀 KV Cache 量化（4 或 8），降低长上下文内存占用",
    )
    parser.add_argument(
        "--prompt-cache-size",
        type=int,
        default=10,
        help="KV 前缀缓存条目上限（默认：10）",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
        help="日志级别（默认：INFO）",
    )

    # optiq 后端专属参数
    optiq_group = parser.add_argument_group("mlx-optiq 专属参数（仅 --backend optiq 生效）")
    optiq_group.add_argument(
        "--mtp",
        action="store_true",
        help="启用 Multi-Token Prediction 投机解码（需模型目录含 optiq/mtp.safetensors）",
    )
    optiq_group.add_argument(
        "--kv-config",
        default="auto",
        help="OptiQ 混合精度 kv_config.json 路径：auto（自动检测模型内置）/ none / 具体路径（默认：auto）",
    )
    optiq_group.add_argument(
        "--idle-timeout",
        type=int,
        default=0,
        help="无请求 N 秒后自动卸载模型释放统一内存（默认：0 常驻）",
    )
    optiq_group.add_argument(
        "--models-dir",
        default="",
        help="可选：指定 checkpoints 目录，允许客户端按 model 字段热切换本地模型",
    )
    optiq_group.add_argument(
        "--no-anthropic",
        action="store_true",
        help="关闭 Anthropic 兼容端点 /v1/messages（默认开启）",
    )
    optiq_group.add_argument(
        "--no-responses",
        action="store_true",
        help="关闭 OpenAI Responses 端点 /v1/responses（默认开启）",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    model_path = resolve_model_path(args.model)

    if args.backend == "optiq":
        optiq_bin = find_optiq_executable()
        cmd = build_optiq_cmd(args, model_path, optiq_bin)
        print(f"[qwen_server] backend=optiq ({optiq_bin})")
        print(f"[qwen_server] model={model_path}")
        print(f"[qwen_server] endpoint=http://{args.host}:{args.port}/v1 (OpenAI + Anthropic)")
        print(f"[qwen_server] auth_hint=Bearer sk-optiq-local (or omit Authorization header)")
        print(f"[qwen_server] mtp={'ON' if args.mtp else 'OFF'} | thinking={'OFF' if args.no_thinking else 'ON (default)'}")
    else:
        mlx_ver, mlx_lm_ver = check_mlx_lm_environment()
        cmd = build_mlx_lm_cmd(args, model_path)
        print(f"[qwen_server] backend=mlx-lm (mlx={mlx_ver}, mlx-lm={mlx_lm_ver})")
        print(f"[qwen_server] model={model_path}")
        print(f"[qwen_server] endpoint=http://{args.host}:{args.port}/v1 (OpenAI)")
        print(f"[qwen_server] thinking={'OFF' if args.no_thinking else 'ON (default)'}")

    sys.stdout.flush()
    os.execv(cmd[0], cmd)


if __name__ == "__main__":
    main()
