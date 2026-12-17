# 多 Agent 系统（MAS）通用架构设计指南

> 本文调研并梳理了业界（Anthropic、LangGraph、OpenAI、Google、Microsoft 等）在生产级多 Agent 系统（Multi-Agent System, MAS）中的通用架构模式、通信协议、上下文与状态管理、失败模式治理、评测方法与框架选型，并结合本仓库 `mas/` 模块给出落地映射与演进建议。

---

## 1. 何时需要多 Agent（以及何时不需要）

在引入多 Agent 之前，首要原则是**不要过早复杂化**。当单个 Agent 配合良好的 Prompt Engineering、工具集和上下文管理就能稳定完成任务时，单 Agent 始终是延迟最低、成本最优、最易调试的方案。

### 1.1 触发多 Agent 的四大真实痛点

| 痛点 | 单 Agent 表现 | 多 Agent 解法 |
|---|---|---|
| **工具过多导致路由退化** | 工具数量超过 10–20 个时，模型选错工具或传参幻觉显著上升 | 按领域拆分为多个专家 Agent，每个 Agent 仅持有 3–6 个高内聚工具 |
| **上下文污染与膨胀** | 搜索网页、长日志、代码检索塞满单一窗口，冲淡核心指令与计划 | 子 Agent 在**隔离上下文**中消化原始噪音，仅返回压缩后的高密度结论 |
| **任务具备天然并行度** | 宽广度调研或多模块分析串行执行，耗时长 | Orchestrator 并发派发多个 Worker 并行探索，大幅缩短端到端墙钟时间 |
| **角色职责与权限冲突** | 同一上下文内“既写代码又自我审查”易产生确认偏误；权限无法精细隔离 | 拆分独立 `reviewer` / `researcher`，在工具层实施最小权限（只读 vs 可执行） |

### 1.2 成本与收益的实证权衡（Anthropic 生产经验）

Anthropic 在《How we built our multi-agent research system》中披露的关键工程数据：
- **Token-as-Compute**：在复杂广度检索评测（如 BrowseComp）中，Token 消耗量可解释约 **80%** 的性能方差；多 Agent 本质上是在多个并行推理分支上安全扩展计算预算的机制。
- **显著收益 vs 显著开销**：强模型总控 + 中等模型并行子代理在复杂研究任务上比单 Agent 基线提升 **90.2%**，但 Token 消耗约为普通单轮对话的 **15×**。
- **结论**：多 Agent 适合**高价值、广度探索、可并行拆解、强上下文隔离**的任务，而不适合低延迟简单问答或强顺序耦合的小任务。

---

## 2. 六大通用协作拓扑模式

### 2.1 模式全景图

```mermaid
flowchart LR
    subgraph P1["1. Pipeline 顺序流水线"]
        A1["Agent A"] --> A2["Agent B"] --> A3["Agent C"]
    end

    subgraph P2["2. Supervisor 主控-工人"]
        S["Supervisor"] <--> W1["Worker 1"]
        S <--> W2["Worker 2"]
        S <--> W3["Worker 3"]
    end

    subgraph P3["3. Swarm 对等移交"]
        H1["Agent 1"] -- "handoff" --> H2["Agent 2"]
        H2 -- "handoff" --> H3["Agent 3"]
        H3 -- "handoff" --> H1
    end

    subgraph P4["4. Evaluator-Optimizer 闭环"]
        G["Generator"] --> E["Evaluator"]
        E -- "NEEDS_REVISION" --> G
        E -- "PASS" --> DONE["输出交付"]
    end
```

### 2.2 六大模式对比与适用场景

