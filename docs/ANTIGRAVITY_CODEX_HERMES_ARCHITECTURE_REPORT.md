# Google Antigravity、OpenAI Codex 与 Nous Hermes Agent 能力用法与技术架构深度对比报告

> **归档路径**：`docs/ANTIGRAVITY_CODEX_HERMES_ARCHITECTURE_REPORT.md`  
> **报告日期**：2026-12-17  
> **调研对象**：Google Antigravity（AGY）、OpenAI Codex（CLI / Cloud Agent）、Nous Research Hermes Agent

---

## 执行摘要

2026 年的通用与研发智能体（Agent）生态已分化出三条极具代表性的技术路线，分别对应三种截然不同的产品哲学与系统架构：

1. **Google Antigravity（全栈多形态智能体编排平台）**：以“**平台级多智能体操作系统**”为核心定位，打通 Desktop App、CLI（`agy`）、AI-First IDE/全主流编辑器插件与 Python SDK 四大形态；深度整合多模型路由（Gemini 4 Neon/Carbon/Hydrogen + Orchestrator）、多智能体编排（Subagent / Swarm / Python Workflow）、内置沙箱浏览器、Artifacts 交付物、MCP Apps 交互式 UI 与企业级沙箱权限体系。
2. **OpenAI Codex（极简高可靠本地优先+云端桥接编码引擎）**：以“**Rust 本地终端脚手架 + 严格双轴安全边界 + 云端异步沙箱**”为核心定位，聚焦软件工程主航道；通过极轻量的模型原生循环、正交解耦的 `sandbox_mode` 与 `approval_policy`，以及 `AGENTS.md` / `SKILL.md` 开放规范，追求高确定性与极低心智负担的代码交付。
3. **Nous Research Hermes Agent（开源持久化自演化个人智能体 OS）**：以“**认知深度（Cognitive Depth）与持久化个人代理**”为核心定位，完全开源、模型无关（Provider-Agnostic）；通过跨 IM 网关（TUI/Telegram/Discord/Slack/WhatsApp/Email）、明文文件记忆系统（`MEMORY.md`/`USER.md`/`SOUL.md` + 后台 Curator + SQLite FTS5）以及**自主沉淀技能（Auto-Created `SKILL.md`）**，打造“越用越懂你”的常驻个人操作系统。

---

## 第一章：Google Antigravity 基本能力与核心用法详解

### 1.1 产品定位与四大交互形态

Google Antigravity 是一个 **AI-First 全栈开发与智能体编排平台**，由统一的底层编译运行时驱动，向上提供四种互补的使用入口：

| 产品形态 | 入口 / 安装方式 | 核心定位与典型场景 |
| :--- | :--- | :--- |
| **Antigravity App**（桌面端） | 独立 Electron 桌面应用 | 脱离单一编辑器，并行监控与编排多个项目、后台定时任务、Subagent、Artifacts、文件 Diff 与终端会话（右侧 HTML Auxiliary Pane） |
| **Antigravity CLI（`agy`）** | 终端运行 `agy` | 轻量极速 TUI 终端交互，适合服务器/命令行高频开发、脚本化工作流与快速任务执行；配置文件位于 `~/.gemini/antigravity-cli/settings.json` |
| **Antigravity IDE 与插件** | 独立 AI-First IDE（基于 VS Code）或 VS Code / JetBrains / Android Studio / Visual Studio / Zed / Xcode / Eclipse 官方插件 | 提供三层编码模态：**被动补全**（Tab / Supercomplete / Tab-to-Jump / Tab-to-Import）、**行内指令**（`⌘+I` / `Ctrl+I` 局部重构）、**侧边栏协作 Agent**（规划模式 + Visual Diff + 诊断自动修复） |
| **Antigravity Python SDK** | `pip install google-antigravity` | 以异步上下文管理器 `async with Agent(config) as agent:` 在 Python 流水线与自动化测试中编程式拉起智能体，支持实时流式消费 `thoughts` 与强类型 `tool_calls` |

### 1.2 核心模型体系与推理调度

- **Gemini 4 Neon**：旗舰推理模型，支持 `Low` / `Medium` / `High` / `Extra`（`xhigh`）四档思考预算（Thinking Level），专攻复杂架构设计、长程排障与深度研究。
- **Gemini 4 Carbon**：前沿综合主力模型，兼顾高推理质量与响应速度。
- **Gemini 4 Hydrogen**：高速轻量模型，适合全计划默认日常任务与高频子任务执行。
- **Orchestrator 双模型路由**：自动将**规划器模型（如 Neon/Carbon）**与**高速执行器模型（如 Hydrogen）**配对协同，兼顾顶层决策精度与底层执行速度。

