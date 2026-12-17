"""Filesystem storage, schema templates, history snapshots, and seeding for Knowledge Studio."""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from .models import (
    DocCreateRequest,
    DocMeta,
    DocUpdateRequest,
    VersionSnapshot,
    normalize_tags,
    now_iso,
    parse_markdown_file,
    render_markdown_file,
)


PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_KB_ROOT = PROJECT_ROOT / "outputs" / "27_私人知识库"

DEFAULT_SCHEMA: dict[str, Any] = {
    "categories": [
        "01_技术与工程",
        "02_阅读与笔记",
        "03_调研与决策",
        "04_灵感与随想",
    ],
    "statuses": [
        {"value": "draft", "label": "草稿"},
        {"value": "active", "label": "活跃"},
        {"value": "evergreen", "label": "常青"},
        {"value": "archived", "label": "归档"},
    ],
    "types": [
        {
            "value": "note",
            "label": "通用笔记",
            "icon": "📝",
            "template": "## 核心要点\n\n- \n\n## 详细记录\n\n\n## 关联思考\n\n- 相关条目：[[]]\n",
        },
        {
            "value": "research",
            "label": "技术调研",
            "icon": "🔬",
            "template": "## 调研背景与问题\n\n\n## 方案对比\n\n| 方案 | 优点 | 缺点 | 适用场景 |\n| --- | --- | --- | --- |\n| 方案 A |  |  |  |\n| 方案 B |  |  |  |\n\n## 结论与建议\n\n\n## 参考来源\n\n- \n",
        },
        {
            "value": "book",
            "label": "读书笔记",
            "icon": "📚",
            "template": "## 一句话收获\n\n\n## 核心观点摘录\n\n1. \n2. \n\n## 个人启发与行动项\n\n- [ ] \n",
        },
        {
            "value": "concept",
            "label": "概念卡片",
            "icon": "💡",
            "template": "## 定义\n\n\n## 为什么重要\n\n\n## 典型案例\n\n\n## 关联概念\n\n- [[]]\n",
        },
        {
            "value": "decision",
            "label": "决策记录",
            "icon": "🧭",
            "template": "## 决策背景\n\n\n## 备选方案\n\n1. \n2. \n\n## 最终选择与理由\n\n\n## 复盘指标\n\n- \n",
        },
        {
            "value": "snippet",
            "label": "代码/片段",
            "icon": "🧩",
            "template": "## 用途说明\n\n\n## 代码 / 命令\n\n```bash\n\n```\n\n## 注意事项\n\n- \n",
        },
    ],
}


