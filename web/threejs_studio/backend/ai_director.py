"""AI 3D 场景与物理导演：把自然语言转成 3D 物理场景 JSON 或实时物理指令。"""
from __future__ import annotations

import json
import math
import os
import random
import re
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[3] / ".env")

VALID_SHAPES = {"box", "sphere", "cylinder", "cone", "torus", "octahedron"}
VALID_MATERIALS = {"matte", "metal", "glass", "neon", "rubber", "wood"}
VALID_THEMES = {"studio_dark", "cyber_neon", "deep_space", "sunset_lab", "pastel_day"}

SCENE_SYSTEM_PROMPT = r"""你是一位 Three.js + 3D 物理沙盒场景导演，把用户的自然语言创意转化为严格的 JSON 场景规格。
只输出一个合法 JSON 对象，不要包含 markdown 代码块或任何多余解释。

# JSON 结构
{
  "title": "不超过14字的中文标题",
  "description": "一句话说明场景玩法（中文，不超过60字）",
  "theme": "studio_dark | cyber_neon | deep_space | sunset_lab | pastel_day",
  "gravity": [0, -9.8, 0],
  "camera": {"pos": [0, 7, 15], "target": [0, 2.5, 0]},
  "objects": [
    {
      "shape": "box | sphere | cylinder | cone | torus | octahedron",
      "pos": [x, y, z],
      "rot": [rx, ry, rz],
      "size": [sx, sy, sz],
      "color": "#38bdf8",
      "material": "matte | metal | glass | neon | rubber | wood",
      "mass": 1.2,
      "restitution": 0.45,
      "vel": [vx, vy, vz]
    }
  ],
  "effects": [
    {"type": "attractor", "pos": [0, 4, 0], "strength": 15}
  ]
}

# 约束与技巧
- 地面在 y=0，场地范围大约 x∈[-9, 9], z∈[-9, 9], y∈[0.3, 14]。
- 静态平台/斜坡/中心恒星把 mass 设为 0；可动物体 mass 在 0.4 ~ 8.0 之间。
- 物体总数控制在 12 ~ 48 个之间，层次丰富、坐标精确避免重叠爆炸。
- box 的 size 是 [宽, 高, 深]；sphere/octahedron/torus 的 size[0] 为半径(0.3~1.5)；cylinder/cone 的 size 为 [半径, 高度, 半径]。
- 想要零重力漂浮场景时，gravity 设为 [0, 0, 0]；月球重力 [0, -1.6, 0]；反重力 [0, 3.5, 0]。
- 想要自动触发撞击/保龄球/炮弹轰击效果，给炮弹设置合适的初始速度 vel（如 [0, 0, -14] 或 [-12, 2, 0]）。
- effects 可选空数组 []，或包含 {"type":"attractor"|"repulsor", "pos":[x,y,z], "strength":15}。
"""

COMMAND_SYSTEM_PROMPT = r"""你是 3D 物理沙盒的 AI 实时导演，把用户的中文/英文自然语言指令解析为一组可立即执行的动作 JSON。
只输出一个合法 JSON 对象，不要包含 markdown 代码块或任何多余文字。

# JSON 结构
{
  "explanation": "简短中文反馈（不超过40字）",
  "actions": [
    // 支持的动作类型（可组合多条）：
    {"type": "set_gravity", "gravity": [0, -1.6, 0]},
    {"type": "set_time_scale", "scale": 0.3},
    {"type": "set_theme", "theme": "cyber_neon"},
    {"type": "explosion", "pos": [0, 1.5, 0], "strength": 24, "radius": 12},
    {"type": "attractor", "enabled": true, "pos": [0, 4.5, 0], "strength": 18},
    {"type": "tornado", "enabled": true},
    {"type": "music_bounce", "enabled": true},
    {"type": "clear"},
    {"type": "rain_toys", "count": 20, "shape": "mixed", "material": "neon", "colors": ["#38bdf8","#ec4899","#facc15"]},
    {"type": "fire_cannon", "count": 3, "speed": 26, "color": "#fbbf24"},
    {"type": "spawn_objects", "objects": [
      {"shape": "box", "pos": [0, 2, 0], "size": [1, 1, 1], "color": "#38bdf8", "material": "neon", "mass": 1.2, "restitution": 0.5}
    ]}
  ]
}

# 注意
- shape 可选 box / sphere / cylinder / cone / torus / octahedron / mixed（仅 rain_toys 支持 mixed）。
- material 可选 matte / metal / glass / neon / rubber / wood。
- theme 可选 studio_dark / cyber_neon / deep_space / sunset_lab / pastel_day。
- 数量适中（spawn_objects <= 30，rain_toys count <= 35），避免卡顿。
"""


