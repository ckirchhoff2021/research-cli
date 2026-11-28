# ∮ Math Studio · 曲线曲面工作室

本地运行的数学图形工作室：输入函数/参数方程/极坐标方程即可交互绘制 2D 曲线与 3D 曲面，
支持用一句自然语言让 AI 自动生成图形，作品可存入画廊。

## 启动

```bash
bash web/math_studio/run_studio.sh        # 默认 http://127.0.0.1:8903
bash web/math_studio/run_studio.sh 9000   # 指定端口
```

依赖仓库 `.venv`（fastapi / uvicorn / volcengine-sdk / python-dotenv）。
AI 能力读取 `.env` 中的 `BRAIN_API_KEY` / `BRAIN_MODEL_NAME`（Ark 豆包模型）。

## 能力

| 模式 | 输入 | 示例 |
| --- | --- | --- |
| y=f(x) | 直角坐标显函数（支持多曲线叠加） | `sin(x)/(x+0.00001)` |
| 参数 2D | x=x(t), y=y(t) | 心形、利萨茹曲线 |
| 极坐标 | r=r(θ) | 玫瑰线、蝴蝶曲线、螺线 |
| z=f(x,y) | 显式曲面 + 投影等高线 | 马鞍面、水波涟漪、猴鞍面 |
| 参数 3D | x=x(u,v), y=y(u,v), z=z(u,v) | 球面、环面、莫比乌斯带、海螺 |

- 表达式为 math.js 语法：`pi`、`e`、`^` 幂、`sin/cos/exp/log/sqrt/abs` 等，范围端点可写 `2*pi`。
- 采样点/网格密度可调；2D 等比例坐标；3D 可旋转缩放。
- 导出 PNG（2D/3D）与 SVG（2D）。

## AI 文本转图形

左上角输入自然语言（或点建议词），后端调用 Ark LLM 输出严格 JSON 绘图规格：

- 「画一颗爱心」「八叶玫瑰线」「莫比乌斯带」「像停车场的螺旋斜坡」
- API：`POST /api/ai-graph {"text": "..."}` → 图形 spec

也支持深链：`http://127.0.0.1:8903/#preset=heart`、`#ai=画一个甜甜圈环面`。

## 画廊

点击「存入画廊」会把 spec 与缩略图保存到：

```text
outputs/22_数学曲线工作室/gallery/<时间戳>/{spec.json,thumb.png}
```

右侧画廊可一键重新载入或删除，刷新页面作品仍在。

## 内置预设（14 个）

sinc、阻尼振荡、利萨茹、心形、蝴蝶、八叶玫瑰、阿基米德螺线、
马鞍面、水波涟漪、猴鞍面、球面、环面、莫比乌斯带、海螺曲面。

## 目录

```text
web/math_studio/
├── run_studio.sh
├── backend/
│   ├── server.py     # FastAPI：AI / 画廊 / 静态资源
│   ├── ai.py         # 自然语言 → 图形 spec（Ark）
│   └── presets.py    # 内置图形预设
└── static/
    ├── index.html / styles.css / app.js
    └── vendor/       # plotly.min.js + math.min.js（离线）
```
