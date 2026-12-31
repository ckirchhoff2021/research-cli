# 关键环境配置
1. 本地skill路径:  `/Users/chenxiang/Downloads/Git/research-cli/skills`
2. 本地python执行环境: `/Users/chenxiang/Downloads/Git/research-cli/.venv`
3. 本地关键API Key配置信息: `/Users/chenxiang/Downloads/Git/research-cli/.env`
4. 所有生成的结果保存在: `/Users/chenxiang/Downloads/Git/research-cli/outputs`，保存的时候自动归置到不同的类别目录，当所在目录没有相应类别时，按已有的目录格式创建新的目录进行结果归置

# 工程约定与避坑指南
- **架构总览**：新增或修改模块前优先查阅 `docs/ARCHITECTURE.md`。
- **多虚拟环境隔离（严禁混装）**：
  - `.venv`：主 Agent、FastAPI/Streamlit、Web Studio、时序预测与 `pytest`。
  - `.venv-optiq`：Qwen3.5 MLX 推理、Embedding 服务与 `harness_rl` 强化学习训练。
  - `.venv-tts`：官方 `mlx-audio`（SenseVoiceSmall STT / Qwen3-TTS）。
  - `.venv-cosyvoice`：`mlx-audio-plus`（CosyVoice2 / CosyVoice3 声音克隆）。
  - `.venv-mflux`：本地离线图像生成（`mflux` + `Qwen-Image-2.1-mflux-q4`）。
- **测试规范**：使用 `.venv/bin/pytest -v` 运行核心测试（`pyproject.toml` 已通过 `testpaths` 与 `norecursedirs` 排除 `checkpoints/`）。
- **Skills 路由提示**：
  - 知识考据/HTML 精排图册用 `skills/picture-book`；故事/儿童读物 Markdown 绘本用 `skills/picture-book-creator`。
  - 云端图像生成/多图融合/图层拆分/局部改图用 `skills/image-generator`；本地离线 MLX 文生图与图生图用 `skills/local-image-generator`。
  - `skills/tech-reports-skills/` 为多技能合集目录（内含 6 个子技能），引用时需指向其子目录。