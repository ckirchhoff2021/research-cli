"""Picture Book Studio 核心业务流水线（增强版）。

- 复用 skills/image-generator/scripts/generator.py 完成绘本插图与角色参考图生成
- 支持故事绘本 / 知识科普绘本 / 从 Drama Studio 剧本导入
- 内置强容错 JSON 解析、页面增删排序、角色增删、历史版本回退、翻页交互 HTML & Markdown 导出
"""
from __future__ import annotations

import html
import importlib.util
import json
import os
import re
import shutil
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

from dotenv import dotenv_values, load_dotenv
from openai import OpenAI

load_dotenv()

REPO_ROOT = Path(__file__).resolve().parents[3]
ENV_PATH = REPO_ROOT / ".env"
OUTPUTS_DIR = REPO_ROOT / "outputs"
WORKSPACE = OUTPUTS_DIR / "24_绘本工作室"
REFS_DIR = WORKSPACE / "refs"
WORKSPACE.mkdir(parents=True, exist_ok=True)
REFS_DIR.mkdir(parents=True, exist_ok=True)

STYLE_PRESETS = [
    {
        "id": "watercolor",
        "name": "温暖水彩绘本",
        "swatch": ["#f6d3a5", "#e89f71", "#6c9a8b"],
        "desc": "纸纹水彩、柔光暖调，适合童话与睡前故事",
        "prompt": "Warm hand-painted children's picture book watercolor illustration, soft cold-press paper texture, gentle golden sunlight, delicate ink outlines, cozy storytelling atmosphere, rich background details, no text, no watermark",
    },
    {
        "id": "ghibli",
        "name": "宫崎骏治愈手绘",
        "swatch": ["#8ecae6", "#90be6d", "#f9c74f"],
        "desc": "云海草地与电影级手绘光影，极具治愈感",
        "prompt": "Studio Ghibli inspired hand-drawn animation film still, lush painterly nature background, expressive characters, warm atmospheric sunlight, fluffy clouds, cinematic composition, no text, no watermark",
    },
    {
        "id": "ink_wash",
        "name": "新中式水墨国风",
        "swatch": ["#d8d2c5", "#4a6b6b", "#b5654b"],
        "desc": "宣纸留白与青绿设色，适合古风与节气故事",
        "prompt": "Modern Chinese ink-wash picture book illustration on rice paper texture, poetic misty mountains, elegant mineral pigments, refined brushwork, serene Oriental aesthetic, no text, no watermark",
    },
    {
        "id": "crayon",
        "name": "油画棒童趣风",
        "swatch": ["#ffadad", "#ffd6a5", "#a0c4ff"],
        "desc": "厚涂蜡笔与彩铅肌理，生动活泼适合低幼启蒙",
        "prompt": "Playful oil pastel and colored pencil children's book illustration, thick tactile strokes, vibrant warm palette, charming storybook composition, handcrafted texture, no text, no watermark",
    },
    {
        "id": "cinematic_3d",
        "name": "皮克斯电影质感",
        "swatch": ["#3a86ff", "#ffbe0b", "#fb5607"],
        "desc": "柔和 3D 渲染与微缩光影，角色表情细腻",
        "prompt": "Pixar animated feature film still, soft subsurface scattering, cinematic rim lighting, expressive stylized characters, rich miniature world details, warm depth of field, no text, no watermark",
    },
    {
        "id": "french_flat",
        "name": "法式扁平艺术插画",
        "swatch": ["#264653", "#2a9d8f", "#e76f51"],
        "desc": "几何构成与高级撞色，适合科普与全年龄读物",
        "prompt": "Editorial French flat vector gouache picture book illustration, bold geometric shapes, sophisticated muted color blocking, subtle risograph grain texture, artistic composition, no text, no watermark",
    },
    {
        "id": "colored_pencil",
        "name": "日系治愈彩铅",
        "swatch": ["#f4e4d4", "#d9a79c", "#8ea893"],
        "desc": "细腻彩铅笔触与淡雅空气感，适合日常成长故事",
        "prompt": "Japanese healing colored pencil storybook illustration, fine delicate hatching, soft pastel palette, airy negative space, gentle everyday warmth, no text, no watermark",
    },
    {
        "id": "vintage_print",
        "name": "复古版画童话",
        "swatch": ["#3d405b", "#e07a5f", "#f2cc8f"],
        "desc": "木刻版画与复古印刷肌理，适合寓言与奇幻冒险",
        "prompt": "Vintage European woodblock print fairytale illustration, textured matte paper, rich ochre navy and terracotta palette, intricate folk-art details, timeless storybook charm, no text, no watermark",
    },
]