| 拓扑模式 | 控制流特征 | 典型场景 | 优势 | 局限与风险 |
|---|---|---|---|---|
| **1. Sequential Pipeline（顺序流水线）** | 固定 DAG：A → B → C | 标准化内容生产、ETL 数据处理、固定审批流 | 确定性最高、易于测试与估算成本 | 无法应对开放式、路径依赖的动态探索 |
| **2. Router / Triage（意图路由）** | 入口分类器一次性分发到单一专家 | 客服分流（账单/技术/售后）、多垂直领域问答 | 延迟低、无多余回传开销 | 跨领域复合任务处理能力弱 |
| **3. Supervisor / Orchestrator-Worker（主控-工人）** | 中心化调度；总控拆解任务、并行/串行委派并汇总 | 深度研究、复杂工程任务、多技能综合助手（**本仓库 `mas/` 采用**） | 全局可控、易于审计与质量兜底、天然支持并发 | 总控存在额外 LLM 往返延迟；需防总控上下文膨胀 |
| **4. Hierarchical Teams（层级团队）** | 多层树状：顶层总控 → 部门总控 → 执行工人 | 超大规模企业级工作流（研发/市场/法务跨部门协同） | 突破单个总控的 Prompt 与工具数量上限 | 链路深、延迟与 Token 成本叠加，排障复杂度高 |
| **5. Swarm / Peer-to-Peer Handoffs（蜂群移交）** | 去中心化；Agent 通过 `handoff` 工具直接把控制权移交给同伴 | 流畅的多轮对话交互、动态角色切换 | 省去中心路由器往返，交互自然、延迟低 | 易出现互相踢皮球死循环，全局目标易漂移 |
| **6. Evaluator-Optimizer（反思-评估闭环）** | 生成者与独立评审者迭代循环直至通过或达到上限 | 代码生成+单测修复、长文写作+事实核查 | 显著提升最终产出质量与一致性 | 必须设置最大迭代轮次，防止无限返工 |

> **工程实践建议**：生产系统很少只用单一纯模式，最常见的是**组合架构**——外层采用 **Supervisor** 负责拆解与汇总，内部对关键交付物嵌入 **Evaluator-Optimizer** 质检闭环，并在确定性子流程中穿插 **Pipeline**（例如自定义 LangGraph 图节点）。

---

## 3. 上下文、状态与通信协议设计

### 3.1 上下文策略：隔离 vs 继承

| 策略 | 机制 | 适用场景 | 权衡 |
|---|---|---|---|
| **Isolated（隔离模式，默认推荐）** | 子 Agent 仅收到总控编写的任务简报（Task Brief），看不到主对话历史 | 并行调研、独立代码分析、客观审校 | 彻底避免上下文污染，大幅节省输入 Token；要求总控在委派时写清完整上下文 |
| **Fork（分叉继承模式）** | 子 Agent 继承父 Agent 的完整对话历史与状态前缀 | 需要强依赖前期多轮细微语境的深度续写 | 减少总控转述成本，可复用 Prompt Cache；但若子 Agent 修改系统提示或工具集会导致缓存失效 |

**两条核心上下文工程原则**：
1. **搜索即压缩（Search as Compression）**：让子 Agent 在隔离窗口里吞掉大量原始网页/代码/日志，只把提炼后的结构化摘要回传给主控。
2. **计划外置（Plan Preservation）**：长周期任务（如超过 10 万 Token）容易发生截断遗忘，必须把任务计划、已完成清单与中间产物外部化到文件/数据库，而不是只留在聊天记录里。

### 3.2 Agent 间状态共享范式

1. **消息传递（Message Passing）**：最简单，子 Agent 的最终输出作为 `ToolMessage` 返回给主控。缺点是大数据（长表格、代码库分析）在对话流里反复拷贝会迅速推高 Token 成本。
2. **共享黑板（Shared Blackboard）**：所有专家读写一个中心化的结构化工作区（如本地 `outputs/mas/board/` 目录或 Redis/KV），消息中只传递轻量级**引用指针（note_key / 文件路径）**。非常适合中小规模多 Agent 协作。
3. **外部事务状态存储（State Store / Checkpointer + Vector DB）**：企业级生产方案。将协议交互层保持无状态，核心状态持久化到 SQLite/PostgreSQL Checkpointer 与向量库，支持断点续跑、时间旅行（Time-Travel Debugging）与回滚。

### 3.3 标准化协议栈：MCP + A2A

现代多 Agent 系统的通信正在收敛为「**纵横双协议**」架构：

- **纵向协议 — MCP（Model Context Protocol）**：标准化 **Agent ↔ 工具 / 数据源** 的接入方式，通过统一的 JSON Schema 暴露本地文件、数据库、API 与业务能力，解除模型与底层实现的耦合。
- **横向协议 — A2A（Agent-to-Agent Protocol）**：标准化 **跨框架 / 跨服务 Agent ↔ Agent** 的水平协作。Agent 通过 **Agent Card** 声明能力与认证方式，通过标准任务状态机（`submitted` → `working` → `input_required` → `completed` / `failed`）完成异步长任务委派与进度同步。

