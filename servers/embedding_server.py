"""常驻内存的 Qwen3-Embedding-0.6B-bf16 MLX 本地向量化服务（OpenAI /v1/embeddings 兼容）。

启动方式：
  .venv/bin/python -m servers.embedding_server --host 127.0.0.1 --port 8104 --preload

接口：
  GET  /health         — 服务与模型常驻状态、峰值统一内存
  POST /load           — 预加载模型到 Apple GPU 内存
  POST /unload         — 卸载模型释放统一内存
  GET  /v1/models      — OpenAI 兼容模型列表
  POST /v1/embeddings  — OpenAI 兼容向量接口（支持 dimensions 截断与可选 is_query 指令前缀）
  POST /similarity     — 查询-文档余弦相似度计算与排序接口
"""
from __future__ import annotations

import argparse
import base64
import gc
import struct
import threading
import time
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL_DIR = REPO_ROOT / "checkpoints" / "Qwen3-Embedding-0.6B-bf16"
DEFAULT_TASK_INSTRUCTION = "Given a web search query, retrieve relevant passages that answer the query"

app = FastAPI(title="Qwen3-Embedding MLX Resident Server", docs_url="/docs")

_lock = threading.Lock()
_model: Any = None
_tokenizer: Any = None
_model_path: str = str(DEFAULT_MODEL_DIR)
_model_id: str = DEFAULT_MODEL_DIR.name
_max_length: int = 2048
_loaded_at: float | None = None
_embedding_dim: int = 1024


def load_embedding_model(model_path: str | None = None) -> dict[str, Any]:
    global _model, _tokenizer, _model_path, _model_id, _loaded_at, _embedding_dim
    target = model_path or _model_path
    with _lock:
        if _model is not None and _model_path == target:
            return {
                "ok": True,
                "loaded": True,
                "model_id": _model_id,
                "model_path": _model_path,
                "dimension": _embedding_dim,
                "cached": True,
            }

        mp = Path(target).expanduser()
        if not mp.is_absolute():
            mp = (REPO_ROOT / mp).resolve()
        if not mp.exists():
            raise FileNotFoundError(f"Embedding 模型目录不存在: {mp}")

        t0 = time.perf_counter()
        from mlx_embeddings.utils import load

        model, tokenizer = load(str(mp))
        _model = model
        _tokenizer = tokenizer
        _model_path = str(mp)
        _model_id = mp.name
        _loaded_at = time.time()
        _embedding_dim = int(getattr(getattr(model, "config", None), "hidden_size", 1024))
        load_sec = round(time.perf_counter() - t0, 2)
        return {
            "ok": True,
            "loaded": True,
            "model_id": _model_id,
            "model_path": _model_path,
            "dimension": _embedding_dim,
            "cached": False,
            "load_sec": load_sec,
        }


def unload_embedding_model() -> dict[str, Any]:
    global _model, _tokenizer, _loaded_at
    with _lock:
        _model = None
        _tokenizer = None
        _loaded_at = None
        gc.collect()
        try:
            import mlx.core as mx

            mx.clear_cache()
        except Exception:
            pass
    return {"ok": True, "loaded": False}


def _format_query(text: str, instruction: str | None = None) -> str:
    task = (instruction or DEFAULT_TASK_INSTRUCTION).strip()
    return f"Instruct: {task}\nQuery:{text}"


def _encode_texts(
    texts: list[str],
    dimensions: int | None = None,
    max_length: int | None = None,
) -> tuple[list[list[float]], int]:
    """逐条执行 last-token pooling + L2 归一化，与官方 mlx-embeddings 参考实现完全一致。"""
    if _model is None or _tokenizer is None:
        load_embedding_model()

    import mlx.core as mx

    limit = max(16, min(32768, int(max_length or _max_length)))
    vectors: list[Any] = []
    total_tokens = 0

    with _lock:
        for text in texts:
            ids = _tokenizer(text, return_tensors="mlx", truncation=True, max_length=limit)
            input_ids = ids["input_ids"]
            attention_mask = ids["attention_mask"]
            total_tokens += int(input_ids.shape[-1])
            emb = _model(input_ids, attention_mask=attention_mask).text_embeds[0].astype(mx.float32)
            if dimensions is not None and 0 < dimensions < emb.shape[0]:
                emb = emb[:dimensions]
                norm = mx.sqrt(mx.sum(emb * emb)) + 1e-12
                emb = emb / norm
            vectors.append(emb)

        stacked = mx.stack(vectors)
        mx.eval(stacked)
        py_vecs = stacked.tolist()

    return py_vecs, total_tokens


