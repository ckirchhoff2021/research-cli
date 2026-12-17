"""EchoMate — 全离线本地语音伙伴 FastAPI 后端。

整合三大 Apple Silicon MLX 本地引擎：
  1. SenseVoiceSmall STT (@8101, .venv-tts)
  2. Qwen3.5-OptiQ-4bit LLM (@8103, .venv / .venv-optiq)
  3. CosyVoice2/3 TTS (@8102, .venv-cosyvoice)

所有对话与音频产出自动归置至 outputs/27_离线语音伙伴/，并复用 outputs/25_语音实验室/ 的声音复刻音色库。
"""
from __future__ import annotations

import json
import re
import signal
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from web.media_lab.core.ffmpeg_util import get_ffmpeg_path
from .engine_manager import (
    ALL_ENGINES,
    build_qwen_args,
    get_available_qwen_models,
    llm_engine,
    stt_engine,
    tts_engine,
)
from .personas import BUILTIN_PERSONAS

REPO_ROOT = Path(__file__).resolve().parents[3]
WORKSPACE = REPO_ROOT / "outputs" / "27_离线语音伙伴"
SESSIONS_DIR = WORKSPACE / "sessions"
AUDIO_DIR = WORKSPACE / "audio"
CUSTOM_PERSONAS_FILE = WORKSPACE / "custom_personas.json"

# 复用 Speech Studio 音色库
VOICE_LAB_DIR = REPO_ROOT / "outputs" / "25_语音实验室"
VOICES_DIR = VOICE_LAB_DIR / "voices"
VOICES_META = VOICE_LAB_DIR / "voices.json"

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

for _d in (WORKSPACE, SESSIONS_DIR, AUDIO_DIR, VOICE_LAB_DIR, VOICES_DIR):
    _d.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="EchoMate Offline Voice Companion API", docs_url="/api/docs")


@app.middleware("http")
async def _no_cache_static(request, call_next):
    resp = await call_next(request)
    p = request.url.path
    if p == "/" or p.endswith((".html", ".js", ".css")):
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _safe_slug(text: str) -> str:
    clean = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", text.strip()).strip("_")
    return clean[:24] or "voice"


def _local_httpx(timeout: float = 180.0) -> httpx.Client:
    return httpx.Client(trust_env=False, timeout=timeout)


# ── 工具：解析 Qwen 回复中的 [TIP] 和 [CHOICES]，并清理朗读文本 ──
def _parse_assistant_reply(raw_text: str) -> dict[str, Any]:
    # 移除可能残留的 <think>...</think>
    text = re.sub(r"<think>[\s\S]*?</think>", "", raw_text or "", flags=re.IGNORECASE).strip()

    tip = ""
    choices: list[str] = []
    spoken_lines: list[str] = []

    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        m_tip = re.match(r"^\[TIP\]\s*(.+)$", s, flags=re.IGNORECASE)
        if m_tip:
            tip = m_tip.group(1).strip()
            continue
        m_choices = re.match(r"^\[CHOICES?\]\s*(.+)$", s, flags=re.IGNORECASE)
        if m_choices:
            parts = [p.strip(" ·•-[]\"'") for p in re.split(r"[|｜/]", m_choices.group(1)) if p.strip()]
            choices.extend(parts[:4])
            continue
        spoken_lines.append(s)

    spoken = " ".join(spoken_lines).strip()
    # 清理 Markdown 符号，让 CosyVoice 朗读自然顺滑
    tts_clean = re.sub(r"[*_`#>~]+", "", spoken)
    tts_clean = re.sub(r"\s{2,}", " ", tts_clean).strip()

    return {
        "display_text": spoken or text,
        "tts_text": tts_clean or spoken or text,
        "tip": tip,
        "choices": choices,
    }


