"""GSM8K 数学推理评测脚本（针对本地部署的 Qwen3.5-4B-OptiQ-4bit MLX 服务）。

用法示例：
  # 1. 启动本地 4B 模型服务（推荐 optiq + --mtp + --no-thinking 或按需开启思考链）
  .venv/bin/python -m servers.qwen_server --backend optiq --model 4b --mtp --no-thinking --port 8103

  # 2. 随机抽 50 条 GSM8K 测试题执行评测
  .venv/bin/python tests/eval_gsm8k_qwen35_4b.py --num-samples 50 --seed 42
"""
from __future__ import annotations

import argparse
import json
import math
import random
import re
import time
from pathlib import Path
from typing import Any

import httpx
import pyarrow.parquet as pq
from openai import OpenAI

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PARQUET = REPO_ROOT / "checkpoints" / "datas" / "gsm8k" / "main" / "test-00000-of-00001.parquet"
DEFAULT_OUT_JSON = REPO_ROOT / "outputs" / "24_技术调研报告" / "gsm8k_qwen35_4b_results.json"

SYSTEM_PROMPT = (
    "You are an expert math problem solver. Solve the grade-school math problem step by step clearly and concisely. "
    "On the very last line, output ONLY the final numerical answer in the exact format: #### <number>"
)


def normalize_number(raw: str | None) -> float | None:
    if not raw:
        return None
    s = raw.strip()
    s = s.replace(",", "").replace("$", "").replace("€", "").replace("£", "").replace("%", "").strip()
    # 去掉末尾句号
    s = s.rstrip(".")
    # 处理分数形式 a/b
    frac = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*/\s*(-?\d+(?:\.\d+)?)", s)
    if frac:
        denom = float(frac.group(2))
        if denom != 0:
            return float(frac.group(1)) / denom
    try:
        val = float(s)
        if math.isfinite(val):
            return val
    except ValueError:
        pass
    return None


def extract_gold_answer(answer_text: str) -> tuple[str, float | None]:
    m = re.search(r"####\s*([^\n]+)", answer_text)
    raw = m.group(1).strip() if m else answer_text.strip().splitlines()[-1].strip()
    return raw, normalize_number(raw)


def strip_thinking(text: str) -> tuple[str, str]:
    m = re.search(r"<think>([\s\S]*?)</think>", text or "", flags=re.IGNORECASE)
    if not m:
        return "", (text or "").strip()
    thinking = m.group(1).strip()
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", text or "", flags=re.IGNORECASE).strip()
    return thinking, cleaned


def extract_pred_answer(model_text: str) -> tuple[str, float | None, str]:
    """按优先级提取模型最终数值答案，返回 (raw_str, float_val, extract_method)。"""
    _, text = strip_thinking(model_text)
    if not text:
        text = model_text or ""

    # 1. 优先匹配标准 GSM8K 格式 #### <number>
    matches = re.findall(r"####\s*\$?\s*(-?[\d,]+(?:\.\d+)?(?:\s*/\s*\d+)?)", text)
    if matches:
        raw = matches[-1]
        return raw, normalize_number(raw), "hash_tag"

    # 2. 匹配 LaTeX \boxed{...}
    boxed = re.findall(r"\\boxed\{([^{}]+)\}", text)
    if boxed:
        inner = boxed[-1]
        num_m = re.findall(r"-?[\d,]+(?:\.\d+)?", inner)
        if num_m:
            return num_m[-1], normalize_number(num_m[-1]), "boxed"

    # 3. 匹配常见总结句式
    ans_m = re.findall(
        r"(?:final answer|the answer is|answer)\s*(?:is|:|=)?\s*\$?\s*(-?[\d,]+(?:\.\d+)?)",
        text,
        flags=re.IGNORECASE,
    )
    if ans_m:
        return ans_m[-1], normalize_number(ans_m[-1]), "phrase"

    # 4. 兜底：取全文最后一个数字
    nums = re.findall(r"-?\d[\d,]*(?:\.\d+)?", text)
    if nums:
        return nums[-1], normalize_number(nums[-1]), "last_number"

    return "", None, "none"


def is_correct(gold: float | None, pred: float | None) -> bool:
    if gold is None or pred is None:
        return False
    return abs(gold - pred) <= 1e-4 * max(1.0, abs(gold))


def load_gsm8k_samples(parquet_path: Path, num_samples: int, seed: int) -> list[dict[str, Any]]:
    if not parquet_path.exists():
        raise FileNotFoundError(f"GSM8K 数据文件不存在: {parquet_path}")
    tbl = pq.read_table(parquet_path)
    rows = tbl.to_pylist()
    indexed = [{"dataset_index": i, **r} for i, r in enumerate(rows)]
    rng = random.Random(seed)
    n = min(num_samples, len(indexed))
    return rng.sample(indexed, n)


