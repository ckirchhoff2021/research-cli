"""AI 3D 霓虹桌球 FastAPI 服务（经典 8 球 / 9 球 / 星际桌球 / AI 创意花式摆球）。"""
from __future__ import annotations

import json
import math
import os
import random
import re
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

app = FastAPI(title="AI 3D Neon Billiards Studio")
STATIC_DIR = Path(__file__).resolve().parent / "static"

BALL_COLORS = [
    "#facc15", "#2563eb", "#ef4444", "#7c3aed", "#f97316",
    "#16a34a", "#dc2626", "#111827", "#eab308", "#3b82f6",
    "#f43f5e", "#a855f7", "#fb923c", "#22c55e", "#ec4899",
]


def _rack_8ball() -> dict[str, Any]:
    balls = []
    r = 0.34
    dx = r * 2.04
    dz = r * 1.78
    idx = 0
    for row in range(5):
        for col in range(row + 1):
            x = (col - row * 0.5) * dx
            z = -2.2 - row * dz
            balls.append({
                "pos": [round(x, 3), r + 0.02, round(z, 3)],
                "color": BALL_COLORS[idx % len(BALL_COLORS)],
                "is8": idx == 4,
            })
            idx += 1
    return {
        "id": "classic_8ball",
        "title": "🎱 经典 15 球开局",
        "description": "标准 15 球三角阵，大力开球体验满台撞击与火花！",
        "table_color": "#0d5c3b",
        "friction": 0.24,
        "cue_pos": [0, r + 0.02, 5.2],
        "balls": balls,
        "bumpers": [],
    }


def _rack_9ball() -> dict[str, Any]:
    r = 0.34
    dx = r * 2.05
    dz = r * 1.8
    rows = [1, 2, 3, 2, 1]
    balls = []
    idx = 0
    for r_i, cnt in enumerate(rows):
        for c in range(cnt):
            x = (c - (cnt - 1) * 0.5) * dx
            z = -1.6 - r_i * dz
            balls.append({
                "pos": [round(x, 3), r + 0.02, round(z, 3)],
                "color": "#facc15" if idx == 4 else BALL_COLORS[idx % len(BALL_COLORS)],
                "is8": idx == 4,
            })
            idx += 1
    return {
        "id": "diamond_9ball",
        "title": "💎 9 球菱形快打",
        "description": "9 球菱形阵，中心金色 9 号球，节奏超快！",
        "table_color": "#0e4d64",
        "friction": 0.22,
        "cue_pos": [0, r + 0.02, 5.2],
        "balls": balls,
        "bumpers": [],
    }


def _cyber_pinball_pool() -> dict[str, Any]:
    r = 0.34
    balls = []
    for i in range(10):
        ang = (i / 10) * math.pi * 2
        balls.append({
            "pos": [round(math.cos(ang) * 2.4, 2), r + 0.02, round(-1.5 + math.sin(ang) * 2.4, 2)],
            "color": BALL_COLORS[i % len(BALL_COLORS)],
            "is8": False,
        })
    return {
        "id": "cyber_pinball",
        "title": "🪩 赛博弹珠台球",
        "description": "台面加入 3 个高弹力霓虹保险杠，一杆打出连锁超级反弹！",
        "table_color": "#1e1b4b",
        "friction": 0.16,
        "cue_pos": [0, r + 0.02, 5.5],
        "balls": balls,
        "bumpers": [
            {"pos": [0, 0.42, -1.5], "radius": 0.65, "color": "#f43f5e"},
            {"pos": [-2.6, 0.42, 1.8], "radius": 0.52, "color": "#22d3ee"},
            {"pos": [2.6, 0.42, 1.8], "radius": 0.52, "color": "#facc15"},
        ],
    }