def _detect_qwen_model_id() -> str:
    """从本地 Qwen OpenAI 兼容服务 /v1/models 自动探测当前加载的模型 ID。"""
    try:
        with _local_httpx(timeout=5.0) as client:
            r = client.get(f"{llm_engine.base_url}/v1/models")
            if r.status_code == 200:
                data = r.json()
                models = data.get("data") or []
                if models and isinstance(models[0], dict) and models[0].get("id"):
                    return str(models[0]["id"])
    except Exception:
        pass
    return "default"


def _load_all_personas() -> list[dict[str, Any]]:
    custom = _read_json(CUSTOM_PERSONAS_FILE, [])
    if not isinstance(custom, list):
        custom = []
    return [*BUILTIN_PERSONAS, *custom]


def _get_persona(persona_id: str) -> dict[str, Any]:
    for p in _load_all_personas():
        if p.get("id") == persona_id:
            return p
    return BUILTIN_PERSONAS[0]


def _list_voices() -> list[dict[str, Any]]:
    raw = _read_json(VOICES_META, [])
    if not isinstance(raw, list):
        return []
    out = []
    for v in raw:
        rel = v.get("audio_rel", "")
        full = VOICE_LAB_DIR / rel if rel else None
        if full and full.exists():
            item = dict(v)
            item["preview_url"] = f"/voice-media/{rel}"
            item["abs_path"] = str(full)
            out.append(item)
    return out


def _get_voice(voice_id: str) -> dict[str, Any] | None:
    for v in _list_voices():
        if v.get("id") == voice_id:
            return v
    return None


def _synthesize_to_file(
    text: str,
    voice: dict[str, Any],
    tts_model: str = "cosyvoice3",
    speed: float = 1.0,
    lang_code: str = "zh",
) -> dict[str, Any]:
    fname = f"ai_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.wav"
    out_path = AUDIO_DIR / fname
    payload = {
        "model": tts_model or "cosyvoice3",
        "text": text,
        "ref_audio": voice["abs_path"],
        "ref_text": voice.get("ref_text", ""),
        "output_path": str(out_path),
        "speed": float(speed),
        "lang_code": lang_code or "zh",
    }
    with _local_httpx(timeout=180.0) as client:
        r = client.post(f"{tts_engine.base_url}/synthesize", json=payload)
        if r.status_code >= 400:
            detail = r.text
            try:
                detail = r.json().get("detail", detail)
            except Exception:
                pass
            raise RuntimeError(f"CosyVoice 合成失败: {detail}")
        res = r.json()
    res["audio_url"] = f"/media/audio/{fname}"
    return res


# ── 1. 本地三引擎托管接口 ──
class StartEngineBody(BaseModel):
    qwen_model: str = "4b"
    qwen_backend: str = "auto"
    thinking: bool = False
    tts_model: str = "cosyvoice3"


@app.get("/api/engines/status")
def api_engines_status():
    return {
        "ok": True,
        "engines": {k: svc.status() for k, svc in ALL_ENGINES.items()},
        "qwen_models": get_available_qwen_models(),
        "optiq_available": (REPO_ROOT / ".venv-optiq" / "bin" / "optiq").exists(),
    }


@app.post("/api/engines/{key}/start")
def api_engine_start(key: str, body: StartEngineBody | None = None):
    if key not in ALL_ENGINES:
        raise HTTPException(404, f"未知引擎: {key}")
    cfg = body or StartEngineBody()
    svc = ALL_ENGINES[key]
    extra_args: list[str] | None = None
    if key == "llm":
        extra_args = build_qwen_args(cfg.qwen_model, cfg.qwen_backend, cfg.thinking)
    elif key == "tts":
        extra_args = ["--preload", cfg.tts_model or "cosyvoice3"]
    try:
        st = svc.start(extra_args=extra_args)
    except Exception as exc:
        raise HTTPException(500, str(exc)) from exc
    return {"ok": True, "engine": st}


