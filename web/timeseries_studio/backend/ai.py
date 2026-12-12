"""文本描述 -> 可求值的时序公式（mathjs 语法），调用火山 Ark 文本模型。"""
from __future__ import annotations

import json
import os


def _client():
    from dotenv import dotenv_values
    from openai import OpenAI

    env = dotenv_values(".env")
    return OpenAI(
        base_url=env.get("BRAIN_API_URL") or os.getenv("BRAIN_API_URL"),
        api_key=env.get("BRAIN_API_KEY") or os.getenv("BRAIN_API_KEY"),
    ), env.get("BRAIN_MODEL_NAME") or os.getenv("BRAIN_MODEL_NAME")


def _chat(system: str, user: str, timeout: float = 90) -> str:
    client, model = _client()
    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        temperature=0.7,
        timeout=timeout,
    )
    return (resp.choices[0].message.content or "").strip()


def generate_series(prompt: str) -> dict:
    system = (
        "你是时间序列建模专家，擅长把自然语言描述转成一条可以用数学公式生成的单变量时间序列。"
        "回答必须是严格 JSON，不要输出 markdown 代码块或任何解释。"
    )
    user = f"""根据下面的中文描述，设计一条可用 mathjs 求值的时间序列公式。

可用规则（只能使用这些，不要发明其他函数）：
- t：从 0 开始的整数时间步
- 四则运算、sin/cos/tan/exp/log/sqrt/abs/pow/round、常量 pi
- noise(sigma)：均值 0、标准差 sigma 的高斯白噪声，例如 noise(5)
- season(period, amplitude, phase=0)：等价于 amplitude*sin(2*pi*t/period+phase) 的周期项
- 数值必须是有限实数，公式中不要出现除零或 log(0) 的风险

输出 JSON 字段：
{{"name":"序列中文名(10字内)",
  "formula":"mathjs 公式",
  "freq":"h 或 D 或 W 或 M 之一（小时/日/周/月，没有明显频率用 D）",
  "length":序列长度(整数 80~400),
  "horizon":预测步长(整数 7~60, 按周期合理设置),
  "holdout":预留真值步数(与 horizon 相同),
  "note":"一句话中文说明你如何用公式表达趋势/周期/噪声等特征(40字内)"}}

示例输入：一条有缓慢上升趋势、7 天周期、周末销量更高、带轻微噪声的日销量
示例输出：
{{"name":"日销量","formula":"120 + 0.8*t + season(7,18) + season(3.5,6) + noise(6)","freq":"D","length":180,"horizon":14,"holdout":14,"note":"线性趋势叠加 7 天主周期与半周谐波，周末效应由谐波体现。"}}

用户描述：{prompt}
只输出 JSON。"""
    raw = _chat(system, user)
    raw = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    data = json.loads(raw)
    required = {"name", "formula", "freq", "length", "horizon", "holdout", "note"}
    missing = required - set(data)
    if missing:
        raise ValueError(f"AI 返回缺少字段：{missing}")
    data["length"] = max(20, min(1000, int(data["length"])))
    data["horizon"] = max(1, min(512, int(data["horizon"])))
    data["holdout"] = max(1, min(data["length"] - 5, int(data["holdout"])))
    if data["freq"] not in ("h", "D", "W", "M"):
        data["freq"] = "D"
    return data
