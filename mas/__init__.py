"""Multi-Agent System (MAS) built on top of DeepAgents.

Provides a modular Supervisor + Specialist SubAgents architecture that
integrates directly with research-cli's `.env` configuration, `LocalShellBackend`,
and `outputs/mas/` artifact directory.
"""

from .config import MASConfig, build_chat_model
from .orchestrator import create_mas_agent
from .subagents import build_compiled_qa_subagent, build_default_subagents

__all__ = [
    "MASConfig",
    "build_chat_model",
    "build_default_subagents",
    "build_compiled_qa_subagent",
    "create_mas_agent",
]
