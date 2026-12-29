---
title: Harness-RL 本地强化学习深挖（GRPO 与 2026 变体）
type: deep-dive
category: reinforcement-learning
status: final
summary: 从 GRPO 目标函数的完整推导出发，深挖 group-relative advantage 的方差机理，系统梳理 2026 年 Dr.GRPO/DAPO/GSPO/GiGPO/VAPO 五条变体路线，并映射到 harness_rl 在 MLX 上的本地实现。
tags: [grpo, rl, mlx, reasoning, rlhf]
source: docs/HARNESS_RL_README.md
created: 2026-12-20
---

# Harness-RL 本地强化学习深挖

> 本文是 `docs/HARNESS_RL_README.md` 的深挖版。原文档偏「怎么跑」，本文偏「为什么这么设计」——把 GRPO 从公式机理到 2026 变体谱系讲透，再映射回 harness_rl 在 Apple Silicon 上的本地实现。

## 目录

1. [GRPO 目标函数完整推导](#grpo-目标函数完整推导)
2. [Group-Relative Advantage 的方差机理](#group-relative-advantage-的方差机理)
3. [Token-Level 与 Sequence-Level 的代数恒等式](#token-level-与-sequence-level-的代数恒等式)
4. [2026 变体谱系](#2026-变体谱系)
5. [harness_rl 的 MLX 实现](#harness_rl-的-mlx-实现)
6. [量化案例与演进](#量化案例与演进)
7. [参考来源](#参考来源)

## GRPO 目标函数完整推导

GRPO（Group Relative Policy Optimization）是 PPO 的去评论家（critic-free）变体，核心动机：**用同一 prompt 的一组采样来估计 baseline，替代需要独立训练的 value 网络**。

对每个问题 $q \sim P(Q)$，从旧策略 $\pi_{\theta_{old}}$ 采样 $G$ 条回答 $\{o_i\}_{i=1}^{G}$。目标函数：

$$
\mathcal{J}_{\text{GRPO}}(\theta) = \mathbb{E}_{q,\{o_i\}} \left[ \frac{1}{G}\sum_{i=1}^{G} \frac{1}{|o_i|}\sum_{t=1}^{|o_i|} \min\left( \rho_{i,t} \hat{A}_{i,t},\; \text{clip}\!\left(\rho_{i,t},\, 1-\epsilon,\, 1+\epsilon\right) \hat{A}_{i,t} \right) - \beta\, \mathbb{D}_{KL}\!\left[\pi_\theta \,\|\, \pi_{ref}\right] \right]
$$

其中逐 token 概率比为

$$
\rho_{i,t} = \frac{\pi_\theta(o_{i,t} \mid q, o_{i,<t})}{\pi_{\theta_{old}}(o_{i,t} \mid q, o_{i,<t})}
$$

逐 token 的优势 $\hat{A}_{i,t}$ 用**组内相对标准化**（group-relative）估计：

$$
\hat{A}_{i,t} = \frac{r_i - \text{mean}(\{r_1, \dots, r_G\})}{\text{std}(\{r_1, \dots, r_G\})}
$$

三个设计要点：

1. **优势在组内共享**：一条回答里所有 token 共享同一个序列级优势 $\hat{A}_i$，不做 token-level credit assignment；
2. **长度归一化** $\frac{1}{|o_i|}$：对序列长度取平均，抑制「回答越长越占优」的长度偏差（但这恰是 2026 变体 Dr.GRPO 攻击的软肋，见下文）；
3. **KL 用 unbiased estimator**（k3 估计器），避免直接采样 log-ratio 的有偏性。

## Group-Relative Advantage 的方差机理

GRPO 的去评论家设计的代价是**优势估计方差变大**，但它换来了一个更重要的性质——**天然的自适应 baseline**。因为 baseline 是「同 prompt 当前组的均值」，奖励模型的**标定漂移（calibration shift）**会被自动吸收：无论 reward model 把整组分数整体抬高还是压低，组内标准化后 advantage 的相对结构不变。这是 GRPO 在推理任务上比带独立 critic 的 PPO 更稳的关键原因。

代价则有二：

- **方差随组大小变化**：当 $G$ 较小时（本地常设 $G=4\sim 8$），$\text{std}$ 的估计噪声大，advantage 的符号可能不稳定；
- **组内最优解被「压」**：如果一组里 7 条全错 1 条全对，标准化会把那条对的 advantage 拉得极高、把全错的全拉成负值，梯度会激进地「摧毁」错误模式——这通常是期望行为，但在 reward 有噪声时会导致过拟合单条 lucky sample。

## Token-Level 与 Sequence-Level 的代数恒等式

2026 年 GSPO（Group Sequence Policy Optimization）澄清了一个常被混淆的代数关系：重要性比到底在**哪一层**计算。GRPO 在 token 层逐 token 算 $\rho_{i,t}$ 再逐 token 裁剪；GSPO 则先把整条序列的概率比做**每 token 几何平均**，得到单一的序列级重要性比

$$
s_i = \left(\prod_{t=1}^{|y_i|} \frac{\pi_\theta(o_{i,t} \mid q, o_{i,<t})}{\pi_{old}(o_{i,t} \mid q, o_{i,<t})}\right)^{\frac{1}{|y_i|}} = \exp\!\left(\frac{1}{|y_i|}\sum_{t=1}^{|y_i|} \log \rho_{i,t}\right)
$$

即 $\log s_i$ 正是逐 token log-ratio 的**算术平均**。由此得到的工程含义是：**token-level 裁剪与 sequence-level 裁剪是同一几何量的两种离散化**——GRPO 在 token 层裁剪（细粒度、每步独立稳定、但单个 token 的 ratio 噪声大且易陷入局部），GSPO 在序列层裁剪（整条序列共享单一标量、更忠实于「整条回答好还是坏」的奖励语义、但牺牲了 token 级细粒度修正）。两者各有适用场景：奖励信号是序列级且奖励模型噪声低时 GSPO 更稳，需要 token 级 credit 修正时 GRPO 更灵活。

## 2026 变体谱系

| 变体 | 核心改动 | 解决的病 |
|---|---|---|
| **Dr.GRPO**（无偏） | 删掉**长度归一化** $\frac{1}{|o_i|}$ 与**难度归一化** $\frac{1}{std}$ 两项，恢复无偏 PPO 目标 | GRPO 同时引入 length bias（长度被错误压缩/膨胀）与 difficulty bias（难度被错误伸缩），偏离真实梯度 |
| **DAPO** | 解耦裁剪（clip 上下界独立）＋动态采样（过滤全对/全错组）＋token-level loss＋overlong reward shaping | 熵崩塌、梯度消失、奖励黑客（超长回答刷分） |
| **GSPO** | importance ratio 在序列级计算 | token/序列级语义错配，裁剪粒度失准 |
| **GiGPO** | group-in-group 双层分组优势 | 单层组标准化对「组内多样性」的估计噪声大 |
| **VAPO** | 按 reward 阈值做退出课程学习（长短回答分治） | 值范数爆炸（value norm explosion）、长链推理被无差别惩罚 |

五条路线共同的病灶其实只有一个：**GRPO 把「序列级奖励」强行摊到「token 级梯度」时，中间缺少一个可信的 credit assignment**。Dr.GRPO 从概率论上修正摊派权重，DAPO 从裁剪与采样的边界条件修正，GSPO 从几何层级修正，GiGPO 从估计器层级修正，VAPO 从课程/长度分层修正——是同一个根问题的五个切面。

## harness_rl 的 MLX 实现

harness_rl 把上述 GRPO 训练循环跑在 MLX 上（`.venv-optiq`），工程关键点：

1. **全参数 LoRA 支持 + 显存阶梯**：小批 config `qwen35_4b_small_batch.yaml` 走 LoRA，把可训练参数与 4bit 量化基座分离，适配 32GB 统一内存；
2. **evolver 编排**：`harness_rl/harness/evolver.py` 做「采样 → 打分 → 优势 → 梯度」的回合式驱动，与 `trainer/grpo.py` 的目标函数计算解耦；
3. **本地 reward 闭环**：GSM8K 用规则型 answer-matching 打分（无需外部 reward model），这让 GRPO 的「组内相对优势」可以直接在数学任务上落地，规避了 reward model 训练成本。

## 量化案例与演进

- **去评论家收益**：PPO 需额外训练 value 网络（参数量 +25% 级别、训练吞吐 -30% 级），GRPO 以组采样的 $G$ 倍采样量换掉 critic——当 reward 评估便宜（规则/模型蒸馏）时，这笔交易净赚；
- **熵崩塌是头号工程风险**：DAPO 论文报告不裁剪/不 KL 时 entropy 迅速坍缩，样本多样性崩溃，需要动态采样 + 解耦裁剪兜底；
- **本地可行性**：GSM8K 规则奖励 + LoRA + 4bit 基座，让单卡 Mac 即可复现一个完整的 reasoning-RL 回路（harness_rl 的评测结果见 `docs/QWEN3.5_4B_GSM8K_EVAL.md` 深挖篇）。

演进方向收束为三条：**无偏化**（Dr.GRPO 系修正 length bias）、**序列级一致性**（GSPO 系统一裁剪粒度）、**课程化**（VAPO 系按难度/长度分治），三者共同指向下一代「可信 credit assignment」的 GRPO 家族。

## 参考来源

- GRPO 原始论文：https://arxiv.org/abs/2402.03300
- Dr.GRPO（无偏 GRPO）：https://arxiv.org/abs/2503.20783
- DAPO：https://arxiv.org/abs/2503.14476
- GSPO：https://arxiv.org/abs/2507.18071
- GiGPO：https://arxiv.org/abs/2511.07362
- VAPO：https://arxiv.org/abs/2504.05118
- MLX-LM LoRA 训练：https://github.com/ml-explore/mlx-lm
