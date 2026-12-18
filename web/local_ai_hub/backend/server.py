"""LocalMind — Apple Silicon 全栈本地 AI 工作台 FastAPI 后端。

聚合能力：
1. 硬件与统一内存监控 + 全栈本地 MLX 引擎（Qwen3.5 / SenseVoice / CosyVoice）一键托管；
2. 100% 离线个人知识库 RAG（自动索引 outputs/ 笔记与报告 + 支持上传新文档 + 溯源引用 + 语音朗读）；
3. 本地微调数据集可视化浏览（outputs/26_本地模型微调数据集）+ 一键沉淀高质量问答到 SFT 语料；
4. 本地模型实测压测与思维链可视化（TTFT 首字延迟、生成速率 tok/s）。
"""
from __future__ import annotations

import json
import re
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from web.voice_companion.backend.engine_manager import (
    ALL_ENGINES,
    build_qwen_args,
    embedding_engine,
    get_available_qwen_models,
    llm_engine,
    stt_engine,
    tts_engine,
)

HUB_ENGINES = {
    "llm": llm_engine,
    "embedding": embedding_engine,
    "stt": stt_engine,
    "tts": tts_engine,
}
from .rag import CUSTOM_KB_DIR, kb
from .sysmon import get_system_metrics

REPO_ROOT = Path(__file__).resolve().parents[3]
WORKSPACE = REPO_ROOT / "outputs" / "28_本地全栈AI"
AUDIO_DIR = WORKSPACE / "audio"
CURATED_SFT_FILE = WORKSPACE / "curated_sft.jsonl"
DATASET_DIR = REPO_ROOT / "outputs" / "26_本地模型微调数据集"
CHECKPOINTS_DIR = REPO_ROOT / "checkpoints"
VOICE_LAB_DIR = REPO_ROOT / "outputs" / "25_语音实验室"
VOICES_META = VOICE_LAB_DIR / "voices.json"
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

for _d in (WORKSPACE, AUDIO_DIR, CUSTOM_KB_DIR):
    _d.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="LocalMind Full-Stack Local AI Hub", docs_url="/api/docs")


@app.middleware("http")
async def _no_cache_static(request, call_next):
    resp = await call_next(request)
    p = request.url.path
    if p == "/" or p.endswith((".html", ".js", ".css")):
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


def _local_httpx(timeout: float = 180.0) -> httpx.Client:
    return httpx.Client(trust_env=False, timeout=timeout)


def _probe_port(port: int) -> bool:
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/", method="GET")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=0.35):
            return True
    except Exception:
        return False


def _detect_qwen_model_id() -> str:
    try:
        with _local_httpx(timeout=4.0) as client:
            r = client.get(f"{llm_engine.base_url}/v1/models")
            if r.status_code == 200:
                models = (r.json().get("data") or [])
                if models and isinstance(models[0], dict) and models[0].get("id"):
                    return str(models[0]["id"])
    except Exception:
        pass
    return "default"


def _list_checkpoints() -> list[dict[str, Any]]:
    if not CHECKPOINTS_DIR.exists():
        return []
    out = []
    for p in sorted(CHECKPOINTS_DIR.iterdir()):
        if not p.is_dir() or p.name.startswith("."):
            continue
        size_bytes = sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
        out.append({
            "name": p.name,
            "size_gb": round(size_bytes / (1024**3), 2),
        })
    return out


def _list_voices() -> list[dict[str, Any]]:
    if not VOICES_META.exists():
        return []
    try:
        raw = json.loads(VOICES_META.read_text(encoding="utf-8"))
    except Exception:
        return []
    res = []
    for v in raw if isinstance(raw, list) else []:
        rel = v.get("audio_rel", "")
        full = VOICE_LAB_DIR / rel if rel else None
        if full and full.exists():
            item = dict(v)
            item["abs_path"] = str(full)
            res.append(item)
    return res