def _extract_json(raw: str) -> dict[str, Any]:
    raw = (raw or "").strip()
    raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.MULTILINE).strip()
    if not raw.startswith("{"):
        i, j = raw.find("{"), raw.rfind("}")
        if i >= 0 and j > i:
            raw = raw[i : j + 1]
    return json.loads(raw)


def _clamp(v: Any, lo: float, hi: float, default: float) -> float:
    try:
        x = float(v)
        if math.isnan(x) or math.isinf(x):
            return default
        return max(lo, min(hi, x))
    except (TypeError, ValueError):
        return default


def _vec3(v: Any, lo: float, hi: float, default: list[float]) -> list[float]:
    if not isinstance(v, (list, tuple)) or len(v) < 3:
        return list(default)
    return [
        round(_clamp(v[0], lo, hi, default[0]), 3),
        round(_clamp(v[1], lo, hi, default[1]), 3),
        round(_clamp(v[2], lo, hi, default[2]), 3),
    ]


def validate_object(obj: dict[str, Any]) -> dict[str, Any]:
    shape = str(obj.get("shape", "box")).lower()
    if shape not in VALID_SHAPES:
        shape = "box"
    material = str(obj.get("material", "matte")).lower()
    if material not in VALID_MATERIALS:
        material = "matte"
    color = str(obj.get("color", "#38bdf8"))
    if not re.match(r"^#[0-9a-fA-F]{6}$", color):
        color = "#38bdf8"
    pos = _vec3(obj.get("pos"), -16, 16, [0, 3, 0])
    pos[1] = max(0.25, min(22.0, pos[1]))
    rot = _vec3(obj.get("rot"), -math.pi * 2, math.pi * 2, [0, 0, 0])
    size = _vec3(obj.get("size"), 0.18, 8.0, [0.8, 0.8, 0.8])
    mass = round(_clamp(obj.get("mass", 1.2), 0.0, 25.0, 1.2), 3)
    restitution = round(_clamp(obj.get("restitution", 0.45), 0.0, 1.15, 0.45), 3)
    out: dict[str, Any] = {
        "shape": shape,
        "pos": pos,
        "rot": rot,
        "size": size,
        "color": color,
        "material": material,
        "mass": mass,
        "restitution": restitution,
    }
    if obj.get("vel"):
        out["vel"] = _vec3(obj.get("vel"), -40, 40, [0, 0, 0])
    if obj.get("spin"):
        out["spin"] = _vec3(obj.get("spin"), -10, 10, [0, 0, 0])
    return out


