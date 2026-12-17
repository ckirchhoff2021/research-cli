---
name: qwen35-mlx-local
description: 在 Apple Silicon Mac 上基于 MLX 部署、管理与调用本地 Qwen3.5 OptiQ-4bit 量化对话模型（Qwen3.5-4B-OptiQ-4bit / Qwen3.5-9B-OptiQ-4bit）及本地 Qwen3-Embedding-0.6B-bf16 向量模型的技能，支持 mlx-lm（轻量）、mlx-optiq（官方完整版，含 MTP 投机解码、混合精度 KV-Cache、Anthropic/OpenAI 双协议与量化工具）与 mlx-embeddings（OpenAI /v1/embeddings 兼容向量服务）。当用户要求在本地跑 Qwen3.5、启动/切换本地 MLX 大模型或 Embedding 向量 API 服务、调用本地大模型做离线问答/总结/推理/代码生成/语义检索、对比 4B 与 9B 性能、或使用 optiq 量化/启动本地工作台时使用本技能。
---

# Qwen3.5 本地 MLX 部署与推理技能（双后端）

封装本地 `checkpoints/` 下的 **Qwen3.5-4B-OptiQ-4bit** 与 **Qwen3.5-9B-OptiQ-4bit** 混合精度量化模型，支持根据用户需求在 **两种后端** 与 **两个模型规格** 之间灵活选择。

---

## 一、部署方式选择（执行前先确认或按场景推荐）

当用户要求“部署/启动本地 Qwen3.5 服务”且未指定后端时，根据场景选择或向用户确认：

| 维度 | 方案 A：`mlx-lm`（轻量默认） | 方案 B：`mlx-optiq`（官方完整版） |
|---|---|---|
| 运行环境 | 主环境 `.venv`（`mlx-lm 0.32.2`） | 独立隔离环境 `.venv-optiq`（`mlx-optiq 0.8.12`） |
| 暴露协议 | OpenAI `/v1/chat/completions`、`/v1/models` | **OpenAI `/v1/chat/completions` + `/v1/responses` + Anthropic `/v1/messages`** |
| 专属增强 | 极简轻量、启动快、零额外内存开销 | `--mtp` 投机解码、`kv_config.json` 混合精度 KV-Cache、`:think`/`:no-think` 动态变体、结构化输出、Tool-call 修复、`--idle-timeout` 空闲自动卸载 |
| 鉴权 Header | 任意 `api_key` | Bearer token 须以 `sk-optiq-` 开头（推荐统一用 `sk-optiq-local`），或省略 Authorization Header |
| 推荐人群 | 只需标准 OpenAI 接口、追求最简单稳定 | 需对接 Claude Code / Codex / Cursor、想启用 `--mtp` / 混合精度 KV-Cache / 空闲释放内存 |

### 模型规格选择

| 别名 | 本地目录 | 磁盘大小 | 峰值内存 | 参考速度 | 推荐场景 |
|---|---|---:|---:|---:|---|
| `4b` | `checkpoints/Qwen3.5-4B-OptiQ-4bit` | 3.77 GB | ~3.5 GB | ~45 tok/s | 极速响应、轻量摘要、低内存常驻 |
| `9b` | `checkpoints/Qwen3.5-9B-OptiQ-4bit` | 7.65 GB | ~7.3 GB | ~26 tok/s | 复杂推理、代码编写、高质量中文问答 |
| `embed` | `checkpoints/Qwen3-Embedding-0.6B-bf16` | 1.13 GB | ~1.18 GB | ~55 ms/条 | 本地 RAG 向量化、语义检索、余弦相似度排序（1024 维，支持 MRL 维度截断） |

---

## 二、核心工作流

### 1. 环境与模型状态自检

检查 `.venv`（`mlx-lm`）、`.venv-optiq`（`mlx-optiq`）及本地 `checkpoints/` 完整性：

```bash
.venv/bin/python skills/qwen35-mlx-local/scripts/qwen_cli.py status
```

### 2. 启动本地推理服务（按后端选择）

**方案 A：使用 `mlx-lm` 轻量部署**

```bash
# 9B 模型，端口 8103，默认关闭思考链
.venv/bin/python -m servers.qwen_server --backend mlx-lm --model 9b --no-thinking --port 8103

# 4B 轻量版
.venv/bin/python -m servers.qwen_server --backend mlx-lm --model 4b --no-thinking --port 8103
```

**方案 B：使用 `mlx-optiq` 官方完整部署（自动调用 `.venv-optiq`）**

