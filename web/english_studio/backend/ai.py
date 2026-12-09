"""AI 记忆法 / 造句 / 测验生成：调用火山 Ark 文本模型（.env 中的 BRAIN_* 配置）。"""
from __future__ import annotations

import json
import os


def _client():
    from dotenv import dotenv_values
    from openai import OpenAI

    env = dotenv_values(".env")
    return OpenAI(
        base_url=env.get("BRAIN_API_URL") or os.getenv("BRAIN_API_URL"),
        api_key=env.get("BRAIN_API_KEY") or os.getenv("BRAIN_API_KEY"),
    ), env.get("BRAIN_MODEL_NAME") or os.getenv("BRAIN_MODEL_NAME")


def _chat(system: str, user: str, timeout: float = 60) -> str:
    client, model = _client()
    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        temperature=0.8,
        timeout=timeout,
    )
    return (resp.choices[0].message.content or "").strip()


def mnemonic(word: str) -> dict:
    """为一个单词生成：谐音联想 / 词根词缀 / 画面记忆 / 例句。"""
    system = (
        "你是一位极具创意的儿童英语单词记忆教练，擅长用谐音联想、词根拆解、"
        "夸张画面感帮助记忆。回答必须是严格的 JSON，不要输出 markdown 代码块。"
    )
    user = (
        f"为英语单词「{word}」设计记忆法，返回 JSON，字段：\n"
        '{"phonetic":"音标(可留空)","pos":"词性","zh":"中文含义",'
        '"homophone":"中文谐音联想(巧妙且好记,20字内)",'
        '"root":"词根/词缀或拼写规律拆解(30字内,没有就写空字符串)",'
        '"image":"一个夸张有趣的画面联想(40字内)",'
        '"example":"简单英文例句","exampleZh":"例句中文"}\n'
        "只输出 JSON。"
    )
    raw = _chat(system, user)
    raw = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    data = json.loads(raw)
    data["word"] = word
    return data


def mini_story(words: list[str], level: str = "A1") -> dict:
    """用一组单词编一个适合孩子的短故事（中英对照）。"""
    wl = "、".join(words[:12])
    system = "你是儿童英语绘本作家，语言简单温暖、有重复韵律。输出严格 JSON，不要 markdown。"
    user = (
        f"用这些英语单词：{wl}，编一个 4~6 句、适合 {level} 水平小朋友的短故事。"
        '返回 JSON：{"title":"故事英文标题","lines":[{"en":"英文句子","zh":"中文翻译"}]}'
    )
    raw = _chat(system, user)
    raw = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    return json.loads(raw)


def quiz(words: list[str]) -> list[dict]:
    """针对一组词生成情景选择题。"""
    wl = "、".join(words[:15])
    system = "你是英语出题老师，输出严格 JSON，不要 markdown。"
    user = (
        f"围绕这些单词：{wl}，出 5 道四选一英语小题（词义或填空混合），适合小朋友。"
        '返回 JSON 数组：[{"q":"题干(英文)","options":["A..","B..","C..","D.."],'
        '"answer":0,"why":"中文一句解析"}]，answer 为正确选项下标。'
    )
    raw = _chat(system, user)
    raw = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    data = json.loads(raw)
    return data if isinstance(data, list) else data.get("questions", [])
