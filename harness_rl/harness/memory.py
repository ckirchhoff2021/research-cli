from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from ..types import Rollout, StepMetrics, TaskStats


class HarnessMemory:
    """Append-only JSONL logger for rollouts, metrics, and harness state snapshots."""

    def __init__(self, run_dir: str | Path):
        self.run_dir = Path(run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.metrics_path = self.run_dir / "metrics.jsonl"
        self.rollouts_path = self.run_dir / "rollouts.jsonl"
        self.harness_state_path = self.run_dir / "harness_state.json"

    def log_metrics(self, metrics: StepMetrics) -> None:
        with open(self.metrics_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(metrics.to_dict(), ensure_ascii=False) + "\n")

    def log_rollouts(self, step: int, rollouts: List[Rollout]) -> None:
        with open(self.rollouts_path, "a", encoding="utf-8") as f:
            for idx, r in enumerate(rollouts):
                record = {
                    "step": step,
                    "idx": idx,
                    "task_id": r.task_id,
                    "domain": r.domain,
                    "guidance_used": r.guidance_used,
                    "reward": round(r.reward.total, 4),
                    "passed": r.reward.passed,
                    "advantage": round(r.advantage, 4),
                    "components": r.reward.components,
                    "failure_tags": r.reward.failure_tags,
                    "feedback": r.reward.feedback,
                    "completion_tokens": len(r.completion_tokens),
                    "completion_preview": r.completion_text[:400],
                }
                f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def save_harness_state(
        self,
        step: int,
        task_stats: Dict[str, TaskStats],
        rubric_weights: Dict[str, float],
        failure_counts: Dict[str, int],
    ) -> None:
        payload: Dict[str, Any] = {
            "step": step,
            "rubric_weights": {k: round(v, 4) for k, v in rubric_weights.items()},
            "failure_counts": failure_counts,
            "tasks": {tid: st.to_dict() for tid, st in task_stats.items()},
        }
        with open(self.harness_state_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
