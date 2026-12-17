"""Supervisor / Orchestrator assembly for the DeepAgents Multi-Agent System."""

from __future__ import annotations

from collections.abc import Sequence

from deepagents import CompiledSubAgent, SubAgent, create_deep_agent
from deepagents.backends import LocalShellBackend
from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver

from .config import MASConfig, build_chat_model
from .subagents import build_compiled_qa_subagent, build_default_subagents
from .tools import make_output_archive_tool, make_shared_board_tools

SUPERVISOR_SYSTEM_PROMPT = """你是一个多 Agent 协作系统（MAS）的总控协调者（Supervisor）。
你的核心职责不是事必躬亲，而是高效地拆解复杂任务、并行或串行分派给专业子 Agent，并整合出高质量的最终交付物。

你可以通过 `task` 工具调用以下专业子 Agent：
- `researcher`：联网调研、查资料、整理事实并写入共享黑板。
- `coder`：写代码、查本地仓库、跑数据分析或命令验证，并把结果写入共享黑板。
- `writer`：读取共享黑板素材，撰写结构化 Markdown 报告并归档到 `outputs/mas/`。
- `reviewer`：对阶段产出或最终草稿进行独立质检，给出 PASS / NEEDS_REVISION 反馈。

协作规范：
1. **先拆解再分派**：收到复杂需求时，先拆解为清晰的子任务。若子任务彼此独立（例如“查竞品信息”与“分析本地代码结构”），在同一轮消息中并行调用多个 `task` 工具。
2. **明确任务边界**：每次调用 `task` 时，在 `description` 中清晰写明目标、背景、期望返回格式，以及是否需要读写共享黑板（`shared_board_write` / `shared_board_read`）。
3. **质量闭环**：对于重要交付物，在输出给用户之前，调用 `reviewer` 进行审校；若 `reviewer` 给出 `NEEDS_REVISION`，请安排对应子 Agent 修正后再汇总。
4. **最终汇总**：子 Agent 的回复不会直接展示给用户，你必须基于所有子 Agent 的结果，向用户输出完整、清晰、结构化的最终答复，并说明已归档的文件路径（如有）。
"""


def create_mas_agent(
    *,
    config: MASConfig | None = None,
    supervisor_model: BaseChatModel | None = None,
    subagents: Sequence[SubAgent | CompiledSubAgent] | None = None,
    checkpointer: BaseCheckpointSaver | bool | None = None,
    system_prompt: str | None = None,
):
    """Build and compile the Supervisor + Specialist SubAgents graph.

    Args:
        config: Optional `MASConfig`. Defaults to reading `.env` from project root.
        supervisor_model: Optional pre-built LLM for the Supervisor (useful for tests).
        subagents: Optional custom subagent list. Defaults to `[researcher, coder, writer, reviewer]`.
        checkpointer: LangGraph checkpointer for multi-turn state. Defaults to `MemorySaver()`.
        system_prompt: Optional override for the Supervisor system prompt.
    """
    cfg = config or MASConfig()
    model = supervisor_model or build_chat_model("brain", config=cfg)

    if subagents is not None:
        resolved_subagents: list[SubAgent | CompiledSubAgent] = list(subagents)
    else:
        resolved_subagents = list(
            build_default_subagents(
                config=cfg,
                researcher_model=supervisor_model if supervisor_model is not None else None,
                coder_model=supervisor_model if supervisor_model is not None else None,
                writer_model=supervisor_model if supervisor_model is not None else None,
                reviewer_model=supervisor_model if supervisor_model is not None else None,
            )
        )
        if cfg.include_compiled_qa:
            resolved_subagents.append(build_compiled_qa_subagent())

    board_tools = make_shared_board_tools(cfg.board_dir)
    save_report_tool = make_output_archive_tool(cfg.output_dir)

    memory_paths: list[str] | None = None
    if cfg.enable_memory and (cfg.project_root / "memory" / "AGENTS.md").exists():
        memory_paths = ["./memory/AGENTS.md"]

    skill_paths: list[str] | None = None
    if cfg.enable_skills and (cfg.project_root / "skills").is_dir():
        skill_paths = ["./skills/"]

    resolved_checkpointer = MemorySaver() if checkpointer is None else checkpointer

    return create_deep_agent(
        model=model,
        system_prompt=system_prompt or SUPERVISOR_SYSTEM_PROMPT,
        tools=[*board_tools, save_report_tool],
        subagents=resolved_subagents,
        memory=memory_paths,
        skills=skill_paths,
        checkpointer=resolved_checkpointer,
        backend=LocalShellBackend(
            root_dir=str(cfg.project_root),
            virtual_mode=False,
            inherit_env=True,
        ),
        name="mas_supervisor",
    )