def _split_think(text: str) -> tuple[str, str]:
    m = re.search(r"<think>([\s\S]*?)</think>", text or "", flags=re.IGNORECASE)
    if not m:
        return "", (text or "").strip()
    thinking = m.group(1).strip()
    answer = re.sub(r"<think>[\s\S]*?</think>", "", text or "", flags=re.IGNORECASE).strip()
    return thinking, answer


def _count_jsonl(path: Path) -> int:
    if not path.exists():
        return 0
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as f:
            return sum(1 for line in f if line.strip())
    except Exception:
        return 0


def _dataset_overview() -> dict[str, Any]:
    files = []
    for name, label in (
        ("train.jsonl", "训练集 (train)"),
        ("valid.jsonl", "验证集 (valid)"),
        ("test.jsonl", "测试集 (test)"),
        ("golden_eval.jsonl", "黄金评测集 (golden_eval)"),
    ):
        p = DATASET_DIR / name
        if p.exists():
            files.append({
                "key": name,
                "label": label,
                "count": _count_jsonl(p),
                "size_kb": round(p.stat().st_size / 1024, 1),
            })
    curated_count = _count_jsonl(CURATED_SFT_FILE)
    if curated_count > 0 or CURATED_SFT_FILE.exists():
        files.append({
            "key": "curated_sft.jsonl",
            "label": "本工坊沉淀语料 (curated_sft)",
            "count": curated_count,
            "size_kb": round(CURATED_SFT_FILE.stat().st_size / 1024, 1) if CURATED_SFT_FILE.exists() else 0.0,
        })
    return {"files": files, "total_samples": sum(x["count"] for x in files)}


# 启动时建立一次知识库索引
kb.rebuild()


# ── 1. 总览与系统监控 ──
@app.get("/api/overview")
def api_overview():
    apps = [
        {"name": "EchoMate 语音伙伴", "icon": "🎙️", "port": 8908, "url": "http://127.0.0.1:8908", "cmd": "bash web/voice_companion/run_studio.sh"},
        {"name": "Media Lab 多媒体中枢", "icon": "✦", "port": 8888, "url": "http://127.0.0.1:8888", "cmd": "bash web/media_lab/run_lab.sh"},
        {"name": "Speech 语音实验室", "icon": "🗣️", "port": 8907, "url": "http://127.0.0.1:8907", "cmd": "bash web/speech_studio/run_studio.sh"},
        {"name": "TimeSeries 时序工坊", "icon": "📈", "port": 8905, "url": "http://127.0.0.1:8905", "cmd": "bash web/timeseries_studio/run_studio.sh"},
    ]
    for item in apps:
        item["online"] = _probe_port(item["port"])

    return {
        "ok": True,
        "system": get_system_metrics(),
        "engines": {k: svc.status() for k, svc in HUB_ENGINES.items()},
        "qwen_models": get_available_qwen_models(),
        "checkpoints": _list_checkpoints(),
        "voices": _list_voices(),
        "kb": {
            "doc_count": len(kb.docs),
            "chunk_count": len(kb.chunks),
            "indexed_at": kb.indexed_at,
        },
        "datasets": _dataset_overview(),
        "apps": apps,
    }


# ── 2. 引擎启停控制 ──
class EngineStartBody(BaseModel):
    qwen_model: str = "4b"
    qwen_backend: str = "auto"
    thinking: bool = False
    tts_model: str = "cosyvoice3"


@app.post("/api/engines/{key}/start")
def api_engine_start(key: str, body: EngineStartBody | None = None):
    if key not in HUB_ENGINES:
        raise HTTPException(404, f"未知引擎: {key}")
    cfg = body or EngineStartBody()
    extra = None
    if key == "llm":
        extra = build_qwen_args(cfg.qwen_model, cfg.qwen_backend, cfg.thinking)
    elif key == "tts":
        extra = ["--preload", cfg.tts_model or "cosyvoice3"]
    try:
        st = HUB_ENGINES[key].start(extra_args=extra)
    except Exception as exc:
        raise HTTPException(500, str(exc)) from exc
    return {"ok": True, "engine": st}


