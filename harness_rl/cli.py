from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from .config import HarnessRLConfig
from .trainer import MLXHarnessRLTrainer, load_tasks_jsonl
from .verifiers import build_reward_engine


def cmd_inspect(args: argparse.Namespace) -> None:
    tasks = load_tasks_jsonl(args.tasks)
    domains = Counter(t.domain for t in tasks)
    verifiers = Counter(t.verifier.get("type", "unknown") for t in tasks)
    print(f"Tasks file: {args.tasks} ({len(tasks)} tasks)")
    print(f"Domains:    {dict(domains)}")
    print(f"Verifiers:  {dict(verifiers)}")
    for t in tasks[: args.limit]:
        print(f"  - [{t.task_id}] ({t.domain}, diff={t.difficulty}) {t.prompt[:65].replace(chr(10), ' ')}...")


def cmd_verify_demo(args: argparse.Namespace) -> None:
    tasks = {t.task_id: t for t in load_tasks_jsonl(args.tasks)}
    engine = build_reward_engine()
    samples = [
        (
            "json_01",
            '{"service":"order-api","host":"prod-node-03","level":"ERROR","latency_ms":1840,"error_code":504,"is_timeout":true}',
        ),
        (
            "code_01",
            "```python\ndef dedup_preserve_order(items):\n    seen = set()\n    out = []\n    for x in items:\n        if x not in seen:\n            seen.add(x)\n            out.append(x)\n    return out\n```",
        ),
        ("math_01", "总占用 3.5+7.3+1.2+6.5=18.5，剩余 32-18.5=13.5。\n\\boxed{13.5}"),
        ("logic_01", "逐一验证可得只有乙说真话不矛盾。\n\\boxed{乙}"),
    ]
    for tid, resp in samples:
        if tid not in tasks:
            continue
        res = engine.evaluate(tasks[tid], resp)
        print(f"[{tid}] reward={res.total:.3f} passed={res.passed} components={res.components} | {res.feedback}")


def cmd_train(args: argparse.Namespace) -> None:
    cfg = HarnessRLConfig.from_yaml(args.config)
    if args.steps is not None:
        cfg.grpo.total_steps = args.steps
    if args.batch_size is not None:
        cfg.grpo.batch_size = args.batch_size
    if args.group_size is not None:
        cfg.rollout.group_size = args.group_size
    if args.max_tokens is not None:
        cfg.rollout.max_tokens = args.max_tokens
    if args.output_dir is not None:
        cfg.output_dir = args.output_dir
    if args.enable_judge:
        cfg.judge.enabled = True
    if args.init_adapter is not None:
        cfg.model.init_adapter_path = args.init_adapter

    trainer = MLXHarnessRLTrainer(cfg)
    trainer.train()


def cmd_eval(args: argparse.Namespace) -> None:
    cfg = HarnessRLConfig.from_yaml(args.config)
    if args.adapter:
        cfg.model.init_adapter_path = args.adapter
    if args.max_tokens is not None:
        cfg.rollout.max_tokens = args.max_tokens
    trainer = MLXHarnessRLTrainer(cfg)
    trainer.setup()
    tasks = load_tasks_jsonl(args.tasks) if args.tasks else trainer.tasks
    if args.limit:
        tasks = tasks[: args.limit]
    res = trainer.evaluate(tasks)
    print(json.dumps(res, indent=2, ensure_ascii=False))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="harness_rl",
        description="Local Harness-RL (GRPO + Co-Evolving Harness) framework for MLX quantized LLMs.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_inspect = sub.add_parser("inspect-tasks", help="Inspect a JSONL task dataset.")
    p_inspect.add_argument("--tasks", default="harness_rl/data/sample_tasks.jsonl")
    p_inspect.add_argument("--limit", type=int, default=8)
    p_inspect.set_defaults(func=cmd_inspect)

    p_demo = sub.add_parser("verify-demo", help="Run offline deterministic verifiers on sample solutions.")
    p_demo.add_argument("--tasks", default="harness_rl/data/sample_tasks.jsonl")
    p_demo.set_defaults(func=cmd_verify_demo)

    p_train = sub.add_parser("train", help="Run small-batch Harness-RL GRPO training on MLX.")
    p_train.add_argument("--config", default="harness_rl/configs/qwen35_4b_small_batch.yaml")
    p_train.add_argument("--steps", type=int, default=None)
    p_train.add_argument("--batch-size", type=int, default=None)
    p_train.add_argument("--group-size", type=int, default=None)
    p_train.add_argument("--max-tokens", type=int, default=None)
    p_train.add_argument("--output-dir", type=str, default=None)
    p_train.add_argument("--init-adapter", type=str, default=None)
    p_train.add_argument("--enable-judge", action="store_true", help="Enable optional local 9B Judge on :8103.")
    p_train.set_defaults(func=cmd_train)

    p_eval = sub.add_parser("eval", help="Evaluate base model or trained LoRA adapter greedily.")
    p_eval.add_argument("--config", default="harness_rl/configs/qwen35_4b_small_batch.yaml")
    p_eval.add_argument("--adapter", type=str, default=None)
    p_eval.add_argument("--tasks", type=str, default=None)
    p_eval.add_argument("--limit", type=int, default=None)
    p_eval.add_argument("--max-tokens", type=int, default=None)
    p_eval.set_defaults(func=cmd_eval)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