ASPECT_PRESETS = [
    {"id": "16:9", "label": "16:9 横版宽屏绘本", "size": "2K", "hint": "wide 16:9 horizontal picture book spread composition"},
    {"id": "4:3", "label": "4:3 经典图画书", "size": "2K", "hint": "classic 4:3 picture book illustration composition"},
    {"id": "1:1", "label": "1:1 方形精装绘本", "size": "2K", "hint": "balanced 1:1 square storybook illustration composition"},
    {"id": "3:4", "label": "3:4 竖版读物", "size": "2K", "hint": "vertical 3:4 portrait picture book page composition"},
]

IDEA_TEMPLATES = [
    {
        "mode": "story",
        "title": "追星星的小狐狸",
        "audience": "儿童（4-8岁）",
        "style_id": "watercolor",
        "page_count": 8,
        "idea": "一只总怕黑的小红狐狸阿橘，听说山顶有一颗掉下来的小星星。为了不再害怕夜晚，它背上小灯笼出发寻找星星，路上遇到怕冷的刺猬和迷路的萤火虫，大家互相照亮，最后发现真正的光其实一直藏在自己心里。",
    },
    {
        "mode": "knowledge",
        "title": "一滴水的奇幻旅行",
        "audience": "儿童（4-8岁）",
        "style_id": "french_flat",
        "page_count": 8,
        "idea": "以拟人化的水滴“小蓝”为主角，用生动有趣的故事科普自然界水循环：从大海被太阳晒成水蒸气飞上天空，结成白云、变成雨滴落到高山溪流、滋润森林麦田，最后回到大海。",
    },
    {
        "mode": "story",
        "title": "云端修钟人",
        "audience": "全年龄治愈",
        "style_id": "ghibli",
        "page_count": 8,
        "idea": "在漂浮在云海之上的小镇里，有一位老修钟师和他的机械小鸟。有一天全镇的时间突然慢了下来，人们才发现原来是每个人心里都藏着一件没来得及道别的温柔小事。",
    },
    {
        "mode": "knowledge",
        "title": "二十四节气小画册",
        "audience": "全年龄治愈",
        "style_id": "ink_wash",
        "page_count": 8,
        "idea": "跟着穿着青布小衫的孩童“青禾”，按春夏秋冬四个季节精选 8 个代表节气（立春、清明、立夏、夏至、立秋、白露、立冬、大雪），展现每个节气的物候、美食与自然之美。",
    },
]


def _env(key: str, default: str = "") -> str:
    file_vals = dotenv_values(ENV_PATH) if ENV_PATH.exists() else {}
    return (os.environ.get(key) or file_vals.get(key) or default).strip()


def _slugify(title: str) -> str:
    clean = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", title.strip()).strip("_")
    return clean[:40] or f"book_{int(time.time())}"


def _book_dir(book_id: str) -> Path:
    d = (WORKSPACE / book_id).resolve()
    if not str(d).startswith(str(WORKSPACE.resolve())):
        raise ValueError("非法 book_id")
    return d


