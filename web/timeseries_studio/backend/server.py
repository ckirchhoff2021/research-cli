"""TimesFM Studio FastAPI 服务。

职责：
1. 提供静态前端；
2. 代理本地 TimesFM-3 (MLX) 服务（默认 127.0.0.1:8000），统一绕过系统代理、做参数校验；
3. 转发「文本描述 -> 序列公式」的 AI 请求。
"""
from __future__ import annotations

import json
import math
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import ai

app = FastAPI(title="TimesFM Studio API", docs_url="/api/docs")
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

UPSTREAM = os.getenv("TIMESFM_URL", "http://127.0.0.1:8000").rstrip("/")
MODEL = os.getenv("TIMESFM_MODEL", "timesfm3-mlx")


@app.middleware("http")
async def _no_cache_html(request, call_next):
    resp = await call_next(request)
    if request.url.path == "/" or request.url.path.endswith((".html", ".js", ".css")):
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


def _upstream(path: str, payload: dict | None = None, timeout: float = 300.0):
    """调用 TimesFM 服务；显式绕过系统代理（本机 TUN 代理场景）。"""
    url = f"{UPSTREAM}{path}"
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="ignore")[:600]
        raise HTTPException(502, f"TimesFM 返回错误 {e.code}：{detail}") from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"无法连接 TimesFM 服务（{url}）：{e}") from e


@app.get("/api/health")
def health():
    """Studio 自身始终可用；upstream 字段反映 TimesFM 服务状态。"""
    t0 = time.time()
    try:
        h = _upstream(f"/{MODEL}/health", timeout=6)
        return {"ok": True, "upstream": {"online": True, "latency_ms": int((time.time() - t0) * 1000), **h}}
    except HTTPException as e:
        return {"ok": True, "upstream": {"online": False, "detail": e.detail}}


class ForecastBody(BaseModel):
    series: list[list[float]]
    horizon: int = Field(default=14, ge=1, le=1024)
    return_quantiles: bool = True


@app.post("/api/forecast")
def forecast(body: ForecastBody):
    if not body.series:
        raise HTTPException(400, "至少需要一条序列")
    clean: list[list[float]] = []
    for i, s in enumerate(body.series):
        if len(s) < 2:
            raise HTTPException(400, f"第 {i + 1} 条序列点数太少（至少 2 个点）")
        vals = []
        for x in s:
            if not math.isfinite(x):
                raise HTTPException(400, f"第 {i + 1} 条序列包含 NaN 或无穷值，请先清洗数据")
            vals.append(float(x))
        clean.append(vals)

    payload = {"series_list": clean, "horizon": body.horizon, "return_quantiles": body.return_quantiles}
    t0 = time.time()
    r = _upstream(f"/{MODEL}/predict_batch", payload)
    elapsed = round((time.time() - t0) * 1000)
    results = r.get("results")
    if not isinstance(results, list) or len(results) != len(clean):
        raise HTTPException(502, "TimesFM 返回结果数量与请求不一致")
    return {"ok": True, "elapsed_ms": elapsed, "model": r.get("model", MODEL), "results": results}


class GenerateBody(BaseModel):
    prompt: str


@app.post("/api/generate")
def generate(body: GenerateBody):
    prompt = body.prompt.strip()
    if len(prompt) < 4:
        raise HTTPException(400, "描述太短了，多说一点，例如「有上升趋势和 7 天周期的日销量」")
    if len(prompt) > 600:
        raise HTTPException(400, "描述请控制在 600 字以内")
    try:
        return {"ok": True, "data": ai.generate_series(prompt)}
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"AI 生成失败：{e}") from e


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