@app.post("/api/engines/{key}/stop")
def api_engine_stop(key: str):
    if key not in HUB_ENGINES:
        raise HTTPException(404, f"未知引擎: {key}")
    return {"ok": True, "engine": HUB_ENGINES[key].stop()}


@app.post("/api/engines/start_all")
def api_engines_start_all(body: EngineStartBody | None = None):
    cfg = body or EngineStartBody()
    res = {}
    for key, svc in HUB_ENGINES.items():
        extra = None
        if key == "llm":
            extra = build_qwen_args(cfg.qwen_model, cfg.qwen_backend, cfg.thinking)
        elif key == "tts":
            extra = ["--preload", cfg.tts_model or "cosyvoice3"]
        res[key] = svc.start(extra_args=extra)
    return {"ok": True, "engines": res}


@app.post("/api/engines/stop_all")
def api_engines_stop_all():
    return {"ok": True, "engines": {k: svc.stop() for k, svc in HUB_ENGINES.items()}}


# ── 3. 本地离线知识库 RAG ──
@app.get("/api/kb/docs")
def api_kb_docs():
    return {"ok": True, "docs": kb.docs, "chunk_count": len(kb.chunks)}


@app.post("/api/kb/reindex")
def api_kb_reindex():
    return kb.rebuild()


@app.post("/api/kb/upload")
async def api_kb_upload(
    file: UploadFile | None = File(None),
    title: str = Form(""),
    content: str = Form(""),
):
    if file is not None:
        raw = await file.read()
        if not raw:
            raise HTTPException(400, "上传文件为空")
        fname = Path(file.filename or "note.md").name
        if not fname.lower().endswith((".md", ".txt")):
            fname += ".txt"
        dest = CUSTOM_KB_DIR / fname
        dest.write_bytes(raw)
    elif content.strip():
        safe = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", (title.strip() or "随手记")).strip("_")[:32] or "note"
        dest = CUSTOM_KB_DIR / f"{safe}_{time.strftime('%m%d_%H%M')}.md"
        dest.write_text(f"# {title.strip() or safe}\n\n{content.strip()}\n", encoding="utf-8")
    else:
        raise HTTPException(400, "请上传 .md/.txt 文件或输入笔记正文")

    stats = kb.rebuild()
    return {"ok": True, "file": dest.name, "stats": stats}


@app.delete("/api/kb/docs/{filename}")
def api_kb_delete(filename: str):
    safe = Path(filename).name
    target = CUSTOM_KB_DIR / safe
    if not target.exists():
        raise HTTPException(404, "仅支持删除「自建知识库」中上传的文档")
    target.unlink()
    return kb.rebuild()


class KBAskBody(BaseModel):
    question: str
    top_k: int = 5
    category: str = ""
    temperature: float = 0.5
    max_tokens: int = 768


