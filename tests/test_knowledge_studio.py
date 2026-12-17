"""Tests for Knowledge Studio (structured storage, FTS5 recall, backlinks, snapshots, API)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from web.knowledge_studio.backend.models import (
    DocMeta,
    extract_headings,
    extract_wikilinks,
    parse_markdown_file,
    render_markdown_file,
)
from web.knowledge_studio.backend.server import create_app


def test_frontmatter_roundtrip_and_helpers():
    meta = DocMeta(
        id="kb_test_01",
        title="SQLite 全文检索笔记",
        type="research",
        category="01_技术与工程",
        tags=["SQLite", "FTS5"],
        status="evergreen",
        summary="无 Embedding 本地精准召回方案",
        source="https://www.sqlite.org/fts5.html",
        custom_fields={"优先级": "P0", "评分": 5},
    )
    body = "## 原理\n\n使用 BM25 算法。\n\n## 关联\n\n参考 [[常青笔记写作原则]]。"
    raw = render_markdown_file(meta, body)
    parsed_meta, parsed_body = parse_markdown_file(raw, "fallback", "fallback", "fallback")

    assert parsed_meta.id == "kb_test_01"
    assert parsed_meta.title == "SQLite 全文检索笔记"
    assert parsed_meta.tags == ["SQLite", "FTS5"]
    assert parsed_meta.custom_fields["优先级"] == "P0"
    assert parsed_meta.custom_fields["评分"] == 5
    assert parsed_body == body
    assert extract_wikilinks(parsed_body) == ["常青笔记写作原则"]
    headings = extract_headings(parsed_body)
    assert [h.text for h in headings] == ["原理", "关联"]


def test_full_api_crud_recall_backlinks_and_versions(tmp_path: Path):
    app = create_app(kb_root=tmp_path / "kb", seed_if_empty=True)
    client = TestClient(app)

    # 1. Health & starter seed check
    health = client.get("/api/health").json()
    assert health["status"] == "ok"
    assert health["total_docs"] == 3
    assert health["retrieval_engine"] == "sqlite-fts5-bm25-cjk"

    # 2. Create a structured doc linking to an existing starter doc
    create_resp = client.post(
        "/api/docs",
        json={
            "title": "个人财务复盘框架",
            "type": "decision",
            "category": "03_调研与决策",
            "tags": ["财务", "复盘", "知识管理"],
            "status": "active",
            "summary": "季度资产配置与现金流复盘清单",
            "source": "年度复盘",
            "content": "## 现金流指标\n\n重点跟踪自由现金流和应急储备金。\n\n## 延伸阅读\n\n参考 [[常青笔记写作原则]]。",
            "custom_fields": {"周期": "季度"},
        },
    )
    assert create_resp.status_code == 200
    created = create_resp.json()
    doc_id = created["id"]
    assert created["custom_fields"]["周期"] == "季度"
    assert len(created["resolved_outlinks"]) == 1
    assert created["resolved_outlinks"][0]["title"] == "常青笔记写作原则"

    # Check backlink on target doc
    target_detail = client.get(f"/api/docs/{created['resolved_outlinks'][0]['id']}").json()
    assert any(b["id"] == doc_id for b in target_detail["backlinks"])

    # 3. FTS5 Chinese chunk recall without embeddings
    recall = client.post("/api/recall", json={"query": "自由现金流", "top_k": 5}).json()
    assert recall["total"] >= 1
    top_hit = recall["hits"][0]
    assert top_hit["doc_id"] == doc_id
    assert top_hit["heading"] == "现金流指标"
    assert "自由现金流" in top_hit["snippet"]

    # Structured filter + recall
    filtered = client.post(
        "/api/recall",
        json={"query": "BM25", "category": "03_调研与决策", "type": "research"},
    ).json()
    assert filtered["total"] >= 1
    assert filtered["hits"][0]["title"] == "本地无Embedding精准召回架构"

    # 4. Update doc (triggers snapshot + category move + reindex)
    upd = client.put(
        f"/api/docs/{doc_id}",
        json={
            "title": "个人财务复盘框架 v2",
            "category": "04_灵感与随想",
            "content": "## 现金流指标\n\n新增储蓄率目标 40%。",
        },
    ).json()
    assert upd["title"] == "个人财务复盘框架 v2"
    assert upd["category"] == "04_灵感与随想"
    assert "04_灵感与随想" in upd["rel_path"]

    # Recall reflects updated content immediately
    recall_v2 = client.get("/api/search", params={"q": "储蓄率目标"}).json()
    assert recall_v2["total"] >= 1
    assert recall_v2["hits"][0]["doc_id"] == doc_id

    # 5. Version snapshot & restore
    versions = client.get(f"/api/docs/{doc_id}/versions").json()["items"]
    assert len(versions) >= 1
    ver_id = versions[0]["version_id"]
    restored = client.post(f"/api/docs/{doc_id}/restore/{ver_id}").json()
    assert restored["title"] == "个人财务复盘框架"
    assert "自由现金流" in restored["content"]

    # 6. Related docs (zero-embedding)
    related = client.get(f"/api/docs/{doc_id}/related").json()["items"]
    assert len(related) >= 1

    # 7. Import raw markdown & reindex
    imp = client.post(
        "/api/import/markdown",
        json={
            "filename": "docker_tips.md",
            "raw_markdown": "# Docker 常用排障命令\n\n使用 `docker logs --tail 100` 快速定位容器异常。",
            "category": "01_技术与工程",
        },
    ).json()
    assert imp["title"] == "Docker 常用排障命令"
    reidx = client.post("/api/reindex").json()
    assert reidx["reindexed"] == 5

    # 8. Delete doc
    del_resp = client.delete(f"/api/docs/{doc_id}").json()
    assert del_resp["deleted"] is True
    assert client.get(f"/api/docs/{doc_id}").status_code == 404


def test_embedding_faiss_hybrid_recall_and_persistence(tmp_path: Path):
    import numpy as np

    # Deterministic 4-dim semantic mock: maps domain concepts to orthogonal axes
    def mock_embed(texts: list[str], is_query: bool) -> np.ndarray:
        vecs = []
        for t in texts:
            v = np.array([0.05, 0.05, 0.05, 0.05], dtype=np.float32)
            if any(k in t for k in ("苹果", "MLX", "Apple Silicon", "统一内存", "GPU")):
                v[0] += 1.0
            if any(k in t for k in ("财务", "投资", "资产", "复利", "现金流")):
                v[1] += 1.0
            if any(k in t for k in ("SQLite", "FTS5", "BM25", "检索", "召回")):
                v[2] += 1.0
            if any(k in t for k in ("笔记", "写作", "知识管理", "常青")):
                v[3] += 1.0
            vecs.append(v)
        return np.vstack(vecs)

    kb_dir = tmp_path / "kb_vec"
    app = create_app(kb_root=kb_dir, seed_if_empty=True, embed_fn=mock_embed, auto_embed_on_init=True)
    client = TestClient(app)

    # Create a doc about Apple Silicon MLX (no mention of "苹果")
    created = client.post(
        "/api/docs",
        json={
            "title": "MLX 本地推理实践",
            "type": "research",
            "category": "01_技术与工程",
            "tags": ["MLX", "GPU"],
            "summary": "利用 Apple Silicon 统一内存运行大模型",
            "content": "## 核心优势\n\nApple Silicon 的统一内存架构让 GPU 推理零拷贝。",
        },
    ).json()
    mlx_id = created["id"]

    # Health shows hybrid engine & ready vector index
    health = client.get("/api/health").json()
    assert health["retrieval_engine"] == "hybrid-fts5-faiss-rrf"
    assert health["embedding"]["index_ready"] is True
    assert health["embedding"]["indexed_docs"] == 4

    # Pure semantic query with ZERO keyword overlap ("苹果") recalls MLX doc #1!
    sem_res = client.post("/api/recall", json={"query": "苹果", "mode": "semantic", "top_k": 3}).json()
    assert sem_res["used_semantic"] is True
    assert sem_res["hits"][0]["doc_id"] == mlx_id
    assert sem_res["hits"][0]["semantic_score"] > 0.9

    # Hybrid RRF recall combines FTS5 + FAISS
    hyb_res = client.post("/api/recall", json={"query": "MLX 苹果", "mode": "hybrid", "top_k": 3}).json()
    assert hyb_res["used_semantic"] is True
    assert hyb_res["hits"][0]["doc_id"] == mlx_id
    assert hyb_res["hits"][0]["recall_source"] == "hybrid"

    # Persistence check: reload a fresh app without auto_embed_on_init -> FAISS loads from disk
    assert (kb_dir / ".kb" / "vectors.faiss").exists()
    app2 = create_app(kb_root=kb_dir, seed_if_empty=False, embed_fn=mock_embed, auto_embed_on_init=False)
    client2 = TestClient(app2)
    status2 = client2.get("/api/embedding/status").json()
    assert status2["index_ready"] is True
    assert status2["indexed_docs"] == 4

    # Deleting doc removes it from vector index
    client2.delete(f"/api/docs/{mlx_id}")
    status3 = client2.get("/api/embedding/status").json()
    assert status3["indexed_docs"] == 3

