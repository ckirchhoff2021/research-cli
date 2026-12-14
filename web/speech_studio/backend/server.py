"""Speech Studio FastAPI 后端服务。

职责：
1. 托管并代理本地常驻 MLX 推理服务（SenseVoiceSmall STT @8101、CosyVoice2/3 TTS @8102）；
2. 管理可复用声音复刻音色库（outputs/25_语音实验室/voices/）与合成历史（generated/）；
3. 提供 AI 口播文案创作接口；
4. 托管前端静态资源与媒体文件。
"""
from __future__ import annotations

import json
import re
import shutil
import signal
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from web.media_lab.core.ffmpeg_util import get_ffmpeg_path
from . import aiwriter
from .service_manager import stt_service, tts_service

REPO_ROOT = Path(__file__).resolve().parents[3]
WORKSPACE = REPO_ROOT / "outputs" / "25_语音实验室"
VOICES_DIR = WORKSPACE / "voices"
GENERATED_DIR = WORKSPACE / "generated"
UPLOADS_DIR = WORKSPACE / "uploads"
VOICES_META = WORKSPACE / "voices.json"
HISTORY_META = WORKSPACE / "history.json"
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

for _d in (WORKSPACE, VOICES_DIR, GENERATED_DIR, UPLOADS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Speech Studio API", docs_url="/api/docs")


@app.middleware("http")
async def _no_cache_html(request, call_next):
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
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _safe_slug(text: str) -> str:
    clean = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", text.strip()).strip("_")
    return clean[:24] or "audio"


def _local_httpx() -> httpx.Client:
    return httpx.Client(trust_env=False, timeout=180.0)


# ── 本机麦克风直录（兜底 WKWebView 不支持 getUserMedia 的场景）──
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
        fname = f"mic_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.wav"
        dest = UPLOADS_DIR / fname
        cmd = [
            ffmpeg, "-y",
            "-f", "avfoundation",
            "-i", ":0",
            "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le",
            str(dest),
        ]
        _mic_proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        _mic_path = dest
        # 稍微等待确认未因权限立刻退出
        time.sleep(0.25)
        if _mic_proc.poll() is not None:
            err = (_mic_proc.stderr.read().decode("utf-8", errors="replace") if _mic_proc.stderr else "")[-240:]
            _mic_proc = None
            _mic_path = None
            raise HTTPException(500, f"本机麦克风启动失败（请在 macOS 系统设置 → 隐私与安全性 → 麦克风 中允许 Media Lab）：{err}")

    return {"ok": True, "recording": True}


@app.post("/api/mic/stop")
def api_mic_stop():
    global _mic_proc, _mic_path
    with _mic_lock:
        proc = _mic_proc
        dest = _mic_path
        _mic_proc = None
        _mic_path = None

    if proc is None or dest is None:
        raise HTTPException(400, "当前没有进行中的录音")

    if proc.poll() is None:
        try:
            if proc.stdin:
                proc.stdin.write(b"q")
                proc.stdin.flush()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.send_signal(signal.SIGINT)
                proc.wait(timeout=2)
            except Exception:
                proc.kill()

    if not dest.exists() or dest.stat().st_size < 100:
        raise HTTPException(500, "录音文件为空，请确认麦克风已开启且说话超过 1 秒")

    rel = dest.relative_to(WORKSPACE).as_posix()
    return {"ok": True, "audio_rel": rel, "audio_url": f"/media/{rel}", "filename": dest.name}


# ── 健康与模型部署状态 ────────────────────────────────────────
@app.get("/api/health")
def health():
    return {
        "ok": True,
        "stt": stt_service.status(),
        "tts": tts_service.status(),
    }


@app.get("/api/services/status")
def services_status():
    return {
        "ok": True,
        "stt": stt_service.status(),
        "tts": tts_service.status(),
        "ai_styles": aiwriter.AI_STYLES,
    }


class ServiceStartBody(BaseModel):
    preload: str | None = None


@app.post("/api/services/{name}/start")
def start_service(name: str, body: ServiceStartBody | None = None):
    try:
        if name == "stt":
            return {"ok": True, "service": stt_service.start(["--preload"])}
        if name == "tts":
            preload = (body.preload if body and body.preload else "cosyvoice3")
            return {"ok": True, "service": tts_service.start(["--preload", preload])}
        raise HTTPException(400, f"未知服务: {name}")
    except Exception as e:
        raise HTTPException(500, str(e)) from e


@app.post("/api/services/{name}/stop")
def stop_service(name: str):
    if name == "stt":
        return {"ok": True, "service": stt_service.stop()}
    if name == "tts":
        return {"ok": True, "service": tts_service.stop()}
    raise HTTPException(400, f"未知服务: {name}")


class TTSModelBody(BaseModel):
    model: str = "cosyvoice3"


@app.post("/api/services/tts/load")
def tts_load_model(body: TTSModelBody):
    try:
        with _local_httpx() as c:
            r = c.post(f"{tts_service.base_url}/load", json={"model": body.model})
            if r.status_code != 200:
                raise HTTPException(r.status_code, r.text)
            return r.json()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"TTS 服务未就绪：{e}") from e


