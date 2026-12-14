"""AI 口播文案创作模块（调用项目 .env 配置的大脑模型）。"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import dotenv_values
from openai import OpenAI

REPO_ROOT = Path(__file__).resolve().parents[3]
ENV_PATH = REPO_ROOT / ".env"

AI_STYLES = [
    {"id": "podcast", "label": "🎙 播客口播", "desc": "自然松弛、像和朋友聊天，带呼吸感"},
    {"id": "story", "label": "📖 故事旁白", "desc": "画面感强、抑扬顿挫、娓娓道来"},
    {"id": "promo", "label": "🔥 短视频解说", "desc": "前3秒抓人眼球、节奏明快、口语有力"},
    {"id": "healing", "label": "🌙 晚安治愈", "desc": "温柔舒缓、语速柔和、抚慰人心"},
    {"id": "news", "label": "📰 资讯速递", "desc": "信息密度高、干练清晰、播音腔"},
]

LENGTH_MAP = {
    "short": "50~90 字（约 15~25 秒口播）",
    "medium": "120~200 字（约 35~55 秒口播）",
    "long": "240~360 字（约 70~100 秒口播）",
}


def _env(key: str) -> str:
    vals = dotenv_values(ENV_PATH) if ENV_PATH.exists() else {}
    return (os.environ.get(key) or vals.get(key) or "").strip()


def generate_speech_text(topic: str, style_id: str = "podcast", length: str = "medium") -> str:
    api_key = _env("BRAIN_API_KEY")
    base_url = _env("BRAIN_API_URL")
    model = _env("BRAIN_MODEL_NAME")
    if not api_key or not base_url or not model:
        raise RuntimeError("未配置大脑模型环境变量（BRAIN_API_KEY / BRAIN_API_URL / BRAIN_MODEL_NAME）")

    style = next((s for s in AI_STYLES if s["id"] == style_id), AI_STYLES[0])
    len_desc = LENGTH_MAP.get(length, LENGTH_MAP["medium"])

    sys_prompt = (
        "你是专业有声内容与口播文案撰稿人。请直接输出适合 TTS 声音克隆朗读的纯口语正文：\n"
        "1. 不要输出标题、序号、舞台提示、括号动作说明或 Markdown 符号（如 **、#、-）；\n"
        "2. 合理使用逗号、句号、感叹号和问号控制朗读停顿与语气；\n"
        f"3. 风格要求：{style['label']}（{style['desc']}）；\n"
        f"4. 字数要求：{len_desc}。"
    )
    client = OpenAI(api_key=api_key, base_url=base_url, timeout=90.0)
    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": f"请围绕以下主题创作一段口播文本：\n{topic.strip()}"},
        ],
        temperature=0.75,
    )
    return (resp.choices[0].message.content or "").strip()
