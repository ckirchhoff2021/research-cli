"""FastAPI server for Knowledge Studio (local-first structured personal knowledge base)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .embed_service import EmbeddingServiceManager
from .models import (
    AskRequest,
    DocCreateRequest,
    DocUpdateRequest,
    ImportMarkdownRequest,
    RecallRequest,
    StructurizeRequest,
)
from .rag import ask_with_recall, get_llm_status, llm_available, structurize_raw_text
from .search import KnowledgeIndex
from .storage import DEFAULT_KB_ROOT, KnowledgeStorage


STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


class CategoryCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)


class EmbeddingConfigRequest(BaseModel):
    base_url: str = Field(..., min_length=1)
    model: str = Field(..., min_length=1)
    api_key: Optional[str] = None


def create_app(
    kb_root: Optional[Path] = None,
    seed_if_empty: bool = True,
    embed_fn: Any = None,
    auto_embed_on_init: bool = False,
) -> FastAPI:
    storage = KnowledgeStorage(kb_root=kb_root or DEFAULT_KB_ROOT, seed_if_empty=seed_if_empty)
    index = KnowledgeIndex(storage, embed_fn=embed_fn, auto_embed_on_init=auto_embed_on_init)
    embed_mgr = EmbeddingServiceManager(log_dir=storage.root)

    app = FastAPI(title="Knowledge Studio — 私人知识库", version="1.0.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.storage = storage
    app.state.index = index

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        stats = index.get_stats()
        emb_status = index.vector_store.get_status()
        return {
            "status": "ok",
            "kb_root": str(storage.root),
            "total_docs": stats["total_docs"],
            "retrieval_engine": "hybrid-fts5-faiss-rrf" if emb_status.get("index_ready") else "sqlite-fts5-bm25-cjk",
            "embedding": emb_status,
            "llm_available": llm_available(),
            "llm": get_llm_status(),
        }

    @app.get("/api/embedding/status")
    def embedding_status() -> dict[str, Any]:
        st = index.vector_store.get_status()
        st.update(embed_mgr.get_meta())
        return st

    @app.post("/api/embedding/start")
    def start_embedding_service() -> dict[str, Any]:
        cur = index.vector_store.get_status()
        if cur.get("available"):
            cur.update(embed_mgr.get_meta())
            return {"ok": True, "already_available": True, "embedding": cur}
        res = embed_mgr.start()
        cur = index.vector_store.get_status()
        cur.update(embed_mgr.get_meta())
        return {**res, "embedding": cur}

    @app.post("/api/embedding/stop")
    def stop_embedding_service() -> dict[str, Any]:
        res = embed_mgr.stop()
        cur = index.vector_store.get_status()
        cur.update(embed_mgr.get_meta())
        return {**res, "embedding": cur}

    @app.post("/api/embedding/config")
    def update_embedding_config(req: EmbeddingConfigRequest) -> dict[str, Any]:
        return index.vector_store.update_config(
            base_url=req.base_url,
            model=req.model,
            api_key=req.api_key,
        )

    @app.get("/api/schema")
    def get_schema() -> dict[str, Any]:
        return storage.load_schema()

    @app.post("/api/categories")
    def create_category(req: CategoryCreateRequest) -> dict[str, Any]:
        cats = storage.add_category(req.name)
        return {"categories": cats}

    @app.get("/api/stats")
    def get_stats() -> dict[str, Any]:
        return index.get_stats()

    @app.get("/api/docs")
    def list_docs(
        category: Optional[str] = None,
        type: Optional[str] = None,
        status: Optional[str] = None,
        tag: Optional[str] = None,
        sort_by: str = Query(default="updated_at"),
    ) -> dict[str, Any]:
        items = index.list_docs(category=category, doc_type=type, status=status, tag=tag, sort_by=sort_by)
        return {"items": [item.model_dump() for item in items], "total": len(items)}

    @app.post("/api/docs")
    def create_doc(req: DocCreateRequest) -> dict[str, Any]:
        meta, body, rel_path = storage.create_doc(req)
        index.index_doc(meta, body, rel_path)
        detail = index.get_doc_detail(meta.id)
        return detail.model_dump() if detail else meta.model_dump()

    @app.get("/api/docs/{doc_id}")
    def get_doc(doc_id: str) -> dict[str, Any]:
        detail = index.get_doc_detail(doc_id)
        if not detail:
            raise HTTPException(status_code=404, detail="Document not found")
        return detail.model_dump()

    @app.put("/api/docs/{doc_id}")
    def update_doc(doc_id: str, req: DocUpdateRequest) -> dict[str, Any]:
        rel_path = index.get_rel_path(doc_id)
        if not rel_path:
            raise HTTPException(status_code=404, detail="Document not found")
        try:
            meta, body, new_rel = storage.update_doc(rel_path, req)
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="Document file not found on disk")
        index.index_doc(meta, body, new_rel)
        detail = index.get_doc_detail(meta.id)
        return detail.model_dump() if detail else meta.model_dump()

    @app.delete("/api/docs/{doc_id}")
    def delete_doc(doc_id: str) -> dict[str, Any]:
        rel_path = index.get_rel_path(doc_id)
        if not rel_path:
            raise HTTPException(status_code=404, detail="Document not found")
        try:
            storage.delete_doc(rel_path)
        except FileNotFoundError:
            pass
        index.remove_doc(doc_id)
        return {"deleted": True, "id": doc_id}

    @app.get("/api/docs/{doc_id}/related")
    def get_related(doc_id: str, limit: int = Query(default=5, ge=1, le=20)) -> dict[str, Any]:
        return {"items": index.related_docs(doc_id, limit=limit)}

    @app.get("/api/docs/{doc_id}/versions")
    def list_versions(doc_id: str) -> dict[str, Any]:
        snaps = storage.list_snapshots(doc_id)
        return {"items": [s.model_dump() for s in snaps]}

    @app.get("/api/docs/{doc_id}/versions/{version_id}")
    def get_version(doc_id: str, version_id: str) -> dict[str, Any]:
        try:
            meta, body = storage.read_snapshot(doc_id, version_id)
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="Version snapshot not found")
        return {"meta": meta.model_dump(), "content": body}

    @app.post("/api/docs/{doc_id}/restore/{version_id}")
    def restore_version(doc_id: str, version_id: str) -> dict[str, Any]:
        rel_path = index.get_rel_path(doc_id)
        if not rel_path:
            raise HTTPException(status_code=404, detail="Document not found")
        try:
            meta, body, new_rel = storage.restore_snapshot(rel_path, doc_id, version_id)
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="Version snapshot not found")
        index.index_doc(meta, body, new_rel)
        detail = index.get_doc_detail(meta.id)
        return detail.model_dump() if detail else meta.model_dump()

    @app.post("/api/recall")
    def recall_docs(req: RecallRequest) -> dict[str, Any]:
        hits = index.recall(req)
        used_semantic = any(h.semantic_score is not None for h in hits)
        return {
            "hits": [h.model_dump() for h in hits],
            "total": len(hits),
            "query": req.query,
            "mode_requested": req.mode,
            "used_semantic": used_semantic,
        }

    @app.get("/api/search")
    def search_docs(
        q: str = "",
        category: Optional[str] = None,
        type: Optional[str] = None,
        status: Optional[str] = None,
        tag: Optional[str] = None,
        mode: str = Query(default="hybrid"),
        top_k: int = Query(default=12, ge=1, le=50),
    ) -> dict[str, Any]:
        req = RecallRequest(
            query=q,
            category=category,
            type=type,
            status=status,
            tag=tag,
            mode=mode,
            top_k=top_k,
        )
        hits = index.recall(req)
        used_semantic = any(h.semantic_score is not None for h in hits)
        return {
            "hits": [h.model_dump() for h in hits],
            "total": len(hits),
            "query": q,
            "mode_requested": mode,
            "used_semantic": used_semantic,
        }

    @app.post("/api/import/markdown")
    def import_markdown(req: ImportMarkdownRequest) -> dict[str, Any]:
        meta, body, rel_path = storage.import_markdown(
            filename=req.filename,
            raw_markdown=req.raw_markdown,
            category=req.category,
            doc_type=req.type,
        )
        index.index_doc(meta, body, rel_path)
        detail = index.get_doc_detail(meta.id)
        return detail.model_dump() if detail else meta.model_dump()

    @app.post("/api/ask")
    def ask_kb(req: AskRequest) -> dict[str, Any]:
        hits = index.recall(
            RecallRequest(
                query=req.question,
                category=req.category,
                type=req.type,
                tag=req.tag,
                top_k=req.top_k,
            )
        )
        return ask_with_recall(
            req.question,
            hits,
            llm_mode=req.llm_mode,
            history=req.history,
        )

    @app.post("/api/structurize")
    def structurize_text(req: StructurizeRequest) -> dict[str, Any]:
        schema = storage.load_schema()
        cats = schema.get("categories", [])
        types = [t["value"] for t in schema.get("types", [])]
        return structurize_raw_text(
            raw_text=req.raw_text,
            categories=cats,
            types=types,
            hint_category=req.hint_category,
            hint_type=req.hint_type,
        )

    @app.post("/api/reindex")
    def reindex_all(with_vectors: bool = Query(default=True)) -> dict[str, Any]:
        res = index.rebuild_all(rebuild_vectors=with_vectors)
        return {
            "reindexed": res["reindexed_docs"],
            "vectors": res["vectors"],
            "embedding": index.vector_store.get_status(),
        }

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

        @app.get("/")
        def root_index() -> FileResponse:
            return FileResponse(str(STATIC_DIR / "index.html"))

    return app


app = create_app()
