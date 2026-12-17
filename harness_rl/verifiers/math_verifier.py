from __future__ import annotations

import math
import re
from typing import Dict, List, Optional, Tuple

from ..types import RewardResult, Task
from .base import BaseVerifier


def extract_boxed(text: str) -> Optional[str]:
    """Extract the last \\boxed{...} content (supports simple nested braces)."""
    matches = list(re.finditer(r"\\boxed\{", text))
    if not matches:
        return None
    start = matches[-1].end()
    depth = 1
    idx = start
    while idx < len(text) and depth > 0:
        if text[idx] == "{":
            depth += 1
        elif text[idx] == "}":
            depth -= 1
        idx += 1
    if depth == 0:
        return text[start : idx - 1].strip()
    return None


def _parse_number(text: str) -> Optional[float]:
    cleaned = text.replace(",", "").replace(" ", "").strip()
    # Support LaTeX fractions like \frac{a}{b} or \dfrac{a}{b}
    frac_tex = re.search(r"\\d?frac\{([-+]?\d+(?:\.\d+)?)\}\{([-+]?\d+(?:\.\d+)?)\}", cleaned)
    if frac_tex:
        num, den = float(frac_tex.group(1)), float(frac_tex.group(2))
        return (num / den) if den != 0.0 else None
    # Support plain fractions like 3/4
    frac_plain = re.fullmatch(r"([-+]?\d+(?:\.\d+)?)/([-+]?\d+(?:\.\d+)?)", cleaned)
    if frac_plain:
        num, den = float(frac_plain.group(1)), float(frac_plain.group(2))
        return (num / den) if den != 0.0 else None
    # Support scientific notation and strip trailing units like ms, GB, MB, %
    m = re.search(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", cleaned)
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def _extract_last_number(text: str) -> Optional[float]:
    nums = re.findall(r"[-+]?\d+(?:,\d{3})*(?:\.\d+)?", text)
    if not nums:
        return None
    return _parse_number(nums[-1])


class MathVerifier(BaseVerifier):
    """Numeric math verifier with \\boxed{} format reward + numeric tolerance."""

    verifier_type = "math"

    def verify(
        self,
        task: Task,
        response: str,
        rubric_weights: Optional[Dict[str, float]] = None,
    ) -> RewardResult:
        spec = task.verifier
        expected = float(spec["expected"])
        tolerance = float(spec.get("tolerance", 1e-4))
        require_boxed = bool(spec.get("require_boxed", True))

        boxed = extract_boxed(response)
        has_boxed = boxed is not None
        failure_tags: List[str] = []
        feedback_parts: List[str] = []

        if has_boxed:
            pred = _parse_number(boxed)
        else:
            pred = _extract_last_number(response)
            if require_boxed:
                failure_tags.append("missing_boxed_format")
                feedback_parts.append("Answer not wrapped in \\boxed{...}.")

        if pred is None:
            return RewardResult(
                total=0.0,
                passed=False,
                components={"format": 0.0, "correctness": 0.0},
                feedback="Could not parse any numeric answer.",
                failure_tags=sorted(set(failure_tags + ["no_number_found"])),
            )

        is_correct = math.isclose(pred, expected, rel_tol=0.0, abs_tol=tolerance)
        if not is_correct:
            failure_tags.append("wrong_answer")
            feedback_parts.append(f"Expected {expected}, got {pred}.")

        format_score = 1.0 if (has_boxed or not require_boxed) else 0.0
        correct_score = 1.0 if is_correct else 0.0

        weights = rubric_weights or {}
        w_fmt = 0.15 + weights.get("missing_boxed_format", 0.0)
        w_cor = 0.85
        total = (w_fmt * format_score + w_cor * correct_score) / (w_fmt + w_cor)
        passed = is_correct and (has_boxed or not require_boxed)

        return RewardResult(
            total=float(max(0.0, min(1.0, total))),
            passed=passed,
            components={"format": format_score, "correctness": correct_score},
            feedback="; ".join(feedback_parts) if feedback_parts else f"Verified numeric answer {pred}.",
            failure_tags=sorted(set(failure_tags)),
        )


class ExactVerifier(BaseVerifier):
    """Exact string / label verifier for logic & classification tasks."""

    verifier_type = "exact"

    def verify(
        self,
        task: Task,
        response: str,
        rubric_weights: Optional[Dict[str, float]] = None,
    ) -> RewardResult:
        spec = task.verifier
        expected = str(spec["expected"]).strip()
        require_boxed = bool(spec.get("require_boxed", True))
        case_sensitive = bool(spec.get("case_sensitive", False))

        boxed = extract_boxed(response)
        has_boxed = boxed is not None
        failure_tags: List[str] = []
        feedback_parts: List[str] = []

        candidate = boxed if has_boxed else response.strip().splitlines()[-1].strip() if response.strip() else ""
        if require_boxed and not has_boxed:
            failure_tags.append("missing_boxed_format")
            feedback_parts.append("Answer not wrapped in \\boxed{...}.")

        norm_exp = expected if case_sensitive else expected.lower()
        norm_cand = candidate.strip() if case_sensitive else candidate.strip().lower()

        if norm_cand == norm_exp:
            is_correct = True
        elif not has_boxed and norm_exp:
            if norm_exp.isascii() and norm_exp.isalnum():
                is_correct = re.search(rf"\b{re.escape(norm_exp)}\b", norm_cand) is not None
            else:
                is_correct = norm_exp in norm_cand
        else:
            is_correct = False
        if not is_correct:
            failure_tags.append("wrong_answer")
            feedback_parts.append(f"Expected '{expected}', got '{candidate[:60]}'.")

        format_score = 1.0 if (has_boxed or not require_boxed) else 0.0
        correct_score = 1.0 if is_correct else 0.0

        weights = rubric_weights or {}
        w_fmt = 0.15 + weights.get("missing_boxed_format", 0.0)
        w_cor = 0.85
        total = (w_fmt * format_score + w_cor * correct_score) / (w_fmt + w_cor)
        passed = is_correct and (has_boxed or not require_boxed)

        return RewardResult(
            total=float(max(0.0, min(1.0, total))),
            passed=passed,
            components={"format": format_score, "correctness": correct_score},
            feedback="; ".join(feedback_parts) if feedback_parts else f"Verified exact answer '{expected}'.",
            failure_tags=sorted(set(failure_tags)),
        )