def _trick_shot() -> dict[str, Any]:
    r = 0.34
    balls = [
        {"pos": [-3.6, r + 0.02, -6.4], "color": "#f43f5e", "is8": False},
        {"pos": [3.6, r + 0.02, -6.4], "color": "#38bdf8", "is8": False},
        {"pos": [-3.8, r + 0.02, 0.0], "color": "#facc15", "is8": False},
        {"pos": [3.8, r + 0.02, 0.0], "color": "#34d399", "is8": False},
        {"pos": [0, r + 0.02, -2.5], "color": "#111827", "is8": True},
        {"pos": [-1.2, r + 0.02, -3.5], "color": "#a855f7", "is8": False},
        {"pos": [1.2, r + 0.02, -3.5], "color": "#fb923c", "is8": False},
    ]
    return {
        "id": "trick_shot",
        "title": "🎯 花式一杆清台",
        "description": "4 颗袋口绝杀球 + 中心花式阵，轻松爽感连进！",
        "table_color": "#064e3b",
        "friction": 0.22,
        "cue_pos": [0, r + 0.02, 4.6],
        "balls": balls,
        "bumpers": [],
    }


TABLES = [_rack_8ball(), _rack_9ball(), _cyber_pinball_pool(), _trick_shot()]

AI_TABLE_PROMPT = r"""你是 3D 花式桌球关卡设计师。台面范围 x∈[-4.1, 4.1], z∈[-7.2, 7.2]，6 个球袋位于四角(±4.4, ±7.5)与中袋(±4.5, 0)。
只输出一个合法 JSON 对象，不要 markdown 或多余文字：
{
  "title": "不超过14字中文标题",
  "description": "一句话说明玩法",
  "table_color": "#0d5c3b",
  "friction": 0.22,
  "cue_pos": [0, 0.36, 5.0],
  "balls": [{"pos": [x, 0.36, z], "color": "#f43f5e", "is8": false}],
  "bumpers": [{"pos": [x, 0.42, z], "radius": 0.55, "color": "#facc15"}]
}
要求：balls 数量 6~15 颗，坐标不重叠，bumpers 0~3 个。
"""


def _fallback_table(prompt: str) -> dict[str, Any]:
    r = 0.34
    balls = []
    for i in range(10):
        ang = (i / 10) * math.pi * 2
        rad = 1.6 + (i % 2) * 1.1
        balls.append({
            "pos": [round(math.cos(ang) * rad, 2), r + 0.02, round(-2.0 + math.sin(ang) * rad, 2)],
            "color": BALL_COLORS[i % len(BALL_COLORS)],
            "is8": i == 0,
        })
    bumpers = [{"pos": [0, 0.42, -2.0], "radius": 0.6, "color": "#f43f5e"}] if any(k in prompt for k in ["反弹", "弹珠", "赛博", "障碍"]) else []
    return {
        "id": f"ai_{random.randint(1000,9999)}",
        "title": f"🤖 AI · {prompt[:10]}",
        "description": f"根据「{prompt[:24]}」生成的花式桌球局",
        "table_color": "#1e1b4b" if "赛博" in prompt or "霓虹" in prompt else "#0d5c3b",
        "friction": 0.18,
        "cue_pos": [0, r + 0.02, 5.2],
        "balls": balls,
        "bumpers": bumpers,
    }


@app.get("/api/health")
def health():
    return {"ok": True, "studio": "billiards_studio"}


@app.get("/api/tables")
def get_tables():
    return {"tables": TABLES}


class AITableBody(BaseModel):
    prompt: str


@app.post("/api/ai/table")
def ai_table(body: AITableBody):
    prompt = (body.prompt or "").strip()
    if not prompt:
        raise HTTPException(400, "请输入花式桌球创意")
    try:
        from openai import OpenAI
        api_key = os.getenv("BRAIN_API_KEY") or os.getenv("ARK_API_KEY")
        base_url = os.getenv("BRAIN_API_URL") or os.getenv("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3")
        model = os.getenv("BRAIN_MODEL_NAME") or "doubao-pro-32k"
        if not api_key:
            raise RuntimeError("no key")
        client = OpenAI(api_key=api_key, base_url=base_url, timeout=45.0)
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": AI_TABLE_PROMPT},
                {"role": "user", "content": prompt},
            ],
            temperature=0.6,
            max_tokens=1400,
        )
        raw = (resp.choices[0].message.content or "").strip()
        raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.MULTILINE).strip()
        i, j = raw.find("{"), raw.rfind("}")
        tbl = json.loads(raw[i : j + 1])
        tbl["id"] = f"ai_{random.randint(1000,9999)}"
        return {"ok": True, "table": tbl, "source": "llm"}
    except Exception:  # noqa: BLE001
        return {"ok": True, "table": _fallback_table(prompt), "source": "fallback"}


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