@app.post("/api/services/tts/unload")
def tts_unload_model(body: TTSModelBody | None = None):
    try:
        payload = {"model": body.model} if body and body.model else {}
        with _local_httpx() as c:
            r = c.post(f"{tts_service.base_url}/unload", json=payload)
            return r.json()
    except Exception as e:
        raise HTTPException(502, f"TTS 服务未就绪：{e}") from e


# ── 语音转写（SenseVoiceSmall 常驻服务）───────────────────────
@app.post("/api/stt/transcribe")
async def transcribe(
    file: UploadFile = File(...),
    language: str = Form("auto"),
    use_itn: bool = Form(True),
):
    raw = await file.read()
    if not raw:
        raise HTTPException(400, "上传的音频为空")

    suffix = Path(file.filename or "rec.webm").suffix or ".webm"
    fname = f"{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}{suffix}"
    saved_path = UPLOADS_DIR / fname
    saved_path.write_bytes(raw)
    saved_rel = saved_path.relative_to(WORKSPACE).as_posix()

    try:
        with _local_httpx() as c:
            r = c.post(
                f"{stt_service.base_url}/transcribe",
                files={"file": (fname, raw, file.content_type or "audio/webm")},
                data={"language": language, "use_itn": str(use_itn).lower()},
            )
            if r.status_code != 200:
                detail = r.json().get("detail") if r.headers.get("content-type", "").startswith("application/json") else r.text
                raise HTTPException(r.status_code, detail)
            res = r.json()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"SenseVoice STT 服务未启动或不可达，请先点击顶部「启动 STT 服务」：{e}") from e

    res["audio_rel"] = saved_rel
    res["audio_url"] = f"/media/{saved_rel}"
    return res


# ── 声音复刻音色库 ────────────────────────────────────────────
@app.get("/api/voices")
def list_voices():
    voices = _read_json(VOICES_META, [])
    valid = [v for v in voices if (WORKSPACE / v["audio_rel"]).exists()]
    return {"ok": True, "voices": valid}


@app.post("/api/voices")
async def save_voice_profile(
    name: str = Form(...),
    ref_text: str = Form(...),
    audio_rel: str = Form(""),
    file: UploadFile | None = File(None),
):
    clean_name = name.strip()
    clean_text = ref_text.strip()
    if not clean_name:
        raise HTTPException(400, "请填写音色名称")
    if not clean_text:
        raise HTTPException(400, "请填写参考音频对应的文本（或先点击自动识别）")

    vid = f"v_{int(time.time())}_{uuid.uuid4().hex[:6]}"
    if file is not None:
        raw = await file.read()
        if not raw:
            raise HTTPException(400, "上传的参考音频为空")
        suffix = Path(file.filename or "ref.webm").suffix or ".webm"
        dest = VOICES_DIR / f"{vid}_{_safe_slug(clean_name)}{suffix}"
        dest.write_bytes(raw)
    elif audio_rel.strip():
        src = (WORKSPACE / audio_rel.strip()).resolve()
        if not str(src).startswith(str(WORKSPACE.resolve())) or not src.exists():
            raise HTTPException(404, "引用的音频文件不存在")
        dest = VOICES_DIR / f"{vid}_{_safe_slug(clean_name)}{src.suffix}"
        shutil.copy2(src, dest)
    else:
        raise HTTPException(400, "请上传参考音频、录制麦克风音频或引用已转写音频")

    rel = dest.relative_to(WORKSPACE).as_posix()
    profile = {
        "id": vid,
        "name": clean_name,
        "ref_text": clean_text,
        "audio_rel": rel,
        "audio_url": f"/media/{rel}",
        "created_at": time.time(),
    }
    voices = _read_json(VOICES_META, [])
    voices.insert(0, profile)
    _write_json(VOICES_META, voices)
    return {"ok": True, "voice": profile}