def _extract_json(raw: str) -> dict[str, Any]:
    """强容错 JSON 提取：兼容代码块、前后解释文字、尾逗号等常见 LLM 输出偏差。"""
    text = (raw or "").strip()
    if not text:
        raise ValueError("模型返回为空，请检查大脑模型配置或稍后重试")

    # 1. 剥离 markdown 代码块
    m_fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if m_fence:
        text = m_fence.group(1).strip()

    # 2. 截取首个 { 到末个 }
    first = text.find("{")
    last = text.rfind("}")
    if first != -1 and last != -1 and last > first:
        text = text[first : last + 1]

    # 3. 直接尝试解析
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # 4. 清理尾逗号后再试
    cleaned = re.sub(r",\s*([}\]])", r"\1", text)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as e:
        snippet = text[:260].replace("\n", " ")
        raise ValueError(f"模型返回的 JSON 无法解析（{e.msg}）。片段：{snippet}...") from e


def _load_image_generator():
    script_path = REPO_ROOT / "skills" / "image-generator" / "scripts" / "generator.py"
    spec = importlib.util.spec_from_file_location("pb_image_generator", str(script_path))
    if not spec or not spec.loader:
        raise RuntimeError(f"无法加载图像生成脚本: {script_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    base_url = _env("IMAGE_GEN_BASE_URL")
    api_key = _env("IMAGE_GEN_API_KEY")
    model = _env("IMAGE_GEN_MODEL")
    if not base_url or not api_key or not model:
        raise RuntimeError("未配置图像生成环境变量（IMAGE_GEN_BASE_URL / IMAGE_GEN_API_KEY / IMAGE_GEN_MODEL）")
    return mod.ImageGenerator(base_url, api_key, model)


def _get_llm_client() -> tuple[OpenAI, str]:
    api_key = _env("BRAIN_API_KEY")
    base_url = _env("BRAIN_API_URL")
    model = _env("BRAIN_MODEL_NAME")
    if not api_key or not base_url or not model:
        raise RuntimeError("未配置大脑模型环境变量（BRAIN_API_KEY / BRAIN_API_URL / BRAIN_MODEL_NAME）")
    return OpenAI(api_key=api_key, base_url=base_url, timeout=180.0), model


def _download_image(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        dest.write_bytes(resp.read())


def list_drama_projects() -> list[dict[str, Any]]:
    """列出 Drama Studio 中已有项目，支持一键导入剧本改编为绘本。"""
    items = []
    for pf in sorted(OUTPUTS_DIR.glob("*/project.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            data = json.loads(pf.read_text(encoding="utf-8"))
            title = data.get("title") or data.get("script", {}).get("title") or pf.parent.name
            idea = data.get("idea") or data.get("script", {}).get("synopsis") or ""
            shots = data.get("shots") or data.get("script", {}).get("shots") or []
            if title or shots:
                items.append({
                    "id": pf.parent.name,
                    "title": title,
                    "idea": idea,
                    "shot_count": len(shots),
                })
        except Exception:
            continue
    return items[:20]


def get_drama_script_text(project_id: str) -> dict[str, str]:
    pf = (OUTPUTS_DIR / project_id / "project.json").resolve()
    if not str(pf).startswith(str(OUTPUTS_DIR.resolve())) or not pf.exists():
        raise FileNotFoundError(f"找不到短剧项目: {project_id}")
    data = json.loads(pf.read_text(encoding="utf-8"))
    title = data.get("title") or data.get("script", {}).get("title") or project_id
    lines = [f"原剧本标题：{title}"]
    synopsis = data.get("idea") or data.get("script", {}).get("synopsis")
    if synopsis:
        lines.append(f"故事梗概：{synopsis}")
    chars = data.get("characters") or data.get("script", {}).get("characters") or []
    if chars:
        lines.append("角色设定：")
        for c in chars:
            lines.append(f"- {c.get('name', '')}：{c.get('appearance', '') or c.get('description', '')}")
    shots = data.get("shots") or data.get("script", {}).get("shots") or []
    if shots:
        lines.append("分镜剧情：")
        for i, s in enumerate(shots, 1):
            desc = s.get("visual_prompt") or s.get("description") or s.get("scene") or ""
            dial = s.get("dialogue") or s.get("narration") or ""
            lines.append(f"{i}. {desc} {f'（台词：{dial}）' if dial else ''}")
    return {"title": title, "idea": "\n".join(lines)}


def list_books() -> list[dict[str, Any]]:
    books = []
    for d in sorted(WORKSPACE.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not d.is_dir() or d.name == "refs":
            continue
        meta = d / "book.json"
        if not meta.exists():
            continue
        try:
            data = json.loads(meta.read_text(encoding="utf-8"))
            pages = data.get("pages", [])
            done_pages = sum(1 for p in pages if p.get("image_rel"))
            cover = pages[0].get("image_rel") if pages else None
            books.append({
                "id": data["id"],
                "title": data.get("title", d.name),
                "mode": data.get("mode", "story"),
                "audience": data.get("audience", "全年龄"),
                "style_name": data.get("style_name", ""),
                "aspect": data.get("aspect", "16:9"),
                "page_count": len(pages),
                "done_pages": done_pages,
                "cover_url": f"/media/{cover}" if cover else None,
                "updated_at": data.get("updated_at", d.stat().st_mtime),
            })
        except Exception:
            continue
    return books


def load_book(book_id: str) -> dict[str, Any]:
    meta = _book_dir(book_id) / "book.json"
    if not meta.exists():
        raise FileNotFoundError(f"绘本不存在: {book_id}")
    return json.loads(meta.read_text(encoding="utf-8"))


def save_book(book: dict[str, Any]) -> dict[str, Any]:
    book["updated_at"] = time.time()
    d = _book_dir(book["id"])
    d.mkdir(parents=True, exist_ok=True)
    (d / "images").mkdir(parents=True, exist_ok=True)
    (d / "book.json").write_text(json.dumps(book, ensure_ascii=False, indent=2), encoding="utf-8")
    return book


def delete_book(book_id: str) -> dict[str, Any]:
    d = _book_dir(book_id)
    if not d.exists():
        raise FileNotFoundError(f"绘本不存在: {book_id}")
    shutil.rmtree(d)
    return {"ok": True, "deleted": book_id}


def list_shared_refs() -> list[dict[str, Any]]:
    REFS_DIR.mkdir(parents=True, exist_ok=True)
    refs = []
    for p in sorted(REFS_DIR.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
            rel = p.relative_to(WORKSPACE).as_posix()
            refs.append({"name": p.name, "rel": rel, "url": f"/media/{rel}"})
    return refs


def create_book_from_idea(
    idea: str,
    title: str = "",
    mode: str = "story",
    audience: str = "儿童（4-8岁）",
    style_id: str = "watercolor",
    aspect: str = "16:9",
    page_count: int = 8,
    log: Callable[[str, float | None], None] | None = None,
) -> dict[str, Any]:
    """调用 LLM 生成绘本结构：角色外观锁定 + 封面 + N 页文案与画面 Prompt（带重试容错）。"""
    preset = next((s for s in STYLE_PRESETS if s["id"] == style_id), STYLE_PRESETS[0])
    aspect_cfg = next((a for a in ASPECT_PRESETS if a["id"] == aspect), ASPECT_PRESETS[0])

    mode_desc = (
        "知识科普绘本（每页兼顾准确科普知识点与生动故事性，可附带简短趣味小知识）"
        if mode == "knowledge"
        else "故事绘本（注重起承转合、情绪递进与温暖结局）"
    )

    if log:
        log(f"正在调用大脑模型策划【{mode_desc[:6]}】大纲与 {page_count} 页分镜...", 0.18)

    client, model = _get_llm_client()
    sys_prompt = (
        "你是专业绘本主编与美术指导。请只输出合法的 JSON 对象，不要输出任何开场白、解释或 Markdown 代码块。\n"
        "JSON Schema：\n"
        "{\n"
        '  "title": "绘本书名（简短有诗意）",\n'
        '  "summary": "一句话故事梗概",\n'
        '  "characters": [\n'
        '    {"name": "角色名", "role": "主角/配角", "appearance_lock": "详细外貌、发型、服饰与配色锁定（中英双语），保证全书一致"}\n'
        "  ],\n"
        '  "pages": [\n'
        "    {\n"
        '      "page_no": 0,\n'
        '      "scene_title": "封面",\n'
        '      "narration": "封面副标题或扉页寄语",\n'
        '      "tip": "可选：知识小贴士或亲子共读提示（故事绘本可留空）",\n'
        '      "image_prompt": "Detailed English illustration prompt describing framing, character pose, environment, lighting and mood. No text in image."\n'
        "    }\n"
        "  ]\n"
        "}\n"
        f"要求：\n"
        f"1. 类型：{mode_desc}；目标读者：{audience}；\n"
        f"2. page_no=0 为封面，后续为 1 到 {page_count} 页正文（共 {page_count + 1} 页）；\n"
        f"3. 每页 narration 控制在 35~85 字，画面感强、朗朗上口；\n"
        f"4. image_prompt 必须用英文编写，避免在画面中渲染文字。"
    )
    user_prompt = (
        f"绘本主题/素材：\n{idea}\n\n"
        f"指定书名（留空则自动拟定）：{title or '自动拟定'}\n"
        f"画风：{preset['name']}\n"
        f"画幅：{aspect_cfg['label']}"
    )

    parsed: dict[str, Any] | None = None
    last_err: Exception | None = None
    for attempt in range(1, 3):
        try:
            if log and attempt > 1:
                log(f"第 1 次返回格式异常，正在自动重试策划（第 {attempt} 次）...", 0.4)
            kwargs: dict[str, Any] = {
                "model": model,
                "messages": [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.7 if attempt == 1 else 0.4,
                "max_tokens": 4096,
            }
            resp = client.chat.completions.create(**kwargs)
            raw = (resp.choices[0].message.content or "").strip()
            if log:
                log(f"已收到模型响应（{len(raw)} 字符），正在解析分镜结构...", 0.7)
            parsed = _extract_json(raw)
            if not isinstance(parsed.get("pages"), list) or len(parsed["pages"]) == 0:
                raise ValueError("返回 JSON 缺少有效的 pages 数组")
            break
        except Exception as e:
            last_err = e
            if log:
                log(f"尝试 {attempt} 失败：{e}", None)

    if not parsed:
        raise RuntimeError(f"AI 绘本策划失败：{last_err}")

    final_title = title.strip() or str(parsed.get("title") or "未命名绘本").strip()
    book_id = f"{time.strftime('%Y%m%d_%H%M%S')}_{_slugify(final_title)}"

    characters = []
    for idx, ch in enumerate(parsed.get("characters", [])):
        characters.append({
            "id": f"char_{idx + 1}",
            "name": ch.get("name", f"角色{idx + 1}"),
            "role": ch.get("role", "主角" if idx == 0 else "配角"),
            "appearance_lock": ch.get("appearance_lock", ""),
            "ref_rel": None,
        })

    pages = []
    for idx, pg in enumerate(parsed.get("pages", [])):
        pno = int(pg.get("page_no", idx))
        pages.append({
            "page_no": pno,
            "scene_title": pg.get("scene_title", "封面" if pno == 0 else f"第 {pno} 页"),
            "narration": pg.get("narration", ""),
            "tip": pg.get("tip", ""),
            "image_prompt": pg.get("image_prompt", ""),
            "image_rel": None,
            "history": [],
        })

    book = {
        "id": book_id,
        "title": final_title,
        "summary": parsed.get("summary", ""),
        "idea": idea,
        "mode": mode,
        "audience": audience,
        "style_id": preset["id"],
        "style_name": preset["name"],
        "style_prompt": preset["prompt"],
        "aspect": aspect_cfg["id"],
        "aspect_hint": aspect_cfg["hint"],
        "size": aspect_cfg["size"],
        "characters": characters,
        "pages": pages,
        "created_at": time.time(),
        "updated_at": time.time(),
    }
    save_book(book)
    if log:
        log(f"绘本《{final_title}》策划完成，共 {len(pages)} 页、{len(characters)} 位角色", 0.95)
    return book


def polish_page_text(book_id: str, page_no: int, instruction: str = "") -> dict[str, Any]:
    """用 LLM 润色单页绘本文案并同步优化英文画面 Prompt。"""
    book = load_book(book_id)
    page = next((p for p in book.get("pages", []) if int(p["page_no"]) == int(page_no)), None)
    if not page:
        raise ValueError(f"找不到页码: {page_no}")
    client, model = _get_llm_client()
    prompt = (
        f"绘本《{book['title']}》（读者：{book.get('audience', '')}）第 {page_no} 页（{page['scene_title']}）。\n"
        f"当前文案：{page['narration']}\n"
        f"当前英文画面提示词：{page['image_prompt']}\n"
        f"润色要求：{instruction or '让中文文案更有画面感和韵律，并让英文画面提示词更细腻生动'}\n"
        '请只输出 JSON：{"narration":"润色后的中文文案","image_prompt":"优化后的英文画面提示词"}'
    )
    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": "你是资深绘本文字与视觉编辑，只输出合法 JSON。"},
            {"role": "user", "content": prompt},
        ],
        temperature=0.7,
    )
    data = _extract_json(resp.choices[0].message.content or "")
    if data.get("narration"):
        page["narration"] = data["narration"]
    if data.get("image_prompt"):
        page["image_prompt"] = data["image_prompt"]
    return save_book(book)


def generate_character_ref(
    book_id: str,
    char_id: str,
    feedback: str = "",
    log: Callable[[str, float | None], None] | None = None,
) -> dict[str, Any]:
    book = load_book(book_id)
    ch = next((c for c in book.get("characters", []) if c["id"] == char_id), None)
    if not ch:
        raise ValueError(f"找不到角色: {char_id}")

    prompt = (
        f"Picture book character design sheet, full body front and three-quarter view on clean warm ivory background, "
        f"{ch['appearance_lock']}. Unified art style: {book['style_prompt']}."
    )
    if feedback.strip():
        prompt += f" Revision notes: {feedback.strip()}."

    if log:
        log(f"正在生成角色「{ch['name']}」定妆参考图...", 0.3)

    gen = _load_image_generator()
    url = gen.text2image(prompt=prompt, size=book.get("size", "2K"))
    dest = _book_dir(book_id) / "images" / f"ref_{char_id}_{int(time.time())}.jpg"
    _download_image(url, dest)
    ch["ref_rel"] = dest.relative_to(WORKSPACE).as_posix()
    save_book(book)
    if log:
        log(f"角色「{ch['name']}」参考图已保存", 0.95)
    return book


def generate_page_image(
    book_id: str,
    page_no: int,
    feedback: str = "",
    log: Callable[[str, float | None], None] | None = None,
) -> dict[str, Any]:
    book = load_book(book_id)
    page = next((p for p in book.get("pages", []) if int(p["page_no"]) == int(page_no)), None)
    if not page:
        raise ValueError(f"找不到页码: {page_no}")

    char_locks = "; ".join(
        f"{c['name']}: {c['appearance_lock']}" for c in book.get("characters", []) if c.get("appearance_lock")
    )
    ref_paths = [
        str((WORKSPACE / c["ref_rel"]).resolve())
        for c in book.get("characters", [])
        if c.get("ref_rel") and (WORKSPACE / c["ref_rel"]).exists()
    ]

    full_prompt = f"{page['image_prompt']}. "
    if book.get("aspect_hint"):
        full_prompt += f"Framing: {book['aspect_hint']}. "
    if char_locks:
        full_prompt += f"Character consistency: {char_locks}. "
    full_prompt += f"Unified picture book style: {book['style_prompt']}."
    if feedback.strip():
        full_prompt += f" User revision feedback: {feedback.strip()}."

    if log:
        log(f"正在生成第 {page_no} 页（{page['scene_title']}）插图（携带 {len(ref_paths)} 张角色参考图）...", 0.35)

    gen = _load_image_generator()
    url = gen.text2image(
        prompt=full_prompt,
        size=book.get("size", "2K"),
        source_image=ref_paths if ref_paths else None,
    )
    safe_scene = _slugify(page["scene_title"])[:20]
    fname = f"{page_no:02d}_{safe_scene}_{int(time.time())}.jpg"
    dest = _book_dir(book_id) / "images" / fname
    _download_image(url, dest)

    rel = dest.relative_to(WORKSPACE).as_posix()
    if page.get("image_rel") and page["image_rel"] not in page.setdefault("history", []):
        page["history"].append(page["image_rel"])
    page["image_rel"] = rel
    save_book(book)
    if log:
        log(f"第 {page_no} 页插图已保存", 0.95)
    return book


def rollback_page_image(book_id: str, page_no: int, target_rel: str) -> dict[str, Any]:
    """将某页插图切换回历史版本。"""
    book = load_book(book_id)
    page = next((p for p in book.get("pages", []) if int(p["page_no"]) == int(page_no)), None)
    if not page:
        raise ValueError(f"找不到页码: {page_no}")
    history = page.setdefault("history", [])
    if target_rel not in history:
        raise ValueError("该版本不在历史记录中")
    cur = page.get("image_rel")
    if cur and cur != target_rel and cur not in history:
        history.append(cur)
    page["image_rel"] = target_rel
    return save_book(book)


def generate_all_pages(
    book_id: str,
    only_missing: bool = True,
    log: Callable[[str, float | None], None] | None = None,
) -> dict[str, Any]:
    book = load_book(book_id)
    targets = [
        p for p in book.get("pages", [])
        if (not only_missing) or (not p.get("image_rel"))
    ]
    total = len(targets)
    if total == 0:
        if log:
            log("所有页面均已有插图，无需重复生成", 1.0)
        return book

    for idx, pg in enumerate(targets, 1):
        if log:
            log(f"批量绘制 [{idx}/{total}]：第 {pg['page_no']} 页《{pg['scene_title']}》", (idx - 1) / total)
        book = generate_page_image(book_id, pg["page_no"])
    export_book(book_id)
    return book


def export_book(book_id: str) -> dict[str, str]:
    """导出标准 Markdown 绘本与带翻页交互的单文件 HTML 绘本。"""
    book = load_book(book_id)
    bdir = _book_dir(book_id)
    title = book["title"]

    md_lines = [
        f"# {title}",
        "",
        f"> {book.get('summary', '')}",
        "",
        f"- **目标读者**：{book.get('audience', '')}",
        f"- **画风设定**：{book.get('style_name', '')}",
        "",
    ]
    for pg in book.get("pages", []):
        heading = "封面" if pg["page_no"] == 0 else f"第 {pg['page_no']} 页 · {pg['scene_title']}"
        md_lines.append(f"## {heading}")
        md_lines.append("")
        if pg.get("image_rel"):
            img_name = Path(pg["image_rel"]).name
            md_lines.append(f"![{heading}](images/{img_name})")
            md_lines.append("")
        if pg.get("narration"):
            md_lines.append(pg["narration"])
            md_lines.append("")
        if pg.get("tip"):
            md_lines.append(f"> 💡 {pg['tip']}")
            md_lines.append("")

    md_path = bdir / f"{_slugify(title)}绘本.md"
    md_path.write_text("\n".join(md_lines), encoding="utf-8")

    # 交互式翻页 HTML（支持翻书模式与滚动模式切换 + 键盘翻页）
    pages_payload = []
    for pg in book.get("pages", []):
        img_name = Path(pg["image_rel"]).name if pg.get("image_rel") else ""
        pages_payload.append({
            "heading": "封面" if pg["page_no"] == 0 else f"第 {pg['page_no']} 页 · {pg['scene_title']}",
            "narration": pg.get("narration", ""),
            "tip": pg.get("tip", ""),
            "img": f"images/{img_name}" if img_name else "",
        })

    pages_json = json.dumps(pages_payload, ensure_ascii=False).replace("</", "<\\/")
    html_doc = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{html.escape(title)}</title>
<style>
*{{box-sizing:border-box}}
body{{margin:0;background:#141210;color:#f5efe6;font-family:-apple-system,BlinkMacSystemFont,"PingFang SC",serif;}}
header{{display:flex;justify-content:space-between;align-items:center;padding:16px 28px;border-bottom:1px solid #2d2823;background:#1b1815;position:sticky;top:0;z-index:10;}}
header h1{{margin:0;font-size:20px;}}
header p{{margin:2px 0 0;font-size:12px;color:#b2a799;}}
.btn{{background:#2b2621;color:#f5efe6;border:1px solid #443c34;border-radius:8px;padding:7px 14px;cursor:pointer;font-size:13px;}}
.btn:hover{{border-color:#e5b97a;}}
.flip-stage{{max-width:1040px;margin:28px auto;padding:0 20px;}}
.spread{{background:#1e1b18;border:1px solid #352f29;border-radius:18px;overflow:hidden;display:grid;grid-template-columns:1.35fr 1fr;min-height:520px;box-shadow:0 20px 50px rgba(0,0,0,.45);}}
.art{{background:#0e0d0c;display:flex;align-items:center;justify-content:center;}}
.art img{{width:100%;height:100%;max-height:600px;object-fit:contain;display:block;}}
.copy{{padding:32px;display:flex;flex-direction:column;justify-content:center;gap:14px;}}
.tag{{color:#e5b97a;font-size:12px;letter-spacing:1.2px;}}
.copy p{{margin:0;font-size:19px;line-height:1.9;color:#f6f0e6;}}
.tip{{font-size:13px;color:#d6c2a3;background:rgba(229,185,122,.1);border-left:3px solid #e5b97a;padding:8px 12px;border-radius:6px;}}
.nav{{display:flex;justify-content:center;align-items:center;gap:18px;margin-top:18px;}}
@media(max-width:760px){{.spread{{grid-template-columns:1fr;}}}}
</style></head><body>
<header>
  <div><h1>{html.escape(title)}</h1><p>{html.escape(book.get("summary", ""))}</p></div>
  <button class="btn" onclick="window.print()">🖨 打印 / 存为 PDF</button>
</header>
<div class="flip-stage">
  <div class="spread">
    <div class="art"><img id="img" alt="" /></div>
    <div class="copy">
      <div id="tag" class="tag"></div>
      <p id="narration"></p>
      <div id="tip" class="tip" style="display:none"></div>
    </div>
  </div>
  <div class="nav">
    <button class="btn" onclick="go(-1)">← 上一页</button>
    <span id="counter" style="color:#b2a799;font-size:13px"></span>
    <button class="btn" onclick="go(1)">下一页 →</button>
  </div>
</div>
<script>
const PAGES = {pages_json};
let idx = 0;
function render(){{
  const p = PAGES[idx] || {{}};
  document.getElementById("tag").textContent = p.heading || "";
  document.getElementById("narration").textContent = p.narration || "";
  const tip = document.getElementById("tip");
  if (p.tip) {{ tip.textContent = "💡 " + p.tip; tip.style.display = "block"; }} else {{ tip.style.display = "none"; }}
  const img = document.getElementById("img");
  img.src = p.img || "";
  img.style.display = p.img ? "block" : "none";
  document.getElementById("counter").textContent = (idx + 1) + " / " + PAGES.length;
}}
function go(d){{ idx = Math.max(0, Math.min(PAGES.length - 1, idx + d)); render(); }}
window.addEventListener("keydown", e => {{ if (e.key === "ArrowLeft") go(-1); if (e.key === "ArrowRight") go(1); }});
render();
</script></body></html>"""

    html_path = bdir / f"{_slugify(title)}绘本.html"
    html_path.write_text(html_doc, encoding="utf-8")

    return {
        "md_rel": md_path.relative_to(WORKSPACE).as_posix(),
        "html_rel": html_path.relative_to(WORKSPACE).as_posix(),
        "md_url": f"/media/{md_path.relative_to(WORKSPACE).as_posix()}",
        "html_url": f"/media/{html_path.relative_to(WORKSPACE).as_posix()}",
    }
