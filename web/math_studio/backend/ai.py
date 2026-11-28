"""AI 图形编剧：把自然语言描述转换为曲线/曲面的结构化绘图规格 JSON。

规格由前端 math.js 求值、Plotly 渲染。表达式只允许数学函数与常量。
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[3] / ".env")


SYSTEM_PROMPT = r"""你是一位数学图形专家，把用户的自然语言描述转成严格 JSON 的绘图规格，供程序用 math.js 求值、Plotly 渲染。

只输出一个 JSON 对象，不要输出 markdown 代码块、解释或任何多余文字。

# 图形模式 mode（五选一）
- "yfx"：直角坐标二维曲线 y=f(x)。series 每项 {"label","expr"（y 关于 x 的表达式）,"color"}
- "parametric2d"：二维参数曲线。series 每项 {"label","x","y"（关于 t）,"color"}
- "polar"：极坐标曲线 r=r(theta)。series 每项 {"label","r"（关于 theta）,"color"}
- "zfx"：三维直角曲面 z=f(x,y)。series 只允许 1 项 {"label","expr"（z 关于 x,y）,"colorscale"}
- "parametric3d"：三维参数曲面。series 只允许 1 项 {"label","x","y","z"（关于 u,v）,"colorscale"}

# ranges
按模式给出自变量闭区间，端点写成数字或含 pi 的表达式字符串：
- yfx → {"x":["-10","10"]}
- parametric2d → {"t":["0","2*pi"]}
- polar → {"theta":["0","2*pi"]}
- zfx → {"x":["-3","3"],"y":["-3","3"]}
- parametric3d → {"u":["0","2*pi"],"v":["0","pi"]}

# 其他字段
- "samples"：2D 采样点数（400~2000，闭合曲线建议 800+）；3D 模式用 "grid"（每维网格点数，40~120）
- "title"：不超过 14 个字的中文标题
- "explanation"：一句话说明这是什么图形、表达式含义（中文，不超过 60 字）

# 表达式语法（math.js 兼容）
- 常量：pi、e；幂用 ^；乘法必须写 *；可用 sin cos tan asin acos atan sinh cosh exp log sqrt abs sign floor ceil round min max。
- 参数曲面三坐标都要写成 u、v 的表达式。
- 多叶玫瑰线、利萨茹等闭合图形务必保证参数区间覆盖完整周期。
- 注意数值稳定：例如球面参数用 cos/sin；含除法时避免分母在区间内为 0（可加极小量 eps=0.0001）。

# 输出示例
{"title":"心形曲线","mode":"parametric2d","ranges":{"t":["0","2*pi"]},"samples":900,
"series":[{"label":"心形","x":"16*sin(t)^3","y":"13*cos(t)-5*cos(2*t)-2*cos(3*t)-cos(4*t)","color":"#e0594d"}],
"explanation":"经典心形参数方程，t 从 0 走到 2π 描出一颗爱心。"}

若用户描述无法用单个函数表达（如"画一只猫"），选择最接近的数学图形并在 explanation 中说明。
"""


def _parse_json(raw: str) -> dict:
    raw = raw.strip()
    raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.MULTILINE).strip()
    if not raw.startswith("{"):
        i, j = raw.find("{"), raw.rfind("}")
        if i >= 0 and j > i:
            raw = raw[i : j + 1]
    return json.loads(raw)


ALLOWED_KEYS = {"label", "expr", "x", "y", "z", "r", "color", "colorscale"}


def validate_spec(spec: dict) -> dict:
    """结构校验与归一化，不合法直接抛 ValueError。"""
    mode = spec.get("mode")
    if mode not in {"yfx", "parametric2d", "polar", "zfx", "parametric3d"}:
        raise ValueError(f"未知图形模式: {mode}")
    series = spec.get("series")
    if not isinstance(series, list) or not series:
        raise ValueError("series 不能为空")
    if mode in {"zfx", "parametric3d"} and len(series) > 1:
        raise ValueError("3D 曲面目前只支持一个系列")
    for s in series:
        extra = set(s) - ALLOWED_KEYS
        if extra:
            raise ValueError(f"series 含非法字段: {extra}")
    if not isinstance(spec.get("ranges"), dict):
        raise ValueError("缺少 ranges")
    if mode in {"zfx", "parametric3d"}:
        spec["grid"] = max(20, min(150, int(spec.get("grid", 70))))
        spec.pop("samples", None)
    else:
        spec["samples"] = max(100, min(3000, int(spec.get("samples", 700))))
        spec.pop("grid", None)
    spec["title"] = str(spec.get("title") or "未命名图形")[:30]
    spec["explanation"] = str(spec.get("explanation") or "")[:200]
    return spec


def text_to_graph(text: str, log=None) -> dict:
    text = (text or "").strip()
    if not text:
        raise ValueError("描述不能为空")
    from volcenginesdkarkruntime import Ark

    base_url = os.getenv("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3")
    api_key = os.getenv("BRAIN_API_KEY") or os.getenv("ARK_API_KEY")
    model = os.getenv("BRAIN_MODEL_NAME", "doubao-pro-32k")
    if not api_key:
        raise RuntimeError("未配置 BRAIN_API_KEY，无法使用 AI 转图形")
    if log:
        log(f"AI 图形解析｜{text[:40]}")
    client = Ark(base_url=base_url, api_key=api_key, timeout=120)
    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": text},
        ],
        temperature=0.4,
        max_tokens=2000,
    )
    raw = resp.choices[0].message.content
    spec = validate_spec(_parse_json(raw))
    if log:
        log(f"完成 {spec['mode']}｜{spec['title']}｜{len(spec['series'])} 个系列")
    return spec
