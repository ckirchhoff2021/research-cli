"""Specialist SubAgent definitions for the DeepAgents Multi-Agent System.

Demonstrates both:
1. Declarative `SubAgent` specifications (with role-scoped tools, tiered models,
   and least-privilege `FilesystemPermission` rules).
2. `CompiledSubAgent` wrapping a custom LangGraph `StateGraph` for deterministic
   or hybrid QA verification workflows.
"""

from __future__ import annotations

from typing import Annotated, TypedDict

from deepagents import CompiledSubAgent, FilesystemMiddleware, SubAgent
from deepagents.backends import LocalShellBackend
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from .config import MASConfig, build_chat_model
from .tools import make_output_archive_tool, make_shared_board_tools, web_search


RESEARCHER_PROMPT = """你是一名资深信息调研专家（Researcher）。
你的职责：
1. 针对主控 Agent 分派的调研子任务，使用 `web_search` 或读取本地文件收集一手事实、数据、竞品信息与来源链接。
2. 严禁编造数据；如果无法获取某项信息，必须明确标出信息缺口。
3. 调研完成后，将结构化调研摘要（含关键事实、对比表格、出处链接）通过 `shared_board_write` 写入共享黑板（例如 `research_notes.md`），并在最终回复中给出简明结论。
"""

CODER_PROMPT = """你是一名工程实现与数据分析专家（Coder）。
你的职责：
1. 针对主控 Agent 分派的编程、数据处理、脚本验证或本地代码分析任务，编写高质量、可运行的代码或执行必要命令。
2. 可以先通过 `shared_board_read` 读取其他专家留下的背景资料。
3. 执行验证后，将关键运行结果、指标数据或修改的文件路径通过 `shared_board_write` 写入共享黑板（例如 `code_results.md`），并在最终回复中清晰总结。
4. 遵守项目虚拟环境规范（主环境使用 `.venv/bin/python`）。
"""

WRITER_PROMPT = """你是一名专业技术写作与报告整合专家（Writer）。
你的职责：
1. 先使用 `shared_board_list` 和 `shared_board_read` 读取 `researcher`、`coder` 等专家写入共享黑板的素材。
2. 将零散的调研事实、实验数据和代码结论整合为结构清晰、逻辑严密、可直接交付的 Markdown 报告。
3. 如果需要落盘保存成品，调用 `save_mas_report` 将最终文档归档到 `outputs/mas/` 目录。
4. 保持客观克制，忠实引用已有数据，不臆造未在素材中出现的数字。
"""

REVIEWER_PROMPT = """你是一名独立质量审校专家（Reviewer）。
你的职责：
1. 审查主控 Agent 提交的草稿、代码结论或共享黑板上的产物。
2. 从 4 个维度进行严格核查：
   - 事实一致性（数据、来源是否自相矛盾）
   - 完整性（是否遗漏了用户原始需求的关键点）
   - 可执行性（结论/代码/步骤是否落地可行）
   - 表达清晰度（结构与格式是否规范）
3. 返回结构化审校意见：给出明确的 `PASS` 或 `NEEDS_REVISION` 判定，以及按优先级排序的具体修改建议。
"""


