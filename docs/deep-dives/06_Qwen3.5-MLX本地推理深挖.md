---
title: Qwen3.5 MLX 本地推理深挖（量化原理与投机解码）
type: deep-dive
category: local-inference
status: final
summary: 从 MLX 框架的底层机理（统一内存/延迟计算/可组合变换）出发，推导仿射量化与 OptiQ 敏感度感知混合精度的数学原理，剖析 MTP 投机解码的加速机理，并映射到 Qwen3.5-4B/9B 在 Apple Silicon 的实测数据。
tags: [mlx, quantization, optiq, speculative-decoding, apple-silicon]
source: docs/QWEN3.5_MLX_README.md
created: 2026-12-20
---

# Qwen3.5 MLX 本地推理深挖

> 本文是 `docs/QWEN3.5_MLX_README.md` 的深挖版。原文档是部署指南（怎么跑、跑多快），本文讲**为什么这么快**——MLX 的统一内存与延迟计算如何省算力、OptiQ 混合精度量化凭什么把 4B 压到 3.49GB、MTP 投机解码又为何能在解码阶段再提速。

## 目录

1. [MLX 底层机理](#mlx-底层机理)
2. [混合精度量化的数学原理](#混合精度量化的数学原理)
3. [OptiQ 敏感度感知分配](#optiq-敏感度感知分配)
4. [MTP 投机解码](#mtp-投机解码)
5. [本地推理栈与实测](#本地推理栈与实测)
6. [参考来源](#参考来源)

## MLX 底层机理

MLX 是 Apple 为自家芯片设计的数组框架，四个特性共同决定「为什么它能跑得比 PyTorch-on-MPS 快、且省内存」：

### 1. 统一内存（Unified Memory）

CPU 与 GPU **共享同一块物理内存**。数组在 CPU/GPU 之间迁移是**零拷贝**——不是「搬数据」，而是「改指针归属」。这消除了传统 CUDA 架构里 host↔device 的 PCIe 拷贝瓶颈。在 32GB 统一内存的 Mac 上，意味着模型权重、KV cache、激活可以自由跨越「显存/内存」的边界，这是本地跑 9B 模型不 OOM 的物理基础。

### 2. 延迟计算（Lazy Evaluation）

`mx.add(a, b)` 只**建计算图节点，不真正算**；直到 `mx.eval()` 才物化。收益有二：一是**算子融合**（相邻算子合并成单个 Metal kernel，减少访存往返）；二是「**只用才算**」——梯度只需中间值时，无关分支根本不执行。这对应了「可组合函数变换」的另一半。

### 3. 可组合函数变换（Composable Transforms）

`mx.grad` / `mx.vmap` / `mx.compile` / `mx.jit` 可以**任意嵌套组合**，且二阶导直接是 `grad(grad(f))`。这是 PyTorch 的 `autograd` 难以做到的自由度——它让「写一次前向，自动得到梯度、向量化、编译版本」成为可能，是 MLX 上做 RL/微调（如 harness_rl）如此轻量的原因。

### 4. Metal 后端 + `mx.fast`

`mx.fast` 提供高度调优的算子（rms_norm、SDPA 等），自定义 Metal kernel 可 JIT 编译。`mx.compile` 把整个计算图编译成融合 Metal 程序，这是解码阶段 45 tok/s 的算力来源。

## 混合精度量化的数学原理

### 仿射量化

最基础的线性量化把浮点权重 $W$ 近似为整数与 scale 的乘积：

$$
\hat{W} = s \cdot \text{round}\!\left(\frac{W}{s}\right) + b
$$

其中 $s$（scale）与 $b$（bias/zero-point）由权重分布确定。逐组（per-group）量化时每个 group 独立一组 $s,b$，用精度换空间。

### 实际位宽（bpw）的隐藏成本

「4-bit」并非真的 4 bit/权重，因为 scale 与 bias 仍以 16-bit 存储、按 group 分摊：

$$
\text{bpw} = \text{bits} + \frac{16 + 16}{g}
$$

以 group size $g=64$ 计：4-bit/g64 实际是 $4.5$ bpw，8-bit/g64 实际是 $8.5$ bpw。**group size 越小，量化精度越高，但 scale/bias 的额外开销占比越大**——这就是「group 64」成为甜点值的原因：在精度与空间之间平衡。

### GPTQ：逐层误差最小化

GPTQ 的目标是逐层最小化量化前后的输出误差：

$$
\min_{\hat{W}} \| W X - \hat{W} X \|_F^2
$$

用标定集 $X$ 的 Hessian $H = 2XX^T$ 做**逐列贪心补偿**——量化某列权重后，把误差按 Hessian 分摊到其余未量化列，使总输出误差最小。这是「误差补偿」路线：**先量化，再修正未量化的部分**。

## OptiQ 敏感度感知分配

OptiQ 与 GPTQ/AWQ 的关键差异：它不追求「每层误差最小」，而是追求「**在总预算内，把位数花在敏感度最高的层**」。原理：

1. **逐层测敏感度**：在标定文本上，量化某一层、其余层保持原精度，测该层输出分布的 KL 散度：

$$
S_l = D_{KL}\!\left(P_{ref}(h_l) \,\|\, P_{quant}(h_l)\right)
$$

2. **贪心背包分配**：按 $S_l$ 排序，给最敏感层 8-bit、次敏感层 6-bit、其余 4-bit，group size 在 {32, 64, 128} 中选择，直至满足目标平均位宽。

3. **同一信号多任务复用**：同一套 $S_l$ 同时驱动 KV cache 精度与 LoRA rank 的分配——敏感层不只权重给高位，其 KV cache 也保持高精度。

这正是 Qwen3.5-OptiQ-4bit 的「敏感层 8bit、其余 4bit、group 64」配置的来历：它比**均匀 4-bit**多花一点空间在关键层，换来显著低于均匀量化的精度损失。

## MTP 投机解码

投机解码（Speculative Decoding）用「小步快跑 + 大步验证」打破自回归解码的串行瓶颈。**MTP（Multi-Token Prediction）**是投机解码的一种实现：

1. **草稿阶段**：一个轻量 draft 头（或附加 MTP 模块，比主模型浅得多）以低延迟一次性预测 $k$ 个候选 token；
2. **验证阶段**：主模型**一次前向**并行验证这 $k$ 个候选（单次 forward 吃 $k$ 个 token，而非 $k$ 次 forward）；
3. **接受/回退**：从首个不匹配处截断，接受匹配前缀，回退重采样后续。

加速比的上限由「草稿命中率」决定——命中率越高，单次主模型 forward 摊销的 token 越多。数学上，若平均接受长度 $\bar{a}$，则吞吐近似提升 $\bar{a}$ 倍（理想上限，实际受草稿前向开销与验证串行约束打折）。MTP 的巧妙在于**草稿头与主模型共享隐藏表示**，无需额外训练独立 draft 模型，训练与推理成本都低。

## 本地推理栈与实测

```mermaid
flowchart TB
    subgraph HW["Apple Silicon（统一内存 + Metal GPU）"]
        subgraph MLX["MLX 运行时"]
            Q["Qwen3.5-4B/9B<br/>OptiQ-4bit（敏感层 8bit / g64）"]
            MTPH["MTP 头（投机解码草稿）"]
            KV["混合精度 KV Cache"]
        end
    end
    subgraph ENV["双虚拟环境隔离"]
        L["mlx-lm（轻量）"]
        O["mlx-optiq（完整：--mtp / 双协议 / 空闲卸载）"]
    end
    subgraph SVC["本地微服务"]
        QS["qwen_server :8103<br/>OpenAI/Anthropic 双协议"]
        ES["embedding_server :8104"]
    end
    Q --> QS
    ES --> E["Qwen3-Embedding-0.6B-bf16"]
    E --> ES
    Q -. "MTP 草稿" .-> MTPH
    MTPH -. "验证" .-> Q
```

实测锚点（原文数据）：

| 配置 | 生成速度 | 峰值显存 |
|---|---|---|
| 4B-OptiQ-4bit | 45.1 tok/s | 3.49 GB |
| 9B-OptiQ-4bit | 26.0 tok/s | 7.33 GB |
| 4B + MTP 投机解码 | 37–43 tok/s | — |

**演进趋势**：量化从「均匀位宽」走向「敏感度感知混合精度」（OptiQ 路线）；KV cache 从 FP16 走向「混合精度 + 量化 KV」；推理服务从「一模型一进程」走向「单进程多模型 + 会话亲和 + 空闲卸载」（oMLX/Olla 模式）。三者共同指向同一个目标：**在固定 32GB 统一内存里，跑更大、更快、更省**。

## 参考来源

- MLX 官方（WWDC25 入门）：https://developer.apple.com/videos/play/wwdc2025/315/
- OptiQ 位宽分配原理：https://mlx-optiq.com/docs/sensitivity
- MLX 量化（4/8bit、KV cache、MTP）：https://llmformac.com/mlx-quantization
- DeepSeek-V3 技术报告（MTP 多 token 预测）：https://arxiv.org/abs/2412.19437
- mlx-lm：https://github.com/ml-explore/mlx-lm
- mlx-optiq：https://mlx-optiq.com/
