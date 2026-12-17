# research-cli

一个基于 DeepAgents 框架的科研工作流命令行工具，帮助自动化日常科研任务。

## 架构概览

```
research-cli/
├── app.py                 # Streamlit Web 界面入口
├── api_server.py          # FastAPI 远程服务入口（兼容 OpenAI 协议）
├── main.py                # 命令行入口，接收任务参数调用代理
├── agent.py               # 核心代理初始化逻辑
├── stream.py              # 流式输出逻辑
├── harness_rl/            # Apple Silicon MLX 小批量 GRPO + Co-Evolving Harness 训练框架
├── servers/               # 本地模型推理服务（Qwen3.5 / Embedding / STT / TTS / TimesFM / Chronos）
├── web/                   # Media Lab 网关与 15 个零构建可视化 Studio 工坊
├── docs/                  # 系统架构与专项技术文档（见 docs/ARCHITECTURE.md）
├── pyproject.toml         # 项目配置与依赖管理（含 pytest testpaths）
├── uv.lock                # uv 依赖锁定文件
├── .env / .env.example    # 环境变量配置
├── .streamlit/config.toml # Streamlit 配置
├── memory/                # 代理长期记忆存储，包含 AGENTS.md 行为规范
├── skills/                # 自定义技能集，扩展代理专项能力
├── tools/                 # 自定义工具实现，供代理调用
├── sessions/              # 会话数据存储
├── checkpoints/           # 本地模型权重目录（git-ignored）
├── outputs/               # 输出文件存储（按类别自动归档）
└── tests/                 # 核心自动化测试用例
```

> 📐 完整系统架构图、4 个独立虚拟环境对照表与命令速查请参见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)；专项文档见 [docs/HARNESS_RL_README.md](docs/HARNESS_RL_README.md)、[docs/QWEN3.5_MLX_README.md](docs/QWEN3.5_MLX_README.md) 与 [docs/QWEN3.5_4B_GSM8K_EVAL.md](docs/QWEN3.5_4B_GSM8K_EVAL.md)。

### 核心组件

1. **大模型层**：兼容 OpenAI API 协议的大模型后端，支持自定义模型地址、API Key
2. **DeepAgents 框架层**：提供代理编排、记忆管理、技能调度、工具调用、子代理协作能力
3. **业务扩展层**：
   - 自定义工具：对接科研场景需要的各类 API、脚本、数据处理能力
   - 自定义技能：封装科研领域专业工作流
   - 子代理：拆分复杂任务为多代理协作流程
4. **交互层**：命令行入口，接收用户任务 prompt 并输出执行结果

## 快速开始

### 1. 环境准备

- Python >= 3.12
- uv 包管理器（如果没有可以用 `pip install uv` 安装）

### 2. 安装依赖

```bash
uv sync
```

### 3. 配置环境变量

```bash
cp .env.example .env
```

编辑 `.env` 文件，填写你的大模型配置：
```env
BRAIN_API_KEY=你的API密钥
BRAIN_API_URL=模型API地址
BRAIN_MODEL_NAME=使用的模型名称
```

### 4. 运行工具

```bash
uv run python main.py --task_prompt "你的科研任务描述"
```

示例：
```bash
uv run python main.py --task_prompt "给我讲个笑话。"
```

## 扩展开发

### 添加自定义工具

在 `tools/custom_tools.py` 中添加新的工具函数，遵循 DeepAgents 工具定义规范即可被代理自动调用。

### 添加自定义技能

在 `skills/` 目录下新建 SKILL.md 文件，按照技能规范编写领域工作流，代理会自动加载并使用。

### 配置代理行为

编辑 `memory/AGENTS.md` 文件，定义代理的角色定位、行为准则、输出规范等。

## 运行模式

| 模式 | 命令 | 说明 |
|------|------|------|
| 普通模式 | `uv run python main.py --task_prompt "..."` | 一次性输出最终结果 |
| 控制台模式 | `uv run python main.py -c --task_prompt "..."` | 树形结构展示执行过程 |
| 流式模式 | `uv run python main.py -c -s --task_prompt "..."` | 实时流式刷新执行过程 |
| Web 界面 | `uv run streamlit run app.py` | 图形化界面，支持多会话管理 |
| HTTP API | `uv run python api_server.py --host 0.0.0.0 --port 8322` | 远程调用 Research Agent |

## 测试用例

### 基础对话

```bash
# 普通模式
uv run python main.py --task_prompt "讲个笑话"

# 流式模式
uv run python -m tests.test_stream --task "讲个笑话"
```

### 文件操作

```bash
# 读取并分析文件
uv run python -m tests.test_stream --task "读取 main.py 的内容并告诉我它是做什么的"

# 探索项目结构
uv run python -m tests.test_stream --task "列出当前目录下所有 Python 文件"
```

### 代码生成

