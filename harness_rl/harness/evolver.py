from __future__ import annotations

import random
from collections import Counter
from typing import Dict, List, Tuple

from ..config import HarnessConfig
from ..types import Rollout, Task, TaskStats


class HarnessEvolver:
    """
    Lightweight Co-Evolving Training Harness:
      1. Adaptive Task Sampling (p_t): focuses batch budget on high-variance tasks.
      2. Rollout Guidance (g_t): injects/decays failure-aware hints to prevent 0-reward collapse.
      3. Dynamic Rubric Weights (c_t): emphasizes systematic failure modes during verification.
    """

    def __init__(self, tasks: List[Task], cfg: HarnessConfig, seed: int = 42):
        self.tasks = list(tasks)
        self.task_map: Dict[str, Task] = {t.task_id: t for t in self.tasks}
        self.cfg = cfg
        self.rng = random.Random(seed)
        self.stats: Dict[str, TaskStats] = {
            t.task_id: TaskStats(task_id=t.task_id, domain=t.domain) for t in self.tasks
        }
        self.failure_counts: Counter[str] = Counter()

    def sampling_weights(self) -> Dict[str, float]:
        """Compute unnormalized sampling weight per task."""
        weights: Dict[str, float] = {}
        for task in self.tasks:
            if not self.cfg.enable_adaptive_sampling:
                weights[task.task_id] = 1.0
                continue
            st = self.stats[task.task_id]
            if st.attempts == 0:
                # Slight optimism bonus so every task is visited early
                weights[task.task_id] = 1.25
                continue
            # Bell-shaped learning potential peaking at target_pass_rate (0.5)
            p = st.pass_rate
            dist = abs(p - self.cfg.target_pass_rate)
            potential = max(0.0, 1.0 - 2.0 * dist)  # 1.0 at p=0.5, 0.0 at p=0 or p=1
            # Still prioritize unsolved tasks with active guidance over already-mastered tasks
            unsolved_boost = 0.35 if (p < 0.2 and st.guidance_level > 0) else 0.0
            weights[task.task_id] = self.cfg.exploration_floor + potential + unsolved_boost
        return weights

    def sample_batch(self, batch_size: int) -> List[Task]:
        """Sample `batch_size` distinct tasks (or with replacement if pool < batch_size)."""
        if not self.tasks:
            raise ValueError("Task pool is empty.")
        k = min(batch_size, len(self.tasks))
        weights_map = self.sampling_weights()
        pool = list(self.tasks)
        selected: List[Task] = []
        for _ in range(k):
            w = [weights_map[t.task_id] for t in pool]
            chosen = self.rng.choices(pool, weights=w, k=1)[0]
            selected.append(chosen)
            pool.remove(chosen)
        return selected

    def build_prompt(self, task: Task) -> Tuple[str, bool]:
        """Return (effective_prompt, guidance_used) with optional Rollout Guidance g_t."""
        if not self.cfg.enable_rollout_guidance:
            return task.prompt, False

        st = self.stats[task.task_id]
        if st.guidance_level <= 0:
            return task.prompt, False

        hints: List[str] = []
        if task.guidance:
            hints.append(task.guidance)
        if st.guidance_level >= 2 and st.recent_failures:
            hints.append(f"注意避免以下常见错误：{st.recent_failures[-1]}")

        if not hints:
            return task.prompt, False

        guidance_block = "\n".join(f"- {h}" for h in hints)
        augmented = f"{task.prompt}\n\n【解题提示】\n{guidance_block}"
        return augmented, True

    def current_rubric_weights(self) -> Dict[str, float]:
        """Return dynamic rubric boost weights c_t based on accumulated failure frequencies."""
        if not self.cfg.enable_dynamic_rubric or not self.failure_counts:
            return {}
        total_failures = sum(self.failure_counts.values())
        if total_failures == 0:
            return {}
        boost = self.cfg.failure_penalty_boost
        return {
            tag: min(boost, boost * (count / total_failures) * 2.5)
            for tag, count in self.failure_counts.items()
        }

    def update(self, task_id: str, group_rollouts: List[Rollout]) -> None:
        """Update per-task stats, guidance schedule g_t, and failure memory after a group rollout."""
        if not group_rollouts:
            return
        st = self.stats[task_id]
        n = len(group_rollouts)
        n_pass = sum(1 for r in group_rollouts if r.reward.passed)
        mean_r = sum(r.reward.total for r in group_rollouts) / n

        st.attempts += n
        st.passes += n_pass
        alpha = self.cfg.ema_alpha
        st.ema_reward = (1.0 - alpha) * st.ema_reward + alpha * mean_r

        for r in group_rollouts:
            for tag in r.reward.failure_tags:
                self.failure_counts[tag] += 1
            if not r.reward.passed and r.reward.feedback:
                st.recent_failures.append(r.reward.feedback[:120])
        st.recent_failures = st.recent_failures[-10:]

        # Co-evolve Rollout Guidance g_t
        if n_pass == 0:
            st.consecutive_zero_groups += 1
            st.consecutive_full_groups = 0
            if st.consecutive_zero_groups >= self.cfg.zero_group_trigger:
                st.guidance_level = min(2, st.guidance_level + 1)
        elif n_pass == n:
            st.consecutive_full_groups += 1
            st.consecutive_zero_groups = 0
            if st.consecutive_full_groups >= self.cfg.full_group_decay:
                st.guidance_level = max(0, st.guidance_level - 1)
                st.consecutive_full_groups = 0
        else:
            # Healthy mixed group: reset consecutive collapse counters
            st.consecutive_zero_groups = 0
            st.consecutive_full_groups = 0

    def active_guidance_count(self) -> int:
        return sum(1 for st in self.stats.values() if st.guidance_level > 0)