### 1.3 日常核心用法与高效工作流

1. **上下文精准注入（`@` Mentions 与媒体拖拽）**：
   - 在对话框中输入 `@` 可直接挂载文件/文件夹、历史会话、终端输出、项目规则（Rules）以及指定 MCP Server/工具；支持直接粘贴截图、PDF、音视频进行多模态理解。
2. **内置 Slash Commands（高频工作流快捷键）**：
   - `/plan`：复杂任务先出分步计划并等待确认再执行；
   - `/grill-me`：通过交互式追问在编码前对齐架构决策；
   - `/goal`：超长周期目标模式（如过夜深度任务），持续推进直至目标彻底达成；
   - `/teamwork` / `/swarm`：启动多智能体团队或共享消息板蜂群协作；
   - `/browser`：调用内置可视化浏览器子智能体执行页面操作、登录态交互与前端验收；
   - `/schedule`：创建一次性延时提醒或周期性 Cron 后台自动化任务；
   - `/compact`：手动压缩长对话上下文释放窗口；
   - `/learn`：将本次纠错或复杂配置经验固化为持久化规则/技能；
   - `/boost`：开启深度思考、多视角分析与严格验证模式。
3. **定制化扩展体系（Customizations）**：
   - **Rules（规则）**：项目根目录 `AGENTS.md` 或 `.agents/rules/` 定义工程约束，每轮自动生效；
   - **Skills（技能）**：`.agents/skills/<name>/SKILL.md` 采用渐进式披露，按需加载领域 SOP；
   - **Plugins（插件）**：将 Skills、Rules、Custom Agents、Hooks、MCP Server 与 Sidecar 打包为可一键启停的命名空间单元，支持 Marketplace 一键安装；
   - **Hooks & MCP**：通过生命周期钩子注入确定性拦截逻辑，通过 MCP（含 **MCP Apps** 嵌入式交互界面）连接 GitHub、Google Workspace、数据库等外部生态。
4. **权限与安全配置**：
   - 支持全局设置与项目级覆写：工具执行策略（`always-proceed`、`request-review`、`strict`、`proceed-in-sandbox`）、Terminal Sandbox 开关、跨工作区文件访问策略、网络出站策略、命令黑白名单与浏览器域名白名单。

---

## 第二章：三大 Agent 核心架构深度拆解

### 2.1 Google Antigravity：多层次事件驱动编排架构

```mermaid
flowchart TB
    subgraph Surface["多端接入层 (Surfaces)"]
        App["Desktop App<br/>(Chat + Auxiliary Pane)"]
        CLI["agy CLI"]
        IDE["IDE / 全家桶插件"]
        SDK["Python SDK"]
    end

    subgraph Core["核心编排运行时 (Compiled Runtime + Reactive Event Loop)"]
        Model["模型路由层<br/>Neon / Carbon / Hydrogen / Orchestrator"]
        Ctx["上下文与定制引擎<br/>AGENTS.md + 渐进式 Skills + Plugins + Hooks"]
        Orch["三层编排原语<br/>1. Subagents (research/browser/image-gen/custom)<br/>2. Native Swarm (共享消息板 + inherit/share/branch)<br/>3. Python Workflows (run_workflow: parallel/pipeline)"]
        Msg["反应式消息与调度总线<br/>(免轮询异步唤醒 + Cron/Timer + Artifacts 存储)"]
    end

    subgraph Exec["隔离执行与扩展层"]
        Sand["OS Terminal Sandbox<br/>(默认无网 + 工作区隔离 + 显式 Bypass 审批)"]
        Web["Browser Subagent<br/>(内置 Webview + 独立 browser_sandbox)"]
        MCP["MCP & MCP Apps<br/>(外部数据源 + 侧边栏/行内交互 UI)"]
    end

    Surface <--> Core
    Core <--> Exec
```

**架构设计核心特点**：
- **三层递进式多智能体编排**：单点子任务用 `invoke_subagent`（支持 `inherit`/`share`/`branch` 工作区隔离）；多角色并行协同用 **Native Swarm**（共享公告板 + 角色分工 + 独立工作副本）；大规模可编程扇出/归约用 **`run_workflow`**（Python 脚本直接编排 `agent` / `parallel` / `pipeline` / `phase`）。
- **反应式异步内核（Reactive Wakeup）**：后台命令、子智能体、Workflow 与定时任务全部基于事件推送自动唤醒主会话，彻底消除传统 Agent 轮询消耗 Token 的弊端。
- **一等公民 Artifacts 与结构化进度**：独立于代码仓之外的持久化目录（`<appDataDir>/brain/<conversation-id>`）存放计划书、调研报告、中间 Scratch 脚本与截图，并通过 `update_steps` / `update_focus` 向 UI 实时同步高层执行进度。
- **深度隔离的内置浏览器代理**：`browser` 子智能体运行在独立无 Shell 沙箱中，且由宿主系统注入不可伪造的 `BROWSER_HOST_FACTS`（记录真实访问源、拦截源与截图路径）防止视觉/网页提示注入欺骗主控智能体。

