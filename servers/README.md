# Time Series Forecasting API Service

本地时间序列预测模型推理服务，基于 FastAPI + uvicorn，支持多个时序基础模型，提供统一的 REST API。

## 支持的模型

| 模型 Key | 模型名称 | 参数量 | 后端 | 平台 | 路由前缀 |
|----------|---------|--------|------|------|---------|
| `timesfm3` | TimesFM 3.0 | ~700M | PyTorch (CPU) | 跨平台 | `/timesfm3` |
| `timesfm3-mlx` | TimesFM 3.0 | ~700M | **MLX (Apple GPU)** | **macOS Apple Silicon** | `/timesfm3-mlx` |
| `tsfm25` | TimesFM 2.5 | 200M | Transformers (CPU) | 跨平台 | `/tsfm25` |
| `chronos2` | Chronos-2 | 120M | PyTorch (CPU/CUDA) | 跨平台 | `/chronos2` |

### 关于 MLX 加速

TimesFM 3.0 提供两个后端版本：

- **`timesfm3`**（默认）：使用 PyTorch 后端，纯 CPU 推理，跨平台兼容。
- **`timesfm3-mlx`**：使用 Apple [MLX](https://github.com/ml-explore/mlx) 框架，在 Apple Silicon Mac（M1/M2/M3/M4）上利用 GPU 加速，推理速度显著快于 CPU 版本。需要显式指定 `--models timesfm3-mlx` 启用，仅在 macOS 上可用。

## 前置条件

- Python 3.12+
- 模型权重已放置在 `checkpoints/` 目录下
- TimesFM 源码在 `checkpoints/timesfm/src/` 下（作为本地包加载，无需 pip install）

## 安装依赖

项目使用 `uv` 管理依赖，所有运行依赖已声明在项目根目录的 `pyproject.toml` 中：

```bash
cd /path/to/research-cli

# 如果还没有 .venv，先创建虚拟环境并安装依赖
uv sync

# 或者用 pip 安装
pip install -e .
```

### 核心运行依赖

| 包名 | 最低版本 | 用途 | 平台 |
|------|---------|------|------|
| `fastapi` | ≥0.115 | Web 框架 | 跨平台 |
| `uvicorn[standard]` | ≥0.30 | ASGI 服务器 | 跨平台 |
| `numpy` | ≥1.26 | 数值计算 | 跨平台 |
| `torch` | ≥2.15 | PyTorch（TimesFM 2.5/3.0 PyTorch 后端、Chronos-2） | 跨平台 |
| `transformers` | ≥5.27 | Transformers（TimesFM 2.5 加载） | 跨平台 |
| `huggingface-hub` | ≥0.30 | 模型 Hub 工具（TimesFM 模型加载必需） | 跨平台 |
| `safetensors` | ≥0.5.3 | 安全模型权重格式（TimesFM 必需） | 跨平台 |
| `chronos-forecasting` | ≥2.0 | Chronos-2 官方推理库 | 跨平台 |
| `mlx` | ≥0.32 | MLX 框架（TimesFM 3.0 GPU 加速） | 仅 macOS Apple Silicon (arm64) |

> **注意**：`mlx` 仅在 macOS arm64（Apple Silicon）上安装，其他平台会自动跳过。TimesFM 包（v3.0.2）以源码形式放在 `checkpoints/timesfm/src/`，其核心依赖 `numpy`、`huggingface-hub`、`safetensors` 已在上方声明，服务启动时会自动将该源码路径加入 `sys.path`，无需 pip install timesfm。

## 启动方法

### 1. 激活虚拟环境

```bash
cd /path/to/research-cli
source .venv/bin/activate
```

### 2. 启动服务

**默认启动（3 个跨平台模型：timesfm3 + tsfm25 + chronos2）：**

```bash
uvicorn servers.main:app --host 0.0.0.0 --port 8000
```

**使用 MLX 加速版 TimesFM 3.0（macOS Apple Silicon 推荐）：**

```bash
FORECAST_MODELS=timesfm3-mlx,tsfm25,chronos2 uvicorn servers.main:app --port 8000
```

**只启动指定模型：**

```bash
# 只启动 TimesFM 3.0 MLX 版本
FORECAST_MODELS=timesfm3-mlx uvicorn servers.main:app --port 8000

# 只启动 Chronos-2
FORECAST_MODELS=chronos2 uvicorn servers.main:app --port 8000
```

**通过 CLI 参数启动：**

```bash
python -m servers.main --models timesfm3-mlx,chronos2 --port 8000
```

**开发模式（自动重载）：**

```bash
python -m servers.main --models timesfm3-mlx --port 8000 --reload
```

启动后访问 http://localhost:8000/docs 可查看自动生成的 Swagger API 文档。

## API 说明

### 通用端点

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/` | 服务信息与可用模型列表 |
| GET | `/health` | 聚合健康检查 |
| GET | `/{model}/health` | 单模型健康检查 |
| POST | `/{model}/predict` | 单序列预测 |
| POST | `/{model}/predict_batch` | 批量预测 |

### `POST /{model}/predict` — 单序列预测

**请求体：**

```json
{
  "series": [0.1, 0.3, 0.5, 0.7, 0.9, 0.8, 0.6, 0.4, 0.2, 0.1],
  "horizon": 12,
  "return_quantiles": true
}
```

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `series` | `float[]` | ✅ | — | 输入时间序列（单变量，浮点数数组） |
| `horizon` | `int` | ❌ | 12 | 预测步长 |
| `return_quantiles` | `bool` | ❌ | `true` | 是否返回分位数预测 |

**TimesFM 2.5 额外参数：**

| 字段 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| `context_len` | `int` | 512 | 模型上下文长度（32 ~ 16384） |

**Chronos-2 额外参数：**

| 字段 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| `quantile_levels` | `float[]` | `null`（返回全部分位数） | 指定返回的分位数子集，如 `[0.1, 0.5, 0.9]` |

**响应：**

```json
{
  "model": "timesfm-3.0",
  "result": {
    "forecast": [0.59, 0.31, 0.16, 0.09],
    "quantiles": [
      [0.55, 0.57, 0.58, 0.58, 0.59, 0.59, 0.60, 0.60, 0.61],
      [0.27, 0.29, 0.29, 0.30, 0.31, 0.32, 0.33, 0.34, 0.37],
      [0.11, 0.13, 0.14, 0.15, 0.16, 0.17, 0.18, 0.20, 0.22],
      [0.02, 0.05, 0.06, 0.08, 0.09, 0.10, 0.11, 0.12, 0.15]
    ],
    "quantile_levels": [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
  }
}
```

| 字段 | 说明 |
|------|------|
| `forecast` | 点预测（中位数）结果，长度 = `horizon` |
| `quantiles` | 分位数预测，形状 `[horizon, num_quantiles]`；`quantiles[i][j]` 表示第 i 步在第 j 个分位数下的预测值 |
| `quantile_levels` | 分位数水平列表 |

### `POST /{model}/predict_batch` — 批量预测

**请求体：**

```json
{
  "series_list": [
    [0.1, 0.3, 0.5, 0.7, 0.9],
    [0.9, 0.7, 0.5, 0.3, 0.1]
  ],
  "horizon": 12,
  "return_quantiles": true
}
```

**响应：**

```json
{
  "model": "timesfm-3.0",
  "results": [
    { "forecast": [...], "quantiles": [...], "quantile_levels": [...] },
    { "forecast": [...], "quantiles": [...], "quantile_levels": [...] }
  ]
}
```

### 各模型分位数说明

| 模型 | 分位数 | 数量 | 最大预测长度 |
|------|--------|------|-------------|
| TimesFM 3.0 (PyTorch/MLX) | 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9 | 9 | 1024 |
| TimesFM 2.5 | 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9 | 9 | 128 |
| Chronos-2 | 0.01, 0.05, 0.1, 0.15, ..., 0.9, 0.95, 0.99 | 21 | 1024 |

## 调用示例

### cURL

```bash
curl -X POST http://localhost:8000/timesfm3-mlx/predict \
  -H "Content-Type: application/json" \
  -d '{
    "series": [0.1, 0.3, 0.5, 0.7, 0.9, 0.8, 0.6, 0.4, 0.2, 0.1],
    "horizon": 12,
    "return_quantiles": true
  }'
```

### Python (httpx)

```python
import httpx

data = {
    "series": [0.1, 0.3, 0.5, 0.7, 0.9, 0.8, 0.6, 0.4, 0.2],
    "horizon": 12,
    "return_quantiles": True,
}
resp = httpx.post("http://localhost:8000/timesfm3-mlx/predict", json=data)
result = resp.json()
print(result["result"]["forecast"])
```

### Python (requests)

```python
import requests

resp = requests.post(
    "http://localhost:8000/chronos2/predict",
    json={
        "series": [1.0, 2.0, 3.0, 2.5, 1.5],
        "horizon": 6,
        "quantile_levels": [0.1, 0.5, 0.9],
    },
)
print(resp.json())
```

## 模型权重路径

默认从以下路径加载模型，可通过环境变量覆盖：

| 模型 | 环境变量 | 默认路径 |
|------|---------|---------|
| TimesFM 3.0 | `TIMESFM3_CKPT` | `checkpoints/timesfm-3.0-pytorch` |
| TimesFM 2.5 | `TIMESFM25_CKPT` | `checkpoints/timesfm-2.5-200m-transformers` |
| Chronos-2 | `CHRONOS2_CKPT` | `checkpoints/chronos-2` |

## 文件结构

```
servers/
├── __init__.py        # Python 包标识
├── main.py            # 统一服务入口（uvicorn 启动点）
├── tsfm.py            # TimesFM 3.0 (PyTorch/CPU) 服务
├── tsfm3_mlx.py       # TimesFM 3.0 (MLX/Apple GPU) 服务
├── tsfm25.py          # TimesFM 2.5 (200M) 服务
└── chronos2.py        # Chronos-2 服务
```