```bash
# 生成代码
uv run python -m tests.test_stream --task "写一个快速排序的 Python 实现"

# 代码审查
uv run python -m tests.test_stream --task "检查 agent.py 中有哪些可以优化的地方"
```

### 技能调用

```bash
# 图像生成
uv run python -m tests.test_stream --task "生成一张宫崎骏风格的大海图像"

# 网页搜索
uv run python -m tests.test_stream --task "搜索 Python 3.13 的新特性"
```

### 指定会话追踪

```bash
# 指定 thread-id 用于 LangSmith/LangGraph 链路追踪
uv run python main.py -c -s --task_prompt "分析项目结构" --thread-id my-session-001
uv run python -m tests.test_stream --task "继续上次的分析" --thread-id my-session-001
```

### Web 界面

```bash
# 启动 Streamlit Web 界面
uv run streamlit run app.py --server.port 8501

# 或者使用 run.sh 脚本
./run.sh --web
```

启动后访问 **http://localhost:8501**，即可使用图形化界面进行对话。

### Studio 可视化创作工坊

两个零前端构建（原生 HTML/CSS/JS）的可视化工作台，支持人工干预、实时预览与带反馈重新生成：

| 工坊 | 能力 | 默认地址 | 启动 |
|---|---|---|---|
| 🎬 Drama Studio | 创意→剧本→角色→分镜→配音→片段→成片全流程 | http://127.0.0.1:8899 | `bash web/drama_studio/run_studio.sh` |
| 🎨 Image Studio | 文生图 / 图生图 / 风格迁移 + 类 Photoshop 本地编辑 | http://127.0.0.1:8900 | `bash web/image_studio/run_studio.sh` |

此外，`web/` 还包含 `media_lab` 统一网关及 `knowledge_studio`、`local_ai_hub`、`podcast_studio`、`picturebook_studio`、`speech_studio`、`voice_companion`、`math_studio`、`english_studio`、`timeseries_studio`、`threejs_studio`、`gallery3d_studio`、`golf_studio`、`music_viz_studio` 等共 16 个工坊模块，详见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

首次使用先安装对应依赖并配置 `.env`（参见 [.env.example](.env.example)）：

```bash
pip install -r web/drama_studio/requirements.txt   # 或 web/image_studio/requirements.txt
```

### 本地语音模型（SenseVoice 识别 / CosyVoice 合成）

`checkpoints/` 下保存了转换为 **Apple MLX 格式**（调用 Mac GPU，无需联网）的本地语音模型，
由两个独立的虚拟环境承载，二者**不要混用**（`mlx-audio` 与 `mlx-audio-plus` 共用 `mlx_audio`
包名，互相覆盖会导致环境损坏）：

| 环境 | 语音库 | 可用模型 |
|---|---|---|
| `.venv-tts`（Python 3.12，已就绪） | 官方 `mlx-audio` 0.6.10 | **SenseVoiceSmall**（语音识别）、Qwen3-TTS |
| `.venv-cosyvoice`（Python 3.12，已就绪） | 第三方 `mlx-audio-plus` 0.1.8 | **CosyVoice2 / CosyVoice3**（语音合成/声音克隆），已实测通过 |

| checkpoint | 大小 | 格式 | 用途 |
|---|---|---|---|
| `checkpoints/SenseVoiceSmall` | 898M | mlx-audio | 中/英/日/粤等多语种语音转文字（SANM+CTC，非流式，速度极快） |
| `checkpoints/CosyVoice2-0.5B-fp16` | 1.5G | mlx-audio-plus | 零样本声音克隆 TTS、指令风格、声音转换 |
| `checkpoints/CosyVoice3-0.5B-fp16` | 1.6G | mlx-audio-plus | CosyVoice 新一代，多语种效果更佳 |

> ⚠️ 兼容性提示：SenseVoiceSmall 只能用 `.venv-tts` 跑；mlx-audio-plus 已删除经典 sensevoice
> 模型族（其 `funasr` 是基于 Qwen3 的 Fun-ASR-Nano，权重不通用）。CosyVoice2/3 只能用
> mlx-audio-plus 跑；官方 mlx-audio 与项目里的 transformers/torch 均不识别这些 checkpoint。
> 运行需要 Metal GPU，请在终端中执行；无 GPU 的沙箱/无头会话会报 `No Metal device available`。

#### ① SenseVoiceSmall 语音识别

命令行：

```bash
.venv-tts/bin/python -m mlx_audio.stt.generate \
  --model checkpoints/SenseVoiceSmall \
  --audio /path/to/audio.mp3 \
  --output-path outputs/20_播客工作室/转写稿/audio \
  --format json          # txt / srt / vtt / json
```

Python 调用：