---

### 2.2 OpenAI Codex：Rust 本地优先与双轴安全边界架构

```mermaid
flowchart TB
    subgraph Entry["开发入口"]
        CLI["Codex CLI (Rust / Apache 2.0)<br/>极速本地终端 Harness"]
        Cloud["Codex Cloud / Container Runner<br/>(隔离远端容器 + 持久化 SQLite)"]
    end

    subgraph Loop["模型原生执行循环 (Model-Native Agent Loop)"]
        Ingest["分层上下文注入<br/>根→CWD 递归 AGENTS.md + AGENTS.override.md<br/>+ 2% 预算 SKILL.md 元数据"]
        Reason["Think-Act-Respond 精简循环<br/>(深度适配 OpenAI 编码/推理模型)"]
    end

    subgraph Security["正交双轴安全控制面"]
        SB["轴 1: sandbox_mode (能力边界)<br/>read-only | workspace-write | danger-full-access<br/>(OS 级文件系统保护 + 网络隔离)"]
        AP["轴 2: approval_policy (审批策略)<br/>on-request | never<br/>(人类确认检查点)"]
    end

    Entry --> Loop
    Loop --> Security
    Security --> Tools["Shell / Git / Test Suite / File Patch"]
```

**架构设计核心特点**：
- **极简 Rust 原生底座**：开源 CLI 采用 Rust 编写，启动延迟极低、内存占用极小，避免重型运行时依赖，把复杂度最大限度收拢回模型自身（Model-Native Harness）。
- **“能力边界”与“审批时机”严格正交**：明确分离 **Sandbox Mode（Agent 物理上能碰什么）** 与 **Approval Policy（何时必须问人类）**。即使配置自动执行，OS 级沙箱仍硬性锁死 `.vscode/`、系统目录与未授权网络访问。
- **云端容器与凭证解耦**：在云端异步执行场景下，Codex 运行于一次性容器（如 `debian-trixie`）并配合受控出网代理，实现 API 密钥与执行环境物理隔离。
- **开放标准驱动的轻量上下文**：深度拥抱 **`AGENTS.md`**（从项目根递归向下合并并支持 `AGENTS.override.md` 局部覆写）与 **`SKILL.md`**（启动期仅占 ~2% 上下文预算，按需加载脚本与参考文档）。

---

### 2.3 Nous Research Hermes Agent：持久化自演化个人 Agent OS 架构

```mermaid
flowchart TB
    subgraph GW["全渠道统一网关 (Multi-Platform Gateway)"]
        Chan["TUI | Telegram | Discord | Slack | WhatsApp | Signal | Email"]
    end

    subgraph Core["Python 模块化核心 (run_agent.py)"]
        Router["Provider-Agnostic LLM 路由<br/>(Nous Hermes / OpenRouter / vLLM / Ollama / Claude / GPT)"]
        Loop["同步可中断执行循环 + 并行 Subagents + Python RPC 脚本"]
        Cron["自然语言定时任务引擎 (Cron Scheduler)"]
    end

    subgraph Mem["持久化认知记忆与自演化子系统 (~/.hermes/)"]
        MD["明文核心记忆<br/>MEMORY.md / USER.md / SOUL.md"]
        Curator["后台 Curator (Proactive Self-Nudging)<br/>周期性审查对话并提炼偏好与纠错"]
        FTS["SQLite FTS5 跨会话全文检索引擎 + 用户画像建模 (Honcho)"]
        SkillGen["自主技能生成器<br/>自动将复杂多步解法沉淀为 agentskills.io SKILL.md"]
    end

    subgraph Backends["可插拔执行后端与工具"]
        Exec["Local | Docker (只读根/降权/PID限额) | SSH | Modal | Singularity | Daytona"]
        MCP["40+ 内置工具 + 原生 MCP + @tool Python 装饰器"]
    end

    GW <--> Core
    Core <--> Mem
    Core <--> Backends
```

