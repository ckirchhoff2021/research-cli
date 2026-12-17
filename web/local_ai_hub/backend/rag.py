"""100% 离线混合检索本地知识库引擎（中英双语 BM25 + 字符二元组，零外部依赖）。"""
from __future__ import annotations

import math
import re
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
OUTPUTS_DIR = REPO_ROOT / "outputs"
CUSTOM_KB_DIR = OUTPUTS_DIR / "28_本地全栈AI" / "knowledge"
CUSTOM_KB_DIR.mkdir(parents=True, exist_ok=True)

# 默认扫描的个人知识目录（跳过大体积生成媒体/缓存）
DEFAULT_SCAN_SOURCES: list[tuple[str, Path]] = [
    ("阅读笔记", OUTPUTS_DIR / "23_阅读笔记"),
    ("技术调研", OUTPUTS_DIR / "24_技术调研报告"),
    ("使用指南", OUTPUTS_DIR / "24_使用指南"),
    ("自建知识库", CUSTOM_KB_DIR),
    ("微调文档", OUTPUTS_DIR / "26_本地模型微调数据集"),
    ("项目文档", REPO_ROOT / "README.md"),
]


def _tokenize(text: str) -> list[str]:
    """中英混合分词：英文/数字按词切分，中文按单字 + 相邻二元组切分，兼顾召回与精度。"""
    s = (text or "").lower()
    tokens: list[str] = []
    # 英文单词与数字
    tokens.extend(re.findall(r"[a-z0-9_.-]{2,}", s))
    # 中文连续片段 -> 单字 + 2-gram
    for seg in re.findall(r"[\u4e00-\u9fff]+", s):
        if len(seg) == 1:
            tokens.append(seg)
        else:
            for i in range(len(seg)):
                tokens.append(seg[i])
                if i + 1 < len(seg):
                    tokens.append(seg[i : i + 2])
    return tokens


def _chunk_markdown(text: str, max_chars: int = 520, overlap: int = 80) -> list[tuple[str, str]]:
    """按标题与段落智能分块，返回 [(section_title, chunk_text), ...]。"""
    lines = text.splitlines()
    sections: list[tuple[str, list[str]]] = []
    cur_title = "正文"
    cur_lines: list[str] = []

    for line in lines:
        m = re.match(r"^#{1,4}\s+(.+)$", line.strip())
        if m:
            if cur_lines:
                sections.append((cur_title, cur_lines))
            cur_title = m.group(1).strip()
            cur_lines = []
        else:
            cur_lines.append(line)
    if cur_lines:
        sections.append((cur_title, cur_lines))

    chunks: list[tuple[str, str]] = []
    for title, sec_lines in sections:
        body = "\n".join(sec_lines).strip()
        if not body:
            continue
        if len(body) <= max_chars:
            chunks.append((title, body))
            continue
        start = 0
        while start < len(body):
            end = min(len(body), start + max_chars)
            piece = body[start:end].strip()
            if piece:
                chunks.append((title, piece))
            if end >= len(body):
                break
            start = max(start + 1, end - overlap)
    return chunks


@dataclass
class KBChunk:
    chunk_id: int
    doc_id: str
    category: str
    title: str
    section: str
    rel_path: str
    text: str
    tf: Counter[str]
    length: int


class LocalKnowledgeBase:
    def __init__(self) -> None:
        self.docs: list[dict[str, Any]] = []
        self.chunks: list[KBChunk] = []
        self.df: Counter[str] = Counter()
        self.avg_len: float = 1.0
        self.indexed_at: float = 0.0

    def _collect_files(self) -> list[tuple[str, Path]]:
        files: list[tuple[str, Path]] = []
        seen: set[Path] = set()
        for category, src in DEFAULT_SCAN_SOURCES:
            if not src.exists():
                continue
            if src.is_file():
                rp = src.resolve()
                if rp not in seen:
                    seen.add(rp)
                    files.append((category, rp))
                continue
            for ext in ("*.md", "*.txt"):
                for p in src.rglob(ext):
                    if p.name.startswith(".") or "node_modules" in p.parts:
                        continue
                    rp = p.resolve()
                    if rp not in seen and rp.stat().st_size < 2 * 1024 * 1024:
                        seen.add(rp)
                        files.append((category, rp))
        return files

    def rebuild(self) -> dict[str, Any]:
        t0 = time.time()
        docs: list[dict[str, Any]] = []
        chunks: list[KBChunk] = []
        df: Counter[str] = Counter()

        cid = 0
        for idx, (category, path) in enumerate(self._collect_files()):
            try:
                raw = path.read_text(encoding="utf-8", errors="ignore").strip()
            except Exception:
                continue
            if not raw:
                continue

            try:
                rel_path = str(path.relative_to(REPO_ROOT))
            except Exception:
                rel_path = path.name

            doc_id = f"doc_{idx}_{path.stem[:20]}"
            piece_list = _chunk_markdown(raw)
            docs.append({
                "id": doc_id,
                "category": category,
                "name": path.name,
                "rel_path": rel_path,
                "size_kb": round(path.stat().st_size / 1024, 1),
                "chunks": len(piece_list),
                "mtime": path.stat().st_mtime,
                "deletable": CUSTOM_KB_DIR.resolve() in path.parents,
            })

            for section, text in piece_list:
                toks = _tokenize(f"{path.stem} {section} {text}")
                if not toks:
                    continue
                tf = Counter(toks)
                for term in tf:
                    df[term] += 1
                chunks.append(
                    KBChunk(
                        chunk_id=cid,
                        doc_id=doc_id,
                        category=category,
                        title=path.name,
                        section=section,
                        rel_path=rel_path,
                        text=text,
                        tf=tf,
                        length=len(toks),
                    )
                )
                cid += 1

        self.docs = docs
        self.chunks = chunks
        self.df = df
        self.avg_len = (sum(c.length for c in chunks) / len(chunks)) if chunks else 1.0
        self.indexed_at = time.time()
        return {
            "ok": True,
            "doc_count": len(docs),
            "chunk_count": len(chunks),
            "elapsed_ms": round((self.indexed_at - t0) * 1000, 1),
        }

    def search(self, query: str, top_k: int = 5, category: str = "") -> list[dict[str, Any]]:
        if not self.chunks:
            self.rebuild()
        q_tokens = _tokenize(query)
        if not q_tokens or not self.chunks:
            return []

        N = len(self.chunks)
        k1 = 1.5
        b = 0.75
        scored: list[tuple[float, KBChunk]] = []

        for ch in self.chunks:
            if category and ch.category != category:
                continue
            score = 0.0
            for term in set(q_tokens):
                f = ch.tf.get(term, 0)
                if f == 0:
                    continue
                df_t = self.df.get(term, 0)
                idf = math.log(1.0 + (N - df_t + 0.5) / (df_t + 0.5))
                denom = f + k1 * (1.0 - b + b * (ch.length / self.avg_len))
                score += idf * ((f * (k1 + 1.0)) / denom)
            if score > 0:
                scored.append((score, ch))

        scored.sort(key=lambda x: x[0], reverse=True)
        top = scored[: max(1, min(12, top_k))]
        max_score = top[0][0] if top else 1.0

        return [
            {
                "chunk_id": ch.chunk_id,
                "category": ch.category,
                "title": ch.title,
                "section": ch.section,
                "rel_path": ch.rel_path,
                "text": ch.text,
                "score": round(sc, 3),
                "relevance": min(99, max(10, int((sc / max(max_score, 1e-6)) * 96))),
            }
            for sc, ch in top
        ]


kb = LocalKnowledgeBase()
