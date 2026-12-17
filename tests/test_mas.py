"""Unit tests for the DeepAgents Multi-Agent System (`mas/`)."""

from __future__ import annotations

from pathlib import Path

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage

from mas.config import MASConfig
from mas.orchestrator import create_mas_agent
from mas.run import main as mas_cli_main
from mas.subagents import build_compiled_qa_subagent, build_default_subagents
from mas.tools import make_output_archive_tool, make_shared_board_tools


class _ToolCapableFakeChatModel(GenericFakeChatModel):
    """Fake chat model that accepts `bind_tools` for offline graph execution tests."""

    def bind_tools(self, tools, *, tool_choice=None, **kwargs):
        return self


def _fake_model(*responses: AIMessage) -> _ToolCapableFakeChatModel:
    msgs = list(responses) if responses else [AIMessage(content="Mock supervisor reply")]
    return _ToolCapableFakeChatModel(messages=iter(msgs))


def test_shared_board_tools_roundtrip(tmp_path: Path):
    write_tool, read_tool, list_tool = make_shared_board_tools(tmp_path / "board")

    assert "empty" in list_tool.invoke({}).lower()

    write_msg = write_tool.invoke(
        {"note_key": "research_notes", "content": "# Findings\n- Fact A", "author": "researcher"}
    )
    assert "research_notes.md" in write_msg

    listed = list_tool.invoke({})
    assert "research_notes.md" in listed

    content = read_tool.invoke({"note_key": "research_notes"})
    assert "author: researcher" in content
    assert "Fact A" in content

    missing = read_tool.invoke({"note_key": "nonexistent"})
    assert "does not exist" in missing


def test_output_archive_tool_sanitizes_and_saves(tmp_path: Path):
    save_tool = make_output_archive_tool(tmp_path / "outputs")
    result = save_tool.invoke({"filename": "../demo_report", "content": "# Report\nDone."})
    assert "Saved deliverable" in result

    saved_files = list((tmp_path / "outputs").glob("*.md"))
    assert len(saved_files) == 1
    assert saved_files[0].read_text(encoding="utf-8") == "# Report\nDone."


def test_build_default_subagents_metadata(tmp_path: Path):
    cfg = MASConfig(output_dir=tmp_path / "out", board_dir=tmp_path / "board")
    fake = _fake_model()
    roster = build_default_subagents(
        config=cfg,
        researcher_model=fake,
        coder_model=fake,
        writer_model=fake,
        reviewer_model=fake,
    )

    names = [s["name"] for s in roster]
    assert names == ["researcher", "coder", "writer", "reviewer"]

    by_name = {s["name"]: s for s in roster}
    assert "middleware" in by_name["researcher"]
    assert "middleware" in by_name["reviewer"]
    assert "middleware" not in by_name["coder"]


def test_compiled_qa_subagent_runs_deterministically():
    qa = build_compiled_qa_subagent()
    assert qa["name"] == "qa_checklist"

    sample_report = (
        "# Architecture Review\n\n"
        "- Finding 1: Modular separation of supervisor and subagents.\n"
        "- Finding 2: Least-privilege filesystem permissions for read-only roles.\n"
    )
    out = qa["runnable"].invoke({"messages": [HumanMessage(content=sample_report)]})
    reply = out["messages"][-1].content
    assert "Status: PASS" in reply


def test_create_mas_agent_compiles_and_delegates_to_subagent(tmp_path: Path):
    cfg = MASConfig(
        output_dir=tmp_path / "out",
        board_dir=tmp_path / "board",
        include_compiled_qa=True,
        enable_memory=False,
        enable_skills=False,
    )
    sample_draft = (
        "# Multi-Agent Architecture Summary\n\n"
        "- Supervisor decomposes tasks and delegates via `task`.\n"
        "- Subagents collaborate through `outputs/mas/board/`.\n"
    )
    supervisor_llm = _fake_model(
        AIMessage(
            content="",
            tool_calls=[
                {
                    "id": "call_qa_1",
                    "name": "task",
                    "args": {
                        "subagent_type": "qa_checklist",
                        "description": sample_draft,
                    },
                }
            ],
        ),
        AIMessage(content="QA passed; final report delivered."),
    )
    agent = create_mas_agent(config=cfg, supervisor_model=supervisor_llm)
    assert agent.name == "mas_supervisor"

    res = agent.invoke(
        {"messages": [HumanMessage(content="Review this draft via qa_checklist")]},
        config={"configurable": {"thread_id": "test-thread-1"}},
    )
    tool_msgs = [m for m in res["messages"] if type(m).__name__ == "ToolMessage"]
    assert any("Status: PASS" in str(m.content) for m in tool_msgs)
    assert res["messages"][-1].content == "QA passed; final report delivered."


def test_cli_list_agents_and_dry_run():
    assert mas_cli_main(["--list-agents", "--include-compiled-qa"]) == 0
    assert mas_cli_main(["--dry-run", "--include-compiled-qa"]) == 0