@app.post("/api/engines/{key}/stop")
def api_engine_stop(key: str):
    if key not in ALL_ENGINES:
        raise HTTPException(404, f"未知引擎: {key}")
    return {"ok": True, "engine": ALL_ENGINES[key].stop()}


@app.post("/api/engines/start_all")
def api_engines_start_all(body: StartEngineBody | None = None):
    cfg = body or StartEngineBody()
    results = {}
    errors = {}
    for key, svc in ALL_ENGINES.items():
        extra_args = None
        if key == "llm":
            extra_args = build_qwen_args(cfg.qwen_model, cfg.qwen_backend, cfg.thinking)
        elif key == "tts":
            extra_args = ["--preload", cfg.tts_model or "cosyvoice3"]
        try:
            results[key] = svc.start(extra_args=extra_args)
        except Exception as exc:
            errors[key] = str(exc)
    return {"ok": len(errors) == 0, "engines": results, "errors": errors}


@app.post("/api/engines/stop_all")
def api_engines_stop_all():
    return {"ok": True, "engines": {k: svc.stop() for k, svc in ALL_ENGINES.items()}}


# ── 2. 音色库接口（与 Speech Studio 共享） ──
@app.get("/api/voices")
def api_list_voices():
    return {"ok": True, "voices": _list_voices()}


@app.post("/api/voices/clone")
async def api_clone_voice(
    file: UploadFile = File(...),
    name: str = Form(...),
    ref_text: str = Form(""),
):
    clean_name = name.strip()
    if not clean_name:
        raise HTTPException(400, "音色名称不能为空")

    raw = await file.read()
    if not raw:
        raise HTTPException(400, "音频文件为空")

    suffix = Path(file.filename or "voice.webm").suffix.lower() or ".webm"
    vid = f"v_{int(time.time())}_{uuid.uuid4().hex[:6]}"
    fname = f"{vid}_{_safe_slug(clean_name)}{suffix}"
    dest = VOICES_DIR / fname
    dest.write_bytes(raw)

    final_ref_text = ref_text.strip()
    # 如果用户未手填参考文本，自动调用本地 SenseVoice 识别
    if not final_ref_text:
        if not stt_engine.probe_health(timeout=0.8)["reachable"]:
            dest.unlink(missing_ok=True)
            raise HTTPException(400, "未填写参考文本且 SenseVoice 未运行，请先启动语音识别引擎或手动输入参考原话")
        try:
            with _local_httpx(timeout=60.0) as client:
                r = client.post(
                    f"{stt_engine.base_url}/transcribe",
                    files={"file": (fname, raw, file.content_type or "audio/webm")},
                    data={"language": "auto", "use_itn": "true"},
                )
                r.raise_for_status()
                final_ref_text = (r.json().get("text") or "").strip()
        except Exception as exc:
            dest.unlink(missing_ok=True)
            raise HTTPException(500, f"自动识别参考音频失败: {exc}") from exc

    if not final_ref_text:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, "未能从音频中识别出清晰人声，请靠近麦克风录制 3~8 秒清晰语音")

    voices = _read_json(VOICES_META, [])
    if not isinstance(voices, list):
        voices = []
    rel = f"voices/{fname}"
    entry = {
        "id": vid,
        "name": clean_name,
        "ref_text": final_ref_text,
        "audio_rel": rel,
        "audio_url": f"/media/{rel}",
        "created_at": time.time(),
    }
    voices.insert(0, entry)
    _write_json(VOICES_META, voices)

    resp_entry = dict(entry)
    resp_entry["preview_url"] = f"/voice-media/{rel}"
    resp_entry["abs_path"] = str(dest)
    return {"ok": True, "voice": resp_entry}


# ── 3. 角色与场景接口 ──
class CustomPersonaBody(BaseModel):
    id: str | None = None
    name: str
    tagline: str = "自定义本地语音角色"
    icon: str = "🤖"
    accent: str = "#a78bfa"
    lang: str = "zh"
    speed: float = 1.0
    greeting: str = "你好呀，很高兴见到你！今天想聊点什么？"
    system_prompt: str


