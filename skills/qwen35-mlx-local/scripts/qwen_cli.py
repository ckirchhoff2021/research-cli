"""Qwen3.5 OptiQ-4bit 本地 MLX 管理与调用 CLI 工具（支持 mlx-lm / mlx-optiq 双后端）。

子命令：
  status     — 检查 .venv (mlx-lm)、.venv-optiq (mlx-optiq) 与本地 checkpoints 状态
  serve      — 启动本地推理服务（通过 --backend mlx-lm|optiq 选择部署方式）
  health     — 检查本地 OpenAI 兼容 API 服务状态
  generate   — 调用 mlx_lm.generate 执行单次离线推理
  chat       — 调用已启动的本地 OpenAI 兼容服务（兼容 mlx-lm 与 optiq serve，支持流式输出）
  benchmark  — 对指定模型运行标准提示词基准测试（吞吐与峰值内存）
"""
from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_BASE_URL = "http://127.0.0.1:8103/v1"
DEFAULT_EMBED_URL = "http://127.0.0.1:8104/v1"
# 同时兼容 mlx-lm（忽略 key）与 optiq serve（校验 sk-optiq- 前缀）
DEFAULT_API_KEY = "sk-optiq-local"
OPTIQ_VENV_PYTHON = REPO_ROOT / ".venv-optiq" / "bin" / "python"
OPTIQ_VENV_BIN = REPO_ROOT / ".venv-optiq" / "bin" / "optiq"

MODEL_ALIASES: dict[str, Path] = {
    "4b": REPO_ROOT / "checkpoints" / "Qwen3.5-4B-OptiQ-4bit",
    "qwen3.5-4b": REPO_ROOT / "checkpoints" / "Qwen3.5-4B-OptiQ-4bit",
    "9b": REPO_ROOT / "checkpoints" / "Qwen3.5-9B-OptiQ-4bit",
    "qwen3.5-9b": REPO_ROOT / "checkpoints" / "Qwen3.5-9B-OptiQ-4bit",
    "embed": REPO_ROOT / "checkpoints" / "Qwen3-Embedding-0.6B-bf16",
    "qwen3-embedding": REPO_ROOT / "checkpoints" / "Qwen3-Embedding-0.6B-bf16",
}


def resolve_model(model_arg: str) -> Path:
    key = model_arg.strip().lower()
    if key in MODEL_ALIASES:
        path = MODEL_ALIASES[key]
    else:
        path = Path(model_arg).expanduser()
        if not path.is_absolute():
            path = (REPO_ROOT / path).resolve()
    if not path.exists():
        raise SystemExit(f"模型目录不存在：{path}")
    return path


def _pkg_version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "未安装"


