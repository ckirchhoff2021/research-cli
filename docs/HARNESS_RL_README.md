# 🏋️ Harness-RL 技术架构与使用指南（Apple Silicon 本地 4B 量化模型小批量强化学习）

`harness_rl` 是面向 Apple Silicon（32 GB 统一内存）打造的轻量级本地强化学习框架，基于 **MLX + QLoRA + GRPO + Co-Evolving Harness**，支持在零云端 API 费用下对本地量化模型（默认 `checkpoints/Qwen3.5-4B-OptiQ-4bit`）进行小批量强化学习训练。训练产出的 LoRA Adapter 100% 兼容 `mlx-lm` 与 `mlx-optiq serve` 热挂载。

---

## 一、核心技术架构

### 1.1 整体闭环流程

```mermaid
flowchart LR
    A["任务池 (JSONL)\njson / code / math / logic"] --> B["Harness Evolver\n自适应采样 p_t + 动态提示 g_t"]
    B --> C["MLX Rollout 引擎\nQwen3.5-4B-OptiQ-4bit + LoRA\n每任务采样 G 条回复"]
    C --> D["组合奖励引擎\n离线规则验证器 + 动态 Rubric c_t\n(可选: 本地 9B Judge :8103)"]
    D --> E["GRPO 组内相对优势\nA_i = (r_i - μ) / (σ + ε)"]
    E --> F["零显存 Reference Pass\n临时置 LoRA scale=0 算 ref_logprobs"]
    F --> G["微批梯度累积 (micro-batch=1)\nClipped Surrogate + k3 KL + AdamW"]
    G --> H["保存标准 LoRA Adapter\noutputs/30_harness_rl/runs/..."]
    D --> I["Harness Memory\nmetrics / rollouts / harness_state"]
    I --> B
```

### 1.2 四大关键机制

1. **Co-Evolving Harness（动态演进训练外壳：`harness_rl/harness/evolver.py`）**
   - **自适应任务采样（$p_t$）**：跟踪每个任务的实时通过率，采样权重在目标通过率 `0.5`（GRPO 组内奖励方差最大）处达到峰值，自动降权已完全掌握的任务，同时保留探索下限 `exploration_floor`。
   - **动态 Rollout Guidance（$g_t$）**：当任务连续触发 `zero_group_trigger` 次全 0 分组（Reward Collapse）时，自动升级提示等级（Level 1 注入任务 `guidance`，Level 2 追加历史失败诊断）以打破零梯度僵局；连续 `full_group_decay` 次全通过后自动撤回提示，确保策略脱离提示后仍能独立答对。
   - **动态 Rubric 权重（$c_t$）**：统计全池高频失败标签（如 `extra_text_or_markdown`、`missing_boxed_format`、`type_mismatch`），动态提升验证器中对应维度的扣分权重，引导梯度集中修正当前系统性短板。

2. **零额外内存 Reference Policy（`harness_rl/trainer/grpo.py`）**
   - 传统 GRPO 往往需同时常驻一份冻结参考模型用于计算 KL 散度。本框架利用 MLX `LoRALinear` 的前向公式 $y = W_{\text{base}}x + \text{scale}\cdot(x A B)$，通过 `disable_lora_scales` 上下文临时将所有 LoRA 层的 `scale` 置为 `0.0`，直接前向得到精确的冻结底座 `ref_logprobs` 后再恢复 `scale`，**显存增量严格为 0**。

3. **GRPO 损失函数与微批梯度累积（`harness_rl/trainer/mlx_trainer.py`）**
   - Rollout 阶段直接从 `mlx_lm.generate.stream_generate` 捕获精确 token ID 与旧策略对数概率 $\log \pi_{\theta_{\text{old}}}$，避免编解码错位与额外前向开销。
   - 单条 rollout 的目标函数采用 PPO/GRPO 截断代理目标 + Schulman $k_3$ 非负无偏 KL 估计：
     $$\mathcal{L}_{\text{GRPO}} = -\mathbb{E}_t\left[\min\left(r_t A,\ \text{clip}(r_t, 1-\epsilon, 1+\epsilon) A\right)\right] + \beta \cdot \mathbb{E}_t\left[e^{\log \pi_{\text{ref}} - \log \pi_\theta} - (\log \pi_{\text{ref}} - \log \pi_\theta) - 1\right]$$
   - 反向传播逐条 rollout 执行（micro-batch = 1）并做梯度树累加，再经 `clip_grad_norm` 后执行一次 `AdamW` 更新，最后调用 `mx.clear_cache()` 释放临时图内存；4B 模型峰值统一内存控制在 **6~9 GB**。
   - 若某步所有采样组方差均为 0（无有效优势信号），安全跳过参数更新（`SKIP(zero-var)`）并触发 Harness 演进。

