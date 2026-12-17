"""Configuration and tiered LLM factory for the DeepAgents MAS."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_openai import ChatOpenAI

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "outputs" / "mas"
DEFAULT_BOARD_DIR = DEFAULT_OUTPUT_DIR / "board"

load_dotenv(PROJECT_ROOT / ".env")

ModelTier = Literal["brain", "lite", "small"]


@dataclass
class MASConfig:
    """Runtime configuration for the Multi-Agent System."""

    project_root: Path = PROJECT_ROOT
    output_dir: Path = DEFAULT_OUTPUT_DIR
    board_dir: Path = DEFAULT_BOARD_DIR
    local_base_url: str | None = None
    local_model_name: str | None = None
    temperature: float = 0.5
    timeout: int = 300
    streaming: bool = True
    use_tiered_models: bool = True
    enable_memory: bool = True
    enable_skills: bool = True
    include_compiled_qa: bool = False


def _resolve_tier_env(tier: ModelTier) -> tuple[str | None, str | None, str | None]:
    """Read (api_key, base_url, model_name) for a given tier, falling back to BRAIN_*."""
    prefix = tier.upper()
    api_key = os.getenv(f"{prefix}_API_KEY") or os.getenv("BRAIN_API_KEY")
    base_url = os.getenv(f"{prefix}_API_URL") or os.getenv("BRAIN_API_URL")
    model_name = os.getenv(f"{prefix}_MODEL_NAME") or os.getenv("BRAIN_MODEL_NAME")
    return api_key, base_url, model_name


def build_chat_model(
    tier: ModelTier = "brain",
    *,
    config: MASConfig | None = None,
    temperature: float | None = None,
) -> BaseChatModel:
    """Construct a ChatOpenAI model from `.env` or a local OpenAI-compatible endpoint.

    Supports:
    - Tiered cloud models: `BRAIN_*` (Supervisor), `LITE_*` / `SMALL_*` (SubAgents)
    - Local Apple Silicon MLX server: pass `config.local_base_url` (e.g. `http://127.0.0.1:8080/v1`)
    """
    cfg = config or MASConfig()
    resolved_temp = cfg.temperature if temperature is None else temperature

    if cfg.local_base_url:
        return ChatOpenAI(
            api_key=os.getenv("LOCAL_API_KEY", "mlx-local"),
            base_url=cfg.local_base_url,
            model=cfg.local_model_name or os.getenv("LOCAL_MODEL_NAME", "qwen3.5"),
            temperature=resolved_temp,
            timeout=cfg.timeout,
            streaming=cfg.streaming,
        )

    effective_tier: ModelTier = tier if cfg.use_tiered_models else "brain"
    api_key, base_url, model_name = _resolve_tier_env(effective_tier)

    if not api_key or not model_name:
        raise ValueError(
            f"Missing LLM configuration for tier '{effective_tier}'. "
            "Please configure BRAIN_API_KEY, BRAIN_API_URL, and BRAIN_MODEL_NAME in .env, "
            "or pass --local-url to use a local OpenAI-compatible server."
        )

    return ChatOpenAI(
        api_key=api_key,
        base_url=base_url,
        model=model_name,
        temperature=resolved_temp,
        timeout=cfg.timeout,
        streaming=cfg.streaming,
    )
