#!/usr/bin/env python
"""SenseVoiceSmall MLX 本地语音识别（ASR）封装。

兼容 mlx-audio 0.6.x 与 mlx-audio-plus 0.1.8：
直接读取 FunASR/PyTorch 格式的 model.safetensors（无需转换），
配合自带的 am.mvn 和 sentencepiece bpe 词表运行。

用法：
  .venv-tts/bin/python tools/sensevoice_stt.py /path/to/audio.wav
  .venv-tts/bin/python tools/sensevoice_stt.py a.wav --model checkpoints/SenseVoiceSmall --language zh --json

说明：本脚本直接用真实目录并显式导入 SenseVoice 类，不依赖
mlx-audio CLI 按目录名推断架构的逻辑，因此目录名无需包含横杠。
"""

import argparse
import json
import time
from pathlib import Path

import mlx.core as mx

from mlx_audio.stt.models.sensevoice import ModelConfig
from mlx_audio.stt.models.sensevoice.sensevoice import SenseVoiceSmall

DEFAULT_MODEL = str(Path(__file__).resolve().parents[1] / "checkpoints" / "SenseVoiceSmall")


def load_sensevoice(model_path: str) -> SenseVoiceSmall:
    mp = Path(model_path)
    config = ModelConfig.from_dict(json.loads((mp / "config.json").read_text(encoding="utf-8")))
    model = SenseVoiceSmall(config)

    weights = mx.load(str(mp / "model.safetensors"))
    weights = SenseVoiceSmall.sanitize(weights)
    weights = {k: v.astype(mx.float32) for k, v in weights.items()}
    model.load_weights(list(weights.items()), strict=False)
    mx.eval(model.parameters())

    return SenseVoiceSmall.post_load_hook(model, mp)


def main():
    parser = argparse.ArgumentParser(description="SenseVoiceSmall 本地 ASR（MLX）")
    parser.add_argument("audio", help="音频文件路径（任意常见格式，自动重采样到 16kHz）")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="模型目录")
    parser.add_argument("--language", default="auto", choices=["auto", "zh", "en", "ja", "ko", "yue", "nospeech"])
    parser.add_argument("--no-itn", action="store_true", help="关闭逆文本正则化（数字/标点口语化）")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出（含语言/情绪/音频事件）")
    args = parser.parse_args()

    model = load_sensevoice(args.model)

    t0 = time.time()
    result = model.generate(
        args.audio, language=args.language, use_itn=not args.no_itn
    )
    elapsed = time.time() - t0

    if args.json:
        seg = result.segments[0]
        print(json.dumps({
            "text": result.text,
            "language": seg.get("language"),
            "emotion": seg.get("emotion"),
            "event": seg.get("event"),
            "elapsed_sec": round(elapsed, 2),
        }, ensure_ascii=False, indent=2))
    else:
        print(result.text)


if __name__ == "__main__":
    main()