def run_eval(args: argparse.Namespace) -> dict[str, Any]:
    samples = load_gsm8k_samples(Path(args.data), args.num_samples, args.seed)
    http_client = httpx.Client(trust_env=False, timeout=180.0)
    client = OpenAI(base_url=args.base_url, api_key=args.api_key, http_client=http_client)

    models = client.models.list().data
    if not models:
        raise RuntimeError(f"本地服务 {args.base_url} 未返回可用模型")
    model_id = args.model or models[0].id
    if args.variant:
        base_id = model_id.split(":")[0]
        model_id = f"{base_id}:{args.variant}"

    print(f"=== GSM8K 评测开始 ===")
    print(f"服务地址 : {args.base_url}")
    print(f"评测模型 : {model_id}")
    print(f"抽样数量 : {len(samples)} / 1319 (seed={args.seed})")
    print(f"采样参数 : temperature={args.temperature}, max_tokens={args.max_tokens}\n")

    results: list[dict[str, Any]] = []
    correct_count = 0
    total_elapsed = 0.0
    total_prompt_tokens = 0
    total_completion_tokens = 0
    truncated_count = 0
    method_counts: dict[str, int] = {}

    t_all = time.perf_counter()
    for idx, item in enumerate(samples, 1):
        gold_raw, gold_val = extract_gold_answer(item["answer"])
        t0 = time.perf_counter()
        resp = client.chat.completions.create(
            model=model_id,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": item["question"]},
            ],
            temperature=args.temperature,
            max_tokens=args.max_tokens,
        )
        elapsed = time.perf_counter() - t0
        choice = resp.choices[0]
        content = choice.message.content or ""
        reasoning = getattr(choice.message, "reasoning_content", None) or ""
        finish_reason = choice.finish_reason or ""
        if finish_reason == "length":
            truncated_count += 1

        usage = resp.usage
        p_tok = int(getattr(usage, "prompt_tokens", 0) or 0)
        c_tok = int(getattr(usage, "completion_tokens", 0) or 0)
        tok_s = (c_tok / elapsed) if elapsed > 0 and c_tok > 0 else 0.0

        pred_raw, pred_val, method = extract_pred_answer(content)
        ok = is_correct(gold_val, pred_val)
        if ok:
            correct_count += 1

        total_elapsed += elapsed
        total_prompt_tokens += p_tok
        total_completion_tokens += c_tok
        method_counts[method] = method_counts.get(method, 0) + 1

        mark = "✓" if ok else "✗"
        acc_now = (correct_count / idx) * 100
        print(
            f"[{idx:02d}/{len(samples)}] {mark} | idx={item['dataset_index']:4d} | "
            f"gold={gold_raw:>8s} pred={pred_raw:>8s} ({method:<11s}) | "
            f"{elapsed:5.2f}s {c_tok:4d}tok ({tok_s:4.1f} tok/s) | acc={acc_now:5.1f}%"
        )

        results.append({
            "sample_no": idx,
            "dataset_index": item["dataset_index"],
            "question": item["question"],
            "gold_answer_full": item["answer"],
            "gold_raw": gold_raw,
            "gold_val": gold_val,
            "pred_raw": pred_raw,
            "pred_val": pred_val,
            "extract_method": method,
            "correct": ok,
            "finish_reason": finish_reason,
            "elapsed_sec": round(elapsed, 3),
            "prompt_tokens": p_tok,
            "completion_tokens": c_tok,
            "tok_per_sec": round(tok_s, 2),
            "reasoning": reasoning,
            "model_output": content,
        })

    wall_sec = round(time.perf_counter() - t_all, 2)
    n = len(samples)
    accuracy = round((correct_count / n) * 100, 2) if n else 0.0
    avg_latency = round(total_elapsed / n, 2) if n else 0.0
    avg_comp_tok = round(total_completion_tokens / n, 1) if n else 0.0
    overall_tok_s = round(total_completion_tokens / max(total_elapsed, 1e-6), 2)

    summary = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "base_url": args.base_url,
        "model": model_id,
        "dataset": str(args.data),
        "num_samples": n,
        "seed": args.seed,
        "temperature": args.temperature,
        "max_tokens": args.max_tokens,
        "correct": correct_count,
        "wrong": n - correct_count,
        "accuracy_pct": accuracy,
        "truncated_count": truncated_count,
        "wall_time_sec": wall_sec,
        "avg_latency_sec": avg_latency,
        "total_prompt_tokens": total_prompt_tokens,
        "total_completion_tokens": total_completion_tokens,
        "avg_completion_tokens": avg_comp_tok,
        "overall_tok_per_sec": overall_tok_s,
        "extract_methods": method_counts,
    }

    report = {"summary": summary, "results": results}
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n=== 评测汇总 ===")
    print(f"准确率     : {correct_count}/{n} ({accuracy:.2f}%)")
    print(f"截断次数   : {truncated_count}")
    print(f"总耗时     : {wall_sec:.2f}s（单题平均 {avg_latency:.2f}s）")
    print(f"平均输出   : {avg_comp_tok:.1f} tokens/题 | 整体生成速率 {overall_tok_s:.2f} tok/s")
    print(f"明细已保存 : {out_path}")
    return report


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="GSM8K 50题随机抽样评测（Qwen3.5-4B-OptiQ-4bit MLX）")
    p.add_argument("--data", default=str(DEFAULT_PARQUET), help="GSM8K test parquet 路径")
    p.add_argument("--base-url", default="http://127.0.0.1:8103/v1", help="本地 OpenAI 兼容服务地址")
    p.add_argument("--api-key", default="sk-optiq-local", help="API Key")
    p.add_argument("--model", default="", help="指定模型 ID（留空自动探测）")
    p.add_argument("--variant", default="", help="optiq 模型变体后缀，如 no-think / think")
    p.add_argument("--num-samples", type=int, default=50, help="随机抽样题数（默认 50）")
    p.add_argument("--seed", type=int, default=42, help="随机种子（默认 42）")
    p.add_argument("--temperature", type=float, default=0.0, help="采样温度（默认 0.0 贪心解码）")
    p.add_argument("--max-tokens", type=int, default=1024, help="单题最大生成 token 数（默认 1024）")
    p.add_argument("--output", default=str(DEFAULT_OUT_JSON), help="结果明细 JSON 保存路径")
    return p.parse_args()


if __name__ == "__main__":
    run_eval(parse_args())
