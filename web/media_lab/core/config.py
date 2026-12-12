"""可视化 .env 配置管理与模块就绪状态检查。"""
from __future__ import annotations

import os
import platform
from pathlib import Path
from typing import Any

from dotenv import dotenv_values

REPO_ROOT = Path(__file__).resolve().parents[3]
ENV_PATH = REPO_ROOT / ".env"

CONFIG_GROUPS: list[dict[str, Any]] = [
    {
        "id": "brain",
        "title": "大脑语言模型 (LLM)",
        "description": "用于剧本编写、绘本分页、播客撰稿与时序公式生成",
        "keys": [
            {"key": "BRAIN_API_URL", "label": "API 地址", "secret": False},
            {"key": "BRAIN_API_KEY", "label": "API Key", "secret": True},
            {"key": "BRAIN_MODEL_NAME", "label": "模型名称", "secret": False},
        ],
    },
    {
        "id": "image",
        "title": "图像生成模型",
        "description": "用于 Image Studio、绘本插图、短剧角色定妆照",
        "keys": [
            {"key": "IMAGE_GEN_BASE_URL", "label": "API 地址", "secret": False},
            {"key": "IMAGE_GEN_API_KEY", "label": "API Key", "secret": True},
            {"key": "IMAGE_GEN_MODEL", "label": "模型名称", "secret": False},
        ],
    },
    {
        "id": "video",
        "title": "视频生成模型",
        "description": "用于 Drama Studio 镜头视频生成与图文转视频",
        "keys": [
            {"key": "VIDEO_GEN_BASE_URL", "label": "API 地址", "secret": False},
            {"key": "VIDEO_GEN_API_KEY", "label": "API Key", "secret": True},
            {"key": "VIDEO_GEN_MODEL", "label": "模型名称", "secret": False},
        ],
    },
    {
        "id": "speech",
        "title": "语音合成与分析 (TTS / ASR)",
        "description": "用于 Podcast Studio、短剧配音与音频转写",
        "keys": [
            {"key": "SPEECH_BASE_URL", "label": "语音 API 地址", "secret": False},
            {"key": "SPEECH_API_KEY", "label": "语音 API Key", "secret": True},
            {"key": "SPEECH_MODEL", "label": "语音模型", "secret": False},
            {"key": "DASHSCOPE_API_KEY", "label": "DashScope API Key", "secret": True},
        ],
    },
    {
        "id": "timeseries",
        "title": "时间序列本地推理 (TimesFM)",
        "description": "用于 TimesFM Studio 连接本地 MLX / PyTorch 推理服务",
        "keys": [
            {"key": "TIMESFM_URL", "label": "本地服务地址", "secret": False, "default": "http://127.0.0.1:8000"},
            {"key": "TIMESFM_MODEL", "label": "默认模型", "secret": False, "default": "timesfm3-mlx"},
        ],
    },
]

ALLOWED_KEYS = {item["key"] for g in CONFIG_GROUPS for item in g["keys"]}


def _mask_secret(val: str) -> str:
    if not val:
        return ""
    if len(val) <= 8:
        return "*" * len(val)
    return f"{val[:4]}{'*' * min(12, len(val) - 8)}{val[-4:]}"


def get_config_snapshot() -> dict[str, Any]:
    """返回分组配置快照（密钥已脱敏）与运行环境摘要。"""
    file_vals = dotenv_values(ENV_PATH) if ENV_PATH.exists() else {}
    groups_out = []
    for g in CONFIG_GROUPS:
        items = []
        configured_count = 0
        for item in g["keys"]:
            key = item["key"]
            raw = os.environ.get(key) or file_vals.get(key) or item.get("default", "")
            is_set = bool(raw)
            if is_set:
                configured_count += 1
            items.append({
                "key": key,
                "label": item["label"],
                "secret": item["secret"],
                "is_set": is_set,
                "value": _mask_secret(raw) if item["secret"] else raw,
            })
        groups_out.append({
            "id": g["id"],
            "title": g["title"],
            "description": g["description"],
            "ready": configured_count >= 2 or (g["id"] == "timeseries"),
            "items": items,
        })

    return {
        "env_path": str(ENV_PATH),
        "env_exists": ENV_PATH.exists(),
        "platform": {
            "system": platform.system(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
        "groups": groups_out,
    }


def update_env_values(updates: dict[str, str]) -> dict[str, Any]:
    """安全更新 .env 中允许的键并同步刷新当前进程环境变量。"""
    clean_updates: dict[str, str] = {}
    for k, v in updates.items():
        if k not in ALLOWED_KEYS:
            continue
        val = (v or "").strip()
        # 如果前端回传了脱敏掩码值，则跳过覆盖原密钥
        if "*" in val and any(item["key"] == k and item["secret"] for g in CONFIG_GROUPS for item in g["keys"]):
            continue
        clean_updates[k] = val

    if not clean_updates:
        return {"updated": [], "snapshot": get_config_snapshot()}

    lines = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
    remaining = dict(clean_updates)
    new_lines: list[str] = []

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            new_lines.append(line)
            continue
        key = stripped.split("=", 1)[0].strip()
        if key in remaining:
            val = remaining.pop(key)
            new_lines.append(f"{key}={val}")
        else:
            new_lines.append(line)

    for key, val in remaining.items():
        new_lines.append(f"{key}={val}")

    ENV_PATH.write_text("\n".join(new_lines) + "\n", encoding="utf-8")

    for key, val in clean_updates.items():
        if val:
            os.environ[key] = val

    return {"updated": sorted(clean_updates.keys()), "snapshot": get_config_snapshot()}
