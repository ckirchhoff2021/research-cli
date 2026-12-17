from __future__ import annotations

from typing import Optional

from ..config import JudgeConfig
from .base import BaseVerifier
from .code_verifier import CodeVerifier
from .json_verifier import JsonVerifier
from .local_judge import CompositeRewardEngine, LocalRubricJudge
from .math_verifier import ExactVerifier, MathVerifier


def build_reward_engine(judge_cfg: Optional[JudgeConfig] = None) -> CompositeRewardEngine:
    verifiers = {
        "json": JsonVerifier(),
        "code": CodeVerifier(),
        "math": MathVerifier(),
        "exact": ExactVerifier(),
    }
    cfg = judge_cfg or JudgeConfig(enabled=False)
    judge = LocalRubricJudge(cfg) if cfg.enabled else None
    return CompositeRewardEngine(verifiers=verifiers, judge=judge, judge_cfg=cfg)


__all__ = [
    "BaseVerifier",
    "JsonVerifier",
    "CodeVerifier",
    "MathVerifier",
    "ExactVerifier",
    "LocalRubricJudge",
    "CompositeRewardEngine",
    "build_reward_engine",
]