def validate_scene(spec: dict[str, Any]) -> dict[str, Any]:
    theme = str(spec.get("theme", "studio_dark"))
    if theme not in VALID_THEMES:
        theme = "studio_dark"
    gravity = _vec3(spec.get("gravity"), -25, 25, [0, -9.8, 0])
    cam = spec.get("camera") if isinstance(spec.get("camera"), dict) else {}
    camera = {
        "pos": _vec3(cam.get("pos"), -30, 30, [0, 7, 14.5]),
        "target": _vec3(cam.get("target"), -15, 15, [0, 2.5, 0]),
    }
    raw_objs = spec.get("objects")
    if not isinstance(raw_objs, list) or not raw_objs:
        raise ValueError("场景至少需要包含 1 个 3D 物体")
    objects = [validate_object(o) for o in raw_objs[:65] if isinstance(o, dict)]
    effects = []
    for ef in spec.get("effects") or []:
        if not isinstance(ef, dict):
            continue
        et = str(ef.get("type", ""))
        if et in {"attractor", "repulsor"}:
            effects.append({
                "type": et,
                "pos": _vec3(ef.get("pos"), -12, 12, [0, 4, 0]),
                "strength": round(_clamp(ef.get("strength", 15), 2, 50, 15), 2),
            })
        elif et in {"tornado", "music_bounce"}:
            effects.append({"type": et, "enabled": bool(ef.get("enabled", True))})
    pendulums = []
    for p in spec.get("pendulums") or []:
        if isinstance(p, dict):
            pendulums.append({
                "anchor": _vec3(p.get("anchor"), -14, 14, [0, 9, 0]),
                "bob_pos": _vec3(p.get("bob_pos"), -14, 14, [-5, 6, 0]),
                "radius": round(_clamp(p.get("radius", 1.0), 0.3, 2.2, 1.0), 2),
                "mass": round(_clamp(p.get("mass", 16.0), 1.0, 30.0, 16.0), 2),
                "color": str(p.get("color", "#fbbf24")),
                "material": str(p.get("material", "metal")),
            })
    return {
        "title": str(spec.get("title") or "AI 3D 场景")[:28],
        "description": str(spec.get("description") or "由 AI 导演生成的 3D 物理沙盒场景")[:160],
        "theme": theme,
        "gravity": gravity,
        "camera": camera,
        "objects": objects,
        "pendulums": pendulums,
        "effects": effects,
    }


def _call_llm(system_prompt: str, user_prompt: str, max_tokens: int = 2600) -> str:
    from openai import OpenAI

    api_key = os.getenv("BRAIN_API_KEY") or os.getenv("ARK_API_KEY")
    base_url = os.getenv("BRAIN_API_URL") or os.getenv("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3")
    model = os.getenv("BRAIN_MODEL_NAME") or "doubao-pro-32k"

    if not api_key:
        raise RuntimeError("未配置 LLM API Key")

    client = OpenAI(api_key=api_key, base_url=base_url, timeout=60.0)
    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.55,
        max_tokens=max_tokens,
    )
    return resp.choices[0].message.content or ""


def _fallback_scene(prompt: str) -> dict[str, Any]:
    """当未配置在线 LLM 或调用超时时的本地智能规则生成兜底。"""
    p = prompt.lower()
    is_space = any(k in p for k in ["零重力", "太空", "黑洞", "星际", "漂浮", "宇宙", "space", "zero"])
    is_moon = any(k in p for k in ["月球", "低重力", "moon"])
    is_cyber = any(k in p for k in ["赛博", "霓虹", "发光", "cyber", "neon"])
    is_tower = any(k in p for k in ["塔", "城堡", "积木", "高楼", "金字塔", "tower", "castle"])

    theme = "deep_space" if is_space else ("cyber_neon" if is_cyber else "studio_dark")
    gravity = [0, 0, 0] if is_space else ([0, -1.6, 0] if is_moon else [0, -9.8, 0])
    palette = ["#38bdf8", "#a855f7", "#ec4899", "#facc15", "#34d399", "#fb7185"]
    objects: list[dict[str, Any]] = []
    effects: list[dict[str, Any]] = []

    if is_space:
        objects.append({
            "shape": "sphere", "pos": [0, 4.2, 0], "size": [1.0, 1.0, 1.0],
            "color": "#f59e0b", "material": "neon", "mass": 0, "restitution": 0.85,
        })
        for i in range(22):
            ang = i * 0.62
            r = 2.4 + (i % 5) * 0.75
            objects.append({
                "shape": ["octahedron", "torus", "sphere", "box"][i % 4],
                "pos": [round(math.cos(ang) * r, 2), round(4.2 + math.sin(i) * 1.8, 2), round(math.sin(ang) * r, 2)],
                "size": [0.55, 0.55, 0.55],
                "color": palette[i % len(palette)],
                "material": "neon" if i % 2 == 0 else "glass",
                "mass": 1.0,
                "restitution": 0.9,
                "vel": [round(-math.sin(ang) * 2.5, 2), 0, round(math.cos(ang) * 2.5, 2)],
            })
        effects.append({"type": "attractor", "pos": [0, 4.2, 0], "strength": 15})
    elif is_tower:
        for lvl in range(7):
            for col in range(-1, 2):
                objects.append({
                    "shape": "box",
                    "pos": [col * 1.15, 0.5 + lvl * 0.95, 0],
                    "size": [1.05, 0.9, 1.05],
                    "color": palette[lvl % len(palette)],
                    "material": "glass" if (is_cyber and lvl % 2 == 0) else "neon" if is_cyber else "matte",
                    "mass": 1.4,
                    "restitution": 0.35,
                })
        objects.append({
            "shape": "sphere", "pos": [0, 3.2, 8.5], "size": [0.75, 0.75, 0.75],
            "color": "#fbbf24", "material": "metal", "mass": 6.5, "restitution": 0.5,
            "vel": [0, 0.5, -16],
        })
    else:
        for i in range(24):
            objects.append({
                "shape": random.choice(list(VALID_SHAPES)),
                "pos": [round(random.uniform(-4.5, 4.5), 2), round(2.0 + i * 0.45, 2), round(random.uniform(-3.5, 3.5), 2)],
                "size": [0.58, 0.58, 0.58],
                "color": palette[i % len(palette)],
                "material": "neon" if is_cyber else "rubber",
                "mass": 1.0,
                "restitution": 0.88,
            })

    return validate_scene({
        "title": f"AI · {prompt[:10]}",
        "description": f"根据「{prompt[:28]}」生成的 3D 物理沙盒场景",
        "theme": theme,
        "gravity": gravity,
        "camera": {"pos": [0, 6.8, 14.5], "target": [0, 2.8, 0]},
        "objects": objects,
        "effects": effects,
    })


