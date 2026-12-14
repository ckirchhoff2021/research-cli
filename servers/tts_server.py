"""常驻内存的 CosyVoice2 / CosyVoice3 MLX 声音复刻推理服务（运行于 .venv-cosyvoice）。

启动方式：
  .venv-cosyvoice/bin/python -m servers.tts_server --host 127.0.0.1 --port 8102 --preload cosyvoice3

接口：
  GET  /health      — 服务状态及当前常驻内存的模型列表
  POST /load        — 预加载指定模型（cosyvoice2 / cosyvoice3）到 Apple GPU 内存
  POST /unload      — 卸载指定或全部模型释放内存
  POST /synthesize  — 声音复刻合成，直接复用常驻模型不重复加载
"""
from __future__ import annotations

import argparse
import gc
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

REPO_ROOT = Path(__file__).resolve().parents[1]
MODEL_REGISTRY = {
    "cosyvoice3": {
        "name": "CosyVoice3-0.5B-fp16",
        "path": REPO_ROOT / "checkpoints" / "CosyVoice3-0.5B-fp16",
    },
    "cosyvoice2": {
        "name": "CosyVoice2-0.5B-fp16",
        "path": REPO_ROOT / "checkpoints" / "CosyVoice2-0.5B-fp16",
    },
}

app = FastAPI(title="CosyVoice2/3 MLX Resident TTS Server")

_lock = threading.Lock()
_models: dict[str, Any] = {}
_loaded_at: dict[str, float] = {}


def _find_ffmpeg() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    for pattern in (REPO_ROOT / ".venv" / "lib", REPO_ROOT / ".venv-cosyvoice" / "lib"):
        if pattern.exists():
            for p in pattern.rglob("ffmpeg-macos*"):
                if p.is_file():
                    return str(p)
    return None


