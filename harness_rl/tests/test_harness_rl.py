from __future__ import annotations

import math
from pathlib import Path

import pytest

from harness_rl.config import HarnessConfig, HarnessRLConfig
from harness_rl.harness import HarnessEvolver, HarnessMemory
from harness_rl.trainer import compute_group_advantages, load_tasks_jsonl
from harness_rl.types import RewardResult, Rollout, Task
from harness_rl.verifiers import build_reward_engine

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_TASKS = REPO_ROOT / "harness_rl/data/sample_tasks.jsonl"
DEFAULT_CONFIG = REPO_ROOT / "harness_rl/configs/qwen35_4b_small_batch.yaml"


def test_load_config_and_tasks():
    cfg = HarnessRLConfig.from_yaml(DEFAULT_CONFIG)
    assert cfg.model.model_path == "checkpoints/Qwen3.5-4B-OptiQ-4bit"
    assert cfg.rollout.group_size == 4
    tasks = load_tasks_jsonl(SAMPLE_TASKS)
    assert len(tasks) == 20
    assert {t.domain for t in tasks} == {"json", "code", "math", "logic"}


def test_json_verifier_strict_and_partial():
    tasks = {t.task_id: t for t in load_tasks_jsonl(SAMPLE_TASKS)}
    engine = build_reward_engine()

    good = '{"service":"order-api","host":"prod-node-03","level":"ERROR","latency_ms":1840,"error_code":504,"is_timeout":true}'
    res_good = engine.evaluate(tasks["json_01"], good)
    assert res_good.passed is True
    assert math.isclose(res_good.total, 1.0, abs_tol=1e-6)

    # Markdown fence should incur format penalty and fail strict_only_json
    fenced = f"```json\n{good}\n```"
    res_fenced = engine.evaluate(tasks["json_01"], fenced)
    assert res_fenced.passed is False
    assert 0.7 < res_fenced.total < 1.0
    assert "extra_text_or_markdown" in res_fenced.failure_tags

    # Wrong type (string instead of int)
    bad_type = '{"service":"order-api","host":"prod-node-03","level":"ERROR","latency_ms":"1840","error_code":504,"is_timeout":true}'
    res_bad = engine.evaluate(tasks["json_01"], bad_type)
    assert res_bad.passed is False
    assert "type_mismatch" in res_bad.failure_tags


def test_code_verifier_pass_partial_and_syntax_error():
    tasks = {t.task_id: t for t in load_tasks_jsonl(SAMPLE_TASKS)}
    engine = build_reward_engine()

    good_code = """```python
def dedup_preserve_order(items):
    seen = set()
    res = []
    for x in items:
        if x not in seen:
            seen.add(x)
            res.append(x)
    return res
```"""
    res = engine.evaluate(tasks["code_01"], good_code)
    assert res.passed is True
    assert math.isclose(res.total, 1.0, abs_tol=1e-6)

    # Partial credit when only empty list passes
    partial_code = "def dedup_preserve_order(items):\n    return []\n"
    res_p = engine.evaluate(tasks["code_01"], partial_code)
    assert res_p.passed is False
    assert 0.3 < res_p.total < 0.7
    assert "test_failed" in res_p.failure_tags

    # Syntax error
    res_syn = engine.evaluate(tasks["code_01"], "def dedup_preserve_order(items:\n pass")
    assert res_syn.passed is False
    assert res_syn.total == 0.0
    assert "syntax_error" in res_syn.failure_tags


def test_math_and_exact_verifiers():
    tasks = {t.task_id: t for t in load_tasks_jsonl(SAMPLE_TASKS)}
    engine = build_reward_engine()

    res_math = engine.evaluate(tasks["math_01"], "计算得 32 - 18.5 = 13.5。\n\\boxed{13.5}")
    assert res_math.passed is True
    assert math.isclose(res_math.total, 1.0, abs_tol=1e-6)

    res_no_box = engine.evaluate(tasks["math_01"], "剩余内存为 13.5 GB")
    assert res_no_box.passed is False
    assert 0.7 < res_no_box.total < 1.0
    assert "missing_boxed_format" in res_no_box.failure_tags

    res_logic = engine.evaluate(tasks["logic_01"], "只有乙说真话。\n\\boxed{乙}")
    assert res_logic.passed is True
    assert math.isclose(res_logic.total, 1.0, abs_tol=1e-6)


def test_grpo_group_advantages():
    # Identical rewards -> zero advantages (no NaN / noise amplification)
    assert compute_group_advantages([1.0, 1.0, 1.0, 1.0]) == [0.0, 0.0, 0.0, 0.0]

    adv = compute_group_advantages([0.0, 0.5, 0.5, 1.0], normalize_by_std=True)
    assert math.isclose(sum(adv), 0.0, abs_tol=1e-6)
    assert adv[0] < 0.0 and adv[-1] > 0.0
    assert math.isclose(adv[1], 0.0, abs_tol=1e-6)


def test_harness_evolver_guidance_and_sampling(tmp_path: Path):
    tasks = load_tasks_jsonl(SAMPLE_TASKS)[:4]
    evolver = HarnessEvolver(tasks, HarnessConfig(zero_group_trigger=1, full_group_decay=1), seed=7)

    t0 = tasks[0]
    prompt_before, used_before = evolver.build_prompt(t0)
    assert used_before is False
    assert prompt_before == t0.prompt

    # Simulate a 0%-pass group -> should activate guidance level 1 & dynamic rubric weights
    failed_group = [
        Rollout(
            task_id=t0.task_id,
            domain=t0.domain,
            prompt_text=t0.prompt,
            prompt_tokens=[1, 2],
            completion_text="bad",
            completion_tokens=[3],
            reward=RewardResult(total=0.1, passed=False, feedback="Missing key", failure_tags=["missing_key"]),
        )
        for _ in range(4)
    ]
    evolver.update(t0.task_id, failed_group)
    assert evolver.stats[t0.task_id].guidance_level == 1
    prompt_after, used_after = evolver.build_prompt(t0)
    assert used_after is True
    assert "【解题提示】" in prompt_after
    assert evolver.current_rubric_weights().get("missing_key", 0.0) > 0.0

    # Simulate a 100%-pass group -> should decay guidance back to 0
    passed_group = [
        Rollout(
            task_id=t0.task_id,
            domain=t0.domain,
            prompt_text=t0.prompt,
            prompt_tokens=[1, 2],
            completion_text="good",
            completion_tokens=[3],
            reward=RewardResult(total=1.0, passed=True, feedback="OK", failure_tags=[]),
        )
        for _ in range(4)
    ]
    evolver.update(t0.task_id, passed_group)
    assert evolver.stats[t0.task_id].guidance_level == 0

    # Memory logging smoke check
    mem = HarnessMemory(tmp_path)
    mem.log_rollouts(1, passed_group)
    mem.save_harness_state(1, evolver.stats, evolver.current_rubric_weights(), dict(evolver.failure_counts))
    assert (tmp_path / "rollouts.jsonl").exists()
    assert (tmp_path / "harness_state.json").exists()
