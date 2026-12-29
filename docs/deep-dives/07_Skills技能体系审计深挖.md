---
title: Skills 技能体系审计深挖（渐进式披露与技能自演化）
type: deep-dive
category: agent-skills
status: final
summary: 从 Agent Skills 的渐进式披露三级加载机理出发，把审计发现的三个问题（嵌套过深/触发词重叠/同步偏差）逐一映射到「哪一层披露失效」，并追踪 2026 年标准捐赠 AAIF 与技能自我创建（self-created skills）的演进。
tags: [skills, progressive-disclosure, context-budget, agent]
source: docs/SKILLS_AUDIT.md
created: 2026-12-20
---

# Skills 技能体系审计深挖

> 本文是 `docs/SKILLS_AUDIT.md` 的深挖版。原文档是「体检报告」（发现问题 + 给建议），本文讲**问题背后的机理**——把三个审计问题映射到 Agent Skills 规范的「渐进式披露」机制上，从而给出可复用的治理框架。

## 目录

1. [Agent Skills 的本质与渐进式披露](#agent-skills-的本质与渐进式披露)
2. [三级加载的 token 预算](#三级加载的-token-预算)
3. [审计三问题的机理映射](#审计三问题的机理映射)
4. [技能自我创建的演进](#技能自我创建的演进)
5. [2026 演进](#2026-演进)
6. [参考来源](#参考来源)

## Agent Skills 的本质与渐进式披露

Agent Skills 是一个**开放目录格式**：一个技能 = 一个文件夹 + `SKILL.md`（YAML frontmatter + Markdown 指令）+ 可选的 `scripts/`、`references/`、`assets/`。它的核心机制不是「指令怎么写」，而是**渐进式披露（Progressive Disclosure）**——按需分层加载，让技能库可以近乎无限扩张而不吃掉上下文。

```mermaid
flowchart TB
    subgraph L1["① 元数据层（~100 tokens/技能）"]
        M["name + description<br/>启动时全量加载"]
    end
    subgraph L2["② 指令层（<500 行 / <5000 tokens）"]
        I["SKILL.md 全文<br/>description 匹配任务时才读入"]
    end
    subgraph L3["③ 资源层（按需，零成本）"]
        R["scripts/ · references/ · assets/<br/>仅在执行时读取"]
    end
    L1 -->|"description 命中"| L2 -->|"需要具体工具/文档"| L3
```

**底层经济学**：上下文窗口是**公共品，且每轮都在竞争注意力**。文件「不读即零成本」——100 个技能若每个元数据只有 ~100 tokens，全量加载仅 10K tokens；但若把 100 份 SKILL.md 全文都塞进去，就是 500K tokens 起步。渐进式披露把「技能库规模」与「上下文占用」解耦，这是它能支撑「无限技能」的根本原因。

## 三级加载的 token 预算

三级加载各自有工程红线（来自规范与 2026 实践）：

1. **元数据层**：`name` + `description` 控制在 ~100 tokens。`description` 承载**触发职责**——它既是「何时加载」的路由键，也是「何时不加载」的负向排除器；
2. **指令层**：建议 **<500 行 / <5000 tokens**。超限的 SKILL.md 会挤占主任务的推理空间，反噬收益；
3. **资源层**：理论上无限，但应遵循「引用而非内联」——把长文档、大脚本放 `references/`/`scripts/`，SKILL.md 只留入口。

一句话总结预算纪律：**「元数据决定暴露，指令决定质量，资源决定深度，三者各司其职，不可混用」**。

## 审计三问题的机理映射

原审计的 P1/P2/P3 三个问题，本质是**渐进式披露的三个层级各坏了一处**：

| 审计问题 | 失效的层级 | 机理诊断 | 治理原则 |
|---|---|---|---|
| **P1** `tech-reports-skills/` 嵌套过深 | 元数据层 | 6 个子技能被埋在无顶层 SKILL.md 的中间目录里，**扁平扫描看不到它们的 name+description**，等于「技能存在但元数据层不可见」 | 元数据层要求**扁平可发现**；规范硬性约束嵌套 ≤8 层，多技能合集目录必须平铺或软链到扫描根 |
| **P2** `picture-book` vs `picture-book-creator` 触发词重叠 | 指令层 | 两个技能的 description 都声明「绘本/图文」触发，**路由键歧义**导致加载了错误的指令层 | `description` 承载触发职责，需写**负向排除条件**（「不含故事改编」「非考据图册」），让两个路由键互斥 |
| **P3** `skills/` vs `.agents/skills/` 同步偏差 | 元数据层的「暴露集合」 | 17 个源技能里只有 6 个镜像到 `.agents/skills/`，**元数据层暴露的集合 ≠ 源集合** | 「暴露」是**上下文预算决策**，不是「越多越好」——只把高频技能镜像进自动加载目录，其余按需 `skill_view` 手动加载 |

**关键洞察**：P1/P2/P3 不是三个孤立 bug，而是同一个治理问题的三张脸——**「元数据层（暴露什么）+ 指令层（如何路由）+ 资源层（如何同步）」需要一套统一的治理规范**。原审计的建议（平铺软链、负向排除、同步脚本）恰好分别对应这三层。

## 技能自我创建的演进

2026 年最值得关注的方向是**技能自我创建（self-created skills）**——Agent 在解决完一个非平凡任务后，自动把「这次踩的坑 + 走通的路」固化成新技能。社区实测（长期运行的 Claude Code 环境）：

- `~/.claude/skills/auto/` 下数月积累 **64 个自动生成技能**；
- 必须设「乱造防范」：`author: auto` 隔离命名空间 + 定期审查 + 触发词去重，否则技能库会退化成「一堆只有自己看得懂的笔记」。

这对应 Hermes 的 `skill_manage` 与 Curator 的设计意图——**技能是活的资产，会随使用复利增长**，但需要「自动生成 + 人工治理」双轨，而非放任自流。skill 目录的双轨制（`.agents/skills/` 自动加载 vs `skills/` 手动维护）正是这一治理模型的工程落地。

## 2026 演进

1. **标准捐赠 AAIF**：Anthropic 2025-12-18 发布 Agent Skills 标准，**2026-10-22 捐赠给 Agentic AI Foundation（Linux Foundation）**，与 MCP、AGENTS.md、goose 同家治理。至此，「指令文件」这条线（AGENTS.md + SKILL.md）与「协议」这条线（MCP + A2A）完成了**治理层的大一统**。
2. **生态覆盖**：70+ 平台集成（ChatGPT、Cursor 等），SKILL.md 成为跨客户端可迁移的「可编程工作单元」。
3. **规范化收紧**：嵌套层级（≤8 层）、`author` 命名空间隔离、description 触发职责等工程约束从「最佳实践」沉淀为「规范条款」。

**落地映射**：research-cli 的 `skills/`（17 源）+ `.agents/skills/`（6 镜像）双目录架构，本质是「**全量仓库**」与「**元数据层暴露集合**」的分离，与 2026 规范方向一致。下一步治理动作：①平铺 `tech-reports-skills/` 的 6 个子技能到扫描根；②给 `picture-book` 系写互斥 description；③把同步脚本纳入维护，而非手工镜像。

## 参考来源

- Agent Skills 规范：https://agentskills.io/specification
- Claude Agent Skills 概述：https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview
- Anthropic 捐赠 Agent Skills 给 AAIF：https://anthropic.com/news/donating-agent-skills-to-the-agentic-ai-foundation
- 渐进式披露与可编程工作：https://wrk3.substack.com/p/agent-skills-new-currency-of-work
- 自我创建技能实践：https://www.solomaker.dev/articles/22994b86-f49e-4fb6-96a9-ede296332b88
