---
title: 三大 Agent 架构深度对比与演进（Antigravity / Codex / Hermes）
type: deep-dive
category: ai-agent-architecture
status: final
summary: 拆解 Google Antigravity、OpenAI Codex、Nous Hermes 三条 Agent 路线的底层架构机理，追踪 2026 年 Agent Computer、协议标准化、指令文件规范与记忆自演化四条演进主线。
tags: [agent, architecture, mcp, a2a, computer-use, skills]
source: docs/ANTIGRAVITY_CODEX_HERMES_ARCHITECTURE_REPORT.md
created: 2026-12-20
---

# 三大 Agent 架构深度对比与演进

> 本文是 `docs/ANTIGRAVITY_CODEX_HERMES_ARCHITECTURE_REPORT.md` 的深挖版，在原「能力对比」之上补齐**底层机理、2026 演进主线与量化证据**。三条路线不是三个产品，而是 Agent 系统三种不同的「信任模型」与「状态模型」在工程上的投影。

## 目录

1. [三条路线的本质差异](#三条路线的本质差异)
2. [统一分层视图](#统一分层视图)
3. [核心机理深挖](#核心机理深挖)
4. [2026 演进主线](#2026-演进主线)
5. [量化证据](#量化证据)
6. [演进趋势与选型](#演进趋势与选型)
7. [参考来源](#参考来源)

## 三条路线的本质差异

三者的分歧可以用一个三元组概括——**「编排深度 × 安全边界 × 记忆形态」**，每条路线只把其中一元做到极致：

| 路线 | 极致的一元 | 核心赌注 | 一句话架构 |
|---|---|---|---|
| Google Antigravity | 编排深度 | 大型工程无法靠单一循环解决 | 平台级多智能体操作系统，三层编排 + 内置浏览器 + 反应式调度 |
| OpenAI Codex | 安全边界 | Bitter Lesson：脚手架越薄，模型变强收益越大 | Rust 薄壳 + `sandbox_mode × approval_policy` 双轴硬隔离 |
| Nous Hermes | 记忆形态 | Agent 是 7×24 在线的数字分身，价值随使用复利 | 模型无关内核 + 明文文件记忆 + 自动技能沉淀 |

这三元的差异决定了后续所有子系统的设计走向。例如「长期记忆」：Antigravity 靠 Artifacts 持久化目录（工程显式管理）、Codex 靠「仓库即状态」（Repo-as-State，避免维护易腐烂的隐式记忆）、Hermes 靠 `MEMORY/USER/SOUL.md` 明文档案 + SQLite FTS5（跨会话连续记忆）。三者的共同点只有一个：**都不把记忆留在聊天记录里**。

## 统一分层视图

把三条路线拉平到同一张分层图上，才能看清它们在同一层上做了不同取舍：

```mermaid
flowchart TB
    subgraph L1["接入层 Surfaces"]
        A1["App / CLI / IDE / SDK"]
        C1["Rust CLI / Cloud"]
        H1["TUI / Telegram / Discord / Slack / Email"]
    end
    subgraph L2["编排层 Orchestration"]
        A2["Subagent + Swarm + Python Workflow<br/>（三层递进编排）"]
        C2["Think-Act-Respond<br/>模型原生精简循环"]
        H2["Orchestrator-Worker<br/>并行 Subagent + Python RPC"]
    end
    subgraph L3["状态与记忆层 State"]
        A3["Artifacts 目录 + 会话 Transcript<br/>（工程显式管理）"]
        C3["Repo-as-State<br/>AGENTS.md 分层注入"]
        H3["MEMORY/USER/SOUL.md + FTS5 + Curator<br/>（持久化自演化）"]
    end
    subgraph L4["安全与执行层 Security"]
        A4["OS Terminal Sandbox（默认断网）<br/>+ 浏览器隔离 + 宿主事实锚定"]
        C4["sandbox_mode × approval_policy<br/>正交双轴硬隔离"]
        H4["Local / Docker / SSH / Modal / Daytona<br/>用户自选信任梯度"]
    end
    subgraph L5["扩展层 Extensibility"]
        A5["MCP + MCP Apps + Plugins + Hooks"]
        C5["MCP + SKILL.md（~2% 预算）"]
        H5["MCP + @tool 装饰器 + agentskills.io"]
    end
    L1 --> L2 --> L3 --> L4 --> L5
```

**读图方式**：L3（状态层）是三条路线差异最大的地方，也是「Agent 会失忆」这一经典痛点的三种解法的分水岭。

## 核心机理深挖

### 1. 编排层的本质：控制流形态决定可靠上限

Antigravity 的三层编排（Subagent → Swarm → Python Workflow）对应的其实是**三种控制流形态**：

- **Subagent**（`invoke_subagent`）= 单点递归，带 `inherit/share/branch` 三种工作区隔离语义；
- **Native Swarm** = 去中心化对等协作，靠共享公告板同步，各角色独立工作副本；
- **Python Workflow**（`run_workflow`）= 可编程扇出/归约，把编排权交还给确定性代码。

Codex 反其道而行——它相信「模型原生循环」就够了：不建重型编排引擎，把复杂度收拢回模型自身。这条路的代价是**上限由模型决定**，收益是**下限极高**（启动延迟低、心智负担小、不易被编排框架的抽象泄漏坑到）。

Hermes 走中间路线：Orchestrator-Worker 并行 Subagent，但额外提供 **Python RPC 脚本**——把多步工具调用压缩为零上下文开销的单次执行。这本质上是一种「把编排逻辑下沉到脚本进程」的取舍，与 Antigravity 的 Python Workflow 殊途同归，但更轻。

### 2. 安全层的本质：能力边界与审批时机的正交性

Codex 的安全设计是最值得细拆的，因为它把两个常被混淆的维度**严格正交**了：

- **`sandbox_mode`（能力边界）**：Agent 物理上能碰什么——`read-only` / `workspace-write` / `danger-full-access`，由 OS 级文件系统保护 + 网络隔离硬性兜底；
- **`approval_policy`（审批时机）**：何时必须问人类——`on-request` / `never`。

关键洞察：**「自动执行」不等于「无边界」**。即使配置 `never`（永不询问），OS 沙箱仍会锁死 `.vscode/`、系统目录与未授权网络。而 Antigravity 用「细粒度多层策略 + 宿主事实锚定」实现同一目标——浏览器子代理通过宿主注入的 `BROWSER_HOST_FACTS`（不可伪造的访问源/拦截源/截图路径）防间接提示注入。两者的共同点是：**Markdown 规则不是安全边界，OS 层才是**。

### 3. 记忆层的本质：状态外部化 vs 自我演化

2026 年记忆系统出现一个范式转变（见 [记忆综述](https://arxiv.org/abs/2602.06052)）：从「检索基础设施固定」转向「评分函数/融合策略/生成策略也自演化」。代表工作：

- **EvolveMem**（[arXiv:2605.13941](https://arxiv.org/abs/2605.13941)）：记忆选择与写入策略本身通过 RL 在线优化；
- **MemSkill / MemRL**：把记忆当作可执行程序（memory-as-program），共演化验证。

这条主线对 Hermes 的启示最直接——它的后台 Curator（周期性反思 + 提炼偏好）正是「自我演化」的雏形，只是仍停留在规则驱动的定期审查，尚未引入运行时 RL。

## 2026 演进主线

### 主线一：Computer-Use 从「专用模型」收编进「主力模型」

2026 年最大的架构变化是 **agentic computer-use 成为主模型原生能力**，而非外挂专用模型：

- **Gemini 3.5 Flash（2026-06）**：原生内置 computer use，覆盖浏览器/移动/桌面三环境，动作带 `intent` 推理字段，含注入攻击检测与需确认动作（[官方](https://blog.google/innovation-and-ai/models-and-research/gemini-models/introducing-computer-use-gemini-3-5-flash/)）。此前 2.5 Computer Use 是独立专用模型，现已并入主 Flash。
- **Claude** 推出 `computer_toolset_20260801`（17 个成员工具），并区分「browser use tool」（网页内）与「computer use tool」（桌面级）。

这意味着「工具适配模型」正在被「模型适配工具」取代——模型直接看截图、输出像素级动作，安全（对抗训练 + 注入扫描）下沉到模型层。对三条路线的冲击是：Antigravity 的内置沙箱浏览器会从「编排能力」变成「模型原生能力」，差异化被抹平，竞争焦点上移到编排与状态层。

### 主线二：协议标准化收敛到基金会治理

- **IETF 126（2026-07）**召开 `agentproto` BoF，立场明确：**不册封 MCP/A2A/ACP，只抽取可复用协议管道**（[minutes](https://datatracker.ietf.org/meeting/126/materials/minutes-126-agentproto-202607230700-01)）。
- **A2A 与 IBM ACP 已合并**，归 Linux Foundation 治理。
- 协议分层共识已经稳定：**MCP = agent↔工具、A2A = agent↔agent 任务委派、ACP/ANP = 轻量消息与去中心化身份**，三者分层互补而非竞争。

当前最大缺口是**跨域委托凭据（delegation credential）**——Agent 把任务委派给另一个 Agent 时，如何传递受控凭证，仍无标准。这是下一阶段的兵家必争之地。

### 主线三：指令文件三层分立 + 正式标准化

- **AGENTS.md 正式标准化**：由 Linux Foundation 旗下 **Agentic AI Foundation（aaif.io）** 托管；**SKILL.md** 有独立开放规范（[agentskills.io](https://agentskills.io/specification)），Claude Code / Codex / Cursor / Gemini CLI / Copilot / OpenCode 六家原生支持。
- 三层指令文件的分工已经固化：**AGENTS.md（常驻规则）＋ SKILL.md（渐进式披露）＋ 沙箱/权限（OS 级硬边界）**。

### 主线四：记忆自演化 + 本地验证

短期↔长期记忆统一管理成为新基准。演进方向是「记忆即程序 + 共演化验证 + 运行时强化学习」，把记忆系统的三个自由度（存什么、何时存、怎么融合）全部交给学习，而非手工规则。

## 量化证据

| 指标 | 数值 | 出处 |
|---|---|---|
| MCP 活跃公共 server | 10,000+；Python SDK 1.64 亿/月下载 | Linux Foundation，2026-04 |
| AGENTS.md 采用 | 60,000+ 开源项目 | agents.md，2026-11 |
| Vercel Next.js 16 评测 | 无文档 53% → 技能+指令 79% → **AGENTS.md 8KB 索引 100%** | [Vercel blog](https://vercel.com/blog/agents-md-outperforms-skills-in-our-agent-evals) |
| 11 个 coding agent 子系统 | 9/11 内置 SKILL.md、8/11 内置 MCP | [ibl.ai 源码研究](https://ibl.ai/blog/coding-agent-harness-source-code-study-eleven-agents.md) |

Vercel 那条数据尤其值得注意：**AGENTS.md 压缩索引（8KB）击败了完整技能+指令**——它印证了「上下文窗口是公共品，每轮都在竞争注意力」这一工程判断：不是塞得越多越好，而是「在正确时机给正确的最小信息」。

## 演进趋势与选型

1. **编排深度不再是护城河**：computer-use 原生化 + 协议标准化后，编排能力趋同，竞争上移到**状态管理（记忆/持久化）与安全模型**。
2. **记忆是下一个战场**：从规则驱动的 Curator 走向 RL 驱动的自演化记忆（EvolveMem 路线）。
3. **选型结论不变但理由更新**：大型全栈工程选 Antigravity（编排 + Artifacts 审阅流）；高频终端编码选 Codex（双轴安全 + 极简）；7×24 个人助理选 Hermes（模型无关 + 持久化记忆 + 自动技能）。新变量是——若团队已重度投资 AGENTS.md/SKILL.md 资产，三条路线都可迁移，锁定期最短的是 Codex。

## 参考来源

- Computer use（Gemini 3.5 Flash）：https://blog.google/innovation-and-ai/models-and-research/gemini-models/introducing-computer-use-gemini-3-5-flash/
- Claude computer use：https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool
- IETF agentproto BoF minutes：https://datatracker.ietf.org/meeting/126/materials/minutes-126-agentproto-202607230700-01
- 11 个 coding agent 源码研究：https://ibl.ai/blog/coding-agent-harness-source-code-study-eleven-agents.md
- SKILL.md 规范：https://agentskills.io/specification
- AGENTS.md：https://agents.md/
- Vercel AGENTS.md 评测：https://vercel.com/blog/agents-md-outperforms-skills-in-our-agent-evals
- 记忆综述：https://arxiv.org/abs/2602.06052
- EvolveMem：https://arxiv.org/abs/2605.13941