@app.get("/health")
def health():
    peak_gb = 0.0
    if _model is not None:
        try:
            import mlx.core as mx

            peak_gb = round(mx.get_peak_memory() / (1024**3), 2)
        except Exception:
            pass
    return {
        "ok": True,
        "service": "qwen3-embedding-mlx",
        "loaded": _model is not None,
        "model_id": _model_id,
        "model_path": _model_path,
        "dimension": _embedding_dim,
        "max_length": _max_length,
        "peak_memory_gb": peak_gb,
        "loaded_at": _loaded_at,
    }


class LoadBody(BaseModel):
    model_path: str | None = None


@app.post("/load")
def api_load(body: LoadBody | None = None):
    try:
        return load_embedding_model(body.model_path if body else None)
    except Exception as exc:
        raise HTTPException(500, str(exc)) from exc


@app.post("/unload")
def api_unload():
    return unload_embedding_model()


@app.get("/v1/models")
def api_v1_models():
    return {
        "object": "list",
        "data": [
            {
                "id": _model_id,
                "object": "model",
                "created": int(_loaded_at or time.time()),
                "owned_by": "mlx-local",
            }
        ],
    }


class EmbeddingsRequest(BaseModel):
    model: str = DEFAULT_MODEL_DIR.name
    input: str | list[str]
    encoding_format: str = "float"
    dimensions: int | None = None
    user: str | None = None
    # 扩展参数：Qwen3-Embedding 查询模式自动拼接官方 Instruct 前缀
    is_query: bool = False
    instruction: str | None = None
    max_length: int | None = None


@app.post("/v1/embeddings")
def api_v1_embeddings(body: EmbeddingsRequest):
    raw_inputs = [body.input] if isinstance(body.input, str) else list(body.input)
    if not raw_inputs:
        raise HTTPException(400, "input 不能为空")

    texts = [
        _format_query(t, body.instruction) if body.is_query else t
        for t in raw_inputs
    ]

    try:
        vectors, total_tokens = _encode_texts(
            texts,
            dimensions=body.dimensions,
            max_length=body.max_length,
        )
    except Exception as exc:
        raise HTTPException(500, f"Embedding 推理失败: {exc}") from exc

    data_items = []
    for idx, vec in enumerate(vectors):
        if body.encoding_format == "base64":
            emb_val: Any = base64.b64encode(struct.pack(f"<{len(vec)}f", *vec)).decode("ascii")
        else:
            emb_val = vec
        data_items.append({"object": "embedding", "index": idx, "embedding": emb_val})

    return {
        "object": "list",
        "data": data_items,
        "model": _model_id,
        "usage": {
            "prompt_tokens": total_tokens,
            "total_tokens": total_tokens,
        },
    }


class SimilarityRequest(BaseModel):
    queries: list[str]
    documents: list[str]
    instruction: str | None = None
    dimensions: int | None = None


@app.post("/similarity")
def api_similarity(body: SimilarityRequest):
    if not body.queries or not body.documents:
        raise HTTPException(400, "queries 和 documents 均不能为空")

    t0 = time.perf_counter()
    q_texts = [_format_query(q, body.instruction) for q in body.queries]
    q_vecs, q_tok = _encode_texts(q_texts, dimensions=body.dimensions)
    d_vecs, d_tok = _encode_texts(body.documents, dimensions=body.dimensions)

    # 向量已做 L2 归一化，点积即余弦相似度
    scores: list[list[float]] = []
    ranked: list[list[dict[str, Any]]] = []
    for qi, qv in enumerate(q_vecs):
        row = [round(sum(a * b for a, b in zip(qv, dv)), 6) for dv in d_vecs]
        scores.append(row)
        order = sorted(range(len(row)), key=lambda i: row[i], reverse=True)
        ranked.append([
            {"doc_index": di, "score": row[di], "document": body.documents[di]}
            for di in order
        ])

    return {
        "ok": True,
        "model": _model_id,
        "scores": scores,
        "ranked": ranked,
        "usage": {"total_tokens": q_tok + d_tok},
        "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Qwen3-Embedding MLX Resident Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8104)
    parser.add_argument("--model", default=str(DEFAULT_MODEL_DIR), help="本地 Embedding checkpoint 路径")
    parser.add_argument("--max-length", type=int, default=2048, help="单条文本最大 token 截断长度（默认 2048）")
    parser.add_argument("--preload", action="store_true", help="启动时立即加载模型常驻内存")
    args = parser.parse_args()

    global _model_path, _max_length
    _model_path = args.model
    _max_length = args.max_length

    if args.preload:
        print(f"[Embedding] 正在预加载模型: {_model_path}")
        info = load_embedding_model(_model_path)
        print(f"[Embedding] 已常驻内存 ({info['model_id']}, dim={info['dimension']}, 耗时 {info.get('load_sec', 0)}s)")

    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
