"""Hybrid local recall engine: SQLite FTS5 (BM25 + CJK n-gram) + FAISS Embedding (RRF fusion)."""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Callable, Optional

import numpy as np

from .embeddings import VectorStore
from .models import (
    DocDetail,
    DocMeta,
    DocSummary,
    LinkRef,
    RecallHit,
    RecallRequest,
    count_words,
    extract_headings,
    extract_wikilinks,
    split_into_chunks,
)
from .storage import KnowledgeStorage


CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")
LATIN_TOKEN_RE = re.compile(r"[A-Za-z0-9_+#.-]+")


def tokenize_for_index(text: str) -> str:
    """Produce space-separated tokens for FTS5: Latin words + CJK unigrams & bigrams."""
    if not text:
        return ""
    tokens: list[str] = []
    for m in LATIN_TOKEN_RE.finditer(text):
        tok = m.group(0).lower().strip("._-")
        if tok:
            tokens.append(tok)
    for m in CJK_RUN_RE.finditer(text):
        run = m.group(0)
        n = len(run)
        if n == 1:
            tokens.append(run)
        else:
            for i in range(n - 1):
                tokens.append(run[i : i + 2])
            for ch in run:
                tokens.append(ch)
    return " ".join(tokens)


def extract_query_terms(query: str) -> tuple[list[str], list[str]]:
    """Return (fts_tokens, display_terms_for_highlight)."""
    q = (query or "").strip()
    if not q:
        return [], []
    fts_tokens: list[str] = []
    display_terms: list[str] = []

    for m in LATIN_TOKEN_RE.finditer(q):
        raw = m.group(0).strip("._-")
        if raw:
            fts_tokens.append(raw.lower())
            display_terms.append(raw)

    for m in CJK_RUN_RE.finditer(q):
        run = m.group(0)
        display_terms.append(run)
        n = len(run)
        if n == 1:
            fts_tokens.append(run)
        elif n == 2:
            fts_tokens.append(run)
        else:
            for i in range(n - 1):
                fts_tokens.append(run[i : i + 2])

    # Deduplicate while preserving order
    fts_dedup = list(dict.fromkeys(fts_tokens))
    disp_dedup = list(dict.fromkeys(display_terms))
    return fts_dedup, disp_dedup


def build_fts_match_expr(tokens: list[str]) -> str:
    """Build a safe FTS5 MATCH expression using OR so partial queries recall cleanly."""
    safe = []
    for tok in tokens:
        cleaned = tok.replace('"', "").strip()
        if cleaned:
            safe.append(f'"{cleaned}"')
    return " OR ".join(safe)


def extract_snippet(text: str, terms: list[str], max_len: int = 220) -> str:
    """Extract a clean window around the first matching term."""
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if not clean:
        return ""
    if len(clean) <= max_len:
        return clean

    lower_clean = clean.lower()
    best_pos = -1
    for t in terms:
        pos = lower_clean.find(t.lower())
        if pos != -1 and (best_pos == -1 or pos < best_pos):
            best_pos = pos

    if best_pos == -1:
        return clean[:max_len].rstrip() + "..."

    start = max(0, best_pos - 60)
    end = min(len(clean), start + max_len)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(clean) else ""
    return prefix + clean[start:end].strip() + suffix


def _term_set(text: str) -> set[str]:
    toks = tokenize_for_index(text).split()
    return {t for t in toks if len(t) >= 2}


