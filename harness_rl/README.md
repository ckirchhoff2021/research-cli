# 🏋️ `harness_rl`：Apple Silicon 本地轻量 Harness-RL 框架（4B 量化模型小批量强化学习）

面向 32 GB 统一内存 Mac 打造的本地 **Harness-RL（GRPO + Co-Evolving Harness + 可验证奖励）** 框架，原生基于 `mlx` / `mlx-lm` 对本地量化模型（默认 `checkpoints/Qwen3.5-4B-OptiQ-4bit`）进行 **QLoRA 小批量强化学习**。训练产出的 LoRA Adapter 100% 兼容 `mlx-lm` 与 `mlx-optiq serve` 热挂载。

---

## 一、核心设计亮点

1. **Co-Evolving Harness（动态演进训练外壳）**
   - **自适应任务采样（$p_t$）**：动态统计每个任务的通过率，优先采样通过率接近 `0.5`（GRPO 组内奖励方差最大）的高价值任务，自动降权已掌握任务，避免算力浪费。
   - **动态 Rollout Guidance（$g_t$）**：当某任务连续出现全 0 分组（Reward Collapse）时，自动注入解题提示与历史失败诊断；当模型连续满分掌握后，自动衰减并撤回提示，确保无提示也能独立答对。
   - **动态 Rubric 权重（$c_t$）**：实时统计全池高频失败标签（如 `extra_text_or_markdown`、`missing_boxed_format`、`type_mismatch`），在验证器打分中动态加重对应维度惩罚。
2. **零额外内存 Reference Policy**
   - 计算 GRPO 的 KL 散度时，通过 `disable_lora_scales` 上下文临时将所有 LoRA 层 `scale` 置 `0.0`，直接得到冻结底座模型的精确 `ref_logprobs`，**无需在内存中加载第二份 4B 模型**。
3. **32 GB Mac 友好微批梯度累积**
   - 每次反向传播逐条 rollout 计算梯度并累积（micro-batch = 1），4B 量化模型峰值统一内存仅约 **6~9 GB**，即便同时在 `8103` 端口挂载本地 `Qwen3.5-9B-OptiQ-4bit` 当 Rubric Judge 也游刃有余。
4. **纯离线验证器 + 可选本地 9B Judge**
   - 内置 4 类确定性规则验证器（`json` 强 Schema/类型/嵌套校验、`code` 隔离进程单测、`math` 容差+`\boxed{}` 格式、`exact` 精确逻辑匹配）。
   - 可选开启 `--enable-judge` 调用本地 `http://127.0.0.1:8103/v1` 的 `Qwen3.5-9B-OptiQ-4bit` 做 Rubric 联合打分（服务未启动时自动优雅降级为纯规则打分）。

---

## 二、目录结构

```text
harness_rl/
├── README.md
├── __init__.py / __main__.py / cli.py / config.py / types.py
├── configs/
│   └── qwen35_4b_small_batch.yaml   # 4B 小批量推荐配置
├── data/
│   └── sample_tasks.jsonl           # 20 条内置可验证任务（json / code / math / logic）
├── verifiers/                       # json / code / math / exact + local_judge
├── harness/                         # HarnessEvolver (p_t, g_t, c_t) + HarnessMemory
├── trainer/                         # grpo.py / rollout.py / mlx_trainer.py
└── tests/
    └── test_harness_rl.py           # 单元测试
```

---

## 三、快速开始（在项目根目录执行）

### 1. 检查任务集与离线验证器

```bash
.venv/bin/python -m harness_rl inspect-tasks
.venv/bin/python -m harness_rl verify-demo
```

### 2. 启动小批量 4B QLoRA GRPO 训练（纯离线规则验证器）

```bash
.venv/bin/python -m harness_rl train \
  --config harness_rl/configs/qwen35_4b_small_batch.yaml \
  --steps 20 --batch-size 2 --group-size 4 --max-tokens 256
```

### 3. 开启本地 9B 当 Rubric Judge（可选，零 API 费用）

先在另一个终端启动本地 9B 服务：

```bash
.venv/bin/python -m servers.qwen_server --backend optiq --model 9b --mtp --no-thinking --port 8103
```

然后加 `--enable-judge` 启动训练：

```bash
.venv/bin/python -m harness_rl train \
  --config harness_rl/configs/qwen35_4b_small_batch.yaml \
  --enable-judge
```

### 4. 评测训练前后效果 & 挂载推理

```bash
# 评测底座模型（无 Adapter）
.venv/bin/python -m harness_rl eval --limit 8

# 评测训练后的 RL LoRA Adapter
.venv/bin/python -m harness_rl eval \
  --adapter outputs/30_harness_rl/runs/qwen35_4b_small_batch/adapters/final --limit 8

# 直接挂载到 mlx-optiq 对外提供服务
.venv-optiq/bin/optiq serve \
  --model checkpoints/Qwen3.5-4B-OptiQ-4bit \
  --adapter outputs/30_harness_rl/runs/qwen35_4b_small_batch/adapters/final \
  --mtp --host 127.0.0.1 --port 8103
```

---

## 四、训练产物说明

每次运行会在 `output_dir` 下生成：
- `config.yaml`：本次实验的完整配置快照
- `metrics.jsonl`：每步的 `loss`、`pg_loss`、`kl_loss`、`mean_reward`、`pass_rate`、耗时
- `rollouts.jsonl`：每条采样的回复预览、分项奖励、优势值与失败标签
- `harness_state.json`：Harness Evolver 的实时任务统计、Guidance 级别与动态 Rubric 权重
- `adapters/step_XXXX` & `adapters/final`：标准 `mlx-lm` / `mlx-optiq` 兼容 LoRA 权重
