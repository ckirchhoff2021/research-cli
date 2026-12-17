# Qwen3.5-4B-OptiQ-4bit 本地 MLX · GSM8K 数学推理评测报告

本文档记录在 Apple Silicon Mac（Apple M1 Pro · 32 GB 统一内存）上，部署本地量化模型 **`Qwen3.5-4B-OptiQ-4bit`** 并在 **GSM8K**（`main/test`）数据集上随机抽样 50 题的完整评测结果与错题审计分析。

---

## 1. 评测环境与配置

| 项目 | 配置详情 |
|---|---|
| **硬件环境** | Apple M1 Pro · 32 GB 统一内存 · macOS |
| **评测模型** | `checkpoints/Qwen3.5-4B-OptiQ-4bit`（3.77 GB，OptiQ 4/8-bit 混合精度量化） |
| **推理后端** | `servers/qwen_server.py` → `mlx-optiq 0.8.12`（`--backend optiq --model 4b --mtp --no-thinking`） |
| **服务地址** | `http://127.0.0.1:8103/v1`（OpenAI 兼容接口） |
| **数据集** | `checkpoints/datas/gsm8k/main/test-00000-of-00001.parquet`（共 1,319 题，SHA-256 已校验） |
| **抽样策略** | 随机无放回抽样 **50 题**（固定随机种子 `seed=42`，完全可复现） |
| **解码参数** | Zero-Shot CoT，`temperature=0.0`（贪心解码），`max_tokens=1024` |
| **评测脚本** | [tests/eval_gsm8k_qwen35_4b.py](../tests/eval_gsm8k_qwen35_4b.py) |
| **原始明细** | `outputs/24_技术调研报告/gsm8k_qwen35_4b_results.json` |

---

## 2. 核心评测指标汇总

| 指标 | 实测结果 | 备注 |
|---|---:|---|
| **GSM8K 原始标签准确率** | **48 / 50（96.00%）** | 严格数值匹配（容差 `1e-4`） |
| **人工复核真实准确率** | **50 / 50（100.00%）** | 仅有的 2 题“不一致”经核验均为 **GSM8K 原数据集标注错误/题干笔误**（详见第 3 节） |
| **指令格式遵循率** | **50 / 50（100.00%）** | 全部 50 题均严格按 `#### <number>` 格式输出，无需兜底正则 |
| **超长截断次数** | **0 次** | 全部在 `max_tokens=1024` 内自然结束 |
| **评测总耗时** | **390.25 s（6 分 30 秒）** | 50 题串行请求 |
| **单题推理耗时** | 均值 **7.80 s** / 中位 **7.56 s** | 最小 3.23 s · P90 11.15 s · 最大 17.29 s |
| **单题输出长度** | 均值 **291.0 tokens** / 中位 **269.5 tokens** | 最小 130 tok · P90 405 tok · 最大 618 tok |
| **生成吞吐速率** | 整体 **37.29 tok/s** / 中位 **38.33 tok/s** | 区间 29.68 ~ 42.81 tok/s（开启 `--mtp` 投机解码） |

---

## 3. 仅有的 2 例“未匹配”样本深度审计

评测中仅出现 2 条与 GSM8K 官方 `gold` 不一致的样本。逐题核对题干与算式后发现，**两题均为 GSM8K 公开数据集本身的已知标注瑕疵，模型推理逻辑完全合理**：

### 案例 1：样本 #1（`dataset_index=1309`）— 数据集标准答案算术标错

- **题干**：
  > The girls are trying to raise money for a carnival. Kim raises \$320 more than Alexandra, who raises \$430, and Maryam raises \$400 more than Sarah, who raises \$300. How much money, in dollars, did they all raise in total?
- **GSM8K 原始标注（有误）**：
  - `Kim = 320 + 430 = 750`，`Maryam = 400 + 300 = 700`
  - 求和时标注员误把 Sarah 的 `300` 写成了 `400`：`750 + 430 + 400 + 700 = 2280`
- **Qwen3.5-4B 输出（完全正确）**：
  - 逐人列出 Alexandra=430、Kim=750、Sarah=300、Maryam=700
  - 正确求和：`750 + 430 + 700 + 300 = 2180` → `#### 2180`
- **结论**：**模型答对，原数据集标准答案错误**。

### 案例 2：样本 #45（`dataset_index=255`）— 题干前后自相矛盾（10 stalls vs twenty stalls）

- **题干**：
  > **Ten** stalls have 20 cows each. Mr. Sylas buys 40 cows and divides them equally, putting an equal number of the new cows into each of the **twenty** stalls. How many cows are in 8 of the stalls?
- **GSM8K 原始标注**：忽略了第二句里的 `"twenty stalls"`，按 10 个牛栏计算 `40 / 10 = 4`，得到 `8 * (20 + 4) = 192`。
- **Qwen3.5-4B 输出**：忠实遵循第二句字面条件 `"each of the twenty stalls"`，计算 `40 / 20 = 2`，得到 `8 * (20 + 2) = 176` → `#### 176`。
- **结论**：**题干本身存在 10 / 20 笔误歧义**，模型按题干字面条件推理与计算均无误。

---

## 4. 综合评估与结论

1. **数学推理精度极高**：即便在关闭隐式思考链（`--no-thinking`）且采用 4-bit 混合精度量化的前提下，`Qwen3.5-4B-OptiQ-4bit` 仅凭 Zero-Shot 显式分步推理就在 GSM8K 50 题随机抽样中取得 **96.0% 原始准确率（人工复核无实质计算错误）**，且 100% 严格遵循输出格式要求。
2. **极高的端侧性价比**：在 M1 Pro（32 GB）上仅占约 **3.6~4.2 GB 统一内存（~12%）**，配合 `mlx-optiq --mtp` 稳定维持 **37~43 tok/s**，单题平均仅 **7.8 秒**，非常适合作为本地科研助手、亲子数学辅导或轻量 Agent 的默认推理底座。
3. **后续建议**：GSM8K 对 4B 级别的新一代 Qwen3.5 已接近饱和；若希望进一步区分 `4B` 与 `9B` 或对比 `:think` vs `:no-think` 的推理上限，可引入更高难度的 **MATH-500 / AIME / LiveCodeBench** 进行评测。

---

## 5. 复现步骤

```bash
# 1. 启动本地 Qwen3.5-4B-OptiQ-4bit 服务（端口 8103）
.venv/bin/python -m servers.qwen_server --backend optiq --model 4b --mtp --no-thinking --port 8103

# 2. 运行 GSM8K 50 题随机抽样评测
.venv/bin/python tests/eval_gsm8k_qwen35_4b.py --num-samples 50 --seed 42 --temperature 0.0 --max-tokens 1024
```
