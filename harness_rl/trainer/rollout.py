from __future__ import annotations

from typing import List, Optional, Tuple

from ..config import RolloutConfig


def format_chat_prompt(
    tokenizer,
    user_prompt: str,
    system_prompt: Optional[str] = None,
    enable_thinking: bool = False,
) -> str:
    """Apply tokenizer chat template (supports Qwen3.5 enable_thinking flag)."""
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": user_prompt})

    if hasattr(tokenizer, "apply_chat_template") and getattr(tokenizer, "chat_template", None):
        try:
            return tokenizer.apply_chat_template(
                messages,
                tokenize=False,
                add_generation_prompt=True,
                enable_thinking=enable_thinking,
            )
        except TypeError:
            return tokenizer.apply_chat_template(
                messages,
                tokenize=False,
                add_generation_prompt=True,
            )
    if system_prompt:
        return f"{system_prompt}\n\n{user_prompt}\n"
    return user_prompt


def generate_single_rollout(
    model,
    tokenizer,
    prompt_text: str,
    cfg: RolloutConfig,
) -> Tuple[List[int], str, List[int], Optional[List[float]]]:
    """
    Generate one completion using mlx_lm.stream_generate and capture exact
    prompt_tokens, completion_text, completion_tokens, and rollout old_logprobs.
    """
    import mlx.core as mx
    from mlx_lm.generate import stream_generate
    from mlx_lm.sample_utils import make_sampler

    prompt_tokens = tokenizer.encode(prompt_text)
    if len(prompt_tokens) > cfg.max_prompt_tokens:
        prompt_tokens = prompt_tokens[-cfg.max_prompt_tokens :]

    sampler = make_sampler(
        temp=cfg.temperature,
        top_p=cfg.top_p,
        min_p=cfg.min_p,
    )

    pieces: List[str] = []
    comp_tokens: List[int] = []
    old_logprobs: List[float] = []
    has_all_logprobs = True

    for resp in stream_generate(
        model,
        tokenizer,
        prompt=prompt_tokens,
        max_tokens=cfg.max_tokens,
        sampler=sampler,
    ):
        pieces.append(resp.text)
        tok = int(resp.token)
        comp_tokens.append(tok)
        if resp.logprobs is not None:
            old_logprobs.append(float(resp.logprobs[tok].item()))
        else:
            has_all_logprobs = False

    mx.eval()
    return prompt_tokens, "".join(pieces), comp_tokens, (old_logprobs if has_all_logprobs and comp_tokens else None)
