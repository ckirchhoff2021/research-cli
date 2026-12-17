from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple

from ..types import RewardResult, Task
from .base import BaseVerifier

_TYPE_MAP = {
    "str": str,
    "int": int,
    "float": (int, float),
    "bool": bool,
    "list": list,
    "dict": dict,
}


def _extract_json_candidate(text: str) -> Tuple[Optional[str], bool]:
    """Return (json_str, is_strict_raw_json)."""
    stripped = text.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        return stripped, True
    if stripped.startswith("[") and stripped.endswith("]"):
        return stripped, True

    # Fallback: fenced json block
    m = re.search(r"```(?:json)?\s*([\{\[].*?[\}\]])\s*```", stripped, flags=re.DOTALL)
    if m:
        return m.group(1).strip(), False

    # Fallback: first outermost braces
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end != -1 and end > start:
        return stripped[start : end + 1], False
    return None, False


def _get_nested(obj: Any, dotted_path: str) -> Tuple[bool, Any]:
    cur = obj
    for part in dotted_path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return False, None
    return True, cur


class JsonVerifier(BaseVerifier):
    """Strict JSON schema, type, value, and format verifier with partial credit."""

    verifier_type = "json"

    def verify(
        self,
        task: Task,
        response: str,
        rubric_weights: Optional[Dict[str, float]] = None,
    ) -> RewardResult:
        spec = task.verifier
        weights = rubric_weights or {}
        failure_tags: List[str] = []
        feedback_parts: List[str] = []
        components: Dict[str, float] = {}

        candidate, is_strict = _extract_json_candidate(response)
        if candidate is None:
            return RewardResult(
                total=0.0,
                passed=False,
                components={"parse": 0.0, "format": 0.0, "schema": 0.0, "values": 0.0},
                feedback="No JSON object found in response.",
                failure_tags=["json_missing"],
            )

        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError as exc:
            return RewardResult(
                total=0.05,
                passed=False,
                components={"parse": 0.0, "format": 0.0, "schema": 0.0, "values": 0.0},
                feedback=f"Invalid JSON syntax: {exc.msg}",
                failure_tags=["json_syntax_error"],
            )

        if not isinstance(parsed, dict):
            return RewardResult(
                total=0.1,
                passed=False,
                components={"parse": 0.5, "format": 0.0, "schema": 0.0, "values": 0.0},
                feedback="Parsed JSON is not an object.",
                failure_tags=["json_not_object"],
            )

        components["parse"] = 1.0

        # Format check (strict_only_json)
        strict_only = bool(spec.get("strict_only_json", True))
        if strict_only and not is_strict:
            components["format"] = 0.0
            failure_tags.append("extra_text_or_markdown")
            feedback_parts.append("Response contains extra text or markdown fences around JSON.")
        else:
            components["format"] = 1.0

        # Required keys & types
        required_keys: List[str] = list(spec.get("required_keys", []))
        types_spec: Dict[str, str] = dict(spec.get("types", {}))
        schema_checks = 0
        schema_hits = 0

        for key in required_keys:
            schema_checks += 1
            if key in parsed:
                schema_hits += 1
            else:
                failure_tags.append("missing_key")
                feedback_parts.append(f"Missing required key '{key}'.")

        for key, expected_type_name in types_spec.items():
            if key not in parsed:
                continue
            schema_checks += 1
            val = parsed[key]
            # Note: in Python bool is a subclass of int; handle explicitly
            if expected_type_name == "int":
                ok = isinstance(val, int) and not isinstance(val, bool)
            elif expected_type_name == "float":
                ok = isinstance(val, (int, float)) and not isinstance(val, bool)
            else:
                py_t = _TYPE_MAP.get(expected_type_name)
                ok = isinstance(val, py_t) if py_t is not None else True
            if ok:
                schema_hits += 1
            else:
                failure_tags.append("type_mismatch")
                feedback_parts.append(
                    f"Key '{key}' expected type {expected_type_name}, got {type(val).__name__}."
                )

        components["schema"] = (schema_hits / schema_checks) if schema_checks > 0 else 1.0

        # Expected values, list lengths, nested checks
        expected_values: Dict[str, Any] = dict(spec.get("expected_values", {}))
        list_lengths: Dict[str, int] = dict(spec.get("list_lengths", {}))
        nested_checks: Dict[str, Any] = dict(spec.get("nested_checks", {}))

        val_checks = 0
        val_hits = 0

        for key, exp in expected_values.items():
            val_checks += 1
            if parsed.get(key) == exp:
                val_hits += 1
            else:
                failure_tags.append("value_mismatch")
                feedback_parts.append(f"Key '{key}' expected {exp!r}, got {parsed.get(key)!r}.")

        for key, exp_len in list_lengths.items():
            val_checks += 1
            val = parsed.get(key)
            if isinstance(val, list) and len(val) == exp_len:
                val_hits += 1
            else:
                failure_tags.append("list_length_mismatch")
                feedback_parts.append(f"Key '{key}' expected list of length {exp_len}.")

        for dotted, exp in nested_checks.items():
            val_checks += 1
            if dotted.endswith("_contains"):
                real_path = dotted[: -len("_contains")]
                found, actual = _get_nested(parsed, real_path)
                if found and isinstance(actual, list) and all(item in actual for item in exp):
                    val_hits += 1
                else:
                    failure_tags.append("nested_mismatch")
                    feedback_parts.append(f"Nested list '{real_path}' must contain {exp!r}.")
            else:
                found, actual = _get_nested(parsed, dotted)
                if found and actual == exp:
                    val_hits += 1
                else:
                    failure_tags.append("nested_mismatch")
                    feedback_parts.append(f"Nested field '{dotted}' expected {exp!r}, got {actual!r}.")

        components["values"] = (val_hits / val_checks) if val_checks > 0 else 1.0

        # Weighted score (supports dynamic rubric emphasis from Harness Evolver)
        w_parse = 0.15
        w_format = 0.15 + weights.get("extra_text_or_markdown", 0.0)
        w_schema = 0.30 + weights.get("missing_key", 0.0) + weights.get("type_mismatch", 0.0)
        w_values = 0.40 + weights.get("value_mismatch", 0.0)
        w_sum = w_parse + w_format + w_schema + w_values

        total = (
            w_parse * components["parse"]
            + w_format * components["format"]
            + w_schema * components["schema"]
            + w_values * components["values"]
        ) / w_sum

        passed = (
            components["parse"] == 1.0
            and components["format"] == 1.0
            and components["schema"] == 1.0
            and components["values"] == 1.0
        )

        return RewardResult(
            total=float(max(0.0, min(1.0, total))),
            passed=passed,
            components=components,
            feedback="; ".join(feedback_parts) if feedback_parts else "JSON schema and values verified.",
            failure_tags=sorted(set(failure_tags)),
        )
