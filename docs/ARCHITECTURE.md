# research-cli 系统架构与运维速查

> 本文档整理了 `research-cli` 的最新整体架构、多虚拟环境隔离策略、本地推理服务与 Studio 工坊入口。

## 1. 整体架构图

```mermaid
flowchart TB
    subgraph Clients["交互入口层"]
        CLI["main.py (CLI / Rich Stream)"]
        ST["app.py (Streamlit Web)"]
        API["api_server.py (FastAPI / OpenAI 兼容 :8322)"]
        MLAB["web/media_lab (统一创作网关 + 15 个垂直 Studio)"]
    end

    subgraph Core["Agent 编排核心"]
        AG["agent.py (DeepAgents + LangGraph SQLite Checkpoint)"]
        SK["skills/ (领域工作流技能集)"]
        TL["tools/ (自定义工具)"]
        MEM["memory/ + sessions/ (长期记忆与会话持久化)"]
    end

    subgraph LocalModels["Apple Silicon 本地推理与训练层 (servers/ & harness_rl/)"]
        QWEN["servers/qwen_server.py (Qwen3.5 OptiQ-4bit)"]
        EMB["servers/embedding_server.py (Qwen3-Embedding-0.6B)"]
        STT["servers/stt_server.py (SenseVoiceSmall)"]
        TTS["servers/tts_server.py (CosyVoice2/3 & Qwen3-TTS)"]
        TSFM["servers/main.py (TimesFM 3.0 / 2.5 / Chronos-2)"]
        HRL["harness_rl/ (MLX QLoRA + GRPO + Co-Evolving Harness)"]
    end

    subgraph Storage["数据与产物层"]
        CKPT["checkpoints/ (本地权重，git-ignored)"]
        OUT["outputs/ (按类别自动归档)"]
    end

    CLI --> AG
    ST --> AG
    API --> AG
    AG --> SK
    AG --> TL
    AG --> MEM
    AG --> QWEN
    MLAB --> LocalModels
    LocalModels --> CKPT
    AG --> OUT
    MLAB --> OUT
    HRL --> CKPT
```

## 2. 多虚拟环境对照表

为避免 Apple MLX 生态中同名包或版本冲突（尤其是 `mlx-audio` 与 `mlx-audio-plus` 共用 `mlx_audio` 命名空间），仓库使用 5 个独立虚拟环境：

| 环境目录 | 核心用途 | 关键依赖 / 服务 |
|---|---|---|
| `.venv` | 主科研代理、Web Studio、时序预测、测试 | DeepAgents、FastAPI、Streamlit、PyTorch、FAISS、`pytest` |
| `.venv-optiq` | 本地 Qwen3.5 推理 & Harness-RL 强化学习训练 | `mlx-lm`、`mlx-optiq`、`mlx-embeddings`、`harness_rl` |
| `.venv-tts` | 本地多语种语音识别（STT）与官方语音合成 | 官方 `mlx-audio`（SenseVoiceSmall、Qwen3-TTS） |
| `.venv-cosyvoice` | 零样本声音克隆与指令式 TTS | `mlx-audio-plus`（CosyVoice2 / CosyVoice3） |
| `.venv-mflux` | 本地离线图像生成（文生图 / 图生图） | `mflux`、`mlx`（Qwen-Image-2.1-mflux-q4） |

> ⚠️ 原则：不要在同一个环境里混装 `mlx-audio` 和 `mlx-audio-plus`；Metal GPU 推理/训练需在具备 Apple Silicon GPU 的本地终端运行。

## 3. 核心目录速查

| 目录 / 文件 | 职责说明 |
|---|---|
| `main.py` / `app.py` / `api_server.py` | 命令行、Streamlit、FastAPI/OpenAI 协议三大入口 |
| `agent.py` / `stream.py` | DeepAgents 核心构建与流式事件渲染 |
| `harness_rl/` | 面向 Apple Silicon MLX 的小批量 GRPO + 协同演化 Harness（自适应采样、Rollout 引导、动态 Rubric 权重） |
| `servers/` | 本地推理微服务集合：Qwen3.5、Embedding、STT、TTS、TimesFM/Chronos 时序预测 |
| `web/` | 零前端构建的原生 Web 工坊集群（`media_lab` 统一门户 + 15 个垂直 Studio） |
| `skills/` | 本地自定义 Skill 定义与脚本（`.agents/skills/` 为自动镜像） |
| `docs/` | 专项技术文档（Qwen3.5 MLX、Harness-RL、GSM8K 评测、本文档） |
| `tests/` & `harness_rl/tests/` | 单元测试与接口回归测试（`pyproject.toml` 已配置 `testpaths` 自动排除 `checkpoints/`） |

## 4. 常用命令速查

```bash
# 运行全部核心单元测试（已自动隔离 checkpoints/）
.venv/bin/pytest -v

# 启动 Agent HTTP API（OpenAI 兼容）
.venv/bin/python api_server.py --host 0.0.0.0 --port 8322

# 启动统一时序预测服务（Apple Silicon MLX 加速）
.venv/bin/python -m servers.main --models timesfm3-mlx,chronos2 --port 8000

# 启动本地 Harness-RL 小批量训练
.venv-optiq/bin/python -m harness_rl.cli train --config harness_rl/configs/qwen35_4b_small_batch.yaml
```

## 5. Web Studio 全家桶（`web/`）

- **门户与综合**：`media_lab`（统一创作网关）、`local_ai_hub`（本地模型控制台）
- **内容与多媒体创作**：`drama_studio`、`image_studio`、`podcast_studio`、`picturebook_studio`、`speech_studio`、`voice_companion`
- **知识与科研学习**：`knowledge_studio`（FAISS 混合检索知识库）、`math_studio`、`english_studio`、`timeseries_studio`
- **3D 与交互可视化**：`threejs_studio`、`gallery3d_studio`、`billiards_studio`、`music_viz_studio`
