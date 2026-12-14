"""常驻内存的 SenseVoiceSmall MLX 语音识别推理服务（运行于 .venv-tts）。

启动方式：
  .venv-tts/bin/python -m servers.stt_server --host 127.0.0.1 --port 8101 --preload

接口：
  GET  /health      — 服务与模型常驻状态
  POST /load        — 预加载 SenseVoiceSmall 到 Apple GPU 内存
  POST /unload      — 卸载模型释放内存
  POST /transcribe  — 上传音频文件（支持 wav/mp3/m4a/webm/ogg）并返回转写文本/语言/情绪/事件
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL_DIR = REPO_ROOT / "checkpoints" / "SenseVoiceSmall"

app = FastAPI(title="SenseVoice MLX Resident STT Server")

_lock = threading.Lock()
_model: Any = None
_model_path: str = str(DEFAULT_MODEL_DIR)
_loaded_at: float | None = None


def _find_ffmpeg() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    # 兼容主 .venv 的 imageio-ffmpeg 二进制
    for pattern in (
        REPO_ROOT / ".venv" / "lib",
        REPO_ROOT / ".venv-tts" / "lib",
    ):
        if pattern.exists():
            for p in pattern.rglob("ffmpeg-macos*"):
                if p.is_file():
                    return str(p)
    try:
        import imageio_ffmpeg  # type: ignore

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _ensure_wav_16k(src_path: Path, dst_path: Path) -> Path:
    """将浏览器麦克风录制的 webm/ogg 或 mp3/m4a 转为 16kHz 单声道 WAV，避免解码异常。"""
    if src_path.suffix.lower() == ".wav":
        return src_path
    ffmpeg = _find_ffmpeg()
    if not ffmpeg:
        return src_path
    subprocess.run(
        [
            ffmpeg, "-y", "-i", str(src_path),
            "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le",
            str(dst_path),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return dst_path


def load_sensevoice(model_path: str | None = None) -> dict[str, Any]:
    global _model, _model_path, _loaded_at
    target = model_path or _model_path
    with _lock:
        if _model is not None and _model_path == target:
            return {"ok": True, "loaded": True, "model_path": _model_path, "cached": True}

        t0 = time.time()
        import mlx.core as mx
        from mlx_audio.stt.models.sensevoice import ModelConfig
        from mlx_audio.stt.models.sensevoice.sensevoice import SenseVoiceSmall

        mp = Path(target)
        if not mp.exists():
            raise FileNotFoundError(f"SenseVoiceSmall 模型目录不存在: {mp}")

        config = ModelConfig.from_dict(json.loads((mp / "config.json").read_text(encoding="utf-8")))
        model = SenseVoiceSmall(config)
        weights = mx.load(str(mp / "model.safetensors"))
        weights = SenseVoiceSmall.sanitize(weights)
        weights = {k: v.astype(mx.float32) for k, v in weights.items()}
        model.load_weights(list(weights.items()), strict=False)
        mx.eval(model.parameters())
        model = SenseVoiceSmall.post_load_hook(model, mp)

        _model = model
        _model_path = str(mp)
        _loaded_at = time.time()
        return {
            "ok": True,
            "loaded": True,
            "model_path": _model_path,
            "cached": False,
            "load_sec": round(_loaded_at - t0, 2),
        }


def unload_sensevoice() -> dict[str, Any]:
    global _model, _loaded_at
    with _lock:
        _model = None
        _loaded_at = None
        gc.collect()
        try:
            import mlx.core as mx

            mx.clear_cache()
        except Exception:
            pass
    return {"ok": True, "loaded": False}


@app.get("/health")
def health():
    return {
        "ok": True,
        "service": "sensevoice-stt",
        "loaded": _model is not None,
        "model_path": _model_path,
        "loaded_at": _loaded_at,
    }


@app.post("/load")
def api_load(model_path: str | None = None):
    try:
        return load_sensevoice(model_path)
    except Exception as e:
        raise HTTPException(500, str(e)) from e


@app.post("/unload")
def api_unload():
    return unload_sensevoice()


@app.post("/transcribe")
async def api_transcribe(
    file: UploadFile = File(...),
    language: str = Form("auto"),
    use_itn: bool = Form(True),
):
    if _model is None:
        load_sensevoice()

    suffix = Path(file.filename or "audio.webm").suffix or ".webm"
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(400, "上传的音频文件为空")

    with tempfile.TemporaryDirectory(prefix="sv_stt_") as td:
        src = Path(td) / f"input{suffix}"
        src.write_bytes(raw_bytes)
        wav = Path(td) / "norm.wav"
        try:
            audio_path = _ensure_wav_16k(src, wav)
        except Exception as e:
            raise HTTPException(400, f"音频转码失败：{e}") from e

        with _lock:
            t0 = time.time()
            result = _model.generate(str(audio_path), language=language, use_itn=use_itn)
            elapsed = round(time.time() - t0, 2)

    seg = result.segments[0] if getattr(result, "segments", None) else {}
    return {
        "ok": True,
        "text": (result.text or "").strip(),
        "language": seg.get("language", language),
        "emotion": seg.get("emotion", "neutral"),
        "event": seg.get("event", "Speech"),
        "elapsed_sec": elapsed,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="SenseVoiceSmall MLX Resident STT Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8101)
    parser.add_argument("--model", default=str(DEFAULT_MODEL_DIR))
    parser.add_argument("--preload", action="store_true", help="启动时立即加载模型常驻内存")
    args = parser.parse_args()

    global _model_path
    _model_path = args.model
    if args.preload:
        print(f"[STT] 正在预加载 SenseVoiceSmall: {_model_path}")
        info = load_sensevoice(_model_path)
        print(f"[STT] 模型已常驻内存（耗时 {info.get('load_sec', 0)}s）")

    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
