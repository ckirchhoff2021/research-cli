---
name: local-image-generator
description: 在 Apple Silicon Mac 上使用本地 MLX / mflux（.venv-mflux）与 checkpoints/Qwen-Image-2.1-mflux-q4 执行完全离线的文生图、图生图重绘、多随机种子抽卡与批量出图，无需联网或云端 API Key，原生支持中英文提示词与画面文字渲染。当用户要求本地离线生图、使用本地 Qwen-Image-2.1 或 mflux 模型画图、不消耗云端额度出图、本地离线图生图、或检查本地生图模型环境时触发。
---

# 本地离线图像生成技能（Apple MLX · Qwen-Image-2.1-mflux-q4）

基于独立隔离环境 `.venv-mflux`（`mflux >= 0.25.0` + `mlx`）与本地 4-bit 量化权重 `checkpoints/Qwen-Image-2.1-mflux-q4`（约 8.9 GB），在 Apple Silicon Mac 上实现 **100% 离线** 的高质量文生图与图生图重绘。

> **与云端 `image-generator` 技能的分工**：
> - **本技能（`local-image-generator`）**：完全离线、零 API 费用、隐私不出本机，支持高质量中英文文生图、画面文字渲染与单图图生图（img2img）。
> - **云端技能（`image-generator`）**：当需要多图融合、图层拆分（`layer_decompose`）、坐标局部改图（`interactive_edit`）、2K 极速出图或超分/证件照流水线时使用。

---

## 一、环境与模型规格

| 项目 | 说明 |
|---|---|
| 独立虚拟环境 | `.venv-mflux`（Python 3.12，`mflux 0.25.0`、`mlx 0.32.5`），与 `.venv` / `.venv-optiq` / `.venv-tts` 严格隔离 |
| 默认模型权重 | `checkpoints/Qwen-Image-2.1-mflux-q4`（4-bit 量化 Transformer + 4-bit Qwen3-VL 文本编码器 + Causal VAE，共 ~8.9 GB） |
| 离线保障 | CLI 自动注入 `HF_HUB_OFFLINE=1` 与 `TRANSFORMERS_OFFLINE=1`，绝不触发外网下载 |
| 内存占用 | 默认开启 `--low-ram`（编码后释放文本编码器 + 分块 VAE 解码），峰值 MLX 显存约 **5.3 GB** |
| 默认归档目录 | `outputs/17_AI图像工作室/generated/`（自动按时间戳与主题命名保存 PNG，内嵌生成元数据） |
| Metal GPU 注意 | MLX 推理必须访问 Apple Silicon Metal GPU；在受限沙箱中执行生成命令时需放开沙箱在宿主机运行（`status` 与 `--dry-run` 无需 GPU） |

### 预设档位参考（Apple M1 Pro 32GB 实测基准）

| `--preset` | 默认分辨率 | 默认步数 | 参考耗时（M1 Pro） | 适用场景 |
|---|---|---:|---:|---|
| `fast` | `512×512` | 16 | ~1.8 min | 快速验证构图、提示词试错、批量草图 |
| `balanced`（默认） | `768×768` | 24 | ~4–5 min | 日常高质量配图、兼顾速度与细节 |
| `hq` | `1024×1024` | 30 | ~8–10 min | 精细海报、中英文画面文字清晰渲染 |
| `ultra` | `1024×1024` | 40 | ~11–13 min | 最高细节交付（官方默认满步数） |

> 显式传入 `--width` / `--height` / `--steps` 可覆盖预设；传入 `--aspect`（`1:1`、`16:9`、`9:16`、`4:3`、`3:4`、`3:2`、`2:3`）会自动按 16 像素对齐换算宽高。

---

## 二、核心工作流

所有操作统一通过标准库封装脚本 `skills/local-image-generator/scripts/local_image_cli.py` 调用（使用 `.venv/bin/python` 或 `.venv-mflux/bin/python` 均可，脚本会自动调度 `.venv-mflux/bin/mflux-generate-qwen-2.1`）。

### 1. 环境与模型状态自检（无需 GPU）

```bash
.venv/bin/python skills/local-image-generator/scripts/local_image_cli.py status
```

若 `.venv-mflux` 尚未创建，按以下命令一次性初始化：

```bash
uv venv .venv-mflux --python 3.12
uv pip install --python .venv-mflux/bin/python mflux
```

### 2. 离线文生图（Text-to-Image）