**架构设计核心特点**：
- **“大脑”与“身体”彻底解耦**：不绑定任何闭源模型厂商，既可跑本地 Ollama/vLLM 开源权重（如擅长 XML `<tool_call>` 的 Hermes 系列），也可无缝切至 Claude/GPT/OpenRouter。
- **第一公民级的持久化文件记忆**：与多数“会话结束即失忆”的编码 Agent 不同，Hermes 将人格（`SOUL.md`）、用户画像（`USER.md`）与事实记忆（`MEMORY.md`）落盘为人类可读可编辑的 Markdown，并配以**后台 Curator 主动反思写入**和 **SQLite FTS5 跨会话检索**。
- **闭环程序性自学习（Auto-Created Skills）**：每当交互式攻克一个多步复杂任务后，Hermes 可自动总结并生成符合 `agentskills.io` 开放标准的 `SKILL.md`，下次直接作为 Slash Command 或后台工作流复用。
- **全渠道常驻个人 OS 形态**：通过统一 Gateway 实现“手机 Telegram 发任务 → 后台 Docker/SSH 执行 → 定时 Cron 推送日报 → 回到电脑 TUI 接管”的无缝连续体验，并支持通过 Python RPC 脚本把多步工具调用压缩为零上下文开销的单次执行。

---

## 第三章：三者技术架构全方位对比矩阵

| 对比维度 | Google Antigravity | OpenAI Codex | Nous Research Hermes Agent |
| :--- | :--- | :--- | :--- |
| **核心定位** | 全栈多形态 AI 开发与智能体编排平台 | 专注软件工程的本地+云端编码 Agent | 开源、持久化、自演化的个人 Agent OS |
| **开源与生态属性** | 闭源核心运行时 + 开源 Python SDK + 开放插件/MCP/Skills 生态 | CLI 开源（Rust / Apache 2.0）+ OpenAI 云端沙箱生态 | 全栈开源（Python）+ 社区 `agentskills.io` 生态 |
| **模型绑定策略** | 深度集成 Gemini 4（Neon/Carbon/Hydrogen/Orchestrator）及官方合作模型 | 深度优化适配 OpenAI 编码/推理系列模型 | **完全模型无关**（本地 vLLM/Ollama、OpenRouter、任意主流 API） |
| **交互入口形态** | Desktop App + CLI + 独立 IDE + 7 大主流 IDE 插件 + Python SDK | 本地 Rust CLI + IDE 集成 + 云端异步任务面板 | TUI + **IM 全渠道网关**（Telegram/Discord/Slack/WhatsApp/Email） |
| **多智能体编排** | **最强三层体系**：Subagents + Native Swarm（共享板+独立工作区）+ Python Workflows | 轻量任务委派与云端并发任务为主 | Orchestrator-Worker 并行 Subagents + Python RPC 零上下文脚本 |
| **长期记忆架构** | 会话级 Transcript + 项目 Rules/Skills + Artifacts 持久化目录（偏工程显式管理） | 依赖仓库级 `AGENTS.md` + 技能目录（偏无状态/仓库即记忆） | **最深个人记忆层**：`MEMORY/USER/SOUL.md` + 后台 Curator + SQLite FTS5 + Honcho |
| **技能与自演化** | 渐进式 `SKILL.md` + `/learn` 固化 + Marketplace 插件体系 | `SKILL.md`（~2% 预算按需加载）+ `AGENTS.md` 分层覆写 | **自主创建技能**（解完难题自动生成 `agentskills.io` `SKILL.md`） |
| **浏览器与多模态** | **内置沙箱 Webview Browser Subagent** + 宿主防伪事实校验 + 图像生成 | 以代码/终端/Git 为主，浏览器需外接 MCP/脚本 | 内置 40+ 工具（含网页检索/浏览器自动化）+ MCP 扩展 |
| **沙箱与执行后端** | OS Terminal Sandbox（默认断网/前缀匹配审批）+ 浏览器隔离沙箱 | OS 级硬沙箱（`read-only`/`workspace-write`）+ 云端隔离容器 | **最灵活多后端**：Local / Docker（只读根降权）/ SSH / Modal / Singularity / Daytona |
| **后台自动化** | 内置 `schedule`（单次定时器 + 守护 Cron）+ 反应式异步唤醒 | 云端异步任务执行 | 内置自然语言 Cron 调度器 + 跨 IM 主动推送 |
| **MCP 支持** | 原生支持 MCP + **MCP Apps**（侧边栏/行内渲染交互式 UI） | 支持 MCP 工具扩展 | 原生支持 MCP + `@tool` Python 装饰器极速扩展 |

---

## 第四章：核心架构差异的本质剖析

### 4.1 差异一：设计哲学——“平台级编排 OS” vs. “极简工程引擎” vs. “持久化个人生命体”