STARTER_DOCS: list[dict[str, Any]] = [
    {
        "id": "kb_welcome_guide",
        "title": "私人知识库使用指南",
        "type": "note",
        "category": "01_技术与工程",
        "tags": ["知识库", "工作流", "Markdown"],
        "status": "evergreen",
        "summary": "介绍本私人知识库的结构化元数据、双链组织、无 Embedding 本地极速召回与版本回滚机制。",
        "source": "Knowledge Studio",
        "content": (
            "## 设计理念\n\n"
            "本知识库采用 **本地优先（Local-First）** 架构，所有知识条目以纯文本 `Markdown + YAML Frontmatter` "
            "保存在 `outputs/27_私人知识库/docs/` 目录下，随时可用任意编辑器查看或用 Git 备份。\n\n"
            "## 四大核心能力\n\n"
            "1. **结构化**：每篇文档自带 `type`、`category`、`tags`、`status`、`summary`、`source` 与自定义属性。\n"
            "2. **可预览**：支持 GFM 表格、代码高亮、任务清单、KaTeX 公式、Mermaid 图表与自动目录大纲（TOC）。\n"
            "3. **可修改**：顶部表单改元数据，下方分屏编辑正文；每次保存自动写入 `.kb/history/` 快照，支持一键回滚。\n"
            "4. **可召回**：纯本地 SQLite FTS5 + 中英文分词 + 章节级 BM25 加权检索，无需 Embedding 模型即可毫秒级召回。\n\n"
            "## 双向链接示例\n\n"
            "- 了解检索原理：[[本地无Embedding精准召回架构]]\n"
            "- 了解卡片笔记法：[[常青笔记写作原则]]\n\n"
            "## 架构流程图\n\n"
            "```mermaid\n"
            "flowchart LR\n"
            "    A[Markdown 文件] --> B[YAML Frontmatter 结构化]\n"
            "    A --> C[SQLite FTS5 章节索引]\n"
            "    C --> D[多字段加权 BM25 召回]\n"
            "    B --> E[分类 / 标签 / 双链过滤]\n"
            "```\n"
        ),
    },
    {
        "id": "kb_fts5_architecture",
        "title": "本地无Embedding精准召回架构",
        "type": "research",
        "category": "03_调研与决策",
        "tags": ["SQLite", "FTS5", "BM25", "检索"],
        "status": "evergreen",
        "summary": "不使用向量 Embedding，通过中英文混合分词 + 章节分块 + 多字段加权 BM25 + 双链/标签关联实现高精度本地召回。",
        "source": "内部架构设计",
        "content": (
            "## 为什么选择无 Embedding 方案\n\n"
            "对于个人知识库（数百至数万篇文档），部署向量模型常带来冷启动慢、内存占用高、中文专有名词匹配漂移等问题。"
            "基于 SQLite FTS5 的纯词法 + 结构化混合方案具备 **零依赖、毫秒级响应、完全可解释** 的优势。\n\n"
            "## 核心召回机制\n\n"
            "| 层次 | 技术手段 | 解决的问题 |\n"
            "| --- | --- | --- |\n"
            "| 词元化 | 中文双字/单字 n-gram + 英文词元 | 同时兼容中文短语与英文术语 |\n"
            "| 多字段加权 | `title > tags > summary > heading > body` | 标题与标签命中优先排在前面 |\n"
            "| 章节分块 | 按 Markdown `#` 标题切分 Chunk | 召回具体章节片段并直接锚点跳转 |\n"
            "| 结构化过滤 | 分类 / 类型 / 状态 / 标签联合筛选 | 缩小候选集，提高精准度 |\n\n"
            "## 相关知识推荐算法\n\n"
            "无需向量即可通过以下公式计算文档相关性：\n\n"
            "$$Score(A, B) = 3.0 \\cdot Link(A, B) + 2.0 \\cdot |Tags_A \\cap Tags_B| + 1.0 \\cdot CategoryMatch(A, B)$$\n\n"
            "## 关联条目\n\n"
            "- [[私人知识库使用指南]]\n"
            "- [[常青笔记写作原则]]\n"
        ),
    },
    {
        "id": "kb_evergreen_notes",
        "title": "常青笔记写作原则",
        "type": "concept",
        "category": "02_阅读与笔记",
        "tags": ["卡片笔记", "知识管理", "写作"],
        "status": "active",
        "summary": "原子化、概念导向、密集双链与持续迭代，让私人知识库随时间产生复利。",
        "source": "Andy Matuschak — Evergreen Notes",
        "content": (
            "## 核心原则\n\n"
            "- **原子化（Atomic）**：每篇笔记聚焦一个清晰主题，便于在不同场景下被独立召回与复用。\n"
            "- **概念导向（Concept-Oriented）**：尽量按概念和问题组织，而不是按日期流水账堆砌。\n"
            "- **密集关联（Densely Linked）**：写新笔记时主动用 `[[标题]]` 链接已有条目，形成知识网络。\n"
            "- **持续演化（Evergreen）**：状态从 `draft` → `active` → `evergreen` 逐步打磨，而非写完即忘。\n\n"
            "## 行动清单\n\n"
            "- [x] 建立统一的结构化 Frontmatter 规范\n"
            "- [x] 支持双向链接与反向引用面板\n"
            "- [ ] 每周复盘一次 `draft` 状态笔记并提炼摘要\n\n"
            "## 关联阅读\n\n"
            "- [[私人知识库使用指南]]\n"
        ),
    },
]


def sanitize_filename(name: str, max_len: int = 80) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", (name or "").strip())
    cleaned = re.sub(r"\s+", "_", cleaned).strip("._ ")
    if not cleaned:
        cleaned = "untitled"
    return cleaned[:max_len]


def sanitize_category(category: str) -> str:
    cleaned = sanitize_filename(category or "01_技术与工程", max_len=60)
    return cleaned or "01_技术与工程"