@app.get("/api/personas")
def api_list_personas():
    return {"ok": True, "personas": _load_all_personas()}


@app.post("/api/personas")
def api_save_persona(body: CustomPersonaBody):
    custom = _read_json(CUSTOM_PERSONAS_FILE, [])
    if not isinstance(custom, list):
        custom = []

    pid = (body.id or "").strip() or f"custom_{uuid.uuid4().hex[:8]}"
    item = {
        "id": pid,
        "name": body.name.strip() or "自定义伙伴",
        "tagline": body.tagline.strip() or "自定义本地语音角色",
        "icon": body.icon.strip() or "🤖",
        "accent": body.accent.strip() or "#a78bfa",
        "accent_glow": "rgba(167, 139, 250, 0.35)",
        "lang": body.lang or "zh",
        "speed": float(body.speed or 1.0),
        "greeting": body.greeting.strip() or "你好呀！",
        "quick_prompts": [],
        "system_prompt": body.system_prompt.strip(),
        "builtin": False,
    }
    custom = [c for c in custom if c.get("id") != pid]
    custom.append(item)
    _write_json(CUSTOM_PERSONAS_FILE, custom)
    return {"ok": True, "persona": item}


@app.delete("/api/personas/{pid}")
def api_delete_persona(pid: str):
    custom = _read_json(CUSTOM_PERSONAS_FILE, [])
    if not isinstance(custom, list):
        custom = []
    custom = [c for c in custom if c.get("id") != pid]
    _write_json(CUSTOM_PERSONAS_FILE, custom)
    return {"ok": True}


# ── 4. 会话管理接口 ──
def _session_path(sid: str) -> Path:
    safe = re.sub(r"[^a-zA-Z0-9_-]", "", sid)
    return SESSIONS_DIR / f"{safe}.json"


class CreateSessionBody(BaseModel):
    persona_id: str = "bedtime_story"
    voice_id: str = ""
    title: str = ""


@app.get("/api/sessions")
def api_list_sessions():
    items = []
    for p in SESSIONS_DIR.glob("*.json"):
        data = _read_json(p, None)
        if not isinstance(data, dict):
            continue
        items.append({
            "id": data.get("id", p.stem),
            "title": data.get("title", "未命名对话"),
            "persona_id": data.get("persona_id", "bedtime_story"),
            "voice_id": data.get("voice_id", ""),
            "message_count": len(data.get("messages") or []),
            "updated_at": data.get("updated_at", 0),
        })
    items.sort(key=lambda x: x["updated_at"], reverse=True)
    return {"ok": True, "sessions": items}


@app.post("/api/sessions")
def api_create_session(body: CreateSessionBody):
    persona = _get_persona(body.persona_id)
    sid = f"s_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:5]}"
    now = time.time()
    greeting_msg = {
        "id": f"m_{uuid.uuid4().hex[:8]}",
        "role": "assistant",
        "content": persona.get("greeting", "你好！"),
        "tts_text": persona.get("greeting", "你好！"),
        "tip": "",
        "choices": persona.get("quick_prompts", []),
        "audio_url": "",
        "created_at": now,
    }
    session = {
        "id": sid,
        "title": body.title.strip() or f"{persona['name']} · {time.strftime('%H:%M')}",
        "persona_id": persona["id"],
        "voice_id": body.voice_id,
        "created_at": now,
        "updated_at": now,
        "messages": [greeting_msg],
    }
    _write_json(_session_path(sid), session)
    return {"ok": True, "session": session}


@app.get("/api/sessions/{sid}")
def api_get_session(sid: str):
    p = _session_path(sid)
    if not p.exists():
        raise HTTPException(404, "会话不存在")
    return {"ok": True, "session": _read_json(p, {})}


