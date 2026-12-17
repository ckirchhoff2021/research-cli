from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Dict, List, Optional

from ..config import HarnessRLConfig
from ..harness import HarnessEvolver, HarnessMemory
from ..types import Rollout, StepMetrics, Task
from ..verifiers import build_reward_engine
from .grpo import (
    accumulate_grads,
    completion_token_logprobs,
    compute_group_advantages,
    disable_lora_scales,
    grpo_rollout_loss,
)
from .rollout import format_chat_prompt, generate_single_rollout


def load_tasks_jsonl(path: str | Path) -> List[Task]:
    tasks: List[Task] = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            tasks.append(Task.from_dict(json.loads(line)))
    if not tasks:
        raise ValueError(f"No tasks found in {path}")
    return tasks


class MLXHarnessRLTrainer:
    """
    Small-batch Harness-RL trainer for Apple Silicon MLX quantized models (e.g. Qwen3.5-4B-OptiQ-4bit).
    Combines:
      - QLoRA adapter training (compatible with mlx-lm & mlx-optiq serving)
      - Zero-memory reference policy (temporarily zeroes LoRA scale for KL)
      - Micro-batch gradient accumulation (peak memory ~6-9 GB for 4B)
      - Co-Evolving Harness (adaptive sampling, rollout guidance, dynamic rubrics)
    """

    def __init__(self, cfg: HarnessRLConfig):
        self.cfg = cfg
        self.run_dir = Path(cfg.output_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.cfg.save_yaml(self.run_dir / "config.yaml")

        self.tasks = load_tasks_jsonl(cfg.tasks_path)
        self.eval_tasks = load_tasks_jsonl(cfg.eval_tasks_path) if cfg.eval_tasks_path else self.tasks[: min(6, len(self.tasks))]
        self.reward_engine = build_reward_engine(cfg.judge)
        self.evolver = HarnessEvolver(self.tasks, cfg.harness, seed=cfg.grpo.seed)
        self.memory = HarnessMemory(self.run_dir)

        self.model = None
        self.tokenizer = None
        self.optimizer = None

    def setup(self) -> None:
        """Load quantized base model, attach LoRA layers, and initialize AdamW."""
        import mlx.core as mx
        import mlx.optimizers as optim
        from mlx_lm import load
        from mlx_lm.tuner.utils import (
            linear_to_lora_layers,
            load_adapters,
            print_trainable_parameters,
        )

        mx.random.seed(self.cfg.grpo.seed)

        if self.cfg.judge.enabled and self.reward_engine.judge is not None:
            ok = self.reward_engine.judge.check_health()
            print(f"[harness_rl] Local 9B Judge ({self.cfg.judge.base_url}): {'ONLINE' if ok else 'OFFLINE (fallback to rules)'}")

        print(f"[harness_rl] Loading model from {self.cfg.model.model_path} ...")
        model, tokenizer = load(self.cfg.model.model_path)
        model.freeze()

        if self.cfg.model.init_adapter_path:
            print(f"[harness_rl] Loading initial adapter from {self.cfg.model.init_adapter_path} ...")
            load_adapters(model, self.cfg.model.init_adapter_path)
        else:
            lora_cfg: Dict = {
                "rank": self.cfg.model.lora_rank,
                "scale": self.cfg.model.lora_scale,
                "dropout": self.cfg.model.lora_dropout,
            }
            if self.cfg.model.lora_keys:
                lora_cfg["keys"] = self.cfg.model.lora_keys
            linear_to_lora_layers(
                model,
                num_layers=self.cfg.model.lora_num_layers,
                config=lora_cfg,
                use_dora=self.cfg.model.use_dora,
            )

        print_trainable_parameters(model)

        self.model = model
        self.tokenizer = tokenizer
        self.optimizer = optim.AdamW(
            learning_rate=self.cfg.grpo.learning_rate,
            weight_decay=self.cfg.grpo.weight_decay,
        )

    def save_adapter(self, tag: str = "latest") -> Path:
        """Save LoRA weights in standard mlx-lm / mlx-optiq adapter format."""
        import mlx.core as mx
        from mlx.utils import tree_flatten

        out_dir = self.run_dir / "adapters" / tag
        out_dir.mkdir(parents=True, exist_ok=True)

        adapter_weights = dict(tree_flatten(self.model.trainable_parameters()))
        mx.save_safetensors(str(out_dir / "adapters.safetensors"), adapter_weights)

        lora_params: Dict = {
            "rank": self.cfg.model.lora_rank,
            "scale": self.cfg.model.lora_scale,
            "dropout": self.cfg.model.lora_dropout,
        }
        if self.cfg.model.lora_keys:
            lora_params["keys"] = self.cfg.model.lora_keys

        adapter_config = {
            "fine_tune_type": "dora" if self.cfg.model.use_dora else "lora",
            "num_layers": self.cfg.model.lora_num_layers,
            "lora_parameters": lora_params,
        }
        with open(out_dir / "adapter_config.json", "w", encoding="utf-8") as f:
            json.dump(adapter_config, f, indent=2, ensure_ascii=False)
        return out_dir

    def _collect_group(self, task: Task) -> List[Rollout]:
        effective_prompt, guidance_used = self.evolver.build_prompt(task)
        prompt_text = format_chat_prompt(
            self.tokenizer,
            user_prompt=effective_prompt,
            system_prompt=task.system_prompt,
            enable_thinking=self.cfg.model.enable_thinking,
        )
        rubric_weights = self.evolver.current_rubric_weights()

        group: List[Rollout] = []
        for _ in range(self.cfg.rollout.group_size):
            prompt_tokens, comp_text, comp_tokens, old_lps = generate_single_rollout(
                self.model,
                self.tokenizer,
                prompt_text=prompt_text,
                cfg=self.cfg.rollout,
            )
            reward = self.reward_engine.evaluate(task, comp_text, rubric_weights=rubric_weights)
            group.append(
                Rollout(
                    task_id=task.task_id,
                    domain=task.domain,
                    prompt_text=prompt_text,
                    prompt_tokens=prompt_tokens,
                    completion_text=comp_text,
                    completion_tokens=comp_tokens,
                    reward=reward,
                    guidance_used=guidance_used,
                    old_logprobs=old_lps,
                )
            )

        advantages = compute_group_advantages(
            [r.reward.total for r in group],
            normalize_by_std=self.cfg.grpo.normalize_adv_by_std,
            eps=self.cfg.grpo.advantage_eps,
        )
        for r, adv in zip(group, advantages):
            r.advantage = adv

        self.evolver.update(task.task_id, group)
        return group

    def train_step(self, step: int) -> StepMetrics:
        import mlx.core as mx
        import mlx.nn as nn
        import mlx.optimizers as optim

        t0 = time.time()
        batch_tasks = self.evolver.sample_batch(self.cfg.grpo.batch_size)
        all_rollouts: List[Rollout] = []

        # 1. Rollout phase (eval mode)
        self.model.eval()
        for task in batch_tasks:
            group = self._collect_group(task)
            all_rollouts.extend(group)

        rewards = [r.reward.total for r in all_rollouts]
        mean_r = sum(rewards) / max(len(rewards), 1)
        std_r = math.sqrt(sum((r - mean_r) ** 2 for r in rewards) / max(len(rewards), 1))
        pass_rate = sum(1 for r in all_rollouts if r.reward.passed) / max(len(all_rollouts), 1)
        mean_toks = sum(len(r.completion_tokens) for r in all_rollouts) / max(len(all_rollouts), 1)

        # Filter rollouts with non-empty completion and non-zero advantage
        trainable_rollouts = [
            r for r in all_rollouts if len(r.completion_tokens) > 0 and abs(r.advantage) > 1e-8
        ]

        if not trainable_rollouts:
            metrics = StepMetrics(
                step=step,
                loss=0.0,
                pg_loss=0.0,
                kl_loss=0.0,
                mean_reward=mean_r,
                std_reward=std_r,
                pass_rate=pass_rate,
                mean_completion_tokens=mean_toks,
                skipped_update=True,
                active_guidance_tasks=self.evolver.active_guidance_count(),
                step_time_sec=time.time() - t0,
                task_ids=[t.task_id for t in batch_tasks],
            )
            self.memory.log_metrics(metrics)
            self.memory.log_rollouts(step, all_rollouts)
            self.memory.save_harness_state(
                step,
                self.evolver.stats,
                self.evolver.current_rubric_weights(),
                dict(self.evolver.failure_counts),
            )
            return metrics

        # 2. Compute frozen reference log-probs with zero extra memory
        ref_lps_list = []
        with disable_lora_scales(self.model):
            for r in trainable_rollouts:
                ref_lp = mx.stop_gradient(
                    completion_token_logprobs(self.model, r.prompt_tokens, r.completion_tokens)
                )
                mx.eval(ref_lp)
                ref_lps_list.append(ref_lp)

        # 3. Micro-batch GRPO gradient accumulation (1 rollout at a time to stay <9 GB RAM)
        self.model.train()
        loss_and_grad_fn = nn.value_and_grad(self.model, grpo_rollout_loss)

        acc_grads = None
        total_loss_val = 0.0
        total_pg_val = 0.0
        total_kl_val = 0.0
        inv_n = 1.0 / len(trainable_rollouts)

        for r, ref_lp in zip(trainable_rollouts, ref_lps_list):
            if r.old_logprobs is not None and len(r.old_logprobs) == len(r.completion_tokens):
                old_lp = mx.array(r.old_logprobs, dtype=mx.float32)
            else:
                old_lp = mx.stop_gradient(
                    completion_token_logprobs(self.model, r.prompt_tokens, r.completion_tokens)
                )
                mx.eval(old_lp)

            (loss, (pg_loss, kl_loss)), grads = loss_and_grad_fn(
                self.model,
                r.prompt_tokens,
                r.completion_tokens,
                old_lp,
                ref_lp,
                r.advantage,
                self.cfg.grpo.clip_eps,
                self.cfg.grpo.kl_coef,
            )
            mx.eval(loss, pg_loss, kl_loss, grads)
            acc_grads = accumulate_grads(acc_grads, grads, scale=inv_n)
            mx.eval(acc_grads)

            total_loss_val += float(loss.item()) * inv_n
            total_pg_val += float(pg_loss.item()) * inv_n
            total_kl_val += float(kl_loss.item()) * inv_n

        # 4. Clip gradients & optimizer update
        clipped_grads, _ = optim.clip_grad_norm(acc_grads, max_norm=self.cfg.grpo.max_grad_norm)
        self.optimizer.update(self.model, clipped_grads)
        mx.eval(self.model.parameters(), self.optimizer.state)
        clear_cache_fn = getattr(mx, "clear_cache", None) or getattr(getattr(mx, "metal", None), "clear_cache", None)
        if callable(clear_cache_fn):
            clear_cache_fn()

        metrics = StepMetrics(
            step=step,
            loss=total_loss_val,
            pg_loss=total_pg_val,
            kl_loss=total_kl_val,
            mean_reward=mean_r,
            std_reward=std_r,
            pass_rate=pass_rate,
            mean_completion_tokens=mean_toks,
            skipped_update=False,
            active_guidance_tasks=self.evolver.active_guidance_count(),
            step_time_sec=time.time() - t0,
            task_ids=[t.task_id for t in batch_tasks],
        )
        self.memory.log_metrics(metrics)
        self.memory.log_rollouts(step, all_rollouts)
        self.memory.save_harness_state(
            step,
            self.evolver.stats,
            self.evolver.current_rubric_weights(),
            dict(self.evolver.failure_counts),
        )
        return metrics

    def evaluate(self, tasks: Optional[List[Task]] = None) -> Dict[str, float]:
        """Greedy (temp=0) evaluation without guidance to measure true policy gain."""
        from ..config import RolloutConfig

        eval_list = tasks or self.eval_tasks
        eval_rollout_cfg = RolloutConfig(
            group_size=1,
            max_tokens=self.cfg.rollout.max_tokens,
            temperature=0.0,
            top_p=1.0,
            min_p=0.0,
            max_prompt_tokens=self.cfg.rollout.max_prompt_tokens,
        )

        self.model.eval()
        total_r = 0.0
        total_pass = 0
        by_domain: Dict[str, List[float]] = {}

        for task in eval_list:
            prompt_text = format_chat_prompt(
                self.tokenizer,
                user_prompt=task.prompt,
                system_prompt=task.system_prompt,
                enable_thinking=self.cfg.model.enable_thinking,
            )
            _, comp_text, _, _ = generate_single_rollout(
                self.model, self.tokenizer, prompt_text=prompt_text, cfg=eval_rollout_cfg
            )
            res = self.reward_engine.evaluate(task, comp_text)
            total_r += res.total
            total_pass += int(res.passed)
            by_domain.setdefault(task.domain, []).append(res.total)

        summary: Dict[str, float] = {
            "eval_mean_reward": round(total_r / max(len(eval_list), 1), 4),
            "eval_pass_rate": round(total_pass / max(len(eval_list), 1), 4),
        }
        for dom, scores in by_domain.items():
            summary[f"eval_{dom}_reward"] = round(sum(scores) / len(scores), 4)
        return summary

    def train(self) -> List[StepMetrics]:
        if self.model is None:
            self.setup()

        history: List[StepMetrics] = []
        print(
            f"[harness_rl] Starting small-batch training: steps={self.cfg.grpo.total_steps}, "
            f"batch_size={self.cfg.grpo.batch_size}, group_size={self.cfg.rollout.group_size}, "
            f"max_tokens={self.cfg.rollout.max_tokens}"
        )

        for step in range(1, self.cfg.grpo.total_steps + 1):
            m = self.train_step(step)
            history.append(m)
            status = "SKIP(zero-var)" if m.skipped_update else f"loss={m.loss:.4f} kl={m.kl_loss:.4f}"
            print(
                f"Step {step:03d}/{self.cfg.grpo.total_steps:03d} | "
                f"reward={m.mean_reward:.3f}±{m.std_reward:.3f} | pass={m.pass_rate:.1%} | "
                f"{status} | guidance={m.active_guidance_tasks} | "
                f"toks={m.mean_completion_tokens:.0f} | {m.step_time_sec:.1f}s | tasks={m.task_ids}"
            )

            if self.cfg.grpo.save_every > 0 and step % self.cfg.grpo.save_every == 0:
                saved = self.save_adapter(f"step_{step:04d}")
                self.save_adapter("latest")
                print(f"[harness_rl] Saved LoRA adapter checkpoint -> {saved}")

            if self.cfg.grpo.eval_every > 0 and step % self.cfg.grpo.eval_every == 0:
                eval_res = self.evaluate()
                print(f"[harness_rl] Eval @ step {step}: {eval_res}")

        final_path = self.save_adapter("final")
        self.save_adapter("latest")
        print(f"[harness_rl] Training complete! Final adapter saved to: {final_path}")
        return history
