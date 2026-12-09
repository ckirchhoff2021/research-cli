"""English Studio FastAPI 服务：进阶拼读 / 记单词（闪卡+SRS+游戏）/ AI 记忆法 / 静态资源。"""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import ai

app = FastAPI(title="English Studio API", docs_url="/api/docs")
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@app.middleware("http")
async def _no_cache_html(request, call_next):
    resp = await call_next(request)
    if request.url.path == "/" or request.url.path.endswith((".html", ".js", ".css")):
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@app.get("/api/health")
def health():
    return {"ok": True}


class WordBody(BaseModel):
    word: str


@app.post("/api/mnemonic")
def mnemonic(body: WordBody):
    word = body.word.strip()
    if not word or len(word) > 40:
        raise HTTPException(400, "单词不合法")
    try:
        return {"ok": True, "data": ai.mnemonic(word)}
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"AI 记忆法生成失败：{e}") from e


class StoryBody(BaseModel):
    words: list[str]
    level: str = "A1"


@app.post("/api/story")
def story(body: StoryBody):
    try:
        return {"ok": True, "data": ai.mini_story(body.words, body.level)}
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"AI 故事生成失败：{e}") from e


class QuizBody(BaseModel):
    words: list[str]


@app.post("/api/quiz")
def quiz(body: QuizBody):
    try:
        return {"ok": True, "data": ai.quiz(body.words)}
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"AI 测验生成失败：{e}") from e


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
