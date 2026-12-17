from __future__ import annotations

import ast
import re
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path
from typing import Dict, List, Optional

from ..types import RewardResult, Task
from .base import BaseVerifier


def extract_python_code(text: str) -> str:
    """Extract Python code from markdown fenced block or raw text."""
    stripped = text.strip()
    blocks = re.findall(r"```(?:python|py)?\s*\n(.*?)```", stripped, flags=re.DOTALL | re.IGNORECASE)
    if blocks:
        return blocks[0].strip()
    return stripped


class CodeVerifier(BaseVerifier):
    """Subprocess-isolated Python code verifier with per-test partial credit."""

    verifier_type = "code"

    def __init__(self, timeout_sec: float = 4.0):
        self.timeout_sec = timeout_sec

    def verify(
        self,
        task: Task,
        response: str,
        rubric_weights: Optional[Dict[str, float]] = None,
    ) -> RewardResult:
        spec = task.verifier
        tests: List[str] = list(spec.get("tests", []))
        entry_point: Optional[str] = spec.get("entry_point")

        code = extract_python_code(response)
        if not code:
            return RewardResult(
                total=0.0,
                passed=False,
                components={"syntax": 0.0, "entry_point": 0.0, "tests": 0.0},
                feedback="Empty code response.",
                failure_tags=["empty_code"],
            )

        # 1. Syntax check via AST
        try:
            ast.parse(code)
        except SyntaxError as exc:
            return RewardResult(
                total=0.0,
                passed=False,
                components={"syntax": 0.0, "entry_point": 0.0, "tests": 0.0},
                feedback=f"Python syntax error at line {exc.lineno}: {exc.msg}",
                failure_tags=["syntax_error"],
            )

        # 2. Run tests in an isolated subprocess (one harness script reporting per-test pass count)
        runner_lines = [
            code,
            "",
            "import json as _harness_json",
            "_harness_results = []",
            "_harness_entry_ok = True",
        ]
        if entry_point:
            runner_lines.append(
                f"_harness_entry_ok = {entry_point!r} in globals() and callable(globals()[{entry_point!r}])"
            )

        for idx, test_stmt in enumerate(tests):
            indented_stmt = textwrap.indent(test_stmt.strip("\n"), "    ")
            runner_lines.extend(
                [
                    "try:",
                    indented_stmt,
                    "    _harness_results.append((True, ''))",
                    "except Exception as _harness_e:",
                    f"    _harness_results.append((False, f'Test {idx + 1} failed: {{type(_harness_e).__name__}}: {{_harness_e}}'))",
                ]
            )
        runner_lines.append(
            "print('__HARNESS_RL_RESULT__' + _harness_json.dumps({'entry_ok': _harness_entry_ok, 'results': _harness_results}))"
        )
        script = "\n".join(runner_lines)

        with tempfile.TemporaryDirectory(prefix="harness_rl_code_") as tmpdir:
            script_path = Path(tmpdir) / "test_submission.py"
            script_path.write_text(script, encoding="utf-8")
            try:
                proc = subprocess.run(
                    [sys.executable, "-I", str(script_path)],
                    capture_output=True,
                    text=True,
                    timeout=self.timeout_sec,
                    cwd=tmpdir,
                )
            except subprocess.TimeoutExpired:
                return RewardResult(
                    total=0.1,
                    passed=False,
                    components={"syntax": 1.0, "entry_point": 0.0, "tests": 0.0},
                    feedback=f"Code execution timed out after {self.timeout_sec}s.",
                    failure_tags=["timeout"],
                )

        marker = "__HARNESS_RL_RESULT__"
        payload = None
        for line in proc.stdout.splitlines():
            if marker in line:
                try:
                    import json

                    payload = json.loads(line.split(marker, 1)[1])
                except Exception:
                    payload = None

        if payload is None:
            err_msg = (proc.stderr or proc.stdout).strip()[:240]
            return RewardResult(
                total=0.1,
                passed=False,
                components={"syntax": 1.0, "entry_point": 0.0, "tests": 0.0},
                feedback=f"Runtime error before tests completed: {err_msg}",
                failure_tags=["runtime_error"],
            )

        entry_ok = bool(payload.get("entry_ok", True))
        results = payload.get("results", [])
        n_tests = max(len(tests), 1)
        n_passed = sum(1 for ok, _ in results if ok)
        test_ratio = n_passed / n_tests

        failure_tags: List[str] = []
        feedback_parts: List[str] = []
        if not entry_ok:
            failure_tags.append("missing_entry_point")
            feedback_parts.append(f"Expected callable '{entry_point}' not defined.")
        for ok, msg in results:
            if not ok:
                failure_tags.append("test_failed")
                feedback_parts.append(msg)

        # Partial credit: 0.15 syntax + 0.10 entry_point + 0.75 tests (with dynamic rubric weights)
        weights = rubric_weights or {}
        w_syn = 0.15 + weights.get("syntax_error", 0.0)
        w_entry = 0.10 + weights.get("missing_entry_point", 0.0)
        w_tests = 0.75 + weights.get("test_failed", 0.0)
        total = (w_syn * 1.0 + w_entry * (1.0 if entry_ok else 0.0) + w_tests * test_ratio) / (w_syn + w_entry + w_tests)
        passed = entry_ok and n_passed == len(tests) and len(tests) > 0

        return RewardResult(
            total=float(max(0.0, min(1.0, total))),
            passed=passed,
            components={
                "syntax": 1.0,
                "entry_point": 1.0 if entry_ok else 0.0,
                "tests": test_ratio,
            },
            feedback="; ".join(feedback_parts[:3]) if feedback_parts else f"All {n_passed}/{len(tests)} tests passed.",
            failure_tags=sorted(set(failure_tags)),
        )
