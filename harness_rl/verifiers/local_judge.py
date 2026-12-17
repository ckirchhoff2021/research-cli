from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Dict, Optional, Tuple

from ..config import JudgeConfig
from ..types import RewardResult, Task


class LocalRubricJudge:
    """Optional offline LLM-as-a-Judge powered by local Qwen3.5-9B OpenAI-compatible server."""

    def __init__(self, cfg: JudgeConfig):
        self.cfg = cfg
        self._available: Optional[bool] = None

    def check_health(self) -> bool:
        if not self.cfg.enabled:
            return False
        url = self.cfg.base_url.rstrip("/") + "/models"
        req = urllib.request.Request(
            url,
            headers={"Authorization": f"Bearer {self.cfg.api_key}"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                self._available = resp.status == 200
        except Exception:
            self._available = False
        return bool(self._available)

    def score(self, task: Task, response: str) -> Optional[Tuple[float, str]]:
        """Return (score in [0, 1], critique) or None if judge disabled/unavailable."""
        if not self.cfg.enabled:
            return None
        if self._available is False:
            return None

        rubric_text = "\n".join(f"- {r}" for r in task.rubrics) if task.rubrics else "- 回答准确、简洁、符合指令要求"
        judge_prompt = (
            "你是一个严格的本地强化学习 Rubric 裁判。请根据任务指令和评分标准对候选回答打分。\n"
            "仅输出一个纯 JSON 对象：{\"score\": 0.0到1.0之间的小数, \"critique\": \"一句简短评语\"}\n\n"
            f"【任务指令】\n{task.prompt}\n\n"
            f"【评分标准】\n{rubric_text}\n\n"
            f"【候选回答】\n{response[:1500]}"
        )

        payload = {
            "model": self.cfg.model,
            "messages": [{"role": "user", "content": judge_prompt}],
            "temperature": 0.0,
            "max_tokens": 128,
        }
        url = self.cfg.base_url.rstrip("/") + "/chat/completions"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.cfg.api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.cfg.timeout_sec) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                self._available = True
                content = body["choices"][0]["message"]["content"].strip()
                m = re.search(r"\{.*\}", content, flags=re.DOTALL)
                if not m:
                    return None
                parsed = json.loads(m.group(0))
                score = float(parsed.get("score", 0.0))
                critique = str(parsed.get("critique", "")).strip()
                return max(0.0, min(1.0, score)), critique
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError, json.JSONDecodeError):
            return None


class CompositeRewardEngine:
    """Combines deterministic rule verifiers with optional local 9B rubric judge."""

    def __init__(self, verifiers: Dict[str, object], judge: Optional[LocalRubricJudge] = None, judge_cfg: Optional[JudgeConfig] = None):
        self.verifiers = verifiers
        self.judge = judge
        self.judge_cfg = judge_cfg or JudgeConfig(enabled=False)

    def evaluate(
        self,
        task: Task,
        response: str,
        rubric_weights: Optional[Dict[str, float]] = None,
    ) -> RewardResult:
        vtype = str(task.verifier.get("type", "exact"))
        verifier = self.verifiers.get(vtype)
        if verifier is None:
            raise ValueError(f"Unsupported verifier type: {vtype!r}")

        rule_res: RewardResult = verifier.verify(task, response, rubric_weights=rubric_weights)

        if self.judge is not None and self.judge_cfg.enabled and task.rubrics:
            judged = self.judge.score(task, response)
            if judged is not None:
                j_score, j_critique = judged
                rw = self.judge_cfg.rule_weight
                jw = self.judge_cfg.judge_weight
                blended = (rw * rule_res.total + jw * j_score) / max(rw + jw, 1e-8)
                components = dict(rule_res.components)
                components["local_judge"] = round(j_score, 4)
                feedback = rule_res.feedback
                if j_critique:
                    feedback = f"{feedback} | Judge: {j_critique}"
                return RewardResult(
                    total=float(max(0.0, min(1.0, blended))),
                    passed=rule_res.passed,
                    components=components,
                    feedback=feedback,
                    failure_tags=rule_res.failure_tags,
                )

        return rule_res
