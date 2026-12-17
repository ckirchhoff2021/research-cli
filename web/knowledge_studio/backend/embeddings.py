"""Local OpenAI-compatible Embedding client + FAISS cosine vector store for Knowledge Studio."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Callable, Optional

import faiss
import httpx
import numpy as np
from dotenv import load_dotenv

load_dotenv()


DEFAULT_LOCAL_EMBED_URL = "http://127.0.0.1:8104/v1"
DEFAULT_LOCAL_EMBED_MODEL = "Qwen3-Embedding-0.6B-bf16"


def _normalize_base_url(url: str) -> str:
    u = (url or "").strip().rstrip("/")
    if not u:
        return DEFAULT_LOCAL_EMBED_URL
    if not u.endswith("/v1"):
        u = u + "/v1"
    return u


class EmbeddingClient:
    """Calls local MLX embedding_server (port 8104) or any OpenAI /v1/embeddings endpoint."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout: float = 15.0,
    ):
        env_kb_url = os.getenv("KB_EMBED_BASE_URL", "").strip()
        env_kb_model = os.getenv("KB_EMBED_MODEL", "").strip()
        self.base_url = _normalize_base_url(base_url or env_kb_url or DEFAULT_LOCAL_EMBED_URL)
        self.model = (model or env_kb_model or DEFAULT_LOCAL_EMBED_MODEL).strip()
        self.api_key = api_key or os.getenv("EMBED_API_KEY") or "EMPTY"
        self.timeout = timeout

    def health_check(self) -> dict[str, Any]:
        """Probe the embedding server (supports /health and /v1/models)."""
        root_url = self.base_url[:-3] if self.base_url.endswith("/v1") else self.base_url
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        try:
            with httpx.Client(timeout=2.5) as client:
                r = client.get(f"{root_url}/health", headers=headers)
                if r.status_code == 200:
                    data = r.json()
                    return {
                        "available": True,
                        "base_url": self.base_url,
                        "model": data.get("model_id") or self.model,
                        "dimension": data.get("dimension"),
                        "loaded": data.get("loaded", True),
                    }
                r2 = client.get(f"{self.base_url}/models", headers=headers)
                if r2.status_code == 200:
                    return {
                        "available": True,
                        "base_url": self.base_url,
                        "model": self.model,
                        "dimension": None,
                        "loaded": True,
                    }
        except Exception as exc:
            return {
                "available": False,
                "base_url": self.base_url,
                "model": self.model,
                "error": str(exc),
            }
        return {
            "available": False,
            "base_url": self.base_url,
            "model": self.model,
            "error": "Embedding endpoint unreachable",
        }

    def embed_texts(self, texts: list[str], is_query: bool = False) -> np.ndarray:
        """Embed a batch of texts and return L2-normalized float32 matrix of shape (N, D)."""
        if not texts:
            return np.zeros((0, 0), dtype=np.float32)

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        payload: dict[str, Any] = {
            "model": self.model,
            "input": texts,
            "encoding_format": "float",
        }
        if is_query:
            payload["is_query"] = True

        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(f"{self.base_url}/embeddings", json=payload, headers=headers)
            # Fallback if a non-MLX OpenAI server rejects extra field `is_query`
            if resp.status_code in (400, 422) and is_query:
                payload.pop("is_query", None)
                resp = client.post(f"{self.base_url}/embeddings", json=payload, headers=headers)
            resp.raise_for_status()
            body = resp.json()

        data = sorted(body.get("data", []), key=lambda x: x.get("index", 0))
        vecs = np.array([item["embedding"] for item in data], dtype=np.float32)
        if vecs.ndim == 1:
            vecs = vecs.reshape(1, -1)
        faiss.normalize_L2(vecs)
        return vecs


