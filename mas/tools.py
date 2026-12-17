"""Collaboration tools for Multi-Agent System (shared board, web search, output archive)."""

from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path

import httpx
from langchain.tools import tool
from markdownify import markdownify

from .config import DEFAULT_BOARD_DIR, DEFAULT_OUTPUT_DIR


def _safe_filename(name: str, default_ext: str = ".md") -> str:
    """Sanitize a user/agent-supplied filename to prevent path traversal."""
    cleaned = re.sub(r"[^a-zA-Z0-9_\-\u4e00-\u9fff\.]", "_", name.strip())
    cleaned = cleaned.lstrip(".")
    if not cleaned:
        cleaned = f"artifact_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    if "." not in cleaned:
        cleaned += default_ext
    return cleaned


def _fetch_url_markdown(url: str, timeout: float = 10.0) -> str:
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
    }
    try:
        resp = httpx.get(url, headers=headers, timeout=timeout, follow_redirects=True)
        resp.raise_for_status()
        text = markdownify(resp.text)
        return text[:4000]
    except Exception as exc:
        return f"[Fetch error for {url}: {exc}]"


@tool
def web_search(query: str, max_results: int = 3) -> str:
    """Search the web via Tavily and return concise markdown excerpts with URLs.

    Args:
        query: Search query string.
        max_results: Maximum number of search results to fetch (1-5).
    """
    api_key = os.getenv("TAVILY_API_KEY")
    if not api_key:
        return (
            "Web search unavailable: TAVILY_API_KEY is not configured in .env. "
            "Proceed using local workspace files or existing knowledge."
        )

    from tavily import TavilyClient

    clamped = max(1, min(int(max_results), 5))
    client = TavilyClient(api_key=api_key)
    results = client.search(query, max_results=clamped, topic="general")

    blocks: list[str] = []
    for item in results.get("results", []):
        title = item.get("title", "Untitled")
        url = item.get("url", "")
        snippet = item.get("content", "")
        page_md = _fetch_url_markdown(url) if url else snippet
        blocks.append(f"## {title}\n**URL:** {url}\n\n{page_md or snippet}\n---")

    if not blocks:
        return f"No web results found for '{query}'."
    return f"Found {len(blocks)} result(s) for '{query}':\n\n" + "\n".join(blocks)


def make_shared_board_tools(board_dir: Path = DEFAULT_BOARD_DIR) -> list:
    """Create shared blackboard tools bound to a specific board directory.

    Subagents run in isolated context by default; the shared board lets one
    specialist (e.g. `researcher` or `coder`) publish structured intermediate
    notes that downstream specialists (`writer`, `reviewer`) can read directly.
    """
    resolved_dir = Path(board_dir)

    @tool
    def shared_board_write(note_key: str, content: str, author: str = "agent") -> str:
        """Write or overwrite a shared collaboration note on the MAS blackboard.

        Args:
            note_key: Short identifier for the note (e.g. 'research_notes', 'benchmark_data').
            content: Markdown content to share with other agents.
            author: Name of the agent publishing this note.
        """
        resolved_dir.mkdir(parents=True, exist_ok=True)
        filename = _safe_filename(note_key, default_ext=".md")
        target = resolved_dir / filename
        header = (
            f"<!-- author: {author} | updated_at: {datetime.now().isoformat(timespec='seconds')} -->\n\n"
        )
        target.write_text(header + content, encoding="utf-8")
        return f"Saved shared note '{filename}' to {target}"

    @tool
    def shared_board_read(note_key: str) -> str:
        """Read a shared collaboration note from the MAS blackboard.

        Args:
            note_key: Identifier or filename of the note to read.
        """
        filename = _safe_filename(note_key, default_ext=".md")
        target = resolved_dir / filename
        if not target.exists():
            return f"Note '{filename}' does not exist on the shared board."
        return target.read_text(encoding="utf-8")

    @tool
    def shared_board_list() -> str:
        """List all available collaboration notes currently on the MAS blackboard."""
        if not resolved_dir.exists():
            return "Shared board is empty."
        files = sorted(p.name for p in resolved_dir.iterdir() if p.is_file())
        if not files:
            return "Shared board is empty."
        return "Shared board notes:\n" + "\n".join(f"- {name}" for name in files)

    return [shared_board_write, shared_board_read, shared_board_list]


def make_output_archive_tool(output_dir: Path = DEFAULT_OUTPUT_DIR):
    """Create a tool that archives final MAS deliverables into `outputs/mas/`."""
    resolved_dir = Path(output_dir)

    @tool
    def save_mas_report(filename: str, content: str) -> str:
        """Save a final report or deliverable into the `outputs/mas/` archive directory.

        Args:
            filename: Target filename (e.g. 'market_analysis.md').
            content: Complete Markdown or text content to save.
        """
        resolved_dir.mkdir(parents=True, exist_ok=True)
        safe_name = _safe_filename(filename, default_ext=".md")
        target = resolved_dir / safe_name
        target.write_text(content, encoding="utf-8")
        return f"Saved deliverable to {target}"

    return save_mas_report