class KnowledgeStorage:
    """Manages structured Markdown files, schema config, and version snapshots."""

    def __init__(self, kb_root: Optional[Path] = None, seed_if_empty: bool = True):
        self.root = Path(kb_root) if kb_root else DEFAULT_KB_ROOT
        self.docs_dir = self.root / "docs"
        self.meta_dir = self.root / ".kb"
        self.history_dir = self.meta_dir / "history"
        self.schema_path = self.meta_dir / "schema.json"
        self.db_path = self.meta_dir / "index.db"

        self.docs_dir.mkdir(parents=True, exist_ok=True)
        self.meta_dir.mkdir(parents=True, exist_ok=True)
        self.history_dir.mkdir(parents=True, exist_ok=True)

        self._ensure_schema()
        if seed_if_empty and not any(self.docs_dir.rglob("*.md")):
            self._seed_starter_docs()

    def _ensure_schema(self) -> None:
        if not self.schema_path.exists():
            self._atomic_write_text(
                self.schema_path,
                json.dumps(DEFAULT_SCHEMA, ensure_ascii=False, indent=2),
            )
        schema = self.load_schema()
        for cat in schema.get("categories", []):
            (self.docs_dir / sanitize_category(cat)).mkdir(parents=True, exist_ok=True)

    def load_schema(self) -> dict[str, Any]:
        if not self.schema_path.exists():
            return json.loads(json.dumps(DEFAULT_SCHEMA))
        try:
            data = json.loads(self.schema_path.read_text(encoding="utf-8"))
        except Exception:
            data = json.loads(json.dumps(DEFAULT_SCHEMA))
        # Merge any new category folders discovered on disk
        cats = list(data.get("categories", []))
        if self.docs_dir.exists():
            for child in sorted(self.docs_dir.iterdir()):
                if child.is_dir() and not child.name.startswith(".") and child.name not in cats:
                    cats.append(child.name)
        data["categories"] = cats
        return data

    def add_category(self, category_name: str) -> list[str]:
        cat = sanitize_category(category_name)
        (self.docs_dir / cat).mkdir(parents=True, exist_ok=True)
        schema = self.load_schema()
        if cat not in schema["categories"]:
            schema["categories"].append(cat)
            self._atomic_write_text(
                self.schema_path,
                json.dumps(schema, ensure_ascii=False, indent=2),
            )
        return schema["categories"]

    def _seed_starter_docs(self) -> None:
        now = now_iso()
        for item in STARTER_DOCS:
            meta = DocMeta(
                id=item["id"],
                title=item["title"],
                type=item["type"],
                category=item["category"],
                tags=item["tags"],
                status=item["status"],
                summary=item["summary"],
                source=item["source"],
                created_at=now,
                updated_at=now,
            )
            cat_dir = self.docs_dir / sanitize_category(meta.category)
            cat_dir.mkdir(parents=True, exist_ok=True)
            path = cat_dir / f"{sanitize_filename(meta.title)}.md"
            self._atomic_write_text(path, render_markdown_file(meta, item["content"]))

    @staticmethod
    def _atomic_write_text(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + f".tmp.{uuid.uuid4().hex[:8]}")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)

    def _resolve_doc_path(self, rel_path: str) -> Path:
        full = (self.docs_dir / rel_path).resolve()
        docs_root = self.docs_dir.resolve()
        if docs_root not in full.parents and full != docs_root:
            raise ValueError("Invalid document path")
        return full

    def _allocate_path(self, category: str, title: str, existing_path: Optional[Path] = None) -> Path:
        cat_dir = self.docs_dir / sanitize_category(category)
        cat_dir.mkdir(parents=True, exist_ok=True)
        base = sanitize_filename(title)
        candidate = cat_dir / f"{base}.md"
        if existing_path and candidate.resolve() == existing_path.resolve():
            return candidate
        counter = 2
        while candidate.exists():
            if existing_path and candidate.resolve() == existing_path.resolve():
                return candidate
            candidate = cat_dir / f"{base}_{counter}.md"
            counter += 1
        return candidate

    def scan_all_docs(self) -> list[tuple[DocMeta, str, str]]:
        """Scan all markdown files under docs/ and return [(meta, body, rel_path)]."""
        results: list[tuple[DocMeta, str, str]] = []
        seen_ids: set[str] = set()
        for path in sorted(self.docs_dir.rglob("*.md")):
            if any(part.startswith(".") for part in path.relative_to(self.docs_dir).parts):
                continue
            rel = path.relative_to(self.docs_dir).as_posix()
            parts = path.relative_to(self.docs_dir).parts
            fallback_cat = parts[0] if len(parts) > 1 else "01_技术与工程"
            fallback_id = "kb_" + hashlib.sha1(rel.encode("utf-8")).hexdigest()[:10]
            try:
                raw = path.read_text(encoding="utf-8")
            except Exception:
                continue
            meta, body = parse_markdown_file(raw, fallback_id, path.stem, fallback_cat)
            if meta.id in seen_ids:
                meta.id = f"{meta.id}_{hashlib.sha1(rel.encode('utf-8')).hexdigest()[:4]}"
            seen_ids.add(meta.id)
            results.append((meta, body, rel))
        return results

    def find_file_by_id(self, doc_id: str) -> Optional[tuple[Path, DocMeta, str]]:
        for path in sorted(self.docs_dir.rglob("*.md")):
            if any(part.startswith(".") for part in path.relative_to(self.docs_dir).parts):
                continue
            rel = path.relative_to(self.docs_dir).as_posix()
            parts = path.relative_to(self.docs_dir).parts
            fallback_cat = parts[0] if len(parts) > 1 else "01_技术与工程"
            fallback_id = "kb_" + hashlib.sha1(rel.encode("utf-8")).hexdigest()[:10]
            try:
                raw = path.read_text(encoding="utf-8")
            except Exception:
                continue
            meta, body = parse_markdown_file(raw, fallback_id, path.stem, fallback_cat)
            if meta.id == doc_id:
                return path, meta, body
        return None

    def read_by_rel_path(self, rel_path: str) -> tuple[DocMeta, str]:
        path = self._resolve_doc_path(rel_path)
        if not path.exists():
            raise FileNotFoundError(rel_path)
        parts = path.relative_to(self.docs_dir).parts
        fallback_cat = parts[0] if len(parts) > 1 else "01_技术与工程"
        fallback_id = "kb_" + hashlib.sha1(rel_path.encode("utf-8")).hexdigest()[:10]
        raw = path.read_text(encoding="utf-8")
        return parse_markdown_file(raw, fallback_id, path.stem, fallback_cat)

    def _save_snapshot(self, doc_id: str, raw_text: str) -> str:
        doc_hist = self.history_dir / sanitize_filename(doc_id)
        doc_hist.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        snap_path = doc_hist / f"{ts}.md"
        self._atomic_write_text(snap_path, raw_text)
        # Keep latest 30 snapshots per doc
        snaps = sorted(doc_hist.glob("*.md"))
        for old in snaps[:-30]:
            try:
                old.unlink()
            except OSError:
                pass
        return ts

    def list_snapshots(self, doc_id: str) -> list[VersionSnapshot]:
        doc_hist = self.history_dir / sanitize_filename(doc_id)
        if not doc_hist.exists():
            return []
        items: list[VersionSnapshot] = []
        for snap in sorted(doc_hist.glob("*.md"), reverse=True):
            raw = snap.read_text(encoding="utf-8", errors="ignore")
            meta, _ = parse_markdown_file(raw, doc_id, snap.stem, "")
            # Format readable timestamp from filename YYYYMMDD_HHMMSS_ffffff
            stem = snap.stem
            try:
                dt = datetime.strptime(stem[:15], "%Y%m%d_%H%M%S")
                saved_at = dt.strftime("%Y-%m-%d %H:%M:%S")
            except ValueError:
                saved_at = stem
            items.append(
                VersionSnapshot(
                    version_id=stem,
                    saved_at=saved_at,
                    size_bytes=snap.stat().st_size,
                    title=meta.title,
                )
            )
        return items

    def read_snapshot(self, doc_id: str, version_id: str) -> tuple[DocMeta, str]:
        safe_id = sanitize_filename(doc_id)
        safe_ver = sanitize_filename(version_id)
        snap_path = self.history_dir / safe_id / f"{safe_ver}.md"
        if not snap_path.exists():
            raise FileNotFoundError(f"Snapshot {version_id} not found")
        raw = snap_path.read_text(encoding="utf-8")
        return parse_markdown_file(raw, doc_id, safe_ver, "01_技术与工程")

    def create_doc(self, req: DocCreateRequest) -> tuple[DocMeta, str, str]:
        now = now_iso()
        doc_id = f"kb_{datetime.now().strftime('%Y%m%d')}_{uuid.uuid4().hex[:6]}"
        category = sanitize_category(req.category)
        self.add_category(category)
        meta = DocMeta(
            id=doc_id,
            title=req.title.strip(),
            type=(req.type or "note").strip(),
            category=category,
            tags=normalize_tags(req.tags),
            status=(req.status or "active").strip(),
            summary=(req.summary or "").strip(),
            source=(req.source or "").strip(),
            created_at=now,
            updated_at=now,
            custom_fields=req.custom_fields or {},
        )
        path = self._allocate_path(category, meta.title)
        self._atomic_write_text(path, render_markdown_file(meta, req.content))
        rel_path = path.relative_to(self.docs_dir).as_posix()
        return meta, req.content.strip("\n"), rel_path

    def update_doc(self, rel_path: str, req: DocUpdateRequest) -> tuple[DocMeta, str, str]:
        old_path = self._resolve_doc_path(rel_path)
        if not old_path.exists():
            raise FileNotFoundError(rel_path)
        old_raw = old_path.read_text(encoding="utf-8")
        parts = old_path.relative_to(self.docs_dir).parts
        fallback_cat = parts[0] if len(parts) > 1 else "01_技术与工程"
        fallback_id = "kb_" + hashlib.sha1(rel_path.encode("utf-8")).hexdigest()[:10]
        meta, body = parse_markdown_file(old_raw, fallback_id, old_path.stem, fallback_cat)

        # Snapshot previous state before modifying
        self._save_snapshot(meta.id, old_raw)

        new_category = sanitize_category(req.category) if req.category is not None else meta.category
        if req.category is not None:
            self.add_category(new_category)

        updated_meta = DocMeta(
            id=meta.id,
            title=req.title.strip() if req.title is not None else meta.title,
            type=req.type.strip() if req.type is not None else meta.type,
            category=new_category,
            tags=normalize_tags(req.tags) if req.tags is not None else meta.tags,
            status=req.status.strip() if req.status is not None else meta.status,
            summary=req.summary.strip() if req.summary is not None else meta.summary,
            source=req.source.strip() if req.source is not None else meta.source,
            created_at=meta.created_at,
            updated_at=now_iso(),
            custom_fields=req.custom_fields if req.custom_fields is not None else meta.custom_fields,
        )
        new_body = req.content.strip("\n") if req.content is not None else body
        new_raw = render_markdown_file(updated_meta, new_body)

        # Move file if category or title changed
        target_path = self._allocate_path(updated_meta.category, updated_meta.title, existing_path=old_path)
        self._atomic_write_text(target_path, new_raw)
        if target_path.resolve() != old_path.resolve() and old_path.exists():
            old_path.unlink()

        new_rel = target_path.relative_to(self.docs_dir).as_posix()
        return updated_meta, new_body, new_rel

    def restore_snapshot(self, rel_path: str, doc_id: str, version_id: str) -> tuple[DocMeta, str, str]:
        snap_meta, snap_body = self.read_snapshot(doc_id, version_id)
        req = DocUpdateRequest(
            title=snap_meta.title,
            type=snap_meta.type,
            category=snap_meta.category,
            tags=snap_meta.tags,
            status=snap_meta.status,
            summary=snap_meta.summary,
            source=snap_meta.source,
            content=snap_body,
            custom_fields=snap_meta.custom_fields,
        )
        return self.update_doc(rel_path, req)

    def delete_doc(self, rel_path: str) -> str:
        path = self._resolve_doc_path(rel_path)
        if not path.exists():
            raise FileNotFoundError(rel_path)
        raw = path.read_text(encoding="utf-8")
        fallback_id = "kb_" + hashlib.sha1(rel_path.encode("utf-8")).hexdigest()[:10]
        meta, _ = parse_markdown_file(raw, fallback_id, path.stem, "01_技术与工程")
        self._save_snapshot(meta.id, raw)
        path.unlink()
        return meta.id

    def import_markdown(
        self,
        filename: str,
        raw_markdown: str,
        category: Optional[str] = None,
        doc_type: Optional[str] = None,
    ) -> tuple[DocMeta, str, str]:
        stem = Path(filename).stem or "导入文档"
        fallback_cat = sanitize_category(category or "02_阅读与笔记")
        doc_id = f"kb_{datetime.now().strftime('%Y%m%d')}_{uuid.uuid4().hex[:6]}"
        meta, body = parse_markdown_file(raw_markdown, doc_id, stem, fallback_cat)
        if category:
            meta.category = sanitize_category(category)
        if doc_type:
            meta.type = doc_type
        self.add_category(meta.category)
        # Ensure unique ID on import
        if self.find_file_by_id(meta.id) is not None:
            meta.id = doc_id
        meta.updated_at = now_iso()
        path = self._allocate_path(meta.category, meta.title)
        self._atomic_write_text(path, render_markdown_file(meta, body))
        rel_path = path.relative_to(self.docs_dir).as_posix()
        return meta, body, rel_path
