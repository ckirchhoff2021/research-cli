"""Data models and Markdown + YAML Frontmatter codec for Knowledge Studio."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Optional

import yaml
from pydantic import BaseModel, Field


KNOWN_FRONTMATTER_KEYS = {
    "id",
    "title",
    "type",
    "category",
    "tags",
    "status",
    "summary",
    "source",
    "created_at",
    "updated_at",
}

WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]+)?(?:\|[^\]]+)?\]\]")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)
FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*(?:\n|$)", re.DOTALL)


def now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def slugify_heading(text: str) -> str:
    cleaned = re.sub(r"[^\w\u4e00-\u9fff\s-]", "", text).strip().lower()
    cleaned = re.sub(r"[\s]+", "-", cleaned)
    return cleaned or "section"


class HeadingItem(BaseModel):
    level: int
    text: str
    anchor: str
    line: int


class ChunkItem(BaseModel):
    chunk_index: int
    heading: str
    anchor: str
    content: str


class DocMeta(BaseModel):
    id: str
    title: str
    type: str = "note"
    category: str = "01_技术与工程"
    tags: list[str] = Field(default_factory=list)
    status: str = "active"
    summary: str = ""
    source: str = ""
    created_at: str = Field(default_factory=now_iso)
    updated_at: str = Field(default_factory=now_iso)
    custom_fields: dict[str, Any] = Field(default_factory=dict)


class DocSummary(DocMeta):
    rel_path: str = ""
    word_count: int = 0
    outlink_count: int = 0
    backlink_count: int = 0


class LinkRef(BaseModel):
    id: str
    title: str
    category: str = ""
    type: str = "note"


class DocDetail(DocMeta):
    content: str = ""
    rel_path: str = ""
    word_count: int = 0
    headings: list[HeadingItem] = Field(default_factory=list)
    outlinks: list[str] = Field(default_factory=list)
    resolved_outlinks: list[LinkRef] = Field(default_factory=list)
    backlinks: list[LinkRef] = Field(default_factory=list)


class DocCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    type: str = "note"
    category: str = "01_技术与工程"
    tags: list[str] = Field(default_factory=list)
    status: str = "active"
    summary: str = ""
    source: str = ""
    content: str = ""
    custom_fields: dict[str, Any] = Field(default_factory=dict)


class DocUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    type: Optional[str] = None
    category: Optional[str] = None
    tags: Optional[list[str]] = None
    status: Optional[str] = None
    summary: Optional[str] = None
    source: Optional[str] = None
    content: Optional[str] = None
    custom_fields: Optional[dict[str, Any]] = None


class RecallRequest(BaseModel):
    query: str = ""
    category: Optional[str] = None
    type: Optional[str] = None
    status: Optional[str] = None
    tag: Optional[str] = None
    mode: str = Field(default="hybrid")  # hybrid | semantic | keyword
    top_k: int = Field(default=12, ge=1, le=50)


class RecallHit(BaseModel):
    doc_id: str
    title: str
    category: str
    type: str
    status: str
    tags: list[str]
    summary: str
    heading: str = ""
    anchor: str = ""
    snippet: str = ""
    score: float = 0.0
    fts_score: Optional[float] = None
    semantic_score: Optional[float] = None
    recall_source: str = "keyword"  # hybrid | semantic | keyword
    updated_at: str = ""
    matched_terms: list[str] = Field(default_factory=list)


class VersionSnapshot(BaseModel):
    version_id: str
    saved_at: str
    size_bytes: int
    title: str = ""


class AskRequest(BaseModel):
    question: str = Field(..., min_length=1)
    category: Optional[str] = None
    type: Optional[str] = None
    tag: Optional[str] = None
    top_k: int = Field(default=5, ge=1, le=15)
    llm_mode: str = Field(default="auto")  # auto | cloud | local
    history: list[dict[str, str]] = Field(default_factory=list)


class StructurizeRequest(BaseModel):
    raw_text: str = Field(..., min_length=1)
    hint_category: Optional[str] = None
    hint_type: Optional[str] = None


class ImportMarkdownRequest(BaseModel):
    filename: str
    raw_markdown: str
    category: Optional[str] = None
    type: Optional[str] = None


def extract_wikilinks(markdown_text: str) -> list[str]:
    seen: set[str] = set()
    links: list[str] = []
    for match in WIKILINK_RE.finditer(markdown_text or ""):
        target = match.group(1).strip()
        if target and target not in seen:
            seen.add(target)
            links.append(target)
    return links


def extract_headings(markdown_text: str) -> list[HeadingItem]:
    headings: list[HeadingItem] = []
    anchor_counts: dict[str, int] = {}
    in_code_block = False
    for idx, line in enumerate((markdown_text or "").splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_code_block = not in_code_block
            continue
        if in_code_block:
            continue
        m = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if m:
            level = len(m.group(1))
            text = m.group(2).strip()
            base_anchor = slugify_heading(text)
            count = anchor_counts.get(base_anchor, 0)
            anchor_counts[base_anchor] = count + 1
            anchor = base_anchor if count == 0 else f"{base_anchor}-{count}"
            headings.append(HeadingItem(level=level, text=text, anchor=anchor, line=idx))
    return headings


def split_into_chunks(markdown_text: str, title: str = "", max_chars: int = 900) -> list[ChunkItem]:
    """Split markdown into heading-aligned chunks for precise section recall."""
    lines = (markdown_text or "").splitlines()
    sections: list[tuple[str, str, list[str]]] = []
    current_heading = title or "正文"
    current_anchor = ""
    current_lines: list[str] = []
    anchor_counts: dict[str, int] = {}
    in_code_block = False

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_code_block = not in_code_block
            current_lines.append(line)
            continue
        if not in_code_block:
            m = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
            if m:
                if any(l.strip() for l in current_lines):
                    sections.append((current_heading, current_anchor, current_lines))
                h_text = m.group(2).strip()
                base_anchor = slugify_heading(h_text)
                count = anchor_counts.get(base_anchor, 0)
                anchor_counts[base_anchor] = count + 1
                current_heading = h_text
                current_anchor = base_anchor if count == 0 else f"{base_anchor}-{count}"
                current_lines = []
                continue
        current_lines.append(line)

    if any(l.strip() for l in current_lines) or not sections:
        sections.append((current_heading, current_anchor, current_lines))

    chunks: list[ChunkItem] = []
    idx = 0
    for heading, anchor, sec_lines in sections:
        text = "\n".join(sec_lines).strip()
        if not text:
            continue
        if len(text) <= max_chars:
            chunks.append(ChunkItem(chunk_index=idx, heading=heading, anchor=anchor, content=text))
            idx += 1
        else:
            # Split long section by paragraphs with small overlap
            paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
            buf = ""
            for p in paragraphs:
                if buf and len(buf) + len(p) + 2 > max_chars:
                    chunks.append(ChunkItem(chunk_index=idx, heading=heading, anchor=anchor, content=buf))
                    idx += 1
                    buf = p
                else:
                    buf = f"{buf}\n\n{p}" if buf else p
            if buf:
                chunks.append(ChunkItem(chunk_index=idx, heading=heading, anchor=anchor, content=buf))
                idx += 1

    if not chunks:
        chunks.append(ChunkItem(chunk_index=0, heading=title or "正文", anchor="", content=""))
    return chunks


def count_words(text: str) -> int:
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text or ""))
    latin = len(re.findall(r"[A-Za-z0-9_]+", text or ""))
    return cjk + latin


def normalize_tags(tags: Any) -> list[str]:
    if not tags:
        return []
    if isinstance(tags, str):
        raw = [t.strip() for t in re.split(r"[,，;；\s]+", tags) if t.strip()]
    elif isinstance(tags, list):
        raw = [str(t).strip() for t in tags if str(t).strip()]
    else:
        raw = [str(tags).strip()]
    seen: set[str] = set()
    out: list[str] = []
    for t in raw:
        t = t.lstrip("#")
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out


def parse_markdown_file(raw_text: str, fallback_id: str, fallback_title: str, fallback_category: str) -> tuple[DocMeta, str]:
    """Parse YAML frontmatter + Markdown body into (DocMeta, body)."""
    raw_text = raw_text.lstrip("\ufeff")
    fm_data: dict[str, Any] = {}
    body = raw_text

    m = FRONTMATTER_RE.match(raw_text)
    if m:
        try:
            loaded = yaml.safe_load(m.group(1))
            if isinstance(loaded, dict):
                fm_data = loaded
        except yaml.YAMLError:
            fm_data = {}
        body = raw_text[m.end():]

    # Infer title from first H1 if missing in frontmatter
    title = str(fm_data.get("title") or "").strip()
    if not title:
        h1 = re.search(r"^#\s+(.+?)\s*$", body, re.MULTILINE)
        title = h1.group(1).strip() if h1 else fallback_title

    custom_fields = {
        k: v for k, v in fm_data.items() if k not in KNOWN_FRONTMATTER_KEYS and v is not None
    }

    now = now_iso()
    meta = DocMeta(
        id=str(fm_data.get("id") or fallback_id).strip(),
        title=title,
        type=str(fm_data.get("type") or "note").strip(),
        category=str(fm_data.get("category") or fallback_category).strip(),
        tags=normalize_tags(fm_data.get("tags")),
        status=str(fm_data.get("status") or "active").strip(),
        summary=str(fm_data.get("summary") or "").strip(),
        source=str(fm_data.get("source") or "").strip(),
        created_at=str(fm_data.get("created_at") or now).strip(),
        updated_at=str(fm_data.get("updated_at") or now).strip(),
        custom_fields=custom_fields,
    )
    return meta, body.strip("\n")


def render_markdown_file(meta: DocMeta, body: str) -> str:
    """Serialize (DocMeta, body) into canonical YAML Frontmatter + Markdown."""
    fm: dict[str, Any] = {
        "id": meta.id,
        "title": meta.title,
        "type": meta.type,
        "category": meta.category,
        "tags": normalize_tags(meta.tags),
        "status": meta.status,
        "summary": meta.summary,
        "source": meta.source,
        "created_at": meta.created_at,
        "updated_at": meta.updated_at,
    }
    for k, v in (meta.custom_fields or {}).items():
        if k not in KNOWN_FRONTMATTER_KEYS and v not in (None, ""):
            fm[k] = v

    yaml_str = yaml.safe_dump(
        fm,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
        width=120,
    ).strip()
    clean_body = (body or "").strip("\n")
    if clean_body:
        return f"---\n{yaml_str}\n---\n\n{clean_body}\n"
    return f"---\n{yaml_str}\n---\n"