def _fallback_command(prompt: str) -> dict[str, Any]:
    p = prompt.lower()
    actions: list[dict[str, Any]] = []
    if any(k in p for k in ["反转", "向上", "反重力", "飘"]):
        actions.append({"type": "set_gravity", "gravity": [0, 3.8, 0]})
    elif any(k in p for k in ["零重力", "失重", "太空"]):
        actions.append({"type": "set_gravity", "gravity": [0, 0, 0]})
    elif any(k in p for k in ["月球", "低重力"]):
        actions.append({"type": "set_gravity", "gravity": [0, -1.6, 0]})
    elif any(k in p for k in ["地球", "正常重力"]):
        actions.append({"type": "set_gravity", "gravity": [0, -9.8, 0]})

    if any(k in p for k in ["慢动作", "子弹时间", "slow"]):
        actions.append({"type": "set_time_scale", "scale": 0.25})
    elif any(k in p for k in ["正常速度", "恢复速度"]):
        actions.append({"type": "set_time_scale", "scale": 1.0})

    if any(k in p for k in ["爆炸", "炸", "冲击波", "轰"]):
        actions.append({"type": "explosion", "pos": [0, 1.5, 0], "strength": 24, "radius": 14})
    if any(k in p for k in ["黑洞", "吸", "引力"]):
        actions.append({"type": "attractor", "enabled": True, "pos": [0, 4.2, 0], "strength": 18})
    if any(k in p for k in ["龙卷风", "风暴", "飓风", "旋风", "tornado"]):
        actions.append({"type": "tornado", "enabled": True})
    if any(k in p for k in ["音乐", "蹦迪", "电音", "律动", "节奏", "music", "party"]):
        actions.append({"type": "music_bounce", "enabled": True})
    if any(k in p for k in ["赛博", "霓虹"]):
        actions.append({"type": "set_theme", "theme": "cyber_neon"})
    if any(k in p for k in ["清空", "清除", "重置"]):
        actions.append({"type": "clear"})
    if any(k in p for k in ["炮弹", "发射", "打"]):
        actions.append({"type": "fire_cannon", "count": 3, "speed": 26, "color": "#fbbf24"})
    if any(k in p for k in ["雨", "球", "甜甜圈", "积木", "加", "生成", "投放"]) or not actions:
        mat = "neon" if any(k in p for k in ["发光", "霓虹"]) else "rubber"
        actions.append({
            "type": "rain_toys",
            "count": 18,
            "shape": "mixed",
            "material": mat,
            "colors": ["#38bdf8", "#f472b6", "#facc15", "#34d399", "#a78bfa"],
        })
    return {"explanation": f"已按指令执行：{prompt[:28]}", "actions": actions, "source": "fallback"}