@app.delete("/api/sessions/{sid}")
def api_delete_session(sid: str):
    p = _session_path(sid)
    if p.exists():
        p.unlink()
    return {"ok": True}


@app.get("/api/sessions/{sid}/export", response_class=PlainTextResponse)
def api_export_session(sid: str):
    p = _session_path(sid)
    if not p.exists():
        raise HTTPException(404, "会话不存在")
    data = _read_json(p, {})
    persona = _get_persona(data.get("persona_id", ""))
    lines = [
        f"# {data.get('title', 'EchoMate 对话记录')}",
        f"- 角色：{persona.get('icon', '')} {persona.get('name', '')}",
        f"- 导出时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        "---",
        "",
    ]
    for m in data.get("messages") or []:
        who = "🧑 我" if m.get("role") == "user" else f"{persona.get('icon', '🤖')} {persona.get('name', 'AI')}"
        lines.append(f"### {who}")
        lines.append(m.get("content", ""))
        if m.get("tip"):
            lines.append(f"> 💡 {m['tip']}")
        lines.append("")
    return "\n".join(lines)


# ── 5. 本机麦克风直录兜底（macOS avfoundation） ──
_mic_lock = threading.Lock()
_mic_proc: subprocess.Popen | None = None
_mic_path: Path | None = None


@app.post("/api/mic/start")
def api_mic_start():
    global _mic_proc, _mic_path
    ffmpeg = get_ffmpeg_path()
    if not ffmpeg:
        raise HTTPException(500, "未找到内置 ffmpeg，无法进行本机麦克风直录")
    with _mic_lock:
        if _mic_proc is not None and _mic_proc.poll() is None:
            return {"ok": True, "recording": True}
        fname = f"user_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.wav"
        dest = AUDIO_DIR / fname
        cmd = [
            ffmpeg, "-y",
            "-f", "avfoundation",
            "-i", ":0",
            "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le",
            str(dest),
        ]
        _mic_proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _mic_path = dest
    return {"ok": True, "recording": True}


@app.post("/api/mic/stop")
def api_mic_stop(language: str = "auto"):
    global _mic_proc, _mic_path
    with _mic_lock:
        proc = _mic_proc
        dest = _mic_path
        _mic_proc = None
        _mic_path = None
        if proc is not None and proc.poll() is None:
            try:
                proc.send_signal(signal.SIGINT)
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.terminate()
                except Exception:
                    pass

    if not dest or not dest.exists() or dest.stat().st_size < 1000:
        raise HTTPException(400, "未录到有效语音，请检查系统麦克风权限")

    if not stt_engine.probe_health(timeout=0.8)["reachable"]:
        raise HTTPException(503, "SenseVoice 语音识别引擎未启动，请先在左侧启动引擎")

    raw = dest.read_bytes()
    with _local_httpx(timeout=60.0) as client:
        r = client.post(
            f"{stt_engine.base_url}/transcribe",
            files={"file": (dest.name, raw, "audio/wav")},
            data={"language": language or "auto", "use_itn": "true"},
        )
        if r.status_code >= 400:
            raise HTTPException(500, f"SenseVoice 转写失败: {r.text}")
        res = r.json()

    return {
        "ok": True,
        "text": (res.get("text") or "").strip(),
        "language": res.get("language", language),
        "emotion": res.get("emotion", "neutral"),
        "stt_sec": res.get("elapsed_sec", 0),
        "audio_url": f"/media/audio/{dest.name}",
    }


