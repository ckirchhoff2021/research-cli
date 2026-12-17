"""CLI entry point for the DeepAgents Multi-Agent System (MAS).

Examples:
    # List registered specialist subagents
    .venv/bin/python -m mas --list-agents

    # Run a multi-agent collaborative task
    .venv/bin/python -m mas --task "调研本地仓库的 servers/ 架构并写一份简明评审报告"

    # Stream subagent delegation events in real time
    .venv/bin/python -m mas --task "对比 TimesFM 和 Chronos-2 并输出对比表" --stream

    # Interactive multi-turn session
    .venv/bin/python -m mas --interactive

    # Use a local Apple Silicon MLX Qwen3.5 server
    .venv/bin/python -m mas --local-url http://127.0.0.1:8080/v1 --local-model qwen3.5 --task "分析 agent.py"
"""

from __future__ import annotations

import argparse
from datetime import datetime
from typing import Any

from langchain_core.messages import HumanMessage
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table
from rich.tree import Tree

from .config import MASConfig
from .orchestrator import create_mas_agent
from .subagents import build_compiled_qa_subagent, build_default_subagents


def _truncate(text: Any, limit: int = 400) -> str:
    s = "" if text is None else str(text)
    return s if len(s) <= limit else s[:limit] + "..."


def _make_config(thread_id: str | None) -> dict[str, Any]:
    resolved = thread_id or f"mas-{datetime.now().strftime('%Y%m%d%H%M%S')}"
    return {"configurable": {"thread_id": resolved}}


def render_agent_roster(console: Console, include_compiled_qa: bool = False) -> None:
    """Print a table of all registered subagents without making LLM calls."""
    # Use a placeholder object only for inspecting metadata if env vars are missing
    class _StubModel:
        model_name = "(from .env)"

    stub: Any = _StubModel()
    try:
        subagents: list[Any] = list(build_default_subagents())
    except ValueError:
        subagents = list(
            build_default_subagents(
                researcher_model=stub,
                coder_model=stub,
                writer_model=stub,
                reviewer_model=stub,
            )
        )
    if include_compiled_qa:
        subagents.append(build_compiled_qa_subagent())

    table = Table(title="DeepAgents MAS Specialist Roster", show_lines=True)
    table.add_column("SubAgent", style="bold cyan", no_wrap=True)
    table.add_column("Type", style="magenta", no_wrap=True)
    table.add_column("Permissions", style="yellow", no_wrap=True)
    table.add_column("Description", style="white")

    for spec in subagents:
        kind = "CompiledSubAgent" if "runnable" in spec else "SubAgent"
        perms = "read-only (no exec)" if spec.get("middleware") else "workspace r/w + exec"
        if kind == "CompiledSubAgent":
            perms = "deterministic graph"
        table.add_row(spec["name"], kind, perms, spec["description"])

    console.print(table)


def render_execution_trace(messages: list[Any], console: Console) -> None:
    """Display Supervisor delegation and tool call trace as a Rich tree."""
    tree = Tree("[bold blue]MAS Collaboration Trace[/bold blue]")
    has_events = False

    for msg in messages[:-1]:
        msg_type = type(msg).__name__
        if msg_type == "AIMessage" and getattr(msg, "tool_calls", None):
            for tc in msg.tool_calls:
                has_events = True
                name = tc.get("name", "unknown")
                args = tc.get("args", {})
                if name == "task":
                    target = args.get("subagent_type", "general")
                    desc = _truncate(args.get("description", ""), 260)
                    node = tree.add(
                        f"[bold magenta]Delegate -> {target}[/bold magenta]"
                    )
                    node.add(f"[dim]{desc}[/dim]")
                else:
                    node = tree.add(f"[bold cyan]Tool: {name}[/bold cyan]")
                    node.add(f"[dim]{_truncate(args, 240)}[/dim]")
        elif msg_type == "ToolMessage":
            has_events = True
            tool_name = getattr(msg, "name", "tool")
            node = tree.add(f"[green]Result ({tool_name})[/green]")
            node.add(f"[dim]{_truncate(msg.content, 300)}[/dim]")

    if has_events:
        console.print(tree)
        console.print()