def _other_venv_pkg_version(py_bin: Path, pkg: str) -> str:
    if not py_bin.exists():
        return "环境不存在"
    proc = subprocess.run(
        [
            str(py_bin),
            "-c",
            f"import importlib.metadata as m; print(m.version({pkg!r}))",
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode == 0:
        return proc.stdout.strip()
    return "未安装"


def _dir_size_gb(path: Path) -> float:
    total = sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    return total / (1024**3)


def cmd_status(_args: argparse.Namespace) -> None:
    print("=== 后端 1：mlx-lm（主环境 .venv）===")
    print(f"Python       : {sys.version.split()[0]} ({sys.executable})")
    print(f"mlx          : {_pkg_version('mlx')}")
    print(f"mlx-lm       : {_pkg_version('mlx-lm')} (需 >= 0.30.0 以支持 qwen3_5)")
    print(f"mlx-embeddings: {_pkg_version('mlx-embeddings')} (Qwen3-Embedding-0.6B-bf16)")
    print(f"transformers : {_pkg_version('transformers')}")
    print(f"openai       : {_pkg_version('openai')}")

    print("\n=== 后端 2：mlx-optiq（独立隔离环境 .venv-optiq）===")
    if OPTIQ_VENV_BIN.exists():
        print(f"optiq CLI    : {OPTIQ_VENV_BIN}")
        print(f"mlx-optiq    : {_other_venv_pkg_version(OPTIQ_VENV_PYTHON, 'mlx-optiq')}")
        print(f"mlx-lm       : {_other_venv_pkg_version(OPTIQ_VENV_PYTHON, 'mlx-lm')}")
        print(f"transformers : {_other_venv_pkg_version(OPTIQ_VENV_PYTHON, 'transformers')}")
    else:
        print("状态         : 未安装（可执行 uv venv .venv-optiq --python 3.12 && uv pip install --python .venv-optiq/bin/python mlx-optiq）")

    print("\n=== 本地模型 Checkpoints ===")
    for alias in ("4b", "9b", "embed"):
        p = MODEL_ALIASES[alias]
        if p.exists():
            has_cfg = (p / "config.json").exists()
            size_gb = _dir_size_gb(p)
            if alias == "embed":
                print(
                    f"[{alias}] {p.name} | 存在 ({size_gb:.2f} GB) | "
                    f"config={'OK' if has_cfg else 'MISSING'} | dim=1024 | dtype=bf16"
                )
            else:
                has_kv = (p / "kv_config.json").exists()
                has_mtp = (p / "optiq" / "mtp.safetensors").exists()
                print(
                    f"[{alias}] {p.name} | 存在 ({size_gb:.2f} GB) | "
                    f"config={'OK' if has_cfg else 'MISSING'} | "
                    f"kv_config={'OK' if has_kv else 'NO'} | "
                    f"mtp={'OK' if has_mtp else 'NO'}"
                )
        else:
            print(f"[{alias}] {p.name} | 未找到 ({p})")


def cmd_serve(args: argparse.Namespace) -> None:
    cmd = [
        sys.executable,
        "-m",
        "servers.qwen_server",
        "--backend",
        args.backend,
        "--model",
        args.model,
        "--host",
        args.host,
        "--port",
        str(args.port),
        "--max-tokens",
        str(args.max_tokens),
        "--temp",
        str(args.temp),
    ]
    if args.no_thinking:
        cmd.append("--no-thinking")
    if args.kv_bits is not None:
        cmd.extend(["--kv-bits", str(args.kv_bits)])
    if args.backend == "optiq":
        if args.mtp:
            cmd.append("--mtp")
        if args.kv_config:
            cmd.extend(["--kv-config", args.kv_config])
        if args.idle_timeout > 0:
            cmd.extend(["--idle-timeout", str(args.idle_timeout)])
    os.chdir(REPO_ROOT)
    os.execv(cmd[0], cmd)


def cmd_health(args: argparse.Namespace) -> None:
    from openai import OpenAI

    client = OpenAI(base_url=args.base_url, api_key=args.api_key, timeout=10.0)
    try:
        models = client.models.list().data
    except Exception as exc:
        raise SystemExit(f"无法连接本地服务 {args.base_url}：{exc}") from exc

    print(f"服务正常：{args.base_url}")
    print("已加载模型：")
    for m in models:
        print(f"  - {m.id}")


def cmd_generate(args: argparse.Namespace) -> None:
    model_path = resolve_model(args.model)
    mlx_gen = Path(sys.executable).parent / "mlx_lm.generate"
    cmd = [str(mlx_gen)] if mlx_gen.exists() else [sys.executable, "-m", "mlx_lm", "generate"]

    cmd.extend([
        "--model", str(model_path),
        "--prompt", args.prompt,
        "--max-tokens", str(args.max_tokens),
        "--temp", str(args.temp),
        "--top-p", str(args.top_p),
    ])
    if args.system:
        cmd.extend(["--system-prompt", args.system])
    if args.no_thinking:
        cmd.extend(["--chat-template-config", json.dumps({"enable_thinking": False})])

    proc = subprocess.run(cmd)
    raise SystemExit(proc.returncode)


def cmd_chat(args: argparse.Namespace) -> None:
    from openai import OpenAI

    client = OpenAI(base_url=args.base_url, api_key=args.api_key)
    model_id = args.model
    if not model_id:
        models = client.models.list().data
        if not models:
            raise SystemExit(f"服务 {args.base_url} 未返回任何可用模型。")
        model_id = models[0].id

    messages = []
    if args.system:
        messages.append({"role": "system", "content": args.system})
    messages.append({"role": "user", "content": args.prompt})

    t0 = time.perf_counter()
    if args.stream:
        stream = client.chat.completions.create(
            model=model_id,
            messages=messages,
            max_tokens=args.max_tokens,
            temperature=args.temp,
            stream=True,
        )
        for chunk in stream:
            delta = chunk.choices[0].delta
            content = getattr(delta, "content", None)
            if content:
                print(content, end="", flush=True)
        print(f"\n\n[elapsed={time.perf_counter() - t0:.2f}s | model={model_id}]")
    else:
        resp = client.chat.completions.create(
            model=model_id,
            messages=messages,
            max_tokens=args.max_tokens,
            temperature=args.temp,
        )
        elapsed = time.perf_counter() - t0
        msg = resp.choices[0].message
        reasoning = getattr(msg, "reasoning_content", None)
        if reasoning:
            print("=== Thinking ===")
            print(reasoning.strip())
            print("\n=== Answer ===")
        print(msg.content or "")
        usage = resp.usage
        if usage:
            print(
                f"\n[prompt={usage.prompt_tokens}, completion={usage.completion_tokens}, "
                f"elapsed={elapsed:.2f}s | model={model_id}]"
            )


def cmd_benchmark(args: argparse.Namespace) -> None:
    args.prompt = args.prompt or "用两句话介绍一下Apple Silicon上的MLX框架。"
    args.system = ""
    args.top_p = 0.8
    cmd_generate(args)


def cmd_serve_embed(args: argparse.Namespace) -> None:
    cmd = [
        sys.executable,
        "-m",
        "servers.embedding_server",
        "--host",
        args.host,
        "--port",
        str(args.port),
        "--model",
        str(resolve_model(args.model)),
        "--max-length",
        str(args.max_length),
    ]
    if args.preload:
        cmd.append("--preload")
    os.chdir(REPO_ROOT)
    os.execv(cmd[0], cmd)


def cmd_embed(args: argparse.Namespace) -> None:
    from openai import OpenAI

    client = OpenAI(base_url=args.base_url, api_key=args.api_key)
    extra_body: dict[str, object] = {}
    if args.is_query:
        extra_body["is_query"] = True
    if args.instruction:
        extra_body["instruction"] = args.instruction

    kwargs: dict[str, object] = {
        "model": args.model,
        "input": args.texts,
    }
    if args.dimensions:
        kwargs["dimensions"] = args.dimensions
    if extra_body:
        kwargs["extra_body"] = extra_body

    t0 = time.perf_counter()
    resp = client.embeddings.create(**kwargs)
    elapsed_ms = (time.perf_counter() - t0) * 1000
    dims = len(resp.data[0].embedding) if resp.data else 0
    print(f"model={resp.model} | count={len(resp.data)} | dim={dims} | tokens={resp.usage.total_tokens} | {elapsed_ms:.1f}ms")
    for item in resp.data:
        preview = ", ".join(f"{x:.4f}" for x in item.embedding[:6])
        print(f"  [{item.index}] [{preview}, ...]")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Qwen3.5 OptiQ-4bit 本地 MLX 工具")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="检查双后端环境依赖与本地 checkpoints")

    p_serve = sub.add_parser("serve", help="启动本地推理服务（支持 mlx-lm / optiq 双后端）")
    p_serve.add_argument("--backend", choices=["mlx-lm", "optiq"], default="mlx-lm")
    p_serve.add_argument("--model", default="9b", help="4b / 9b 或本地模型路径")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8103)
    p_serve.add_argument("--max-tokens", type=int, default=2048)
    p_serve.add_argument("--temp", type=float, default=0.7)
    p_serve.add_argument("--no-thinking", action="store_true")
    p_serve.add_argument("--kv-bits", type=int, choices=[4, 8], default=None)
    p_serve.add_argument("--mtp", action="store_true", help="optiq 后端启用 MTP 投机解码")
    p_serve.add_argument("--kv-config", default="auto", help="optiq 混合精度 kv_config（auto / none / 路径）")
    p_serve.add_argument("--idle-timeout", type=int, default=0, help="optiq 空闲自动卸载秒数")

    p_health = sub.add_parser("health", help="检查本地 API 服务状态")
    p_health.add_argument("--base-url", default=DEFAULT_BASE_URL)
    p_health.add_argument("--api-key", default=DEFAULT_API_KEY)

    p_gen = sub.add_parser("generate", help="使用 mlx_lm.generate 执行单次离线推理")
    p_gen.add_argument("--model", default="9b", help="4b / 9b 或本地模型路径")
    p_gen.add_argument("--prompt", required=True, help="用户输入")
    p_gen.add_argument("--system", default="", help="可选系统提示词")
    p_gen.add_argument("--max-tokens", type=int, default=512)
    p_gen.add_argument("--temp", type=float, default=0.7)
    p_gen.add_argument("--top-p", type=float, default=0.8)
    p_gen.add_argument("--no-thinking", action="store_true", help="关闭思考过程")

    p_chat = sub.add_parser("chat", help="调用已启动的本地 OpenAI 兼容服务")
    p_chat.add_argument("--base-url", default=DEFAULT_BASE_URL)
    p_chat.add_argument("--api-key", default=DEFAULT_API_KEY)
    p_chat.add_argument("--model", default="", help="留空自动使用服务端默认模型；optiq 后端支持 :think / :no-think 后缀")
    p_chat.add_argument("--prompt", required=True)
    p_chat.add_argument("--system", default="")
    p_chat.add_argument("--max-tokens", type=int, default=1024)
    p_chat.add_argument("--temp", type=float, default=0.7)
    p_chat.add_argument("--stream", action="store_true")

    p_bench = sub.add_parser("benchmark", help="运行速度与峰值内存基准测试")
    p_bench.add_argument("--model", default="9b", help="4b / 9b 或本地模型路径")
    p_bench.add_argument("--prompt", default="")
    p_bench.add_argument("--max-tokens", type=int, default=256)
    p_bench.add_argument("--temp", type=float, default=0.7)
    p_bench.add_argument("--no-thinking", action="store_true")

    p_serve_emb = sub.add_parser("serve-embed", help="启动本地 Qwen3-Embedding MLX 服务（默认端口 8104）")
    p_serve_emb.add_argument("--model", default="embed", help="embed 或本地 checkpoint 路径")
    p_serve_emb.add_argument("--host", default="127.0.0.1")
    p_serve_emb.add_argument("--port", type=int, default=8104)
    p_serve_emb.add_argument("--max-length", type=int, default=2048)
    p_serve_emb.add_argument("--no-preload", dest="preload", action="store_false", default=True)

    p_embed = sub.add_parser("embed", help="调用本地 OpenAI 兼容 /v1/embeddings 服务")
    p_embed.add_argument("--base-url", default=DEFAULT_EMBED_URL)
    p_embed.add_argument("--api-key", default=DEFAULT_API_KEY)
    p_embed.add_argument("--model", default="Qwen3-Embedding-0.6B-bf16")
    p_embed.add_argument("--dimensions", type=int, default=None, help="可选 MRL 截断维度（如 256 / 512）")
    p_embed.add_argument("--is-query", action="store_true", help="自动拼接 Qwen3-Embedding 官方 Query Instruct 前缀")
    p_embed.add_argument("--instruction", default="", help="自定义检索任务指令")
    p_embed.add_argument("texts", nargs="+", help="待向量化的一条或多条文本")

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    handlers = {
        "status": cmd_status,
        "serve": cmd_serve,
        "health": cmd_health,
        "generate": cmd_generate,
        "chat": cmd_chat,
        "benchmark": cmd_benchmark,
        "serve-embed": cmd_serve_embed,
        "embed": cmd_embed,
    }
    handlers[args.command](args)


if __name__ == "__main__":
    main()