@app.post("/api/kb/ask")
def api_kb_ask(body: KBAskBody):
    q = body.question.strip()
    if not q:
        raise HTTPException(400, "问题不能为空")

    t_ret = time.time()
    hits = kb.search(q, top_k=body.top_k, category=body.category)
    retrieve_ms = round((time.time() - t_ret) * 1000, 1)

    if not llm_engine.probe_health(timeout=1.0)["reachable"]:
        return {
            "ok": True,
            "llm_online": False,
            "answer": "当前本地 Qwen3.5 大模型尚未启动，以下为你直接返回离线知识库检索到的最相关片段。点击顶部「启动 Qwen3.5」即可自动生成带溯源引用的综合回答。",
            "thinking": "",
            "citations": hits,
            "telemetry": {"retrieve_ms": retrieve_ms, "llm_sec": 0, "tok_per_sec": 0},
        }

    context_blocks = []
    for i, h in enumerate(hits, 1):
        context_blocks.append(f"[参考{i}] 文档：《{h['title']}》 | 章节：{h['section']}\n{h['text']}")
    context_text = "\n\n".join(context_blocks) if context_blocks else "（知识库中未检索到直接匹配的片段）"

    sys_prompt = (
        "你是运行在用户 Mac 本地的全栈个人知识库助手 LocalMind。\n"
        "请优先基于下方【本地知识库参考片段】准确、有条理地回答用户问题，并在关键论点后用 [参考1]、[参考2] 标注出处。\n"
        "如果参考片段不足以覆盖问题，请明确说明哪些来自本地知识库、哪些是你的通用补充。"
    )
    user_prompt = f"【本地知识库参考片段】\n{context_text}\n\n【用户问题】\n{q}"

    model_id = _detect_qwen_model_id()
    t_llm = time.time()
    try:
        with _local_httpx(timeout=150.0) as client:
            r = client.post(
                f"{llm_engine.base_url}/v1/chat/completions",
                json={
                    "model": model_id,
                    "messages": [
                        {"role": "system", "content": sys_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    "temperature": float(body.temperature),
                    "max_tokens": int(body.max_tokens),
                },
            )
            if r.status_code >= 400:
                raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
            data = r.json()
    except Exception as exc:
        raise HTTPException(502, f"Qwen3.5 推理失败: {exc}") from exc

    llm_sec = round(time.time() - t_llm, 2)
    raw_content = data.get("choices", [{}])[0].get("message", {}).get("content", "")
    thinking, answer = _split_think(raw_content)
    comp_tokens = (data.get("usage") or {}).get("completion_tokens") or max(1, len(raw_content) // 2)
    tok_per_sec = round(comp_tokens / max(llm_sec, 0.05), 1)

    return {
        "ok": True,
        "llm_online": True,
        "model": model_id,
        "answer": answer,
        "thinking": thinking,
        "citations": hits,
        "telemetry": {
            "retrieve_ms": retrieve_ms,
            "llm_sec": llm_sec,
            "completion_tokens": comp_tokens,
            "tok_per_sec": tok_per_sec,
        },
    }


# ── 4. 本地模型实测压测（带真实首字延迟 TTFT + tok/s） ──
class BenchmarkBody(BaseModel):
    prompt: str
    system_prompt: str = "你是一个专业、简洁、逻辑清晰的本地 AI 助手。"
    temperature: float = 0.7
    max_tokens: int = 512


@app.post("/api/benchmark/run")
def api_benchmark_run(body: BenchmarkBody):
    if not llm_engine.probe_health(timeout=1.0)["reachable"]:
        raise HTTPException(503, "请先启动本地 Qwen3.5 引擎后再进行实测")

    model_id = _detect_qwen_model_id()
    t0 = time.time()
    first_token_at: float | None = None
    chunks: list[str] = []
    chunk_count = 0

    try:
        with _local_httpx(timeout=150.0) as client:
            with client.stream(
                "POST",
                f"{llm_engine.base_url}/v1/chat/completions",
                json={
                    "model": model_id,
                    "messages": [
                        {"role": "system", "content": body.system_prompt},
                        {"role": "user", "content": body.prompt},
                    ],
                    "temperature": float(body.temperature),
                    "max_tokens": int(body.max_tokens),
                    "stream": True,
                },
            ) as resp:
                if resp.status_code >= 400:
                    raise RuntimeError(f"HTTP {resp.status_code}: {resp.read().decode('utf-8', 'ignore')[:300]}")
                for line in resp.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        obj = json.loads(payload)
                        delta = (obj.get("choices") or [{}])[0].get("delta", {})
                        piece = delta.get("content") or delta.get("reasoning_content") or ""
                        if piece:
                            if first_token_at is None:
                                first_token_at = time.time()
                            chunks.append(piece)
                            chunk_count += 1
                    except Exception:
                        continue
    except Exception as exc:
        raise HTTPException(502, f"压测请求失败: {exc}") from exc

    total_sec = round(time.time() - t0, 2)
    ttft_ms = round(((first_token_at or time.time()) - t0) * 1000, 1)
    full_text = "".join(chunks)
    thinking, answer = _split_think(full_text)
    gen_sec = max(0.05, total_sec - (ttft_ms / 1000.0))
    est_tokens = max(chunk_count, len(full_text) // 2)
    tok_per_sec = round(est_tokens / gen_sec, 1)

    return {
        "ok": True,
        "model": model_id,
        "answer": answer,
        "thinking": thinking,
        "metrics": {
            "ttft_ms": ttft_ms,
            "total_sec": total_sec,
            "est_tokens": est_tokens,
            "tok_per_sec": tok_per_sec,
            "chars": len(answer),
        },
    }


# ── 5. 本地微调数据集浏览 & 沉淀 SFT 语料 ──
@app.get("/api/datasets/{filename}")
def api_dataset_samples(filename: str, offset: int = 0, limit: int = 20, q: str = ""):
    safe = Path(filename).name
    target = CURATED_SFT_FILE if safe == "curated_sft.jsonl" else (DATASET_DIR / safe)
    if not target.exists():
        raise HTTPException(404, f"数据集文件不存在: {safe}")

    kw = q.strip().lower()
    matched = []
    with target.open("r", encoding="utf-8", errors="ignore") as f:
        for idx, line in enumerate(f):
            line = line.strip()
            if not line:
                continue
            if kw and kw not in line.lower():
                continue
            try:
                obj = json.loads(line)
            except Exception:
                obj = {"raw": line}
            matched.append({"index": idx + 1, "data": obj})

    total = len(matched)
    page = matched[offset : offset + max(1, min(50, limit))]
    return {"ok": True, "file": safe, "total": total, "offset": offset, "items": page}


class AppendSFTBody(BaseModel):
    user: str
    assistant: str
    system: str = "你是用户的全栈本地 AI 助手。"


@app.post("/api/datasets/append")
def api_dataset_append(body: AppendSFTBody):
    u = body.user.strip()
    a = body.assistant.strip()
    if not u or not a:
        raise HTTPException(400, "问题和回答不能为空")
    record = {
        "messages": [
            {"role": "system", "content": body.system.strip()},
            {"role": "user", "content": u},
            {"role": "assistant", "content": a},
        ]
    }
    with CURATED_SFT_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return {"ok": True, "count": _count_jsonl(CURATED_SFT_FILE), "path": str(CURATED_SFT_FILE)}


# ── 6. 一键用本地复刻音色朗读回答 ──
class SpeakBody(BaseModel):
    text: str
    voice_id: str = ""


@app.post("/api/speak")
def api_speak(body: SpeakBody):
    clean = re.sub(r"\[参考\d+\]", "", body.text or "")
    clean = re.sub(r"[*_`#>~]+", "", clean).strip()
    if not clean:
        raise HTTPException(400, "朗读内容为空")
    if not tts_engine.probe_health(timeout=0.8)["reachable"]:
        raise HTTPException(503, "CosyVoice 语音引擎未启动，请先在总控台启动")

    voices = _list_voices()
    voice = next((v for v in voices if v.get("id") == body.voice_id), None) or (voices[0] if voices else None)
    if not voice:
        raise HTTPException(400, "音色库为空，请先在 EchoMate 或 Speech Studio 中录制一个音色")

    fname = f"kb_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.wav"
    out_path = AUDIO_DIR / fname
    with _local_httpx(timeout=180.0) as client:
        r = client.post(
            f"{tts_engine.base_url}/synthesize",
            json={
                "model": "cosyvoice3",
                "text": clean[:450],
                "ref_audio": voice["abs_path"],
                "ref_text": voice.get("ref_text", ""),
                "output_path": str(out_path),
                "speed": 1.02,
                "lang_code": "zh",
            },
        )
        if r.status_code >= 400:
            raise HTTPException(500, f"语音合成失败: {r.text}")
        res = r.json()
    return {"ok": True, "audio_url": f"/media/audio/{fname}", "elapsed_sec": res.get("elapsed_sec", 0)}


app.mount("/media", StaticFiles(directory=str(WORKSPACE)), name="media")
if STATIC_DIR.exists():
    app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