- **Antigravity 的赌注在“编排深度与全栈闭环”**：它认为真实世界的大型软件工程与知识工作无法靠单一循环解决，因此从底层构建了 **Subagent / Swarm / Python Workflow / 内置浏览器 / MCP Apps / 反应式调度** 一整套重型编排基础设施，把人类角色从“写代码的人”提升为“审阅 Artifacts 与指挥多智能体的架构师”。
- **Codex 的赌注在“模型原生 + 极简高可靠”**：它信奉 *Bitter Lesson*——脚手架越薄、规则越清晰，随着基座模型变强，系统收益越大。因此采用 Rust 打造极速薄壳，把重心放在 `sandbox_mode × approval_policy` 的清晰安全边界与云端并行沙箱吞吐上。
- **Hermes 的赌注在“长期记忆、自主习得与随时随地可达”**：它跳出了“只服务写代码”的狭义框架，把 Agent 视为 7×24 小时在线的**个人数字分身**——通过跨 IM 网关、后台记忆 Curator 与自动生成 `SKILL.md`，让系统的价值随使用时间呈复利增长。

### 4.2 差异二：上下文与状态管理策略

- **Antigravity**：以**工作区 + Artifacts + 子智能体上下文隔离**为核心。长任务中把重型研究、浏览器操作和并行分片派发给独立子智能体，主上下文保持干净，成果沉淀为可点击审阅的 Markdown Artifacts。
- **Codex**：以**代码仓库本身作为单一事实来源（Repo-as-State）**，通过分层 `AGENTS.md` 注入工程约定，避免在会话间维护复杂易腐烂的隐式长期记忆。
- **Hermes**：以**显式个人认知档案（`~/.hermes/`）+ SQLite FTS5** 为核心，强调跨会话、跨渠道的连续记忆与用户偏好自适应，同时通过 Python RPC 脚本把多步中间数据留在脚本进程中，避免污染 LLM 上下文。

### 4.3 差异三：安全边界与可信执行模型

- **Antigravity**：**细粒度多层策略 + 宿主事实锚定**。命令默认运行于断网沙箱，需越权时拆分为最小单步命令触发人工审批并支持前缀泛化授权；浏览器子智能体与主控之间通过宿主级 `BROWSER_HOST_FACTS` 防范间接提示注入伪造结果。
- **Codex**：**正交双轴硬隔离**。`sandbox_mode` 负责操作系统层面的硬性围栏，`approval_policy` 负责交互审批；云端容器配合凭证代理隔离，非常契合 CI/CD 与企业代码库审计规范。
- **Hermes**：**用户自选信任梯度**。从直接本机运行到降权只读根 Docker、远程 SSH、Modal/Daytona 云沙箱全覆盖，赋予极客与自托管用户最大控制权，但安全配置责任更多落在部署者自身。

---

## 第五章：场景化选型指南

| 使用场景 | 首选推荐 | 核心原因 |
| :--- | :--- | :--- |
| **大型全栈项目研发、跨模块重构、前后端联调与深度技术调研** | **Google Antigravity** | 具备 IDE/App/CLI/SDK 全形态、最强三层多智能体编排（Subagent/Swarm/Workflow）、内置浏览器端到端验收、MCP Apps 与 Artifacts 交付体验 |
| **高频终端编码、PR 批量自动化修复、严格安全审计的企业仓库** | **OpenAI Codex** | Rust 终端极速响应、双轴沙箱/审批语义极其清晰、`AGENTS.md` 开箱即用、云端隔离容器天然适合批量异步代码任务 |
| **7×24 个人常驻助理、开源/本地大模型自托管、跨 IM 自动化运维** | **Nous Hermes Agent** | 完全开源且模型无关（支持本地 vLLM/Ollama）、Telegram/Slack 等多渠道网关随时触发、持久化文件记忆与自动技能沉淀带来长期复利 |
| **构建自定义企业级 Agent 应用 / 自动化流水线** | **Antigravity Python SDK** 或 **Hermes 二次开发** | 追求稳定托管运行时与企业级权限编排选 Antigravity SDK；追求完全私有化、深度定制底层循环与开源模型路由选 Hermes |

---

## 参考资料
1. Google Antigravity 官方文档与指南（`antigravity.google/docs`：`app.md`、`cli.md`、`ide.md`、`sdk.md`、`models.md`、`sandbox.md`）。
2. OpenAI Codex CLI（Apache 2.0 Rust 仓库）与 `AGENTS.md` / `SKILL.md` 开放规范文档（2025–2026）。
3. Nous Research Hermes Agent 技术文档与开源架构说明（`hermes-agent.org` / ReadTheDocs, 2026）。