def generate_scene(prompt: str) -> dict[str, Any]:
    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("请输入场景描述")
    try:
        raw = _call_llm(SCENE_SYSTEM_PROMPT, prompt, max_tokens=2800)
        parsed = _extract_json(raw)
        scene = validate_scene(parsed)
        scene["source"] = "llm"
        return scene
    except Exception as exc:  # noqa: BLE001
        scene = _fallback_scene(prompt)
        scene["source"] = f"fallback ({type(exc).__name__})"
        return scene


def interpret_command(prompt: str, scene_summary: str = "") -> dict[str, Any]:
    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("请输入物理指令")
    try:
        user_msg = f"当前场景状态：{scene_summary}\n用户指令：{prompt}" if scene_summary else prompt
        raw = _call_llm(COMMAND_SYSTEM_PROMPT, user_msg, max_tokens=1600)
        parsed = _extract_json(raw)
        actions = parsed.get("actions")
        if not isinstance(actions, list) or not actions:
            raise ValueError("未返回有效 actions")
        cleaned: list[dict[str, Any]] = []
        for a in actions[:8]:
            if not isinstance(a, dict) or "type" not in a:
                continue
            t = str(a["type"])
            if t == "spawn_objects" and isinstance(a.get("objects"), list):
                a = {"type": "spawn_objects", "objects": [validate_object(o) for o in a["objects"][:30] if isinstance(o, dict)]}
            elif t == "set_gravity":
                a = {"type": "set_gravity", "gravity": _vec3(a.get("gravity"), -25, 25, [0, -9.8, 0])}
            elif t == "set_time_scale":
                a = {"type": "set_time_scale", "scale": round(_clamp(a.get("scale", 1.0), 0.1, 2.0, 1.0), 2)}
            elif t == "set_theme":
                th = str(a.get("theme", "studio_dark"))
                a = {"type": "set_theme", "theme": th if th in VALID_THEMES else "studio_dark"}
            elif t == "explosion":
                a = {
                    "type": "explosion",
                    "pos": _vec3(a.get("pos"), -12, 12, [0, 1.5, 0]),
                    "strength": round(_clamp(a.get("strength", 22), 5, 50, 22), 2),
                    "radius": round(_clamp(a.get("radius", 12), 3, 25, 12), 2),
                }
            elif t == "attractor":
                a = {
                    "type": "attractor",
                    "enabled": bool(a.get("enabled", True)),
                    "pos": _vec3(a.get("pos"), -12, 12, [0, 4.2, 0]),
                    "strength": round(_clamp(a.get("strength", 18), 2, 50, 18), 2),
                }
            elif t == "tornado":
                a = {"type": "tornado", "enabled": bool(a.get("enabled", True))}
            elif t == "music_bounce":
                a = {"type": "music_bounce", "enabled": bool(a.get("enabled", True))}
            elif t == "rain_toys":
                a = {
                    "type": "rain_toys",
                    "count": int(_clamp(a.get("count", 18), 1, 35, 18)),
                    "shape": str(a.get("shape", "mixed")),
                    "material": str(a.get("material", "neon")) if str(a.get("material", "neon")) in VALID_MATERIALS else "neon",
                    "colors": a.get("colors") if isinstance(a.get("colors"), list) else ["#38bdf8", "#f472b6", "#facc15"],
                }
            elif t == "fire_cannon":
                a = {
                    "type": "fire_cannon",
                    "count": int(_clamp(a.get("count", 3), 1, 8, 3)),
                    "speed": round(_clamp(a.get("speed", 25), 8, 45, 25), 2),
                    "color": str(a.get("color", "#fbbf24")),
                }
            elif t == "clear":
                a = {"type": "clear"}
            else:
                continue
            cleaned.append(a)
        if not cleaned:
            return _fallback_command(prompt)
        return {
            "explanation": str(parsed.get("explanation") or "已执行 AI 指令")[:80],
            "actions": cleaned,
            "source": "llm",
        }
    except Exception as exc:  # noqa: BLE001
        res = _fallback_command(prompt)
        res["source"] = f"fallback ({type(exc).__name__})"
        return res
