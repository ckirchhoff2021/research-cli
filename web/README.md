# Web Studios 总览（`web/`）

`web/` 目录采用**零前端构建（FastAPI + 原生 HTML/CSS/JS）**架构，包含 **1 个统一聚合网关（`media_lab`）** 和 **15 个垂直 Studio 工坊**，覆盖多媒体创作、本地 MLX AI 引擎、科研学习与 3D 交互可视化。

---

## 一、统一入口：Media Lab & AI Lab（推荐）

| 目录 | 名称 | 默认端口 | 启动命令 |
|---|---|---|---|
| [`media_lab/`](media_lab/) | **Media Lab · 本地多媒体与智能实验室** | `8888` | `bash web/media_lab/run_lab.sh`（或加 `--desktop` 启动桌面窗口） |
| [`ai_lab/`](ai_lab/) | **AI Lab · 本地智能与科研学习中心** | `8889` | `bash web/ai_lab/run_lab.sh`（或加 `--desktop` 启动桌面窗口） |

`media_lab` 是多媒体与 3D 创作统一网关，内置 **作品资产库（Asset Hub，检索 `outputs/`）**、**可视化 `.env` 配置中心** 与 **TimesFM 本地服务托管**，并在 `/apps/<name>` 下挂载了 10 个 Studio：
- `/apps/image` → `image_studio`
- `/apps/picturebook` → `picturebook_studio`
- `/apps/drama` → `drama_studio`
- `/apps/podcast` → `podcast_studio`
- `/apps/speech` → `speech_studio`
- `/apps/timeseries` → `timeseries_studio`
- `/apps/threejs` → `threejs_studio`
- `/apps/gallery3d` → `gallery3d_studio`
- `/apps/billiards` → `billiards_studio`
- `/apps/musicviz` → `music_viz_studio`

`ai_lab` 则是另外 5 个本地智能与学科学习工坊的统一网关，在 `/apps/<name>` 下挂载：
- `/apps/local_ai` → `local_ai_hub`
- `/apps/knowledge` → `knowledge_studio`
- `/apps/voice_companion` → `voice_companion`
- `/apps/math` → `math_studio`
- `/apps/english` → `english_studio`

---

## 二、垂直 Studio 清单（15 个）

### 1. 内容与多媒体创作（6 个）

| 目录 | 名称与定位 | 默认端口 | 启动方式 / 备注 |
|---|---|---|---|
| [`drama_studio/`](drama_studio/) | **Drama Studio · AI 短剧创作工坊**<br>从创意 → 剧本 → 角色定妆 → 分镜 → 配音 → 镜头视频拼接成片的全流程工坊 | `8899` | `bash web/drama_studio/run_studio.sh` |
| [`image_studio/`](image_studio/) | **Image Studio · AI 图像工坊**<br>文生图、图生图、参考图风格迁移与类 PS 图像编辑 | `8900` | `bash web/image_studio/run_studio.sh` |
| [`podcast_studio/`](podcast_studio/) | **Podcast Studio · AI 播客工坊**<br>多主播脚本生成、音色库试听、长文本分段合成与整期音频拼接 | `8901` | `bash web/podcast_studio/run_studio.sh` |
| [`picturebook_studio/`](picturebook_studio/) | **Picture Book Studio · 绘本创作工坊**<br>AI 故事分页、角色与画风锁定、单页带反馈重绘、翻页阅读与 MD/HTML 导出 | `8906` | `bash web/picturebook_studio/run_studio.sh` |
| [`speech_studio/`](speech_studio/) | **Speech Studio · 本地 MLX 语音实验室**<br>托管并代理本地 SenseVoiceSmall（STT `@8101`）与 CosyVoice2/3（TTS `@8102`），支持语音转写与声音复刻 | `8907` | `bash web/speech_studio/run_studio.sh` |
| [`voice_companion/`](voice_companion/) | **EchoMate · 全离线本地语音伙伴**<br>整合 SenseVoiceSmall（STT）+ Qwen3.5-OptiQ-4bit（LLM `@8103`）+ 本地 TTS，实现端到端离线语音对话 | `8908` | `bash web/voice_companion/run_studio.sh` |

### 2. 本地 AI 控制台与知识库（2 个）

