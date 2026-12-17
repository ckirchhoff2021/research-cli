# Qwen3.5 & Qwen3-Embedding 本地 MLX 部署指南（mlx-lm / mlx-optiq / mlx-embeddings）

本文档记录在 Apple Silicon Mac 上部署与测试本地 **Qwen3.5 OptiQ-4bit 对话模型**（`4B` / `9B`）与 **Qwen3-Embedding-0.6B-bf16 向量模型** 的完整方案，支持按需选择 **`mlx-lm`（轻量默认）**、**`mlx-optiq`（官方完整版，支持 `--mtp` 与 Anthropic/OpenAI 双协议）** 与 **`mlx-embeddings`（OpenAI `/v1/embeddings` 兼容向量服务）**。

参考模型页：
- [ModelScope · mlx-community/Qwen3.5-9B-OptiQ-4bit](https://modelscope.cn/models/mlx-community/Qwen3.5-9B-OptiQ-4bit)
- [ModelScope · mlx-community/Qwen3-Embedding-0.6B-bf16](https://modelscope.cn/models/mlx-community/Qwen3-Embedding-0.6B-bf16)

---

## 1. 本地模型清单

模型权重位于 `checkpoints/` 目录，均为 **OptiQ 敏感度感知混合精度量化**（敏感层保留 8-bit，其余层 4-bit，group size = 64），并附带 `optiq/mtp.safetensors`（MTP 投机解码头）与 `kv_config.json`（混合精度 KV-Cache 配置）：

| 别名 | 本地路径 | 磁盘占用 | 规格 / 量化 | 适用场景 |
|---|---|---:|---|---|
| `4b` | `checkpoints/Qwen3.5-4B-OptiQ-4bit` | 3.77 GB | OptiQ 75×8bit + 173×4bit | 极速响应、轻量总结、低内存常驻 |
| `9b` | `checkpoints/Qwen3.5-9B-OptiQ-4bit` | 7.65 GB | OptiQ 132×8bit + 116×4bit | 复杂推理、代码生成、高质量中文问答 |
| `embed` | `checkpoints/Qwen3-Embedding-0.6B-bf16` | 1.13 GB | 原生 `bfloat16` · 1024 维 · 32K 上下文 | 本地离线 RAG 向量化、语义检索、余弦相似度排序（支持 MRL 维度截断） |

---

## 2. 双环境依赖与隔离设计

为避免 `mlx-optiq` 将主环境的 `transformers` 从 `5.27.1` 降级到 `5.12.1`（与项目 `pyproject.toml` 冲突），本项目采用**双环境隔离**（与 `.venv-tts` / `.venv-cosyvoice` 一致）：

| 后端 | 虚拟环境 | 核心版本 | 特点 |
|---|---|---|---|
| `mlx-lm` + `mlx-embeddings` | `.venv`（Python 3.15） | `mlx 0.32.5`, `mlx-lm 0.32.2`, `mlx-embeddings 0.1.0`, `transformers 5.27.1` | 轻量、无依赖冲突、提供 OpenAI 兼容 Chat & Embeddings API |
| `mlx-optiq` | `.venv-optiq`（Python 3.12） | `mlx-optiq 0.8.12`, `mlx-lm 0.32.2`, `transformers 5.12.1` | 官方完整版：支持 `--mtp`、混合精度 KV-Cache、OpenAI + Anthropic `/v1/messages` + `/v1/responses`、空闲自动卸载、`optiq convert` 量化与 `optiq lab` |

### 环境复现命令

```bash
# 1. 主环境安装/升级 mlx-lm 与 mlx-embeddings（不降级 transformers）
uv pip install --python .venv/bin/python -U mlx-lm mlx-embeddings

# 2. 独立环境安装 mlx-optiq
uv venv .venv-optiq --python 3.12
uv pip install --python .venv-optiq/bin/python mlx-optiq
```

随时可用以下命令自检双环境与模型状态：

```bash
.venv/bin/python skills/qwen35-mlx-local/scripts/qwen_cli.py status
```

---

## 3. 本机实测基准与内存占用（Apple Silicon · 32 GB 统一内存）

### 3.1 内存占用与占比对比（32 GB 统一内存）

| 模型 | 磁盘体积 | `mlx-lm` 推理峰值内存（占比） | `optiq serve --mtp` 常驻物理内存（占比） | 说明 |
|---|---:|---:|---:|---|
| **`Qwen3.5-4B-OptiQ-4bit`** | 3.77 GB | **3.49 GB（10.9%）** | **~3.6~4.2 GB（11.3%~13.1%）** | 轻量常驻无压力，适合与 IDE/浏览器长期并行 |
| **`Qwen3.5-9B-OptiQ-4bit`** | 7.65 GB | **7.33 GB（22.9%）** | **8.47 GB（26.5%）** | 含权重 + MTP 投机解码头 + KV Prompt 缓存；建议不用时配 `--idle-timeout 600` 自动卸载 |

> **测量提示**：在 macOS Apple Silicon 上，MLX 的 Metal GPU 统一内存缓冲区不会被传统 `ps` 的 `RSS` 完整计入（例如 9B 服务 `ps` RSS 仅显示 ~1.1 GB / 3.5%，而真实物理占用为 `8672M`）。请以 `top -l 1 -pid <PID> -stats pid,mem` 或 **活动监视器（Memory / 内存）** 为准。

### 3.2 `mlx_lm.generate` 本地直接推理速度

测试提示词：`"用两句话介绍一下Apple Silicon上的MLX框架。"`，`--temp 0.7`，`--max-tokens 256`：

| 模型 | 模式 | Prompt 速度 | 生成速度 | 峰值内存 |
|---|---|---:|---:|---:|
| `Qwen3.5-4B-OptiQ-4bit` | 非思考模式 | **126.6 tok/s** | **45.1 tok/s** | **3.49 GB（10.9%）** |
| `Qwen3.5-4B-OptiQ-4bit` | 默认思考模式 | 5.1 tok/s（含冷加载） | 40.9 tok/s | 3.44 GB（10.8%） |
| `Qwen3.5-9B-OptiQ-4bit` | 非思考模式 | **50.7 tok/s** | **26.0 tok/s** | **7.33 GB（22.9%）** |

### 3.3 `optiq serve --mtp` 4B vs 9B 四维实战评测对比

均在 `http://127.0.0.1:8103/v1`（`optiq` + `--mtp` + 内置 `kv_config.json`）下完成同一套 4 题实测：

| 测试项 | `Qwen3.5-4B-OptiQ-4bit` | `Qwen3.5-9B-OptiQ-4bit` |
|---|---|---|
| **1. 逻辑数学推理（`:think`）**（进出水池，答案 12 小时） | 41.1 tok/s（`max_tokens=1024` 思考链触顶截断，思路正确） | **26.6 tok/s**（`max_tokens=2048`，共 1287 tok / 48.32s，**完全正确输出 12 小时**） |
| **2. Python 代码生成（`:no-think` 流式）** | **TTFT 0.35s** · **35.9 tok/s**；算法含相邻合并，但测试用例混用了 list/tuple | **TTFT 0.65s** · **23.9 tok/s**；代码与测试用例完全可运行，仅按重叠合并（未含 `+1` 相邻） |
| **3. 严格 JSON 信息抽取（`:no-think`）** | 2.15s · 27.9 tok/s · **`json.loads` 一次通过** | 3.21s · 18.4 tok/s · **`json.loads` 一次通过** |
| **4. 中文限字压缩（60 字内，`:no-think`）** | 1.20s · 25.9 tok/s · 46 字，因果清晰 | 2.34s · 15.0 tok/s · **52 字，额外保留 8-bit/4-bit 细节，信息密度更高** |

**选型结论**：
- **日常高频轻量任务（问答、JSON 抽取、摘要、快速补全）**：首选 **`4b`**（首字 0.35s、常驻仅占 ~12% 内存）。
- **复杂推理、高质量中文写作与长代码生成**：首选 **`9b`**（常驻约占 26.5% 内存，配合 `:think` 时建议 `max_tokens >= 2048`）。

---

## 4. 启动本地服务（按需选择后端）

统一通过 `servers/qwen_server.py` 启动（默认端口 `8103`，自动路由到 `.venv` 或 `.venv-optiq`）：

### 方式 A：`mlx-lm` 轻量部署

```bash
# 9B，关闭思考链
.venv/bin/python -m servers.qwen_server --backend mlx-lm --model 9b --no-thinking --port 8103

# 4B 轻量版
.venv/bin/python -m servers.qwen_server --backend mlx-lm --model 4b --no-thinking --port 8103
```

### 方式 B：`mlx-optiq` 官方完整部署（推荐给需要 MTP / Anthropic 接口 / 自动卸载的场景）

```bash
# 9B + MTP 投机解码 + 自动启用模型内置 kv_config.json 混合精度 KV-Cache
.venv/bin/python -m servers.qwen_server --backend optiq --model 9b --mtp --no-thinking --port 8103

# 4B + MTP + 无请求 600 秒后自动卸载模型释放内存
.venv/bin/python -m servers.qwen_server --backend optiq --model 4b --mtp --no-thinking --idle-timeout 600 --port 8103
```

**常用参数说明：**

| 参数 | 默认值 | 适用后端 | 说明 |
|---|---|---|---|
| `--backend` | `mlx-lm` | 全部 | `mlx-lm`（轻量）或 `optiq`（官方完整版） |
| `--model` | `9b` | 全部 | `4b` / `9b` 或本地 checkpoint 路径 |
| `--host` / `--port` | `127.0.0.1` / `8103` | 全部 | 监听地址与端口 |
| `--no-thinking` | 关闭 | 全部 | 注入 `enable_thinking=false`，跳过冗长思考链 |
| `--kv-bits` | `None` | 全部 | 可选 `4` 或 `8`，均匀 KV-Cache 量化 |
| `--mtp` | 关闭 | `optiq` | 启用内置 `optiq/mtp.safetensors` 投机解码 |
| `--kv-config` | `auto` | `optiq` | 自动使用模型自带 `kv_config.json` 做混合精度 KV-Cache |
| `--idle-timeout` | `0` | `optiq` | 无请求 N 秒后自动卸载释放统一内存 |
| `--models-dir` | `""` | `optiq` | 指定模型目录以支持客户端热切换模型 |

---

## 5. API 调用示例

> **重要提示**：`optiq serve` 校验 Bearer Token 需以 `sk-optiq-` 开头（如 `sk-optiq-local`），或完全不传 `Authorization` Header。统一使用 `api_key="sk-optiq-local"` 可同时兼容 `mlx-lm` 与 `optiq` 两个后端。

### 5.1 Python（OpenAI SDK）

```python
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:8103/v1", api_key="sk-optiq-local")
model_id = client.models.list().data[0].id

resp = client.chat.completions.create(
    model=model_id,  # optiq 后端也支持 f"{model_id}:think" 或 f"{model_id}:no-think"
    messages=[{"role": "user", "content": "用一句话说明什么是混合精度量化（OptiQ）？"}],
    max_tokens=256,
    temperature=0.7,
)
print(resp.choices[0].message.content)
```

### 5.2 curl 调用

```bash
# 查看可用模型
curl http://127.0.0.1:8103/v1/models

# 对话补全（兼容 mlx-lm 与 optiq）
curl http://127.0.0.1:8103/v1/chat/completions \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-optiq-local" \
  -d '{
    "model": "checkpoints/Qwen3.5-9B-OptiQ-4bit",
    "messages": [{"role": "user", "content": "介绍一下 Apple MLX 框架。"}],
    "temperature": 0.7,
    "max_tokens": 256
  }'
```

### 5.3 Skill 命令行快捷工具

```bash
# 离线单次推理（无需常驻服务）
.venv/bin/python skills/qwen35-mlx-local/scripts/qwen_cli.py generate \
  --model 9b --no-thinking --prompt "用两句话介绍 MLX。"

# 调用已启动的本地服务（支持流式输出）
.venv/bin/python skills/qwen35-mlx-local/scripts/qwen_cli.py chat \
  --prompt "列举 3 个本地小模型的应用场景。" --stream
```

---

## 6. 本地 Embedding 向量模型部署（`Qwen3-Embedding-0.6B-bf16` · 端口 `8104`）

### 6.1 模型特性与本机实测（Apple M1 Pro · 32 GB 统一内存）

- **权重格式**：原生 `bfloat16` 无量化（`1.13 GB`），默认输出 **1024 维** L2 归一化向量（Last-token pooling），最大上下文 **32,768 tokens**，支持 Matryoshka (`dimensions`) 截断并自动重归一化。
- **本机实测性能**：
  - 模型冷加载耗时：**0.79 s**
  - 常驻峰值统一内存：**1.11 ~ 1.18 GB**（仅占 32 GB 统一内存的 **3.5%**）
  - 推理延迟：5 条中英文文本共 **274.4 ms**（约 **55 ms/条**）；OpenAI `/v1/embeddings` 2 条中文请求端到端 **128.3 ms**
  - 语义区分度实测：相关 Query-Doc 余弦相似度 **0.69 ~ 0.81**，无关文档 **0.03 ~ 0.14**

### 6.2 启动常驻 Embedding 服务

```bash
# 方式 1：直接启动（默认监听 127.0.0.1:8104，自动预加载常驻内存）
.venv/bin/python -m servers.embedding_server --host 127.0.0.1 --port 8104 --preload

# 方式 2：通过 Skill CLI 启动
.venv/bin/python skills/qwen35-mlx-local/scripts/qwen_cli.py serve-embed --port 8104
```

### 6.3 调用示例（OpenAI SDK / curl / 余弦相似度接口）

> **前缀规范**：向量化**文档（Document）**时不要加前缀；向量化**检索问题（Query）**时请传 `extra_body={"is_query": True}`（服务端会自动拼接官方 `Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:` 指令前缀）。

**Python（OpenAI SDK，100% 标准兼容）**：

```python
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:8104/v1", api_key="sk-local")

# 1. 文档向量化（默认 1024 维）
doc_resp = client.embeddings.create(
    model="Qwen3-Embedding-0.6B-bf16",
    input=[
        "MLX 是苹果专为 Apple Silicon 设计的本地 GPU 推理框架。",
        "红烧肉需要先焯水再炒糖色。",
    ],
)

# 2. 查询向量化（自动拼接官方 Query Instruct 前缀；支持 dimensions 截断如 256/512）
q_resp = client.embeddings.create(
    model="Qwen3-Embedding-0.6B-bf16",
    input="Apple Silicon 上用什么框架跑本地大模型？",
    extra_body={"is_query": True},
)
```

**curl 调用 `/v1/embeddings` 与 `/similarity`**：

```bash
# 健康检查
curl http://127.0.0.1:8104/health

# 一键计算 Query 与候选文档的余弦相似度并排序
curl -X POST http://127.0.0.1:8104/similarity \
  -H "Content-Type: application/json" \
  -d '{
    "queries": ["Apple Silicon 上怎么高效跑本地大模型？"],
    "documents": [
      "使用 MLX 框架可以直接在 Apple Silicon 统一内存上运行 4bit 量化 Qwen3.5 模型。",
      "红烧肉的做法需要先焯水再炒糖色。"
    ]
  }'
```

---

## 7. 自定义量化与 OptiQ Lab（可选）

已安装好的 `.venv-optiq` 也支持直接量化其他模型或打开本地可视化工作台：

```bash
# 对任意 Hugging Face / 本地模型执行敏感度感知混合精度量化
.venv-optiq/bin/optiq convert <模型ID或本地路径> --target-bpw 5.0 --candidate-bits 4,8

# 启动 OptiQ Lab 本地 Web 工作台（对话 / 对比 / 量化 / LoRA 微调）
.venv-optiq/bin/optiq lab
```

---

## 8. 常见问题排查

1. **`401 Authorization token must be a Bearer token starting with 'sk-optiq-'`**
   - 使用 `optiq` 后端时，把 `OpenAI(..., api_key="sk-optiq-local")` 即可。
2. **`ValueError: Model type qwen3_5 not supported`**
   - 原因：`mlx-lm < 0.30.0`。执行 `uv pip install --python .venv/bin/python -U mlx-lm`。
3. **`ImportError: [metal::load_device] No Metal device available`**
   - 原因：在沙箱或无 GPU 访问权限会话中运行 MLX；请在本地宿主机终端直接执行。
4. **输出在 `Thinking Process:` 被截断**
   - 原因：Qwen3.5 默认开启思考模式，思考链消耗了 `max_tokens`。调大 `--max-tokens`（1024~4096）或加 `--no-thinking`。