---

## 4. 生产级失败模式与安全护栏

多 Agent 系统本质上是**由非确定性文本引擎组成的分布式系统**，除了传统分布式问题，还会出现独特失效模式：

### 4.1 四大典型失败模式

1. **静默幻觉传播（Silent Failure / Cascading Hallucination）**
   - 与微服务报 HTTP 500 不同，上游 Agent 失败时往往返回一段语法完美、语气自信但事实错误的文本；下游 Agent 毫无察觉地基于错误前提继续推理，导致误差级联放大。
2. **无限循环与 Token 烧毁（Infinite Loops & Runaway Cost）**
   - 例如 `coder` 与 `reviewer` 对某个规范反复拉锯，或 Swarm 模式下两个 Agent 互相 `handoff`，几分钟内即可耗尽预算。
3. **边界类型失配（Payload / Schema Mismatch）**
   - 上游以自然语言返回 `"用户 ID 是 12345"`，下游工具期望严格整型 `12345`，引发解析崩溃或静默逻辑错误。
4. **混淆代理人与工具投毒（Confused Deputy & Tool Poisoning）**
   - 外部网页/文档中嵌入恶意 Prompt Injection，诱使拥有高权限（如 Shell / 写库）的子 Agent 执行越权操作。

### 4.2 必备工程护栏（Guardrails）

| 护栏维度 | 落地措施 |
|---|---|
| **边界强 Schema 校验** | 关键子 Agent 返回值使用结构化输出（Pydantic `BaseModel` / JSON Schema `response_format`），在代码边界拦截格式错误而非寄希望于 Prompt |
| **最小权限工具隔离** | 按角色拆分工具集与中间件：联网调研与审校角色禁止挂载 `write_file` / `execute`；高危操作隔离在受控沙箱内 |
| **硬性熔断器（Circuit Breakers）** | 强制配置最大递归步数（`recursion_limit`）、最大返工轮次（如 Reviewer 最多打回 2 次）与单次任务 Token/费用上限 |
| **分级模型路由（Tiered Models）** | 强推理模型（如 Brain/Opus）负责总控规划与复杂编码，高性价比轻量模型（Lite/Small/本地 MLX）负责资料抽取、格式转换与初审 |
| **Human-in-the-Loop（HITL）** | 对资金、删除、对外发送、代码发布等不可逆操作配置 `interrupt_on` 断点，暂停图执行并等待人工确认后恢复 |
| **确定性规则兜底** | 能用代码/正则/单元测试确定的检查（如格式校验、代码运行、JSON 合法性），优先封装为确定性工具或 `CompiledSubAgent`，不浪费 LLM 推理 |

---

## 5. 可观测性与评测体系（Observability & Evaluation）

多 Agent 的非确定性决定了**没有追踪与评测就无法迭代**：

1. **全链路轨迹追踪（Distributed Tracing）**
   - 借助 LangSmith / OpenTelemetry 记录每一次 `Supervisor -> SubAgent -> Tool` 的嵌套 Span，包含耗时、Token 消耗、输入输出快照与错误栈。
2. **双层评测体系**
   - **端到端结果评测**：针对最终交付物评估正确性、完整性、引用真实性（结合自动化断言 + LLM-as-a-Judge Rubric）。
   - **过程轨迹评测**：检查总控是否选对了子 Agent、是否合理并行、是否出现无效循环、工具调用参数是否合法。
3. **离线确定性回归测试**
   - 使用 Fake/Mock LLM 编写快速单元测试（如验证图编译、角色权限隔离、黑板读写、委派路由），将每次结构改动的回归成本降至毫秒级、零 Token 消耗。

---

## 6. 主流多 Agent 框架对比（2025–2026）