4. **双模离线奖励引擎（`harness_rl/verifiers/`）**
   - **确定性规则验证器**（零延迟、可复现、支持分项得分）：
     - `json`（`JsonVerifier`）：JSON 解析、严禁 Markdown/多余文字、必填字段与精确类型校验（区分 `bool` 与 `int`）、期望值、数组长度及嵌套字段校验。
     - `code`（`CodeVerifier`）：AST 语法检查 + 隔离 `python -I` 子进程单测（带超时保护），按语法/入口函数/单测通过比例给分。
     - `math`（`MathVerifier`）：支持嵌套花括号 `\boxed{...}` 提取、数值容差匹配与格式奖励。
     - `exact`（`ExactVerifier`）：逻辑/分类精确答案匹配。
   - **可选本地 9B Rubric Judge**（`LocalRubricJudge`）：开启 `--enable-judge` 后，通过标准库 `urllib` 调用本地 `http://127.0.0.1:8103/v1/chat/completions`（`Qwen3.5-9B-OptiQ-4bit:no-think`）按任务 `rubrics` 打分，并与规则分按 `0.65 / 0.35` 加权融合；服务离线时自动无缝降级为纯规则打分。

---

## 二、目录结构与模块职责

```text
harness_rl/                                  # 主目录源码包（根目录直接 python -m harness_rl）
├── __init__.py / __main__.py
├── cli.py                                   # CLI：inspect-tasks / verify-demo / train / eval
├── config.py                                # YAML 配置与 dataclass 定义
├── types.py                                 # Task / Rollout / RewardResult / TaskStats / StepMetrics
├── configs/
│   └── qwen35_4b_small_batch.yaml           # 4B 小批量默认配置
├── data/
│   └── sample_tasks.jsonl                   # 20 条内置多领域可验证任务
├── verifiers/                               # json / code / math / exact + local_judge
├── harness/                                 # HarnessEvolver (p_t, g_t, c_t) + HarnessMemory
├── trainer/                                 # grpo.py / rollout.py / mlx_trainer.py
├── tests/
│   └── test_harness_rl.py                   # 单元测试（6 项核心回归）
└── README.md

outputs/30_harness_rl/runs/                  # 默认训练产物与 LoRA 检查点归置目录
└── <run_name>/
    ├── config.yaml                          # 本次运行配置快照
    ├── metrics.jsonl                        # 每步 loss / kl / reward / pass_rate / 耗时
    ├── rollouts.jsonl                       # 采样轨迹、分项得分与失败标签
    ├── harness_state.json                   # Harness 实时任务统计、Guidance 与 Rubric 权重
    └── adapters/
        ├── step_XXXX/                       # 中间检查点
        ├── latest/                          # 最新权重
        └── final/                           # 最终权重（adapters.safetensors + adapter_config.json）
```

---

## 三、快速使用方法（项目根目录执行）

### 1. 环境自检与单元测试

```bash
# 运行 6 项核心单元测试（验证器、GRPO 优势、Harness 演进与日志）
.venv/bin/python -m pytest -v harness_rl/tests/test_harness_rl.py

# 查看内置任务集分布
.venv/bin/python -m harness_rl inspect-tasks

# 运行 4 类离线验证器示例
.venv/bin/python -m harness_rl verify-demo
```

### 2. 启动 4B 量化模型小批量训练（纯离线规则验证）

```bash
.venv/bin/python -m harness_rl train \
  --config harness_rl/configs/qwen35_4b_small_batch.yaml \
  --steps 20 --batch-size 2 --group-size 4 --max-tokens 256
```

常用 CLI 覆盖参数：
- `--steps`：总训练步数（默认 `20`）
- `--batch-size`：每步采样任务数（默认 `2`）
- `--group-size`：每任务 rollout 条数 $G$（默认 `4`，建议 $\ge 4$ 以获得稳定组内方差）
- `--max-tokens`：单条回复最大 token 数（默认 `256`）
- `--init-adapter`：从已有 SFT/RL LoRA 权重继续 RL 训练（如 `outputs/26_本地模型微调数据集/adapters/...`）
- `--output-dir`：自定义实验输出目录

### 3. 开启本地 9B 模型作为 Rubric Judge（可选，零 API 费用）