def run_once(
    agent: Any,
    task_prompt: str,
    *,
    thread_id: str | None,
    stream: bool,
    console: Console,
) -> str:
    """Invoke the MAS Supervisor on a single prompt and render output."""
    console.print(Panel(f"[bold cyan]Task:[/bold cyan] {task_prompt}", border_style="cyan"))
    run_cfg = _make_config(thread_id)
    payload = {"messages": [HumanMessage(content=task_prompt)]}

    if stream:
        final_answer = ""
        for chunk in agent.stream(payload, config=run_cfg, stream_mode="updates"):
            for node_name, update in chunk.items():
                if not isinstance(update, dict):
                    continue
                msgs = update.get("messages") or []
                for msg in msgs:
                    msg_type = type(msg).__name__
                    if msg_type == "AIMessage" and getattr(msg, "tool_calls", None):
                        for tc in msg.tool_calls:
                            name = tc.get("name", "unknown")
                            args = tc.get("args", {})
                            if name == "task":
                                sub = args.get("subagent_type", "general")
                                console.print(
                                    f"[bold magenta]>>> [{node_name}] Delegating to `{sub}`:[/bold magenta] "
                                    f"[dim]{_truncate(args.get('description', ''), 200)}[/dim]"
                                )
                            else:
                                console.print(
                                    f"[bold cyan]>>> [{node_name}] Tool `{name}`[/bold cyan]"
                                )
                    elif msg_type == "ToolMessage":
                        tname = getattr(msg, "name", "tool")
                        console.print(
                            f"[green]<<< Result ({tname}):[/green] "
                            f"[dim]{_truncate(msg.content, 240)}[/dim]"
                        )
                    elif msg_type == "AIMessage" and getattr(msg, "content", None):
                        final_answer = str(msg.content)

        if final_answer:
            console.print(
                Panel(Markdown(final_answer), title="[bold green]Final Answer[/bold green]", border_style="green")
            )
        return final_answer

    result = agent.invoke(payload, config=run_cfg)
    messages = result.get("messages", [])
    render_execution_trace(messages, console)
    final_msg = messages[-1] if messages else None
    answer = str(getattr(final_msg, "content", final_msg or ""))
    console.print(
        Panel(Markdown(answer), title="[bold green]Final Answer[/bold green]", border_style="green")
    )
    return answer


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m mas",
        description="DeepAgents Multi-Agent System (Supervisor + Specialist SubAgents)",
    )
    parser.add_argument("--task", "-t", type=str, default=None, help="Task prompt to execute")
    parser.add_argument(
        "--interactive", "-i", action="store_true", help="Start an interactive multi-turn MAS REPL"
    )
    parser.add_argument(
        "--stream", "-s", action="store_true", help="Stream delegation and tool events live"
    )
    parser.add_argument(
        "--thread-id", type=str, default=None, help="Conversation thread ID for checkpointer memory"
    )
    parser.add_argument(
        "--list-agents", action="store_true", help="List all configured specialist subagents and exit"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate configuration and compile the MAS graph without calling any LLM",
    )
    parser.add_argument(
        "--include-compiled-qa",
        action="store_true",
        help="Also register the deterministic LangGraph CompiledSubAgent (`qa_checklist`)",
    )
    parser.add_argument(
        "--no-tiered-models",
        action="store_true",
        help="Force all subagents to use BRAIN_* instead of LITE_*/SMALL_* tiers",
    )
    parser.add_argument(
        "--local-url",
        type=str,
        default=None,
        help="Use a local OpenAI-compatible endpoint (e.g. http://127.0.0.1:8080/v1)",
    )
    parser.add_argument(
        "--local-model",
        type=str,
        default=None,
        help="Model name for --local-url (default: qwen3.5)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    console = Console()

    if args.list_agents:
        render_agent_roster(console, include_compiled_qa=args.include_compiled_qa)
        return 0

    cfg = MASConfig(
        local_base_url=args.local_url,
        local_model_name=args.local_model,
        use_tiered_models=not args.no_tiered_models,
        include_compiled_qa=args.include_compiled_qa,
    )

    if args.dry_run:
        from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
        from langchain_core.messages import AIMessage

        fake_llm = GenericFakeChatModel(messages=iter([AIMessage(content="ok")]))
        agent = create_mas_agent(config=cfg, supervisor_model=fake_llm)
        render_agent_roster(console, include_compiled_qa=args.include_compiled_qa)
        console.print(
            f"[bold green]Dry-run OK:[/bold green] compiled graph `{agent.name}` "
            f"(output_dir={cfg.output_dir})"
        )
        return 0

    if not args.task and not args.interactive:
        parser.print_help()
        return 1

    agent = create_mas_agent(config=cfg)
    thread_id = args.thread_id or f"mas-{datetime.now().strftime('%Y%m%d%H%M%S')}"

    if args.interactive:
        console.print(
            Panel(
                "进入 DeepAgents 多 Agent 协作模式（输入 `exit` 或 `quit` 退出）",
                border_style="blue",
            )
        )
        while True:
            try:
                user_input = console.input("[bold cyan]You > [/bold cyan]").strip()
            except (EOFError, KeyboardInterrupt):
                console.print("\n[dim]Bye.[/dim]")
                break
            if not user_input:
                continue
            if user_input.lower() in {"exit", "quit", "q"}:
                break
            run_once(
                agent,
                user_input,
                thread_id=thread_id,
                stream=args.stream,
                console=console,
            )
        return 0

    run_once(
        agent,
        args.task,
        thread_id=thread_id,
        stream=args.stream,
        console=console,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
