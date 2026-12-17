from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Dict, Optional

from ..types import RewardResult, Task


class BaseVerifier(ABC):
    """Abstract interface for deterministic or hybrid task verifiers."""

    verifier_type: str = "base"

    @abstractmethod
    def verify(self, task: Task, response: str, rubric_weights: Optional[Dict[str, float]] = None) -> RewardResult:
        raise NotImplementedError