```python
from mlx_audio.stt.generate import generate_transcription

out = generate_transcription(
    model="checkpoints/SenseVoiceSmall",
    audio="/path/to/audio.mp3",
    output_path="/tmp/transcript",
    format="json",          # txt / srt / vtt / json
    language="zh",          # 不指定则自动检测语种
    use_fallback=True,
)
print(out.text)             # 识别文本
print(out.language)         # 检测到的语种
```

#### ② CosyVoice2 / CosyVoice3 语音合成

使用独立环境 `.venv-cosyvoice`（已安装 mlx-audio-plus 0.1.8）。首次运行会联网拉取
说话人编码等少量辅助文件（自动缓存），之后可离线使用。

零样本声音克隆（提供一段参考音频及其文字，复刻其音色念新文案）：

```bash
.venv-cosyvoice/bin/python -m mlx_audio.tts.generate \
  --model checkpoints/CosyVoice3-0.5B-fp16 \
  --text "需要合成的中文内容" \
  --lang_code zh \
  --ref_audio /path/to/ref.wav \
  --ref_text "参考音频里说的原话"
```

其他常用模式：

```bash
# 指令控制语气（CosyVoice2）
.venv-cosyvoice/bin/python -m mlx_audio.tts.generate \
  --model checkpoints/CosyVoice2-0.5B-fp16 --lang_code zh \
  --text "慢慢说，声音温柔一些" \
  --ref_audio ref.wav --ref_text "参考音频原话" \
  --instruct_text "Speak slowly and calmly"

# 声音转换：把 source_audio 的内容换成 ref_audio 说话人的音色
... --ref_audio target.wav --source_audio source.wav

# 输出：默认在当前目录生成 audio_000.wav，用 --file_prefix 改路径/文件名（不含扩展名）
# 通用参数：--speed 语速 --pitch 音调 --play 直接试听 --audio_format wav
```

实测性能（M 系列芯片，CosyVoice2-0.5B）：冷启动加载约 10 秒（进程内只发生一次），
合成实时率约 0.77x（生成 7.5 秒音频约需 5.8 秒），显存/统一内存峰值约 1.7 GB。
长文本建议在同一进程内连续合成或用服务模式，避免反复加载模型。

> 注意：mlx-audio-plus 的 STT 命令行参数是 `--output`（官方 mlx-audio 是 `--output-path`），
> 两个环境的 CLI 参数风格略有差异，以对应环境的 `--help` 为准。识别请继续使用 `.venv-tts`。

### HTTP API

启动服务：

```bash
uv run python api_server.py --host 0.0.0.0 --port 8322
# 或 ./run.sh --api --host 0.0.0.0 --port 8322
```

一次性调用：

```bash
curl -X POST http://127.0.0.1:8322/api/v1/invoke \
  -H 'Content-Type: application/json' \
  -d '{"prompt":"分析当前项目结构","thread_id":"demo-001"}'
```

流式调用访问 `/api/v1/stream`，响应为 Server-Sent Events：

```bash
curl -N -X POST http://127.0.0.1:8322/api/v1/stream \
  -H 'Content-Type: application/json' \
  -d '{"prompt":"分析当前项目结构","thread_id":"demo-001"}'
```

设置 `RESEARCH_API_KEY` 后，API 请求必须携带
`Authorization: Bearer <RESEARCH_API_KEY>`。服务默认监听 `127.0.0.1:8322`，可用
`RESEARCH_API_HOST`、`RESEARCH_API_PORT` 或命令行参数覆盖。

同时兼容 OpenAI Chat Completions 接口：

```bash
curl http://127.0.0.1:8322/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{
    "model": "research-agent",
    "messages": [{"role": "user", "content": "分析当前项目结构"}]
  }'
```

将 `"stream": true` 设置为流式响应；OpenAI SDK 可将 `base_url` 指向
`http://127.0.0.1:8322/v1`。

**Web 界面功能：**
- 🗨️ 多轮对话，自动保存会话历史
- 📁 会话管理：新建、切换、删除会话
- 📊 实时展示 Agent 执行 Trace（思考过程、工具调用）
- 🖼️ 支持图片、音频、视频、表格等多媒体渲染
- 🔍 会话搜索功能

### 从文件读取任务

```bash
# 将任务内容写入文件
echo "帮我写一篇关于孙悟空的散文，并用磁性男嗓音转换成音频" > task.txt

# 从文件读取任务内容，使用流式模式
uv run python main.py --task_prompt "$(cat task.txt)" -s -c

# 或者使用流式模式读取长任务
uv run python -m tests.test_stream --task "$(cat long_task.txt)"
```

## 特性

✅ 开箱即用的科研代理基座
✅ 支持自定义工具、技能、子代理扩展
✅ 本地 shell 执行能力，可直接操作本地文件、运行脚本
✅ 会话记忆持久化
✅ 兼容各类 OpenAI 协议大模型
✅ 实时流式输出，可视化执行过程
✅ 支持 LangSmith/LangGraph 链路追踪