# ── 6. 核心语音闭环：STT -> Qwen3.5 LLM -> CosyVoice TTS ──
@app.post("/api/stt")
async def api_stt(
    file: UploadFile = File(...),
    language: str = Form("auto"),
):
    if not stt_engine.probe_health(timeout=0.8)["reachable"]:
        raise HTTPException(503, "SenseVoice 语音识别引擎尚未启动，请点击左侧「一键启动全部引擎」")

    raw = await file.read()
    if not raw:
        raise HTTPException(400, "录音文件为空")

    suffix = Path(file.filename or "mic.webm").suffix.lower() or ".webm"
    fname = f"user_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}{suffix}"
    saved = AUDIO_DIR / fname
    saved.write_bytes(raw)

    with _local_httpx(timeout=60.0) as client:
        r = client.post(
            f"{stt_engine.base_url}/transcribe",
            files={"file": (fname, raw, file.content_type or "audio/webm")},
            data={"language": language or "auto", "use_itn": "true"},
        )
        if r.status_code >= 400:
            raise HTTPException(500, f"SenseVoice 识别失败: {r.text}")
        res = r.json()

    return {
        "ok": True,
        "text": (res.get("text") or "").strip(),
        "language": res.get("language", language),
        "emotion": res.get("emotion", "neutral"),
        "event": res.get("event", "Speech"),
        "stt_sec": res.get("elapsed_sec", 0),
        "audio_url": f"/media/audio/{fname}",
    }


class ChatTurnBody(BaseModel):
    session_id: str
    text: str
    persona_id: str = "bedtime_story"
    voice_id: str = ""
    tts_model: str = "cosyvoice3"
    enable_tts: bool = True
    speed: float = 1.0
    lang_code: str = "zh"
    user_audio_url: str = ""
    user_emotion: str = ""
    user_language: str = ""
    stt_sec: float = 0.0
    temperature: float = 0.75


@app.post("/api/chat")
def api_chat_turn(body: ChatTurnBody):
    user_text = body.text.strip()
    if not user_text:
        raise HTTPException(400, "消息内容不能为空")

    if not llm_engine.probe_health(timeout=1.0)["reachable"]:
        raise HTTPException(503, "Qwen3.5 本地大模型尚未启动，请点击左侧「一键启动全部引擎」")

    sp = _session_path(body.session_id)
    if not sp.exists():
        raise HTTPException(404, "会话不存在，请新建对话")
    session = _read_json(sp, {})
    persona = _get_persona(body.persona_id or session.get("persona_id", "bedtime_story"))

    now = time.time()
    user_msg = {
        "id": f"m_{uuid.uuid4().hex[:8]}",
        "role": "user",
        "content": user_text,
        "audio_url": body.user_audio_url,
        "emotion": body.user_emotion,
        "language": body.user_language,
        "stt_sec": body.stt_sec,
        "created_at": now,
    }
    messages = session.setdefault("messages", [])
    messages.append(user_msg)

    # 组装多轮上下文（最近 16 条，控制本地延迟）
    llm_messages = [{"role": "system", "content": persona["system_prompt"]}]
    for m in messages[-16:]:
        role = m.get("role")
        if role in ("user", "assistant"):
            llm_messages.append({"role": role, "content": m.get("content", "")})

    model_id = _detect_qwen_model_id()
    t_llm = time.time()
    try:
        with _local_httpx(timeout=120.0) as client:
            r = client.post(
                f"{llm_engine.base_url}/v1/chat/completions",
                json={
                    "model": model_id,
                    "messages": llm_messages,
                    "temperature": float(body.temperature),
                    "max_tokens": 512,
                },
            )
            if r.status_code >= 400:
                raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
            llm_data = r.json()
    except Exception as exc:
        raise HTTPException(502, f"Qwen3.5 本地推理失败: {exc}") from exc

    llm_sec = round(time.time() - t_llm, 2)
    raw_reply = ""
    try:
        raw_reply = llm_data["choices"][0]["message"]["content"] or ""
    except Exception:
        raw_reply = str(llm_data)

    parsed = _parse_assistant_reply(raw_reply)

    # 可选：CosyVoice 声音复刻合成
    audio_url = ""
    tts_sec = 0.0
    tts_warning = ""
    if body.enable_tts:
        voice = _get_voice(body.voice_id) if body.voice_id else None
        if voice is None:
            all_v = _list_voices()
            voice = all_v[0] if all_v else None
        if voice is None:
            tts_warning = "当前音色库为空，请先在左侧录制 5 秒克隆一个音色"
        elif not tts_engine.probe_health(timeout=0.8)["reachable"]:
            tts_warning = "CosyVoice 语音引擎未启动，已仅返回文字回复"
        else:
            try:
                tts_res = _synthesize_to_file(
                    text=parsed["tts_text"],
                    voice=voice,
                    tts_model=body.tts_model,
                    speed=body.speed or persona.get("speed", 1.0),
                    lang_code=body.lang_code or persona.get("lang", "zh"),
                )
                audio_url = tts_res["audio_url"]
                tts_sec = float(tts_res.get("elapsed_sec", 0.0))
            except Exception as exc:
                tts_warning = str(exc)

    assistant_msg = {
        "id": f"m_{uuid.uuid4().hex[:8]}",
        "role": "assistant",
        "content": parsed["display_text"],
        "tts_text": parsed["tts_text"],
        "tip": parsed["tip"],
        "choices": parsed["choices"],
        "audio_url": audio_url,
        "telemetry": {
            "stt_sec": body.stt_sec,
            "llm_sec": llm_sec,
            "tts_sec": tts_sec,
        },
        "tts_warning": tts_warning,
        "created_at": time.time(),
    }
    messages.append(assistant_msg)

    # 自动用第一句用户话更新会话标题
    user_count = sum(1 for m in messages if m.get("role") == "user")
    if user_count == 1:
        short = user_text[:18] + ("…" if len(user_text) > 18 else "")
        session["title"] = f"{persona.get('icon', '')} {short}"

    session["persona_id"] = persona["id"]
    session["voice_id"] = body.voice_id
    session["updated_at"] = time.time()
    _write_json(sp, session)

    return {
        "ok": True,
        "user_message": user_msg,
        "assistant_message": assistant_msg,
        "session_title": session["title"],
    }