32 GB Mac 上 4B 训练（~7 GB）+ 9B 推理服务（~7.3 GB）总占用约 15 GB，可稳定并行：

```bash
# 终端 1：启动本地 9B 推理服务（端口 8103）
.venv/bin/python -m servers.qwen_server --backend optiq --model 9b --mtp --no-thinking --port 8103

# 终端 2：加 --enable-judge 启动联合 Rubric 打分训练
.venv/bin/python -m harness_rl train \
  --config harness_rl/configs/qwen35_4b_small_batch.yaml \
  --enable-judge
```

### 4. 训练前后评测 & 挂载上线

```bash
# 评测 4B 原始底座（贪心解码 temp=0，关闭 Guidance）
.venv/bin/python -m harness_rl eval --limit 8

# 评测训练后的 RL LoRA Adapter
.venv/bin/python -m harness_rl eval \
  --adapter outputs/30_harness_rl/runs/qwen35_4b_small_batch/adapters/final \
  --limit 8

# 直接挂载到 mlx-optiq 启动本地服务（保留 MTP 加速）
.venv-optiq/bin/optiq serve \
  --model checkpoints/Qwen3.5-4B-OptiQ-4bit \
  --adapter outputs/30_harness_rl/runs/qwen35_4b_small_batch/adapters/final \
  --mtp --host 127.0.0.1 --port 8103
```

---

## 四、自定义任务数据集格式（JSONL）

每行一条 JSON，支持通过 `verifier.type` 选择验证器：

```json
{
  "task_id": "json_custom_01",
  "domain": "json",
  "difficulty": 0.5,
  "prompt": "将文本提取为纯 JSON，不要输出额外解释……",
  "verifier": {
    "type": "json",
    "strict_only_json": true,
    "required_keys": ["service", "latency_ms", "is_timeout"],
    "types": {"service": "str", "latency_ms": "int", "is_timeout": "bool"},
    "expected_values": {"service": "order-api", "latency_ms": 1840, "is_timeout": true}
  },
  "rubrics": ["必须是合法纯JSON", "数值和布尔类型严格匹配"],
  "guidance": "只输出单个以 { 开头、} 结尾的纯 JSON 对象。"
}
```

其他 3 类 `verifier` 示例：
- `code`：`{"type": "code", "entry_point": "func_name", "tests": ["assert func_name(1) == 2"]}`
- `math`：`{"type": "math", "expected": 13.5, "tolerance": 0.01, "require_boxed": true}`
- `exact`：`{"type": "exact", "expected": "乙", "require_boxed": true}`

---

## 五、32 GB Mac 推荐参数对照

| 档位 | `batch_size` | `group_size` | `max_tokens` | `lora_num_layers` | 预计单步耗时 | 适用场景 |
|---|---:|---:|---:|---:|---:|---|
| 极速冒烟 | 1 | 4 | 192 | 8 | ~18 s | 验证新任务集/验证器逻辑 |
| 小批量默认 | 2 | 4 | 256 | 8 | ~35 s | 日常 20~50 步定向能力强化 |
| 深度微调 | 2 | 6 | 384 | 12 | ~70 s | 复杂代码/推理任务稳健收敛 |

---

## 六、实机测试与验证记录（2026-12-17）

- **测试环境**：Apple Silicon (`arm64`)，32 GB 统一内存，Python 3.15.2 (`.venv`)，`mlx-lm 0.32.2`，底座模型 `checkpoints/Qwen3.5-4B-OptiQ-4bit`。
- **单元测试**：`.venv/bin/python -m pytest -v harness_rl/tests/test_harness_rl.py` — **6/6 PASSED（0.10s）**。
- **离线验证器自检**：`.venv/bin/python -m harness_rl verify-demo` — `json` / `code` / `math` / `logic` 四类均返回 `reward=1.000, passed=True`。
- **Metal GPU 端到端训练实测**（`steps=2, batch_size=2, group_size=4, max_tokens=192`，可训练参数 `4.058M / 0.096%`）：
  - `Step 001`：`reward=0.500±0.500 | pass=50.0% | SKIP(zero-var) | guidance=1 | 33.7s`（自动触发 `math_03` Guidance 演进）
  - `Step 002`：`reward=0.988±0.033 | pass=87.5% | loss=-0.0011 kl=0.0002 | guidance=1 | 33.8s`（完整执行零显存 KL、GRPO 反向传播、梯度累积与 AdamW 参数更新）
  - 成功导出标准 LoRA 权重至 `outputs/30_harness_rl/runs/smoke_test_grad/adapters/final/`。
