---
title: research-cli 系统架构深挖（LangGraph / DeepAgents / 本地多服务编排）
type: deep-dive
category: system-architecture
status: final
summary: 拆解 research-cli 基于 DeepAgents+LangGraph 的编排核心与 Apple Silicon 本地多服务架构，深入 StateGraph 执行模型、Checkpointer 持久化、Subagent 上下文隔离，并追踪 2026 年动态子代理与本地推理网关的演进。
tags: [langgraph, deepagents, architecture, mlx, local-inference]
source: docs/ARCHITECTURE.md
created: 2026-12-20
---

# research-cli 系统架构深挖

> 本文是 `docs/ARCHITECTURE.md` 的深挖版。原文档是「速查表」，本文补上**底层机理与 2026 演进**。research-cli 的架构价值不在「又一个 Agent 项目」，而在于它把 **图式有状态编排（LangGraph）+ 本地推理微服务集群（MLX）+ 多虚拟环境隔离** 三者缝合成了一个可在 32GB Apple Silicon 上完整闭环的科研操作系统。

## 目录

1. [整体架构：三层一体的设计意图](#整体架构三层一体的设计意图)
2. [编排核心：LangGraph 执行模型](#编排核心langgraph-执行模型)
3. [持久化与时间旅行](#持久化与时间旅行)
4. [Subagent 上下文隔离](#subagent-上下文隔离)
5. [本地推理微服务编排](#本地推理微服务编排)
6. [2026 演进与落地映射](#2026-演进与落地映射)
7. [参考来源](#参考来源)

## 整体架构：三层一体的设计意图

research-cli 的架构可以概括为「**编排核心 + 本地模型层 + 创作/科研表现层**」三层，但真正的设计意图是**让云端 Agent 编排与本地推理能力解耦**——Agent 的「大脑」（DeepAgents/LangGraph 编排循环）跑在 `.venv`，而「感官与四肢」（对话、Embedding、STT、TTS、时序预测）跑在独立的本地微服务，通过 OpenAI 兼容 HTTP 接口连接。

```mermaid
flowchart TB
    subgraph C["编排核心层（.venv）"]
        AG["agent.py<br/>DeepAgents + LangGraph"]
        CHK["Checkpointer<br/>SQLite（MemorySaver→SqliteSaver）"]
        SK["skills/ 领域工作流"]
        TL["tools/ 自定义工具"]
    end
    subgraph M["本地模型层（多虚拟环境 · Metal GPU）"]
        QW["qwen_server :8103<br/>Qwen3.5-4B/9B OptiQ-4bit（.venv-optiq）"]
        EMB["embedding_server :8104<br/>Qwen3-Embedding-0.6B"]
        STT["stt_server · SenseVoiceSmall（.venv-tts）"]
        TTS["tts_server · CosyVoice2/3（.venv-cosyvoice）"]
        TS["timesfm_server · TimesFM3/Chronos-2"]
    end
    subgraph W["表现层"]
        MLAB["media_lab 统一网关<br/>15 个垂直 Studio"]
        API["api_server :8322<br/>OpenAI 兼容"]
        UI["CLI / Streamlit"]
    end
    UI --> AG
    API --> AG
    MLAB --> M
    AG --> CHK
    AG --> SK
    AG --> TL
    AG -. "OpenAI 兼容 HTTP" .-> QW
    AG -.-> EMB
```

**关键取舍**：Agent 编排层不直接 import 本地模型库（避免 `transformers` 版本冲突），而是通过 HTTP 调用本地微服务。这牺牲了微秒级的进程内调用延迟，换来了**四个虚拟环境的彻底隔离**（`mlx-audio` 与 `mlx-audio-plus` 共用 `mlx_audio` 命名空间无法共存，必须分家）。

## 编排核心：LangGraph 执行模型

research-cli 的 Agent 核心基于 **DeepAgents**，其底层是 **LangGraph** 的图式有状态运行时。理解 LangGraph 的关键是三个概念：

### 1. StateGraph + Reducer 通道

LangGraph 把 Agent 建模为一个**状态图**：节点是函数（LLM 调用 / 工具执行），边是控制流，状态通过**带 reducer 的通道**聚合。并行节点写同一个通道时，reducer（如 `operator.add` 追加、覆盖、自定义合并）决定如何合并，这解决了传统链式调用里「并行结果无法安全汇总」的问题。

### 2. Pregel 执行模型（super-step）

底层是 Google Pregel 的**超级步（super-step）**模型：每个 super-step 内，所有就绪节点并行执行，各自产生对通道的更新，一轮 super-step 结束后统一提交。这带来的语义是**「批同步并行」**——同一层的工具调用天然并行，无需手写并发控制。

### 3. DeepAgents 的 Subagent 隔离

DeepAgents 在 LangGraph 之上加了 **harness 层**：子代理通过 `task` 工具做**上下文隔离（context quarantine）**——子代理只拿到父代理编写的任务简报，看不到主对话历史。这正是 MAS 设计指南里「隔离模式」的落地：让子代理在独立窗口里消化原始噪音，只返回压缩后的结论。

## 持久化与时间旅行

LangGraph 的 Checkpointer 是 research-cli「会话持久化」能力的根基，其数据模型值得展开：

- **每 super-step 写状态快照到 checkpoint 表，每节点输出写 writes 表**——前者支持断点续跑，后者支持 task 级容错（单个节点失败可从该节点重放，而非整图重跑）；
- 按 `thread_id` 组织，同一 thread 的多次运行共享一条时间线；
- 三档 durability（`exit` / `async` / `sync`）在「崩溃安全」与「吞吐」之间做取舍。

**时间旅行调试**是状态图架构的独有红利：`replay`（重放历史）/ `fork`（从任意节点分叉）+ `update_state(as_node)`（把任意状态注入图中）让「复现一个 bug 中间态」变成确定性的快照操作，而非靠重跑对话猜。

> **落地映射**：research-cli 当前用 `MemorySaver`（内存态，进程退出即失忆）。MAS 设计指南已规划的演进第一步就是换成仓库已装的 `langgraph-checkpoint-sqlite`（`SqliteSaver`），获得跨进程断点续跑——这与 LangGraph 1.x 的持久化路线完全对齐。

## Subagent 上下文隔离

DeepAgents 的隔离机制对应一个具体的工程指标：**父代理已用 180K tokens 仍可委派，子代理获得完整 200K/1M 窗口**。这是「搜索即压缩（Search as Compression）」原理的直接兑现——子代理的上下文是干净的，父代理只接收压缩后的结论。

2026 年这条线演进出了 **Dynamic Subagents**（见下文），核心变化是隔离边界从「人预定义的子代理」扩展到「模型用代码动态编排的子代理」。

## 本地推理微服务编排

本地模型层是 research-cli 区别于纯云端 Agent 的关键。工程模式有三点值得记录：

### 1. 一进程多模型，替代一模型一进程

传统做法是每个模型一个进程（各自占一份 Metal 运行时开销）。2026 年的本地网关（如 [oMLX](https://github.com/jundot/omlx)）改为**单进程多模型 + 分层 KV cache**（热数据放 RAM、冷数据放 SSD + LRU 逐出），把进程开销摊薄。research-cli 的 `servers/qwen_server.py` 已支持 `--models-dir` 客户端热切换，方向一致。

### 2. 会话级 KV-cache 亲和路由

本地多模型服务需要把同一会话的请求路由到「已经预热了该会话 KV cache」的实例，避免反复重算 prompt 前缀。这是本地推理网关的「会话亲和」设计，类比微服务的 sticky session。

### 3. 统一 OpenAI/Anthropic 兼容网关

`optiq serve` 同时暴露 OpenAI 与 Anthropic 双协议（`/v1/chat/completions` + `/v1/messages`），让上层 Agent 无需感知后端是 `mlx-lm` 还是 `mlx-optiq`。健康检查 + 熔断 + 空闲自动卸载（`--idle-timeout`）是本地服务的标准三件套。

## 2026 演进与落地映射

| 演进方向 | 机制 | research-cli 落地映射 |
|---|---|---|
| **模型写代码编排** | Dynamic Subagents：模型写 JS 编排脚本（循环/分支/`Promise.all` fan-out）经 `task()` 分发 | `mas/` 的 Orchestrator 可升级为动态子代理，替代手写委派图 |
| **增量持久化** | `DeltaChannel` 抑制 append 型通道膨胀；子图三级持久化（None/True/False） | Checkpointer 从 `MemorySaver` 迁 `SqliteSaver` + 开启子图 checkpointer |
| **Harness profiles** | 按模型调优的预设（tau2-bench 上 GPT-5.3 33%→53%） | `mas/config.py` 的 `BRAIN_*/LITE_*` 分级路由可加 profile 层 |
| **本地网关瘦身** | 统一兼容网关 + 会话亲和 + 空闲卸载 | `servers/` 可收敛为单进程多模型网关（oMLX/Olla 模式） |

量化锚点：DeepAgents v0.6 的 Harness profiles 在 tau2-bench 上带来 10–20 分提升；开源模型（Kimi/Qwen/DeepSeek）成本较闭源低 **20×+**——这为「本地模型 + 云端模型混合路由」提供了成本依据。本地侧 SenseVoice STT 解码 60–90ms（RTF≈0.01）、轻量网关空闲仅 ~20MB，说明本地多服务常驻的成本极低。

## 参考来源

- LangGraph Checkpointers：https://docs.langchain.com/oss/python/langgraph/checkpointers
- LangGraph Time Travel：https://docs.langchain.com/oss/python/langgraph/use-time-travel
- LangGraph Subgraphs：https://docs.langchain.com/oss/python/langgraph/use-subgraphs
- DeepAgents Dynamic Subagents：https://www.langchain.com/blog/introducing-dynamic-subagents-in-deep-agents
- DeepAgents 0.6：https://www.langchain.com/blog/deep-agents-0-6
- DeepAgents Changelog：https://github.com/langchain-ai/deepagents/blob/main/libs/deepagents/CHANGELOG.md
- oMLX：https://github.com/jundot/omlx
- Olla：https://github.com/thushan/olla