class SpeakBody(BaseModel):
    text: str
    voice_id: str = ""
    tts_model: str = "cosyvoice3"
    speed: float = 1.0
    lang_code: str = "zh"
    session_id: str = ""
    message_id: str = ""


@app.post("/api/speak")
def api_speak(body: SpeakBody):
    clean = re.sub(r"[*_`#>~]+", "", body.text.strip())
    if not clean:
        raise HTTPException(400, "朗读文本不能为空")
    if not tts_engine.probe_health(timeout=0.8)["reachable"]:
        raise HTTPException(503, "CosyVoice 语音引擎未启动，请先启动引擎")

    voice = _get_voice(body.voice_id) if body.voice_id else None
    if voice is None:
        all_v = _list_voices()
        voice = all_v[0] if all_v else None
    if voice is None:
        raise HTTPException(400, "音色库为空，请先录制并克隆一个音色")

    try:
        res = _synthesize_to_file(
            text=clean,
            voice=voice,
            tts_model=body.tts_model,
            speed=body.speed,
            lang_code=body.lang_code,
        )
    except Exception as exc:
        raise HTTPException(500, str(exc)) from exc

    # 如果绑定了会话消息，顺便把 audio_url 写回缓存
    if body.session_id and body.message_id:
        sp = _session_path(body.session_id)
        if sp.exists():
            sess = _read_json(sp, {})
            for m in sess.get("messages") or []:
                if m.get("id") == body.message_id:
                    m["audio_url"] = res["audio_url"]
                    break
            _write_json(sp, sess)

    return {"ok": True, **res}


# ── 静态资源与媒体挂载 ──
app.mount("/media", StaticFiles(directory=str(WORKSPACE)), name="media")
app.mount("/voice-media", StaticFiles(directory=str(VOICE_LAB_DIR)), name="voice_media")
if STATIC_DIR.exists():
    app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
