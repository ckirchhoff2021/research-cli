"""CLI helper to recall structured knowledge directly from outputs/27_私人知识库."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .models import RecallRequest
from .search import KnowledgeIndex
from .storage import DEFAULT_KB_ROOT, KnowledgeStorage


def main() -> None:
    parser = argparse.ArgumentParser(description="Recall knowledge from Knowledge Studio (FTS5 local index)")
    parser.add_argument("query", nargs="?", default="", help="Search query")
    parser.add_argument("--category", default=None)
    parser.add_argument("--type", dest="doc_type", default=None)
    parser.add_argument("--status", default=None)
    parser.add_argument("--tag", default=None)
    parser.add_argument("--mode", choices=["hybrid", "semantic", "keyword"], default="hybrid")
    parser.add_argument("--reindex-vectors", action="store_true", help="Rebuild FAISS vectors before recall")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--kb-root", default=str(DEFAULT_KB_ROOT))
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args()

    storage = KnowledgeStorage(kb_root=Path(args.kb_root), seed_if_empty=False)
    index = KnowledgeIndex(storage)
    if args.reindex_vectors:
        index.rebuild_all(rebuild_vectors=True)
    hits = index.recall(
        RecallRequest(
            query=args.query,
            category=args.category,
            type=args.doc_type,
            status=args.status,
            tag=args.tag,
            mode=args.mode,
            top_k=args.top_k,
        )
    )
    if args.as_json:
        print(json.dumps([h.model_dump() for h in hits], ensure_ascii=False, indent=2))
        return

    if not hits:
        print("未召回匹配条目。")
        return
    for i, h in enumerate(hits, start=1):
        heading = f" › {h.heading}" if h.heading else ""
        tags_str = ", ".join(h.tags)
        sem_info = f", sim={h.semantic_score:.3f}" if h.semantic_score is not None else ""
        print(f"[{i}] {h.title}{heading}  ({h.recall_source}, score={h.score}{sem_info} | {h.category} | {h.type})")
        if tags_str:
            print(f"    标签: {tags_str}")
        if h.snippet:
            print(f"    片段: {h.snippet}")


if __name__ == "__main__":
    main()
