"""Optional LLM helpers (cited Q&A over FTS5 recall hits + auto-structurize) with offline fallback."""

from __future__ import annotations

import json
import os
import re
from typing import Any, Optional

from dotenv import load_dotenv

from .models import RecallHit, normalize_tags

load_dotenv()


def _get_llm_config() -> tuple[Optional[str], Optional[str], Optional[str]]:
    api_key = os.getenv("BRAIN_API_KEY") or os.getenv("OPENAI_API_KEY")
    base_url = os.getenv("BRAIN_API_URL") or os.getenv("OPENAI_BASE_URL")
    model = os.getenv("BRAIN_MODEL_NAME") or os.getenv("OPENAI_MODEL") or "gpt-4o-mini"
    return api_key, base_url, model


def llm_available() -> bool:
    api_key, _, _ = _get_llm_config()
    return bool(api_key)


def ask_with_recall(question: str, hits: list[RecallHit]) -> dict[str, Any]:
    """Answer a question grounded in FTS5-recalled chunks, with graceful offline fallback."""
    citations = [
        {
            "index": i + 1,
            "doc_id": h.doc_id,
            "title": h.title,
            "heading": h.heading,
            "anchor": h.anchor,
            "snippet": h.snippet,
            "score": h.score,
        }
        for i, h in enumerate(hits)
    ]

    if not hits:
        return {
            "answer": "知识库中暂未召回与该问题直接相关的条目。建议换个关键词，或先新建相关笔记。",
            "citations": [],
            "used_llm": False,
        }

    api_key, base_url, model = _get_llm_config()
    if not api_key:
        lines = ["当前未配置 LLM Key，已为你基于本地 FTS5 召回整理出最相关的知识片段：\n"]
        for c in citations:
            heading = f" › {c['heading']}" if c["heading"] else ""
            lines.append(f"- **[{c['index']}] {c['title']}{heading}**：{c['snippet']}")
        return {"answer": "\n".join(lines), "citations": citations, "used_llm": False}

    try:
        from openai import OpenAI

        client = OpenAI(api_key=api_key, base_url=base_url or None, timeout=30.0)
        context_blocks = []
        for c in citations:
            heading = f" / 章节：{c['heading']}" if c["heading"] else ""
            context_blocks.append(f"[{c['index']}] 文档《{c['title']}》{heading}\n{c['snippet']}")
        prompt = (
            "你是一个严谨的私人知识库助手。请仅根据下方召回的知识片段回答用户问题，"
            "在引用处标注如 [1]、[2]；若片段不足以完整回答，请明确说明。\n\n"
            f"## 召回片段\n" + "\n\n".join(context_blocks) + f"\n\n## 用户问题\n{question}"
        )
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3,
        )
        answer = (resp.choices[0].message.content or "").strip()
        return {"answer": answer, "citations": citations, "used_llm": True}
    except Exception as exc:
        lines = [f"LLM 调用失败（{exc}），已降级展示本地召回片段：\n"]
        for c in citations:
            lines.append(f"- **[{c['index']}] {c['title']}**：{c['snippet']}")
        return {"answer": "\n".join(lines), "citations": citations, "used_llm": False}


def structurize_raw_text(
    raw_text: str,
    categories: list[str],
    types: list[str],
    hint_category: Optional[str] = None,
    hint_type: Optional[str] = None,
) -> dict[str, Any]:
    """Convert unstructured raw text into structured metadata + clean Markdown."""
    text = raw_text.strip()
    default_cat = hint_category or (categories[0] if categories else "01_技术与工程")
    default_type = hint_type or "note"

    api_key, base_url, model = _get_llm_config()
    if api_key:
        try:
            from openai import OpenAI

            client = OpenAI(api_key=api_key, base_url=base_url or None, timeout=30.0)
            sys_prompt = (
                "你是知识整理专家。请把用户提供的原始文本整理为结构化知识条目，"
                "严格返回 JSON（不要 Markdown 代码块包裹），包含字段："
                "title (简明标题), type (从候选类型选一个), category (从候选分类选一个), "
                "tags (3-5个简短标签数组), summary (1-2句精炼摘要), content (排版清晰的Markdown正文，带二级标题)。"
            )
            user_prompt = (
                f"候选分类: {categories}\n候选类型: {types}\n"
                f"偏好分类: {default_cat}\n偏好类型: {default_type}\n\n原始文本:\n{text[:6000]}"
            )
            resp = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.2,
            )
            raw_out = (resp.choices[0].message.content or "").strip()
            raw_out = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_out, flags=re.DOTALL)
            parsed = json.loads(raw_out)
            return {
                "title": str(parsed.get("title") or "未命名笔记").strip(),
                "type": str(parsed.get("type") or default_type).strip(),
                "category": str(parsed.get("category") or default_cat).strip(),
                "tags": normalize_tags(parsed.get("tags")),
                "summary": str(parsed.get("summary") or "").strip(),
                "content": str(parsed.get("content") or text).strip(),
                "used_llm": True,
            }
        except Exception:
            pass

    # Deterministic offline rule-based structuring fallback
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    first_line = re.sub(r"^#+\s*", "", lines[0]) if lines else "新建结构化笔记"
    title = first_line[:40]
    summary = re.sub(r"\s+", " ", text)[:120]
    if len(text) > 120:
        summary += "..."
    hashtags = re.findall(r"#([\w\u4e00-\u9fff-]{2,20})", text)
    tags = normalize_tags(hashtags) or ["待整理"]
    formatted_body = text if re.search(r"^#{1,3}\s+", text, re.MULTILINE) else f"## 核心内容\n\n{text}\n"
    return {
        "title": title,
        "type": default_type,
        "category": default_cat,
        "tags": tags,
        "summary": summary,
        "content": formatted_body,
        "used_llm": False,
    }