| 目录 | 名称与定位 | 默认端口 | 启动方式 / 备注 |
|---|---|---|---|
| [`knowledge_studio/`](knowledge_studio/) | **Knowledge Studio · 私人知识库**<br>Local-first 结构化个人知识库，支持混合检索、Embedding 向量化与本地存储 | `8909` | `bash web/knowledge_studio/run_studio.sh` |
| [`local_ai_hub/`](local_ai_hub/) | **LocalMind · Apple Silicon 全栈本地 AI 工作台**<br>统一内存/硬件监控、本地 MLX 引擎（Qwen3.5 / SenseVoice / CosyVoice）一键托管与离线 RAG（自动索引 `outputs/`） | `8909` | `bash web/local_ai_hub/run_studio.sh`<br>（注意与 `knowledge_studio` 默认端口同为 `8909`，同时运行请传参改端口） |

### 3. 科研与学科学习（3 个）

| 目录 | 名称与定位 | 默认端口 | 启动方式 / 备注 |
|---|---|---|---|
| [`math_studio/`](math_studio/) | **Math Studio · 曲线曲面工作室**<br>AI 文本转数学图形、参数曲线/曲面可视化与画廊保存 | `8903` | `bash web/math_studio/run_studio.sh` |
| [`english_studio/`](english_studio/) | **English Studio · 英语进阶工作室**<br>进阶拼读、闪卡 + SRS 间隔重复记忆、单词游戏与 AI 记忆法 | `8904` | `bash web/english_studio/run_studio.sh` |
| [`timeseries_studio/`](timeseries_studio/) | **TimesFM Studio · 时序预测工作台**<br>代理本地 `servers/` 时序推理服务（默认 `http://127.0.0.1:8000`，支持 `timesfm3-mlx` / `chronos2`） | `8905` | `bash web/timeseries_studio/run_studio.sh` |

### 4. 3D 与交互可视化（4 个）

| 目录 | 名称与定位 | 默认端口 | 启动方式 / 备注 |
|---|---|---|---|
| [`threejs_studio/`](threejs_studio/) | **Three.js Studio · 物理玩具沙盒 & AI+3D 实验室**<br>支持手势追踪、音效互动、AI 3D 导演与场景画廊 | `8910` | `bash web/threejs_studio/run_studio.sh` |
| [`gallery3d_studio/`](gallery3d_studio/) | **3D 虚拟美术馆 · Personal AI Museum**<br>自动扫描 `outputs/` 中的图片作品并构建可漫游的 3D 展厅 | 挂载于 Media Lab | 可通过 Media Lab `/apps/gallery3d` 访问，或独立运行：<br>`.venv/bin/python -m uvicorn web.gallery3d_studio.server:app --port 8911` |
| [`billiards_studio/`](billiards_studio/) | **AI 3D 霓虹桌球 · Billiards Studio**<br>支持经典 8 球、9 球、星际桌球与 LLM 驱动的 AI 创意花式摆球 | 挂载于 Media Lab | 可通过 Media Lab `/apps/billiards` 访问，或独立运行：<br>`.venv/bin/python -m uvicorn web.billiards_studio.server:app --port 8912` |
| [`music_viz_studio/`](music_viz_studio/) | **3D 音乐可视化宇宙 · Music Viz Studio**<br>基于 WebGL / Three.js 的实时 3D 音频频谱与粒子可视化 | 挂载于 Media Lab | 可通过 Media Lab `/apps/musicviz` 访问，或独立运行：<br>`.venv/bin/python -m uvicorn web.music_viz_studio.server:app --port 8913` |

---

## 三、通用说明

- **Python 环境**：所有 Web Studio 后端统一使用项目根目录的 `.venv`（`bash web/<studio>/run_studio.sh [PORT]` 支持传入自定义端口）；依赖本地 MLX 推理的子服务会按需调用 `.venv-optiq` / `.venv-tts` / `.venv-cosyvoice`。
- **环境变量**：API Key（`BRAIN_API_KEY`、`IMAGE_GEN_API_KEY`、`VIDEO_GEN_API_KEY`、`SPEECH_API_KEY`、`DASHSCOPE_API_KEY` 等）统一配置在仓库根目录的 `.env`，也可在 `media_lab` 界面中可视化修改。
- **产物归档**：各工坊生成的图像、音频、绘本、视频等结果自动归置到仓库根目录的 `outputs/` 对应分类目录下。