```bash
# 快速出图验证（512x512, 16 步）
.venv/bin/python skills/local-image-generator/scripts/local_image_cli.py generate \
  --prompt "一只戴着圆框眼镜的橘猫坐在阳光洒落的木质书桌前，桌上放着一杯热拿铁和写着'Qwen 2.1'的笔记本，写实摄影风格" \
  --preset fast --seed 42

# 横版 16:9 高清海报（1024x576, 30 步）
.venv/bin/python skills/local-image-generator/scripts/local_image_cli.py generate \
  --prompt "清晨云海缭绕的黄山奇松与日出，水墨与电影摄影融合质感，画面右上角雅致竖排书法题字'云海奇松'" \
  --preset hq --aspect 16:9 --seed 2026

# 一次生成 3 张不同随机种子对比（自动附加 _s<seed> 后缀）
.venv/bin/python skills/local-image-generator/scripts/local_image_cli.py generate \
  --prompt "赛博朋克雨夜重庆洪崖洞，霓虹倒影，广角电影镜头" \
  --preset fast --num-images 3 --seed 100
```

### 3. 离线图生图重绘（Image-to-Image）

传入 `--image` 与 `--image-strength`（`0.0` 完全贴近原图 ~ `1.0` 几乎完全重绘，默认 `0.6`）：

```bash
.venv/bin/python skills/local-image-generator/scripts/local_image_cli.py generate \
  --image outputs/17_AI图像工作室/generated/source.jpg \
  --image-strength 0.55 \
  --prompt "宫崎骏吉卜力手绘动画风格，温暖午后光线，细腻水彩质感" \
  --preset balanced --seed 42
```

> **能力边界提示**：当前 `Qwen-Image-2.1-mflux-q4` 权重为纯文本编码器打包版本（不含 `visual.` 视觉塔），因此支持基于 VAE 的单图图生图（`--image`），**不支持** `mflux-generate-qwen-2.1-edit` 多参考图指令编辑。

### 4. 批量离线出图与断点续跑（Batch）

支持 `.txt`（每行一条提示词，`#` 开头为注释）、`.json`（字符串数组或对象数组）与 `.jsonl`：

```bash
# 先 dry-run 核对全部命令与输出路径
.venv/bin/python skills/local-image-generator/scripts/local_image_cli.py batch \
  --prompts-file prompts.txt --preset fast --dry-run

# 正式执行（默认开启 --resume，中断后重跑自动跳过已生成图片，完成后生成 manifest.json）
.venv/bin/python skills/local-image-generator/scripts/local_image_cli.py batch \
  --prompts-file prompts.txt --preset balanced \
  --out-dir outputs/17_AI图像工作室/generated/my_offline_series
```

JSON 清单条目可选字段：`name`、`filename`、`prompt`、`negative_prompt`、`preset`、`aspect`、`width`、`height`、`steps`、`seed`、`guidance`、`image`、`image_strength`。

### 5. Apple M1/M2 提速与负向提示词建议

- **M1 / M2 加速**：追加 `--compute-precision float16` 可显著提速（M1/M2 的 `bfloat16` 算力较慢；同 seed 画面会有轻微差异）。
- **TeaCache 加速**：追加 `--step-cache-ratio 0.1` 可跳过部分相近扩散步，缩短耗时。
- **负向提示词（True CFG）**：传入 `--negative-prompt "..."` 时，脚本会在未显式指定 `--guidance` 的情况下自动将其设为 `3.5`（开启 True CFG）；注意开启后每步需做正负两次前向计算，耗时会翻倍，默认无负向提示词时 `guidance=1.0` 速度最快。

---

## 三、交付检查清单

每次完成本地图像生成后，必须：
1. 使用 `read_file` 实际目检生成的图片，确认无黑图、花屏、严重畸变或文字乱码。
2. 确认文件已归档在 `outputs/` 对应目录（默认 `outputs/17_AI图像工作室/generated/`）。
3. 向用户汇报：可点击的本地文件路径、分辨率/步数/Seed、总耗时与峰值显存（若日志输出）。

---

## 四、常见问题排查

1. **`ImportError: [metal::load_device] No Metal device available`**
   - 原因：在无 GPU 权限的受限沙箱中调用了 MLX。解决：在宿主机终端运行，或以非沙箱模式执行生成命令。
2. **加载权重报错 `text_encoder checkpoint mismatch` 或提示不支持 4-bit 文本编码器**
   - 原因：`.venv-mflux` 中 `mflux` 版本过旧（`< 0.25.0`）。解决：`uv pip install --python .venv-mflux/bin/python -U mflux`。
3. **32GB 以下设备内存紧张**
   - 保持默认的 `--low-ram` 开启，优先使用 `--preset fast`（512×512）或 `--preset balanced`（768×768），避免同时常驻其他大模型服务（如 Qwen3.5 9B）。