def _prepare_ref_wav(ref_path: Path, td: Path) -> Path:
    if ref_path.suffix.lower() in {".wav", ".mp3", ".flac"}:
        return ref_path
    ffmpeg = _find_ffmpeg()
    if not ffmpeg:
        return ref_path
    dst = td / "ref_norm.wav"
    subprocess.run(
        [ffmpeg, "-y", "-i", str(ref_path), "-ar", "24000", "-ac", "1", str(dst)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return dst


def load_tts_model(model_key: str) -> dict[str, Any]:
    if model_key not in MODEL_REGISTRY:
        raise ValueError(f"不支持的模型: {model_key}，可选: {list(MODEL_REGISTRY)}")
    info = MODEL_REGISTRY[model_key]
    model_dir = info["path"]
    if not model_dir.exists():
        raise FileNotFoundError(f"模型目录不存在: {model_dir}")

    with _lock:
        if model_key in _models:
            return {"ok": True, "model": model_key, "cached": True, "loaded_models": list(_models.keys())}

        t0 = time.time()
        from mlx_audio.tts.utils import load_model

        model = load_model(model_path=str(model_dir))
        _models[model_key] = model
        _loaded_at[model_key] = time.time()
        return {
            "ok": True,
            "model": model_key,
            "cached": False,
            "load_sec": round(_loaded_at[model_key] - t0, 2),
            "loaded_models": list(_models.keys()),
        }


def unload_tts_model(model_key: str | None = None) -> dict[str, Any]:
    with _lock:
        if model_key:
            _models.pop(model_key, None)
            _loaded_at.pop(model_key, None)
        else:
            _models.clear()
            _loaded_at.clear()
        gc.collect()
        try:
            import mlx.core as mx

            mx.clear_cache()
        except Exception:
            pass
    return {"ok": True, "loaded_models": list(_models.keys())}


@app.get("/health")
def health():
    available = {
        k: {"name": v["name"], "exists": v["path"].exists(), "loaded": k in _models, "loaded_at": _loaded_at.get(k)}
        for k, v in MODEL_REGISTRY.items()
    }
    return {
        "ok": True,
        "service": "cosyvoice-tts",
        "loaded_models": list(_models.keys()),
        "models": available,
    }


class LoadBody(BaseModel):
    model: str = "cosyvoice3"


@app.post("/load")
def api_load(body: LoadBody):
    try:
        return load_tts_model(body.model)
    except Exception as e:
        raise HTTPException(500, str(e)) from e


class UnloadBody(BaseModel):
    model: str | None = None


@app.post("/unload")
def api_unload(body: UnloadBody):
    return unload_tts_model(body.model)


class SynthesizeBody(BaseModel):
    model: str = "cosyvoice3"
    text: str
    ref_audio: str
    ref_text: str
    output_path: str
    speed: float = 1.0
    lang_code: str = "zh"


def _split_sentences(text: str, max_chars: int = 55) -> list[str]:
    """按标点将长文本切分为 25~55 字的自然短句，避免 CosyVoice 长序列 O(L^2) 变慢。"""
    cleaned = re.sub(r"\s+", " ", text.strip())
    if len(cleaned) <= max_chars:
        return [cleaned]

    # 先按句末标点切分
    raw_parts = re.split(r"(?<=[。！？!?；;\n])", cleaned)
    pieces: list[str] = []
    for part in raw_parts:
        p = part.strip()
        if not p:
            continue
        if len(p) <= max_chars:
            pieces.append(p)
        else:
            # 过长单句再按逗号/顿号切分
            sub_parts = re.split(r"(?<=[，,、：:])", p)
            buf = ""
            for sp in sub_parts:
                if len(buf) + len(sp) <= max_chars:
                    buf += sp
                else:
                    if buf.strip():
                        pieces.append(buf.strip())
                    buf = sp
            if buf.strip():
                pieces.append(buf.strip())

    # 合并过短碎片（<18 字）以保持自然语调
    merged: list[str] = []
    for p in pieces:
        if merged and len(merged[-1]) + len(p) <= max_chars and (len(merged[-1]) < 18 or len(p) < 12):
            merged[-1] += p
        else:
            merged.append(p)
    return merged or [cleaned]


def _concat_with_pause(segments: list[np.ndarray], sr: int, pause_sec: float = 0.12) -> np.ndarray:
    """对各句音频做 10ms 淡入淡出并插入自然句间停顿，消除拼接爆音。"""
    if len(segments) == 1:
        return segments[0]
    fade = max(1, int(sr * 0.01))
    pause = np.zeros(int(sr * pause_sec), dtype=np.float32)
    out: list[np.ndarray] = []
    for idx, seg in enumerate(segments):
        s = seg.astype(np.float32, copy=True)
        if len(s) > fade * 2:
            ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
            s[:fade] *= ramp
            s[-fade:] *= ramp[::-1]
        out.append(s)
        if idx < len(segments) - 1:
            out.append(pause)
    return np.concatenate(out)


@app.post("/synthesize")
def api_synthesize(body: SynthesizeBody):
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "待合成文本不能为空")
    ref_path = Path(body.ref_audio)
    if not ref_path.exists():
        raise HTTPException(404, f"参考音频不存在: {body.ref_audio}")
    ref_text = body.ref_text.strip()
    if not ref_text:
        raise HTTPException(400, "声音复刻需要参考音频对应的文本（ref_text），可先点「自动识别」")

    if body.model not in _models:
        load_tts_model(body.model)

    out_path = Path(body.output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    sentences = _split_sentences(text, max_chars=55)

    with tempfile.TemporaryDirectory(prefix="cv_tts_") as td:
        norm_ref = _prepare_ref_wav(ref_path, Path(td))
        with _lock:
            import mlx.core as mx
            from mlx_audio.tts.generate import load_audio

            device_str = str(mx.default_device())
            t0 = time.time()
            model = _models[body.model]
            sr = int(model.sample_rate)
            ref_arr = load_audio(str(norm_ref), sample_rate=sr, volume_normalize=False)

            print(f"[TTS] 开始合成 ({body.model} @ {device_str})：共 {len(text)} 字，切分为 {len(sentences)} 句")
            sent_audios: list[np.ndarray] = []
            for idx, sent in enumerate(sentences, 1):
                st = time.time()
                results = model.generate(
                    text=sent,
                    speed=max(0.5, min(2.0, float(body.speed))),
                    lang_code=body.lang_code or "zh",
                    ref_audio=ref_arr,
                    ref_text=ref_text,
                    verbose=False,
                )
                chunks = [np.asarray(r.audio, dtype=np.float32).reshape(-1) for r in results]
                if chunks:
                    seg = np.concatenate(chunks)
                    sent_audios.append(seg)
                    print(f"[TTS]   第 {idx}/{len(sentences)} 句完成 ({len(sent)}字 -> {len(seg)/sr:.1f}s音频，耗时 {time.time()-st:.1f}s)")

            if not sent_audios:
                raise HTTPException(500, "模型未生成任何音频数据")

            full_audio = _concat_with_pause(sent_audios, sr, pause_sec=0.12)
            sf.write(str(out_path), full_audio, sr)
            mx.clear_cache()
            elapsed = round(time.time() - t0, 2)
            duration = round(len(full_audio) / sr, 2)
            print(f"[TTS] ✅ 合成完成：{duration}s 音频，总耗时 {elapsed}s (RTF={elapsed/max(duration,0.1):.2f})")

    return {
        "ok": True,
        "model": body.model,
        "device": device_str,
        "chunks": len(sentences),
        "output_path": str(out_path),
        "sample_rate": sr,
        "duration_sec": duration,
        "elapsed_sec": elapsed,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="CosyVoice2/3 MLX Resident TTS Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8102)
    parser.add_argument("--preload", default="", help="启动时预加载的模型，逗号分隔，如 cosyvoice3 或 cosyvoice2,cosyvoice3")
    args = parser.parse_args()

    for key in [x.strip() for x in args.preload.split(",") if x.strip()]:
        if key in MODEL_REGISTRY:
            print(f"[TTS] 正在预加载 {key}...")
            info = load_tts_model(key)
            print(f"[TTS] {key} 已常驻内存（耗时 {info.get('load_sec', 0)}s）")

    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