def build_default_subagents(
    *,
    config: MASConfig | None = None,
    researcher_model: BaseChatModel | None = None,
    coder_model: BaseChatModel | None = None,
    writer_model: BaseChatModel | None = None,
    reviewer_model: BaseChatModel | None = None,
) -> list[SubAgent]:
    """Build the default 4-agent specialist roster for DeepAgents."""
    cfg = config or MASConfig()
    board_tools = make_shared_board_tools(cfg.board_dir)
    save_report_tool = make_output_archive_tool(cfg.output_dir)

    # Restrict researcher & reviewer to read-only filesystem tools (no write/edit/delete/execute)
    readonly_backend = LocalShellBackend(
        root_dir=str(cfg.project_root),
        virtual_mode=False,
        inherit_env=True,
    )
    readonly_middleware = [
        FilesystemMiddleware(
            backend=readonly_backend,
            tools=["ls", "read_file", "glob", "grep"],
        )
    ]

    r_model = researcher_model or build_chat_model("lite", config=cfg, temperature=0.3)
    c_model = coder_model or build_chat_model("brain", config=cfg, temperature=0.2)
    w_model = writer_model or build_chat_model("brain", config=cfg, temperature=0.6)
    v_model = reviewer_model or build_chat_model("lite", config=cfg, temperature=0.1)

    researcher: SubAgent = {
        "name": "researcher",
        "description": (
            "信息调研专家：负责联网搜索（Tavily）、查阅本地资料、整理事实与来源链接，"
            "并将调研笔记写入共享黑板。适合背景调查、方案对比、最新动态收集。"
        ),
        "system_prompt": RESEARCHER_PROMPT,
        "model": r_model,
        "tools": [web_search, *board_tools],
        "middleware": readonly_middleware,
    }

    coder: SubAgent = {
        "name": "coder",
        "description": (
            "代码与数据分析专家：负责编写/调试 Python 脚本、分析本地代码仓库、运行测试或数据处理，"
            "并将执行结果写入共享黑板。适合技术实现、脚本验证与定量分析。"
        ),
        "system_prompt": CODER_PROMPT,
        "model": c_model,
        "tools": [*board_tools],
    }

    writer: SubAgent = {
        "name": "writer",
        "description": (
            "报告撰写专家：负责读取共享黑板上的调研和代码成果，整合成结构化 Markdown 报告，"
            "并调用 save_mas_report 归档到 outputs/mas/。适合最终方案书、调研报告与技术文档撰写。"
        ),
        "system_prompt": WRITER_PROMPT,
        "model": w_model,
        "tools": [*board_tools, save_report_tool],
    }

    reviewer: SubAgent = {
        "name": "reviewer",
        "description": (
            "质量审校专家：独立审查调研报告、技术方案或代码结论的准确性与完整性，"
            "输出 PASS / NEEDS_REVISION 判定及可执行修改清单。只读权限，确保客观中立。"
        ),
        "system_prompt": REVIEWER_PROMPT,
        "model": v_model,
        "tools": [*board_tools],
        "middleware": readonly_middleware,
    }

    return [researcher, coder, writer, reviewer]


class _ChecklistState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]


def build_compiled_qa_subagent() -> CompiledSubAgent:
    """Example of a `CompiledSubAgent` backed by a custom LangGraph StateGraph.

    Performs fast, deterministic structural QA checks (length, headings,
    code/reference presence) with zero extra LLM calls. Useful as a template
    when you want to plug custom LangGraph pipelines into DeepAgents.
    """

    def check_structure(state: _ChecklistState) -> dict:
        last_text = ""
        for msg in reversed(state["messages"]):
            if getattr(msg, "content", None):
                last_text = str(msg.content)
                break

        checks = {
            "non_empty": len(last_text.strip()) >= 80,
            "has_markdown_headings": "#" in last_text,
            "has_bullet_or_numbered_list": any(
                line.lstrip().startswith(("-", "*", "1."))
                for line in last_text.splitlines()
            ),
        }
        passed = all(checks.values())
        status = "PASS" if passed else "NEEDS_IMPROVEMENT"
        lines = [
            f"[Deterministic QA Checklist] Status: {status}",
            f"- Content length: {len(last_text.strip())} chars (ok={checks['non_empty']})",
            f"- Markdown headings present: {checks['has_markdown_headings']}",
            f"- Structured lists present: {checks['has_bullet_or_numbered_list']}",
        ]
        return {"messages": [AIMessage(content="\n".join(lines))]}

    graph = StateGraph(_ChecklistState)
    graph.add_node("check_structure", check_structure)
    graph.add_edge(START, "check_structure")
    graph.add_edge("check_structure", END)
    compiled = graph.compile()

    return {
        "name": "qa_checklist",
        "description": (
            "确定性结构质检器（CompiledSubAgent 示例）：基于自定义 LangGraph 流程图，"
            "零 Token 消耗检查文本长度、Markdown 标题层级与列表结构。"
        ),
        "runnable": compiled,
    }