@app.delete("/api/voices/{voice_id}")
def delete_voice_profile(voice_id: str):
    voices = _read_json(VOICES_META, [])
    kept = []
    for v in voices:
        if v["id"] == voice_id:
            p = WORKSPACE / v["audio_rel"]
            if p.exists():
                p.unlink(missing_ok=True)
        else:
            kept.append(v)
    _write_json(VOICES_META, kept)
    return {"ok": True}


# ── AI 文案创作 ───────────────────────────────────────────────
class AIWriteBody(BaseModel):
    topic: str
    style: str = "podcast"
    length: str = "medium"


@app.post("/api/ai/write")
def api_ai_write(body: AIWriteBody):
    if len(body.topic.strip()) < 2:
        raise HTTPException(400, "请输入创作主题")
    try:
        text = aiwriter.generate_speech_text(body.topic, body.style, body.length)
        return {"ok": True, "text": text}
    except Exception as e:
        raise HTTPException(502, f"AI 创作失败：{e}") from e


# ── CosyVoice2 / CosyVoice3 声音复刻合成 ──────────────────────
class SynthesizeBody(BaseModel):
    model: str = "cosyvoice3"
    text: str
    voice_id: str = ""
    audio_rel: str = ""
    ref_text: str = ""
    speed: float = 1.0
    lang_code: str = "zh"


@app.post("/api/tts/synthesize")
def api_synthesize(body: SynthesizeBody):
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "请输入要合成的文本")

    voice_name = "临时参考音"
    ref_audio_path: Path | None = None
    ref_text = body.ref_text.strip()

    if body.voice_id:
        voices = _read_json(VOICES_META, [])
        v = next((x for x in voices if x["id"] == body.voice_id), None)
        if not v:
            raise HTTPException(404, "所选音色不存在")
        voice_name = v["name"]
        ref_audio_path = (WORKSPACE / v["audio_rel"]).resolve()
        if not ref_text:
            ref_text = v["ref_text"]
    elif body.audio_rel:
        ref_audio_path = (WORKSPACE / body.audio_rel).resolve()
        if not str(ref_audio_path).startswith(str(WORKSPACE.resolve())):
            raise HTTPException(400, "非法音频路径")

    if not ref_audio_path or not ref_audio_path.exists():
        raise HTTPException(400, "请先选择一个已保存音色，或录制/上传参考音频")
    if not ref_text:
        raise HTTPException(400, "缺少参考音频文本，请先点击「自动识别参考文本」或手动输入")

    item_id = f"gen_{int(time.time())}_{uuid.uuid4().hex[:6]}"
    out_name = f"{time.strftime('%Y%m%d_%H%M%S')}_{body.model}_{_safe_slug(voice_name)}.wav"
    out_path = GENERATED_DIR / out_name

    try:
        with _local_httpx() as c:
            r = c.post(
                f"{tts_service.base_url}/synthesize",
                json={
                    "model": body.model,
                    "text": text,
                    "ref_audio": str(ref_audio_path),
                    "ref_text": ref_text,
                    "output_path": str(out_path),
                    "speed": body.speed,
                    "lang_code": body.lang_code,
                },
            )
            if r.status_code != 200:
                detail = r.json().get("detail") if r.headers.get("content-type", "").startswith("application/json") else r.text
                raise HTTPException(r.status_code, detail)
            res = r.json()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"CosyVoice TTS 服务未启动或不可达，请先点击顶部「启动 TTS 服务」：{e}") from e

    rel = out_path.relative_to(WORKSPACE).as_posix()
    record = {
        "id": item_id,
        "model": body.model,
        "voice_name": voice_name,
        "text": text,
        "speed": body.speed,
        "duration_sec": res.get("duration_sec", 0),
        "elapsed_sec": res.get("elapsed_sec", 0),
        "audio_rel": rel,
        "audio_url": f"/media/{rel}",
        "created_at": time.time(),
    }
    history = _read_json(HISTORY_META, [])
    history.insert(0, record)
    _write_json(HISTORY_META, history[:100])
    return {"ok": True, "item": record}


@app.get("/api/history")
def list_history():
    history = _read_json(HISTORY_META, [])
    valid = [h for h in history if (WORKSPACE / h["audio_rel"]).exists()]
    return {"ok": True, "items": valid}


@app.delete("/api/history/{item_id}")
def delete_history(item_id: str):
    history = _read_json(HISTORY_META, [])
    kept = []
    for h in history:
        if h["id"] == item_id:
            p = WORKSPACE / h["audio_rel"]
            if p.exists():
                p.unlink(missing_ok=True)
        else:
            kept.append(h)
    _write_json(HISTORY_META, kept)
    return {"ok": True}


app.mount("/media", StaticFiles(directory=str(WORKSPACE)), name="media")
app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
