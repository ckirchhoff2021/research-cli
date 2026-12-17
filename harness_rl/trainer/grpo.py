from __future__ import annotations

import contextlib
import math
from typing import Dict, Iterator, List, Tuple


def compute_group_advantages(
    rewards: List[float],
    normalize_by_std: bool = True,
    eps: float = 1e-6,
) -> List[float]:
    """Compute GRPO group-relative advantages; returns all zeros if group variance collapses."""
    n = len(rewards)
    if n == 0:
        return []
    mean_r = sum(rewards) / n
    var_r = sum((r - mean_r) ** 2 for r in rewards) / n
    std_r = math.sqrt(var_r)
    if std_r < eps:
        return [0.0] * n
    if normalize_by_std:
        return [(r - mean_r) / (std_r + eps) for r in rewards]
    return [r - mean_r for r in rewards]


@contextlib.contextmanager
def disable_lora_scales(model) -> Iterator[None]:
    """
    Temporarily zero out LoRA scale on all LoRA layers to obtain exact frozen
    reference policy logits with zero extra memory overhead.
    """
    saved: List[Tuple[object, float]] = []
    for _, module in model.named_modules():
        if hasattr(module, "lora_a") and hasattr(module, "lora_b") and hasattr(module, "scale"):
            saved.append((module, module.scale))
            module.scale = 0.0
    try:
        yield
    finally:
        for module, orig_scale in saved:
            module.scale = orig_scale


def completion_token_logprobs(model, prompt_tokens: List[int], completion_tokens: List[int]):
    """
    Compute per-token log-probabilities for `completion_tokens` given `prompt_tokens`.
    Returns mx.array of shape [len(completion_tokens)] in float32.
    """
    import mlx.core as mx

    if not prompt_tokens:
        raise ValueError("prompt_tokens must be non-empty.")
    if not completion_tokens:
        raise ValueError("completion_tokens must be non-empty.")

    p_len = len(prompt_tokens)
    c_len = len(completion_tokens)
    full_seq = prompt_tokens + completion_tokens

    inputs = mx.array(full_seq[:-1], dtype=mx.int32)[None, :]  # [1, P + C - 1]
    targets = mx.array(full_seq[1:], dtype=mx.int32)           # [P + C - 1]

    logits = model(inputs)[0]                                  # [P + C - 1, V]
    comp_logits = logits[p_len - 1 : p_len - 1 + c_len].astype(mx.float32)
    comp_targets = targets[p_len - 1 : p_len - 1 + c_len]

    log_probs = comp_logits - mx.logsumexp(comp_logits, axis=-1, keepdims=True)
    token_lp = mx.take_along_axis(log_probs, comp_targets[:, None], axis=-1).squeeze(-1)
    return token_lp


def grpo_rollout_loss(
    model,
    prompt_tokens: List[int],
    completion_tokens: List[int],
    old_logprobs,
    ref_logprobs,
    advantage: float,
    clip_eps: float = 0.2,
    kl_coef: float = 0.04,
):
    """
    Compute clipped GRPO surrogate + Schulman k3 unbiased KL penalty for a single rollout.
    Returns (total_loss, (pg_loss, kl_loss)).
    """
    import mlx.core as mx

    cur_lp = completion_token_logprobs(model, prompt_tokens, completion_tokens)
    log_ratio = mx.clip(cur_lp - old_logprobs, -10.0, 10.0)
    ratio = mx.exp(log_ratio)

    adv = mx.array(advantage, dtype=mx.float32)
    surr1 = ratio * adv
    surr2 = mx.clip(ratio, 1.0 - clip_eps, 1.0 + clip_eps) * adv
    pg_loss = -mx.mean(mx.minimum(surr1, surr2))

    # Non-negative Schulman k3 KL estimator: exp(ref - cur) - (ref - cur) - 1
    ref_diff = mx.clip(ref_logprobs - cur_lp, -10.0, 10.0)
    kl_loss = mx.mean(mx.exp(ref_diff) - ref_diff - 1.0)

    total_loss = pg_loss + kl_coef * kl_loss
    return total_loss, (pg_loss, kl_loss)


def accumulate_grads(acc: Dict | None, new_grads: Dict, scale: float = 1.0):
    """Tree-accumulate gradients in MLX."""
    from mlx.utils import tree_map

    if acc is None:
        return tree_map(lambda g: g * scale, new_grads)
    return tree_map(lambda a, g: a + g * scale, acc, new_grads)
