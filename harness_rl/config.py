from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml


@dataclass
class ModelConfig:
    model_path: str = "checkpoints/Qwen3.5-4B-OptiQ-4bit"
    init_adapter_path: Optional[str] = None
    enable_thinking: bool = False
    lora_rank: int = 8
    lora_scale: float = 16.0
    lora_dropout: float = 0.0
    lora_num_layers: int = 8
    lora_keys: Optional[List[str]] = None
    use_dora: bool = False


@dataclass
class RolloutConfig:
    group_size: int = 4
    max_tokens: int = 256
    temperature: float = 0.8
    top_p: float = 0.95
    min_p: float = 0.05
    max_prompt_tokens: int = 1024


@dataclass
class GRPOConfig:
    total_steps: int = 20
    batch_size: int = 2  # number of tasks per step (total rollouts = batch_size * group_size)
    learning_rate: float = 1e-5
    weight_decay: float = 0.01
    kl_coef: float = 0.04
    clip_eps: float = 0.2
    max_grad_norm: float = 1.0
    normalize_adv_by_std: bool = True
    advantage_eps: float = 1e-6
    save_every: int = 5
    eval_every: int = 10
    seed: int = 42


@dataclass
class HarnessConfig:
    enable_adaptive_sampling: bool = True
    enable_rollout_guidance: bool = True
    enable_dynamic_rubric: bool = True
    exploration_floor: float = 0.15
    target_pass_rate: float = 0.5
    zero_group_trigger: int = 1  # activate guidance after N consecutive 0%-pass groups
    full_group_decay: int = 2    # decay guidance after N consecutive 100%-pass groups
    ema_alpha: float = 0.3
    failure_penalty_boost: float = 0.15


@dataclass
class JudgeConfig:
    enabled: bool = False
    base_url: str = "http://127.0.0.1:8103/v1"
    api_key: str = "sk-optiq-local"
    model: str = "Qwen3.5-9B-OptiQ-4bit:no-think"
    timeout_sec: float = 30.0
    judge_weight: float = 0.35
    rule_weight: float = 0.65


@dataclass
class HarnessRLConfig:
    experiment_name: str = "qwen35_4b_harness_rl"
    tasks_path: str = "harness_rl/data/sample_tasks.jsonl"
    eval_tasks_path: Optional[str] = None
    output_dir: str = "outputs/30_harness_rl/runs/qwen35_4b_small_batch"
    model: ModelConfig = field(default_factory=ModelConfig)
    rollout: RolloutConfig = field(default_factory=RolloutConfig)
    grpo: GRPOConfig = field(default_factory=GRPOConfig)
    harness: HarnessConfig = field(default_factory=HarnessConfig)
    judge: JudgeConfig = field(default_factory=JudgeConfig)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "HarnessRLConfig":
        return cls(
            experiment_name=raw.get("experiment_name", "qwen35_4b_harness_rl"),
            tasks_path=raw.get("tasks_path", "harness_rl/data/sample_tasks.jsonl"),
            eval_tasks_path=raw.get("eval_tasks_path"),
            output_dir=raw.get("output_dir", "outputs/30_harness_rl/runs/qwen35_4b_small_batch"),
            model=ModelConfig(**raw.get("model", {})),
            rollout=RolloutConfig(**raw.get("rollout", {})),
            grpo=GRPOConfig(**raw.get("grpo", {})),
            harness=HarnessConfig(**raw.get("harness", {})),
            judge=JudgeConfig(**raw.get("judge", {})),
        )

    @classmethod
    def from_yaml(cls, path: str | Path) -> "HarnessRLConfig":
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return cls.from_dict(data)

    def save_yaml(self, path: str | Path) -> None:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            yaml.safe_dump(self.to_dict(), f, sort_keys=False, allow_unicode=True)