class KnowledgeIndex:
    """SQLite-backed structured index, bidirectional link graph, FTS5 + FAISS hybrid recall."""

    def __init__(
        self,
        storage: KnowledgeStorage,
        embed_fn: Optional[Callable[[list[str], bool], np.ndarray]] = None,
        auto_embed_on_init: bool = False,
    ):
        self.storage = storage
        self.db_path: Path = storage.db_path
        self.vector_store = VectorStore(storage.meta_dir, embed_fn=embed_fn)
        self._init_db()
        self.rebuild_all(rebuild_vectors=auto_embed_on_init and not self.vector_store.chunks)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS docs (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    type TEXT NOT NULL,
                    category TEXT NOT NULL,
                    status TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT '',
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    custom_json TEXT NOT NULL DEFAULT '{}',
                    rel_path TEXT NOT NULL UNIQUE,
                    content TEXT NOT NULL DEFAULT '',
                    word_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_docs_category ON docs(category);
                CREATE INDEX IF NOT EXISTS idx_docs_type ON docs(type);
                CREATE INDEX IF NOT EXISTS idx_docs_status ON docs(status);
                CREATE INDEX IF NOT EXISTS idx_docs_updated ON docs(updated_at DESC);

                CREATE TABLE IF NOT EXISTS doc_tags (
                    doc_id TEXT NOT NULL,
                    tag TEXT NOT NULL,
                    PRIMARY KEY (doc_id, tag)
                );
                CREATE INDEX IF NOT EXISTS idx_doc_tags_tag ON doc_tags(tag);

                CREATE TABLE IF NOT EXISTS doc_links (
                    source_id TEXT NOT NULL,
                    target_raw TEXT NOT NULL,
                    target_id TEXT,
                    PRIMARY KEY (source_id, target_raw)
                );
                CREATE INDEX IF NOT EXISTS idx_doc_links_target ON doc_links(target_id);

                CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                    doc_id UNINDEXED,
                    chunk_index UNINDEXED,
                    heading_raw UNINDEXED,
                    anchor UNINDEXED,
                    content_raw UNINDEXED,
                    title_tok,
                    tags_tok,
                    summary_tok,
                    heading_tok,
                    content_tok,
                    tokenize = 'unicode61'
                );
                """
            )

    def _upsert_doc_in_conn(self, conn: sqlite3.Connection, meta: DocMeta, body: str, rel_path: str) -> None:
        wc = count_words(body)
        conn.execute(
            """
            INSERT OR REPLACE INTO docs (
                id, title, type, category, status, summary, source,
                tags_json, custom_json, rel_path, content, word_count,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                meta.id,
                meta.title,
                meta.type,
                meta.category,
                meta.status,
                meta.summary,
                meta.source,
                json.dumps(meta.tags, ensure_ascii=False),
                json.dumps(meta.custom_fields, ensure_ascii=False),
                rel_path,
                body,
                wc,
                meta.created_at,
                meta.updated_at,
            ),
        )

        # Tags
        conn.execute("DELETE FROM doc_tags WHERE doc_id = ?", (meta.id,))
        for tag in meta.tags:
            conn.execute("INSERT OR IGNORE INTO doc_tags (doc_id, tag) VALUES (?, ?)", (meta.id, tag))

        # Raw outlinks (resolved in a second pass)
        conn.execute("DELETE FROM doc_links WHERE source_id = ?", (meta.id,))
        for link in extract_wikilinks(body):
            conn.execute(
                "INSERT OR IGNORE INTO doc_links (source_id, target_raw, target_id) VALUES (?, ?, NULL)",
                (meta.id, link),
            )

        # FTS5 chunks
        conn.execute("DELETE FROM chunks_fts WHERE doc_id = ?", (meta.id,))
        title_tok = tokenize_for_index(meta.title)
        tags_tok = tokenize_for_index(" ".join(meta.tags))
        summary_tok = tokenize_for_index(meta.summary)
        chunks = split_into_chunks(body, title=meta.title)
        for ch in chunks:
            conn.execute(
                """
                INSERT INTO chunks_fts (
                    doc_id, chunk_index, heading_raw, anchor, content_raw,
                    title_tok, tags_tok, summary_tok, heading_tok, content_tok
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    meta.id,
                    ch.chunk_index,
                    ch.heading,
                    ch.anchor,
                    ch.content,
                    title_tok,
                    tags_tok,
                    summary_tok,
                    tokenize_for_index(ch.heading),
                    tokenize_for_index(ch.content),
                ),
            )

    def _resolve_all_links(self, conn: sqlite3.Connection) -> None:
        rows = conn.execute("SELECT id, title FROM docs").fetchall()
        id_set = {r["id"] for r in rows}
        title_to_id = {r["title"].strip().lower(): r["id"] for r in rows}

        link_rows = conn.execute("SELECT source_id, target_raw FROM doc_links").fetchall()
        for lr in link_rows:
            raw = lr["target_raw"].strip()
            target_id = raw if raw in id_set else title_to_id.get(raw.lower())
            conn.execute(
                "UPDATE doc_links SET target_id = ? WHERE source_id = ? AND target_raw = ?",
                (target_id, lr["source_id"], lr["target_raw"]),
            )

    @staticmethod
    def _build_embed_chunks(meta: DocMeta, body: str) -> list[dict[str, Any]]:
        chunks = split_into_chunks(body, title=meta.title)
        tags_str = " ".join(meta.tags)
        items: list[dict[str, Any]] = []
        for ch in chunks:
            embed_text = (
                f"标题：{meta.title}\n"
                f"分类：{meta.category} | 类型：{meta.type}\n"
                f"标签：{tags_str}\n"
                f"摘要：{meta.summary}\n"
                f"章节：{ch.heading}\n"
                f"{ch.content}"
            ).strip()
            items.append(
                {
                    "doc_id": meta.id,
                    "chunk_index": ch.chunk_index,
                    "heading": ch.heading,
                    "anchor": ch.anchor,
                    "content": ch.content,
                    "embed_text": embed_text,
                }
            )
        return items

    def rebuild_all(self, rebuild_vectors: bool = False) -> dict[str, Any]:
        docs = self.storage.scan_all_docs()
        all_embed_chunks: list[dict[str, Any]] = []
        with self._connect() as conn:
            conn.execute("DELETE FROM docs")
            conn.execute("DELETE FROM doc_tags")
            conn.execute("DELETE FROM doc_links")
            conn.execute("DELETE FROM chunks_fts")
            for meta, body, rel_path in docs:
                self._upsert_doc_in_conn(conn, meta, body, rel_path)
                if rebuild_vectors:
                    all_embed_chunks.extend(self._build_embed_chunks(meta, body))
            self._resolve_all_links(conn)

        vec_res: dict[str, Any] = {"ok": False, "skipped": True}
        if rebuild_vectors:
            vec_res = self.vector_store.rebuild_all(all_embed_chunks)
        return {"reindexed_docs": len(docs), "vectors": vec_res}

    def index_doc(self, meta: DocMeta, body: str, rel_path: str) -> None:
        with self._connect() as conn:
            self._upsert_doc_in_conn(conn, meta, body, rel_path)
            self._resolve_all_links(conn)
        self.vector_store.upsert_doc_chunks(meta.id, self._build_embed_chunks(meta, body))

    def remove_doc(self, doc_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM docs WHERE id = ?", (doc_id,))
            conn.execute("DELETE FROM doc_tags WHERE doc_id = ?", (doc_id,))
            conn.execute("DELETE FROM doc_links WHERE source_id = ?", (doc_id,))
            conn.execute("DELETE FROM chunks_fts WHERE doc_id = ?", (doc_id,))
            self._resolve_all_links(conn)
        self.vector_store.remove_doc(doc_id)

    def get_rel_path(self, doc_id: str) -> Optional[str]:
        with self._connect() as conn:
            row = conn.execute("SELECT rel_path FROM docs WHERE id = ?", (doc_id,)).fetchone()
            return row["rel_path"] if row else None

    def list_docs(
        self,
        category: Optional[str] = None,
        doc_type: Optional[str] = None,
        status: Optional[str] = None,
        tag: Optional[str] = None,
        sort_by: str = "updated_at",
    ) -> list[DocSummary]:
        where: list[str] = []
        params: list[Any] = []
        if category:
            where.append("d.category = ?")
            params.append(category)
        if doc_type:
            where.append("d.type = ?")
            params.append(doc_type)
        if status:
            where.append("d.status = ?")
            params.append(status)
        if tag:
            where.append("EXISTS (SELECT 1 FROM doc_tags t WHERE t.doc_id = d.id AND t.tag = ?)")
            params.append(tag)

        where_sql = ("WHERE " + " AND ".join(where)) if where else ""
        order_col = {
            "updated_at": "d.updated_at DESC",
            "created_at": "d.created_at DESC",
            "title": "d.title ASC",
            "word_count": "d.word_count DESC",
        }.get(sort_by, "d.updated_at DESC")

        sql = f"""
            SELECT d.*,
                   (SELECT COUNT(*) FROM doc_links l WHERE l.source_id = d.id) AS outlink_count,
                   (SELECT COUNT(*) FROM doc_links l WHERE l.target_id = d.id) AS backlink_count
            FROM docs d
            {where_sql}
            ORDER BY {order_col}
        """
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()

        return [
            DocSummary(
                id=r["id"],
                title=r["title"],
                type=r["type"],
                category=r["category"],
                tags=json.loads(r["tags_json"] or "[]"),
                status=r["status"],
                summary=r["summary"],
                source=r["source"],
                created_at=r["created_at"],
                updated_at=r["updated_at"],
                custom_fields=json.loads(r["custom_json"] or "{}"),
                rel_path=r["rel_path"],
                word_count=r["word_count"],
                outlink_count=r["outlink_count"],
                backlink_count=r["backlink_count"],
            )
            for r in rows
        ]

    def get_doc_detail(self, doc_id: str) -> Optional[DocDetail]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM docs WHERE id = ?", (doc_id,)).fetchone()
            if not row:
                return None

            out_rows = conn.execute(
                """
                SELECT l.target_raw, d.id AS tid, d.title AS ttitle, d.category AS tcat, d.type AS ttype
                FROM doc_links l
                LEFT JOIN docs d ON d.id = l.target_id
                WHERE l.source_id = ?
                """,
                (doc_id,),
            ).fetchall()

            back_rows = conn.execute(
                """
                SELECT DISTINCT d.id, d.title, d.category, d.type
                FROM doc_links l
                JOIN docs d ON d.id = l.source_id
                WHERE l.target_id = ?
                ORDER BY d.updated_at DESC
                """,
                (doc_id,),
            ).fetchall()

        outlinks = [r["target_raw"] for r in out_rows]
        resolved_outlinks = [
            LinkRef(id=r["tid"], title=r["ttitle"], category=r["tcat"], type=r["ttype"])
            for r in out_rows
            if r["tid"]
        ]
        backlinks = [
            LinkRef(id=r["id"], title=r["title"], category=r["category"], type=r["type"])
            for r in back_rows
        ]
        content = row["content"]
        return DocDetail(
            id=row["id"],
            title=row["title"],
            type=row["type"],
            category=row["category"],
            tags=json.loads(row["tags_json"] or "[]"),
            status=row["status"],
            summary=row["summary"],
            source=row["source"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            custom_fields=json.loads(row["custom_json"] or "{}"),
            content=content,
            rel_path=row["rel_path"],
            word_count=row["word_count"],
            headings=extract_headings(content),
            outlinks=outlinks,
            resolved_outlinks=resolved_outlinks,
            backlinks=backlinks,
        )

    def _filtered_doc_map(
        self,
        category: Optional[str] = None,
        doc_type: Optional[str] = None,
        status: Optional[str] = None,
        tag: Optional[str] = None,
    ) -> dict[str, dict[str, Any]]:
        where: list[str] = []
        params: list[Any] = []
        if category:
            where.append("d.category = ?")
            params.append(category)
        if doc_type:
            where.append("d.type = ?")
            params.append(doc_type)
        if status:
            where.append("d.status = ?")
            params.append(status)
        if tag:
            where.append("EXISTS (SELECT 1 FROM doc_tags t WHERE t.doc_id = d.id AND t.tag = ?)")
            params.append(tag)
        where_sql = ("WHERE " + " AND ".join(where)) if where else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT id, title, category, type, status, tags_json, summary, updated_at FROM docs d {where_sql}",
                params,
            ).fetchall()
        return {
            r["id"]: {
                "doc_id": r["id"],
                "title": r["title"],
                "category": r["category"],
                "type": r["type"],
                "status": r["status"],
                "tags": json.loads(r["tags_json"] or "[]"),
                "summary": r["summary"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        }

    def _recall_fts(self, req: RecallRequest) -> list[RecallHit]:
        query = (req.query or "").strip()
        fts_tokens, display_terms = extract_query_terms(query)
        match_expr = build_fts_match_expr(fts_tokens)
        if not match_expr:
            return []

        where: list[str] = ["chunks_fts MATCH ?"]
        params: list[Any] = [match_expr]
        if req.category:
            where.append("d.category = ?")
            params.append(req.category)
        if req.type:
            where.append("d.type = ?")
            params.append(req.type)
        if req.status:
            where.append("d.status = ?")
            params.append(req.status)
        if req.tag:
            where.append("EXISTS (SELECT 1 FROM doc_tags t WHERE t.doc_id = d.id AND t.tag = ?)")
            params.append(req.tag)

        sql = f"""
            SELECT
                c.doc_id,
                c.chunk_index,
                c.heading_raw,
                c.anchor,
                c.content_raw,
                bm25(chunks_fts, 0.0, 0.0, 0.0, 0.0, 0.0, 10.0, 6.0, 4.0, 4.0, 1.0) AS raw_bm25,
                d.title,
                d.category,
                d.type,
                d.status,
                d.tags_json,
                d.summary,
                d.updated_at
            FROM chunks_fts c
            JOIN docs d ON d.id = c.doc_id
            WHERE {' AND '.join(where)}
            ORDER BY raw_bm25 ASC
            LIMIT ?
        """
        params.append(max(req.top_k * 5, 40))

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()

        q_lower = query.lower()
        best_per_doc: dict[str, RecallHit] = {}

        for r in rows:
            tags = json.loads(r["tags_json"] or "[]")
            base_score = max(0.01, -float(r["raw_bm25"]))

            haystack_title = r["title"].lower()
            haystack_tags = " ".join(tags).lower()
            haystack_summary = (r["summary"] or "").lower()
            haystack_heading = (r["heading_raw"] or "").lower()
            haystack_content = (r["content_raw"] or "").lower()
            haystack_chunk = f"{haystack_heading}\n{haystack_content}"

            field_boost = 0.0
            if q_lower in haystack_title:
                field_boost += 12.0
            if q_lower in haystack_tags:
                field_boost += 8.0
            if q_lower in haystack_chunk:
                field_boost += 4.0

            matched = []
            chunk_hits = 0
            for t in display_terms:
                tl = t.lower()
                in_title = tl in haystack_title
                in_tags = tl in haystack_tags
                in_summary = tl in haystack_summary
                in_chunk = tl in haystack_chunk
                if in_title:
                    field_boost += 5.0
                if in_tags:
                    field_boost += 4.0
                if in_summary:
                    field_boost += 2.0
                if in_chunk:
                    field_boost += 2.5
                    chunk_hits += 1
                if in_title or in_tags or in_summary or in_chunk:
                    matched.append(t)

            coverage_boost = 3.0 * (len(matched) / max(1, len(display_terms)))
            chunk_bonus = 1.5 * (chunk_hits / max(1, len(display_terms)))
            final_score = round(base_score + field_boost + coverage_boost + chunk_bonus, 3)

            snippet_source = r["content_raw"] or r["summary"]
            hit = RecallHit(
                doc_id=r["doc_id"],
                title=r["title"],
                category=r["category"],
                type=r["type"],
                status=r["status"],
                tags=tags,
                summary=r["summary"],
                heading=r["heading_raw"] or "",
                anchor=r["anchor"] or "",
                snippet=extract_snippet(snippet_source, display_terms),
                score=final_score,
                fts_score=final_score,
                recall_source="keyword",
                updated_at=r["updated_at"],
                matched_terms=matched or display_terms,
            )

            prev = best_per_doc.get(hit.doc_id)
            if prev is None or hit.score > prev.score:
                best_per_doc[hit.doc_id] = hit

        return sorted(best_per_doc.values(), key=lambda x: x.score, reverse=True)

    def _recall_semantic(self, req: RecallRequest) -> list[RecallHit]:
        query = (req.query or "").strip()
        if not query:
            return []
        doc_map = self._filtered_doc_map(
            category=req.category, doc_type=req.type, status=req.status, tag=req.tag
        )
        if not doc_map:
            return []

        raw_hits = self.vector_store.search(
            query=query,
            top_k=max(req.top_k * 3, 25),
            allowed_doc_ids=set(doc_map.keys()),
        )
        if not raw_hits:
            return []

        _, display_terms = extract_query_terms(query)
        best_per_doc: dict[str, RecallHit] = {}
        for ch in raw_hits:
            did = ch["doc_id"]
            dmeta = doc_map.get(did)
            if not dmeta:
                continue
            sem_score = float(ch["semantic_score"])
            snippet_source = ch.get("content") or dmeta["summary"]
            hit = RecallHit(
                doc_id=did,
                title=dmeta["title"],
                category=dmeta["category"],
                type=dmeta["type"],
                status=dmeta["status"],
                tags=dmeta["tags"],
                summary=dmeta["summary"],
                heading=ch.get("heading") or "",
                anchor=ch.get("anchor") or "",
                snippet=extract_snippet(snippet_source, display_terms),
                score=round(sem_score * 100.0, 2),
                semantic_score=round(sem_score, 4),
                recall_source="semantic",
                updated_at=dmeta["updated_at"],
                matched_terms=display_terms,
            )
            prev = best_per_doc.get(did)
            if prev is None or (hit.semantic_score or 0.0) > (prev.semantic_score or 0.0):
                best_per_doc[did] = hit

        return sorted(best_per_doc.values(), key=lambda x: x.semantic_score or 0.0, reverse=True)

    def recall(self, req: RecallRequest) -> list[RecallHit]:
        """Hybrid (FTS5 + FAISS RRF), pure semantic, or pure keyword recall."""
        query = (req.query or "").strip()
        if not query:
            docs = self.list_docs(
                category=req.category,
                doc_type=req.type,
                status=req.status,
                tag=req.tag,
            )[: req.top_k]
            return [
                RecallHit(
                    doc_id=d.id,
                    title=d.title,
                    category=d.category,
                    type=d.type,
                    status=d.status,
                    tags=d.tags,
                    summary=d.summary,
                    snippet=d.summary,
                    score=1.0,
                    recall_source="keyword",
                    updated_at=d.updated_at,
                )
                for d in docs
            ]

        mode = (req.mode or "hybrid").lower()
        if mode == "keyword":
            return self._recall_fts(req)[: req.top_k]

        if mode == "semantic":
            sem_hits = self._recall_semantic(req)
            if sem_hits:
                return sem_hits[: req.top_k]
            # Graceful fallback if vector index is empty or server offline
            return self._recall_fts(req)[: req.top_k]

        # Hybrid RRF fusion (FTS5 + FAISS)
        fts_hits = self._recall_fts(req)
        sem_hits = self._recall_semantic(req)
        if not sem_hits:
            return fts_hits[: req.top_k]
        if not fts_hits:
            return sem_hits[: req.top_k]

        rrf_k = 30.0
        fts_rank = {h.doc_id: (rank, h) for rank, h in enumerate(fts_hits, start=1)}
        sem_rank = {h.doc_id: (rank, h) for rank, h in enumerate(sem_hits, start=1)}
        all_ids = set(fts_rank.keys()) | set(sem_rank.keys())

        fused: list[RecallHit] = []
        for did in all_ids:
            f_entry = fts_rank.get(did)
            s_entry = sem_rank.get(did)
            rrf = 0.0
            if f_entry:
                rrf += 1.0 / (rrf_k + f_entry[0])
            if s_entry:
                rrf += 1.15 / (rrf_k + s_entry[0])
                rrf += 0.025 * max(0.0, s_entry[1].semantic_score or 0.0)

            base = f_entry[1] if f_entry else s_entry[1]
            # Prefer semantic chunk heading/snippet if only semantic matched or semantic cosine is strong
            if s_entry and (not f_entry or (s_entry[1].semantic_score or 0.0) >= 0.65):
                chosen_heading = s_entry[1].heading or base.heading
                chosen_anchor = s_entry[1].anchor or base.anchor
                chosen_snippet = s_entry[1].snippet or base.snippet
            else:
                chosen_heading = base.heading
                chosen_anchor = base.anchor
                chosen_snippet = base.snippet

            source = "hybrid" if (f_entry and s_entry) else ("semantic" if s_entry else "keyword")
            fused.append(
                RecallHit(
                    doc_id=base.doc_id,
                    title=base.title,
                    category=base.category,
                    type=base.type,
                    status=base.status,
                    tags=base.tags,
                    summary=base.summary,
                    heading=chosen_heading,
                    anchor=chosen_anchor,
                    snippet=chosen_snippet,
                    score=round(rrf * 1000.0, 2),
                    fts_score=f_entry[1].fts_score if f_entry else None,
                    semantic_score=s_entry[1].semantic_score if s_entry else None,
                    recall_source=source,
                    updated_at=base.updated_at,
                    matched_terms=base.matched_terms,
                )
            )

        fused.sort(key=lambda x: x.score, reverse=True)
        return fused[: req.top_k]

    def related_docs(self, doc_id: str, limit: int = 5) -> list[dict[str, Any]]:
        """Zero-embedding related document recommendation via links, shared tags, and token overlap."""
        with self._connect() as conn:
            target = conn.execute("SELECT * FROM docs WHERE id = ?", (doc_id,)).fetchone()
            if not target:
                return []
            others = conn.execute("SELECT * FROM docs WHERE id != ?", (doc_id,)).fetchall()
            linked_ids = {
                r["other_id"]
                for r in conn.execute(
                    """
                    SELECT target_id AS other_id FROM doc_links WHERE source_id = ? AND target_id IS NOT NULL
                    UNION
                    SELECT source_id AS other_id FROM doc_links WHERE target_id = ?
                    """,
                    (doc_id, doc_id),
                ).fetchall()
            }

        target_tags = set(json.loads(target["tags_json"] or "[]"))
        target_terms = _term_set(f"{target['title']} {target['summary']} {' '.join(target_tags)}")
        vec_sims = self.vector_store.doc_similarity_scores(doc_id)

        scored: list[dict[str, Any]] = []
        for o in others:
            o_tags = set(json.loads(o["tags_json"] or "[]"))
            shared_tags = sorted(target_tags & o_tags)
            score = 0.0
            reasons: list[str] = []

            if o["id"] in linked_ids:
                score += 4.0
                reasons.append("双向链接")
            if o["id"] in vec_sims:
                sim = vec_sims[o["id"]]
                score += 5.0 * sim
                reasons.append(f"语义相似 {int(sim * 100)}%")
            if shared_tags:
                score += 2.5 * len(shared_tags)
                reasons.append(f"共同标签: {', '.join(shared_tags[:3])}")
            if o["category"] == target["category"]:
                score += 1.0
            if o["type"] == target["type"]:
                score += 0.5

            o_terms = _term_set(f"{o['title']} {o['summary']} {' '.join(o_tags)}")
            if target_terms and o_terms:
                jaccard = len(target_terms & o_terms) / len(target_terms | o_terms)
                if jaccard > 0.05:
                    score += 3.0 * jaccard

            if score > 0.5:
                scored.append(
                    {
                        "id": o["id"],
                        "title": o["title"],
                        "category": o["category"],
                        "type": o["type"],
                        "tags": list(o_tags),
                        "score": round(score, 2),
                        "reason": " · ".join(reasons) if reasons else "主题相近",
                    }
                )

        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored[:limit]

    def get_stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            total_docs = conn.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
            total_words = conn.execute("SELECT COALESCE(SUM(word_count), 0) FROM docs").fetchone()[0]
            total_links = conn.execute("SELECT COUNT(*) FROM doc_links WHERE target_id IS NOT NULL").fetchone()[0]

            cat_counts = {
                r["category"]: r["cnt"]
                for r in conn.execute("SELECT category, COUNT(*) AS cnt FROM docs GROUP BY category").fetchall()
            }
            type_counts = {
                r["type"]: r["cnt"]
                for r in conn.execute("SELECT type, COUNT(*) AS cnt FROM docs GROUP BY type").fetchall()
            }
            status_counts = {
                r["status"]: r["cnt"]
                for r in conn.execute("SELECT status, COUNT(*) AS cnt FROM docs GROUP BY status").fetchall()
            }
            tag_rows = conn.execute(
                "SELECT tag, COUNT(*) AS cnt FROM doc_tags GROUP BY tag ORDER BY cnt DESC, tag ASC"
            ).fetchall()

        tags = [{"tag": r["tag"], "count": r["cnt"]} for r in tag_rows]
        return {
            "total_docs": total_docs,
            "total_words": total_words,
            "total_links": total_links,
            "categories": cat_counts,
            "types": type_counts,
            "statuses": status_counts,
            "tags": tags,
        }