```bash
# 9B + MTP 投机解码 + 自动加载内置 kv_config.json 混合精度 KV-Cache
.venv/bin/python -m servers.qwen_server --backend optiq --model 9b --mtp --no-thinking --port 8103

# 4B + MTP + 空闲 600 秒自动卸载释放统一内存
.venv/bin/python -m servers.qwen_server --backend optiq --model 4b --mtp --no-thinking --idle-timeout 600 --port 8103
```

> **也可通过统一 CLI 启动**：`.venv/bin/python skills/qwen35-mlx-local/scripts/qwen_cli.py serve --backend optiq --model 9b --mtp --no-thinking`
> **Metal 提示**：MLX 必须访问 macOS Metal GPU 与本地端口，在受限沙箱中执行时需放开沙箱（宿主机运行）。

### 3. 调用本地模型

**方式 1：调用已启动的 API 服务（兼容 `mlx-lm` 与 `optiq`，默认使用 `sk-optiq-local`）**

```bash
# 健康检查（列出当前加载模型与变体）
.venv/bin/python skills/qwen35-mlx-local/scripts/qwen_cli.py health --base-url http://127.0.0.1:8103/v1

# 发送对话（支持 --stream 流式、--system 系统提示词）
.venv/bin/python skills/qwen35-mlx-local/scripts/qwen_cli.py chat \
  --base-url http://127.0.0.1:8103/v1 \
  --prompt "用三点总结 RAG 系统的核心优化方向。" \
  --stream
```

- 若后端是 `optiq`，可在 `--model` 后追加 `:think`、`:no-think`、`:precise`、`:creative` 按单次请求动态切换模式。

**方式 2：无需常驻服务，单次离线推理**

```bash
.venv/bin/python skills/qwen35-mlx-local/scripts/qwen_cli.py generate \
  --model 9b --no-thinking \
  --prompt "写一个 Python 快速排序函数并分析时间复杂度。" \
  --max-tokens 512
```

### 4. 速度与内存基准测试

```bash
.venv/bin/python skills/qwen35-mlx-local/scripts/qwen_cli.py benchmark --model 4b --no-thinking
.venv/bin/python skills/qwen35-mlx-local/scripts/qwen_cli.py benchmark --model 9b --no-thinking
```

### 5. 本地 Embedding 向量服务（`Qwen3-Embedding-0.6B-bf16` · 端口 `8104`）

基于主环境 `.venv` 的 `mlx-embeddings 0.1.0`，提供标准 OpenAI `/v1/embeddings` 与 `/similarity` 接口：

```bash
# 启动常驻向量服务（默认端口 8104，预加载仅耗时 ~0.8s，占用 ~1.11 GB 统一内存）
.venv/bin/python -m servers.embedding_server --host 127.0.0.1 --port 8104 --preload
# 或使用统一 CLI 启动
.venv/bin/python skills/qwen35-mlx-local/scripts/qwen_cli.py serve-embed --port 8104

# 调用本地 /v1/embeddings（文档模式 / 查询模式 / MRL 维度截断）
.venv/bin/python skills/qwen35-mlx-local/scripts/qwen_cli.py embed "苹果 MLX 框架支持统一内存推理"
.venv/bin/python skills/qwen35-mlx-local/scripts/qwen_cli.py embed --is-query --dimensions 256 "MLX 有什么优势？"
```

> **检索前缀规范**：向量化**文档**时不加前缀；向量化**检索 Query** 时传入 `is_query=true`（服务端会自动拼接官方 `Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:` 前缀）。

### 6. 使用 `mlx-optiq` 进行自定义量化或启动本地工作台（可选）

```bash
# 敏感度感知混合精度量化任意 HF/本地模型
.venv-optiq/bin/optiq convert <模型ID或本地路径> --target-bpw 5.0 --candidate-bits 4,8

# 启动 OptiQ Lab 本地可视化工作台（对话 / 对比 / 量化 / LoRA 微调）
.venv-optiq/bin/optiq lab
```

---

## 三、常见问题排查

1. **`401 Authorization token must be a Bearer token starting with 'sk-optiq-'`**
   - 使用 `optiq` 后端时，OpenAI SDK 请传 `api_key="sk-optiq-local"`（`qwen_cli.py` 已默认配置，且同时兼容 `mlx-lm`）。
2. **`ValueError: Model type qwen3_5 not supported`**
   - 升级主环境 `mlx-lm`：`uv pip install --python .venv/bin/python -U mlx-lm`。
3. **输出在 `Thinking Process:` 处截断**
   - 调大 `--max-tokens`（推荐 `1024`~`4096`），或加 `--no-thinking` 关闭思考链。
4. **完整部署手册**：参见 `docs/QWEN3.5_MLX_README.md`。