| 维度 | LangGraph / DeepAgents | OpenAI Agents SDK | CrewAI | AutoGen / MS Agent Framework | Google ADK |
|---|---|---|---|---|---|
| **核心编排范式** | 显式状态机图（Nodes/Edges）+ 声明式 `SubAgent` | 极简代码原语（Handoffs + Agents-as-Tools） | 角色驱动团队（Role/Task/Crew） | 消息对话/事件循环/企业工作流 | 多语言层级组织与上下文工程栈 |
| **语言生态** | Python, TypeScript | Python, TypeScript | Python | Python, .NET (C#) | Python, TS, Go, Java, Kotlin |
| **模型中立性** | 高（任意 OpenAI 兼容/开源/本地模型） | 中（深度优化 OpenAI 生态） | 高（LiteLLM/本地模型） | 高（深度集成 Azure/OpenAI） | 优化 Gemini/GCP，支持扩展 |
| **状态持久化与 HITL** | **极强**（原生 Checkpointer、断点恢复、时间旅行） | 中（Session 运行时对象） | 中（框架内部抽象） | 强（企业后端状态支持） | 强（显式上下文生命周期管理） |
| **可控性与调试** | 高（显式图结构 + 确定性节点混编） | 高（轻量透明、内置 Tracing） | 中（高层封装较厚，定制复杂流受限） | 中高（正处于统一框架演进期） | 高（强调 Token 密度与工程规范） |
| **最适用场景** | 生产级复杂有状态循环、混合确定性节点、严格审计与 HITL | 轻量级对话路由、快速 Handoff 原型 | 角色分工清晰的业务自动化快速验证 | 微软 Azure / .NET 企业级基础设施 | 多语言后端、大规模 GCP/Gemini 集群 |

---

## 7. 与本仓库 `research-cli` 的落地映射及演进路线

本仓库已内置 `deepagents`（底层为 LangGraph），因此采用 **DeepAgents Supervisor + Specialist SubAgents** 是零额外框架负担的最优路线。

### 7.1 当前 `mas/` 已落地的通用设计

| 通用设计原则 | 本仓库 `mas/` 实现位置 |
|---|---|
| Supervisor + 4 专家并行/串行委派 | [mas/orchestrator.py](file:///Users/chenxiang/Downloads/Git/research-cli/mas/orchestrator.py)、[mas/subagents.py](file:///Users/chenxiang/Downloads/Git/research-cli/mas/subagents.py) |
| 上下文隔离 + 共享黑板交接 | [mas/tools.py](file:///Users/chenxiang/Downloads/Git/research-cli/mas/tools.py)（`outputs/mas/board/`） |
| 最小权限工具隔离（只读禁用写/Shell） | [mas/subagents.py](file:///Users/chenxiang/Downloads/Git/research-cli/mas/subagents.py)（`FilesystemMiddleware(tools=["ls", "read_file", "glob", "grep"])`） |
| 确定性节点混编（`CompiledSubAgent`） | [mas/subagents.py](file:///Users/chenxiang/Downloads/Git/research-cli/mas/subagents.py)（`qa_checklist` LangGraph 图） |
| 分级模型路由 + 本地 Apple Silicon MLX 支持 | [mas/config.py](file:///Users/chenxiang/Downloads/Git/research-cli/mas/config.py)（`BRAIN_*` / `LITE_*` / `--local-url`） |
| 离线确定性回归测试 | [tests/test_mas.py](file:///Users/chenxiang/Downloads/Git/research-cli/tests/test_mas.py) |

### 7.2 后续演进路线图（按需渐进开启）

1. **持久化 Checkpointer**：将 `MemorySaver` 替换为仓库已安装的 `langgraph-checkpoint-sqlite`（`SqliteSaver`），支持跨进程断点续跑与历史会话回溯。
2. **结构化审校契约**：为 `reviewer` 增加 Pydantic `response_format`（如 `ReviewResult(verdict: Literal["PASS", "NEEDS_REVISION"], issues: list[str])`），消除自由文本解析歧义。
3. **高危操作 HITL**：在 `coder` 的 Shell 执行或外部写操作上开启 `interrupt_on={"execute": True}`，在 CLI / Web Studio 中支持人工审批后继续。
4. **递归与预算护栏**：在调用 `agent.invoke(..., config={"recursion_limit": 25})` 时注入硬性步数上限与单次任务 Token 统计回调，防止异常死循环。
5. **跨服务扩展（MCP / A2A）**：将仓库现有的本地微服务（如 `servers/` 中的时序预测、STT/TTS、知识库检索）封装为 MCP Server 或专用 SubAgent，纳入统一多 Agent 调度。
