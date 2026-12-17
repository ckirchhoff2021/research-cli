from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class Task:
    """A single RL task with verifiable ground truth and optional rubrics/guidance."""

    task_id: str
    domain: str  # "json" | "code" | "math" | "logic" | "rubric"
    prompt: str
    system_prompt: Optional[str] = None
    difficulty: float = 0.5  # [0.0, 1.0]
    verifier: Dict[str, Any] = field(default_factory=dict)
    rubrics: List[str] = field(default_factory=list)
    guidance: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Task":
        return cls(
            task_id=str(data["task_id"]),
            domain=str(data.get("domain", "general")),
            prompt=str(data["prompt"]),
            system_prompt=data.get("system_prompt"),
            difficulty=float(data.get("difficulty", 0.5)),
            verifier=dict(data.get("verifier", {})),
            rubrics=list(data.get("rubrics", [])),
            guidance=data.get("guidance"),
            metadata=dict(data.get("metadata", {})),
        )


@dataclass
class RewardResult:
    """Structured reward breakdown returned by verifiers and optional judge."""

    total: float
    passed: bool
    components: Dict[str, float] = field(default_factory=dict)
    feedback: str = ""
    failure_tags: List[str] = field(default_factory=list)


@dataclass
class Rollout:
    """One sampled completion for a task, with token IDs and reward."""

    task_id: str
    domain: str
    prompt_text: str
    prompt_tokens: List[int]
    completion_text: str
    completion_tokens: List[int]
    reward: RewardResult
    advantage: float = 0.0
    guidance_used: bool = False
    old_logprobs: Optional[List[float]] = None


@dataclass
class TaskStats:
    """Per-task online statistics tracked by the Co-Evolving Harness."""

    task_id: str
    domain: str
    attempts: int = 0
    passes: int = 0
    ema_reward: float = 0.5
    consecutive_zero_groups: int = 0
    consecutive_full_groups: int = 0
    guidance_level: int = 0  # 0 = off, 1 = concise hint, 2 = strong hint + failure feedback
    recent_failures: List[str] = field(default_factory=list)

    @property
    def pass_rate(self) -> float:
        if self.attempts == 0:
            return 0.5
        return self.passes / self.attempts

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "domain": self.domain,
            "attempts": self.attempts,
            "passes": self.passes,
            "pass_rate": round(self.pass_rate, 4),
            "ema_reward": round(self.ema_reward, 4),
            "consecutive_zero_groups": self.consecutive_zero_groups,
            "consecutive_full_groups": self.consecutive_full_groups,
            "guidance_level": self.guidance_level,
            "recent_failures": self.recent_failures[-5:],
        }


@dataclass
class StepMetrics:
    """Metrics recorded for each GRPO training step."""

    step: int
    loss: float
    pg_loss: float
    kl_loss: float
    mean_reward: float
    std_reward: float
    pass_rate: float
    mean_completion_tokens: float
    skipped_update: bool
    active_guidance_tasks: int
    step_time_sec: float
    task_ids: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step": self.step,
            "loss": round(self.loss, 6),
            "pg_loss": round(self.pg_loss, 6),
            "kl_loss": round(self.kl_loss, 6),
            "mean_reward": round(self.mean_reward, 4),
            "std_reward": round(self.std_reward, 4),
            "pass_rate": round(self.pass_rate, 4),
            "mean_completion_tokens": round(self.mean_completion_tokens, 2),
            "skipped_update": self.skipped_update,
            "active_guidance_tasks": self.active_guidance_tasks,
            "step_time_sec": round(self.step_time_sec, 2),
            "task_ids": self.task_ids,
        }
