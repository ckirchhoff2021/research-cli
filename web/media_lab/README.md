# ✦ Media Lab · 本地多媒体与智能实验室

单入口统一工作台，聚合项目内的 6 大核心模块（无需分别开启多个终端和端口）：

1. **🎨 图像工坊（Image Studio）**：文生图 / 图生图 / 风格迁移 / 类 PS 编辑
2. **📖 绘本工坊（Picture Book Studio）**：AI 故事分页 / 角色与画风锁定 / 单页带反馈重绘 / 翻页阅读 / MD & HTML 导出
3. **🎬 短剧工坊（Drama Studio）**：创意 → 剧本 → 角色 → 分镜 → 配音 → 成片
4. **🎙 播客工坊（Podcast Studio）**：多主播脚本 / 348 款音色 / 长文本拼接
5. **📈 时序预测（TimesFM Studio）**：内置本地 `servers/` 进程托管，一键启停 `timesfm3-mlx` (Apple GPU) / `tsfm25` / `chronos2`
6. **🗂 作品资产库（Asset Hub）**：统一检索 `outputs/`，支持一键转发素材到图像工坊 / 绘本参考图库、Finder 定位

## 启动方式

```bash
# 1. 统一 Web 工作台模式（默认 http://127.0.0.1:8888）
bash web/media_lab/run_lab.sh

# 2. 桌面应用窗口模式（优先 pywebview 原生窗口，否则自动回退 Chrome App 独立窗口）
bash web/media_lab/run_lab.sh --desktop

# 可选：安装 pywebview 获得纯原生 macOS 桌面窗口
uv pip install pywebview
```