class VectorStore:
    """FAISS IndexFlatIP cosine store persisted under .kb/ with graceful offline degradation."""

    def __init__(
        self,
        meta_dir: Path,
        embed_fn: Optional[Callable[[list[str], bool], np.ndarray]] = None,
    ):
        self.meta_dir = Path(meta_dir)
        self.meta_dir.mkdir(parents=True, exist_ok=True)
        self.config_path = self.meta_dir / "embedding_config.json"
        self.faiss_path = self.meta_dir / "vectors.faiss"
        self.chunks_path = self.meta_dir / "vectors_meta.json"

        self._lock = threading.Lock()
        self._custom_embed_fn = embed_fn
        self.client = self._load_client()

        self.dim: int = 0
        self.model_used: str = ""
        self.chunks: list[dict[str, Any]] = []
        self.vectors: Optional[np.ndarray] = None
        self.index: Optional[faiss.IndexFlatIP] = None
        self.last_error: str = ""

        self._load_from_disk()

    def _load_client(self) -> EmbeddingClient:
        if self.config_path.exists():
            try:
                cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
                return EmbeddingClient(
                    base_url=cfg.get("base_url"),
                    model=cfg.get("model"),
                    api_key=cfg.get("api_key"),
                )
            except Exception:
                pass
        return EmbeddingClient()

    def update_config(
        self,
        base_url: str,
        model: str,
        api_key: Optional[str] = None,
    ) -> dict[str, Any]:
        with self._lock:
            self.client = EmbeddingClient(base_url=base_url, model=model, api_key=api_key)
            cfg = {
                "base_url": self.client.base_url,
                "model": self.client.model,
                "api_key": self.client.api_key,
            }
            self.config_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        return self.get_status()

    def _embed(self, texts: list[str], is_query: bool = False) -> np.ndarray:
        if self._custom_embed_fn is not None:
            vecs = np.asarray(self._custom_embed_fn(texts, is_query), dtype=np.float32)
            if vecs.ndim == 1:
                vecs = vecs.reshape(1, -1)
            if vecs.size > 0:
                faiss.normalize_L2(vecs)
            return vecs
        return self.client.embed_texts(texts, is_query=is_query)

    def _rebuild_faiss_index(self) -> None:
        if self.vectors is None or len(self.chunks) == 0 or self.vectors.shape[0] == 0:
            self.index = None
            self.dim = 0
            return
        self.dim = int(self.vectors.shape[1])
        idx = faiss.IndexFlatIP(self.dim)
        idx.add(self.vectors)
        self.index = idx

    def _save_to_disk(self) -> None:
        if self.index is not None and len(self.chunks) > 0:
            faiss.write_index(self.index, str(self.faiss_path))
            meta_payload = {
                "model": self.model_used or self.client.model,
                "dim": self.dim,
                "chunks": self.chunks,
            }
            self.chunks_path.write_text(json.dumps(meta_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            for p in (self.faiss_path, self.chunks_path):
                if p.exists():
                    try:
                        p.unlink()
                    except OSError:
                        pass

    def _load_from_disk(self) -> None:
        if not (self.faiss_path.exists() and self.chunks_path.exists()):
            return
        try:
            meta_payload = json.loads(self.chunks_path.read_text(encoding="utf-8"))
            idx = faiss.read_index(str(self.faiss_path))
            chunks = meta_payload.get("chunks", [])
            if idx.ntotal == len(chunks) and idx.ntotal > 0:
                self.index = idx
                self.dim = int(idx.d)
                self.model_used = str(meta_payload.get("model") or "")
                self.chunks = chunks
                self.vectors = np.vstack([idx.reconstruct(i) for i in range(idx.ntotal)]).astype(np.float32)
        except Exception as exc:
            self.last_error = f"load_failed: {exc}"
            self.index = None
            self.vectors = None
            self.chunks = []

    def get_status(self) -> dict[str, Any]:
        if self._custom_embed_fn is not None:
            server_info = {
                "available": True,
                "base_url": "in-memory-embed",
                "model": "custom-embed",
                "loaded": True,
            }
        else:
            server_info = self.client.health_check()
        doc_ids = {c["doc_id"] for c in self.chunks}
        return {
            **server_info,
            "indexed_chunks": len(self.chunks),
            "indexed_docs": len(doc_ids),
            "dimension": self.dim or server_info.get("dimension"),
            "index_ready": self.index is not None and len(self.chunks) > 0,
            "last_error": self.last_error,
        }

    def rebuild_all(self, chunk_items: list[dict[str, Any]]) -> dict[str, Any]:
        """Embed all document chunks in batches and rebuild the FAISS index."""
        if not chunk_items:
            with self._lock:
                self.chunks = []
                self.vectors = None
                self.index = None
                self.dim = 0
                self.last_error = ""
                self._save_to_disk()
            return {"ok": True, "indexed_chunks": 0, "indexed_docs": 0}

        texts = [item["embed_text"] for item in chunk_items]
        batch_size = 32
        all_vecs: list[np.ndarray] = []
        try:
            for start in range(0, len(texts), batch_size):
                batch = texts[start : start + batch_size]
                vecs = self._embed(batch, is_query=False)
                all_vecs.append(vecs)
            mat = np.vstack(all_vecs).astype(np.float32)
        except Exception as exc:
            self.last_error = str(exc)
            return {"ok": False, "error": str(exc), "indexed_chunks": len(self.chunks)}

        clean_chunks = [
            {
                "doc_id": item["doc_id"],
                "chunk_index": item["chunk_index"],
                "heading": item["heading"],
                "anchor": item["anchor"],
                "content": item["content"],
            }
            for item in chunk_items
        ]
        with self._lock:
            self.chunks = clean_chunks
            self.vectors = mat
            self.model_used = self.client.model
            self.last_error = ""
            self._rebuild_faiss_index()
            self._save_to_disk()

        doc_ids = {c["doc_id"] for c in clean_chunks}
        return {"ok": True, "indexed_chunks": len(clean_chunks), "indexed_docs": len(doc_ids), "dimension": self.dim}

    def upsert_doc_chunks(self, doc_id: str, chunk_items: list[dict[str, Any]]) -> bool:
        """Incrementally replace vectors for a single document. Returns False if server unreachable."""
        if not chunk_items:
            self.remove_doc(doc_id)
            return True

        texts = [item["embed_text"] for item in chunk_items]
        try:
            new_vecs = self._embed(texts, is_query=False)
        except Exception as exc:
            self.last_error = str(exc)
            return False

        new_chunks = [
            {
                "doc_id": item["doc_id"],
                "chunk_index": item["chunk_index"],
                "heading": item["heading"],
                "anchor": item["anchor"],
                "content": item["content"],
            }
            for item in chunk_items
        ]

        with self._lock:
            # If dimension changed (switched embedding model), drop old incompatible vectors
            if self.vectors is not None and self.vectors.shape[1] != new_vecs.shape[1]:
                keep_chunks: list[dict[str, Any]] = []
                keep_vecs: Optional[np.ndarray] = None
            else:
                keep_indices = [i for i, c in enumerate(self.chunks) if c["doc_id"] != doc_id]
                keep_chunks = [self.chunks[i] for i in keep_indices]
                keep_vecs = self.vectors[keep_indices] if (self.vectors is not None and keep_indices) else None

            self.chunks = keep_chunks + new_chunks
            self.vectors = np.vstack([keep_vecs, new_vecs]).astype(np.float32) if keep_vecs is not None else new_vecs
            self.model_used = self.client.model
            self.last_error = ""
            self._rebuild_faiss_index()
            self._save_to_disk()
        return True

    def remove_doc(self, doc_id: str) -> None:
        with self._lock:
            if not self.chunks:
                return
            keep_indices = [i for i, c in enumerate(self.chunks) if c["doc_id"] != doc_id]
            if len(keep_indices) == len(self.chunks):
                return
            self.chunks = [self.chunks[i] for i in keep_indices]
            self.vectors = self.vectors[keep_indices] if (self.vectors is not None and keep_indices) else None
            self._rebuild_faiss_index()
            self._save_to_disk()

    def search(
        self,
        query: str,
        top_k: int = 30,
        allowed_doc_ids: Optional[set[str]] = None,
    ) -> list[dict[str, Any]]:
        """Semantic search over indexed chunks. Returns empty list if offline or unindexed."""
        with self._lock:
            if self.index is None or not self.chunks:
                return []
            index_ref = self.index
            chunks_ref = list(self.chunks)

        try:
            q_vec = self._embed([query], is_query=True)
        except Exception as exc:
            self.last_error = str(exc)
            return []

        if q_vec.shape[1] != index_ref.d:
            self.last_error = f"Dimension mismatch: query={q_vec.shape[1]}, index={index_ref.d}"
            return []

        k = min(len(chunks_ref), max(top_k * 3, 40))
        scores, indices = index_ref.search(q_vec, k)

        results: list[dict[str, Any]] = []
        for score, idx in zip(scores[0], indices[0]):
            if idx < 0 or idx >= len(chunks_ref):
                continue
            ch = chunks_ref[idx]
            if allowed_doc_ids is not None and ch["doc_id"] not in allowed_doc_ids:
                continue
            results.append(
                {
                    **ch,
                    "semantic_score": round(float(score), 4),
                }
            )
            if len(results) >= top_k:
                break
        return results

    def doc_similarity_scores(self, doc_id: str) -> dict[str, float]:
        """Compute cosine similarity from doc_id's mean vector to all other docs."""
        with self._lock:
            if self.vectors is None or not self.chunks:
                return {}
            by_doc: dict[str, list[np.ndarray]] = {}
            for ch, vec in zip(self.chunks, self.vectors):
                by_doc.setdefault(ch["doc_id"], []).append(vec)

        if doc_id not in by_doc:
            return {}
        target_mean = np.mean(by_doc[doc_id], axis=0).astype(np.float32)
        norm = float(np.linalg.norm(target_mean))
        if norm > 0:
            target_mean /= norm

        out: dict[str, float] = {}
        for other_id, vecs in by_doc.items():
            if other_id == doc_id:
                continue
            other_mean = np.mean(vecs, axis=0).astype(np.float32)
            onorm = float(np.linalg.norm(other_mean))
            if onorm > 0:
                other_mean /= onorm
            sim = float(np.dot(target_mean, other_mean))
            if sim > 0.25:
                out[other_id] = round(sim, 4)
        return out
