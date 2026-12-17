# `mas/` — 基于 DeepAgents 的多 Agent 协同系统

`mas`（Multi-Agent System）是面向 `research-cli` 的轻量级多 Agent 协作框架，基于仓库已安装的 `deepagents`（LangGraph 编排）构建。它采用 **Supervisor（总控）+ Specialist SubAgents（专家子代理）+ Shared Blackboard（共享黑板）** 架构，直接复用根目录 `.env` 配置、`LocalShellBackend` 与 `outputs/mas/` 产物归档规范。

---

## 一、技术实现方案

### 1. 整体架构

```mermaid
flowchart TB
    USER["用户输入 / 复杂任务"] --> SUP["Supervisor (mas_supervisor)<br/>任务拆解 · 并行/串行委派 · 汇总交付"]

    SUP -- "task(subagent_type='researcher')" --> RES["researcher（只读，无 Shell）<br/>Tavily 联网调研 + 本地资料检索"]
    SUP -- "task(subagent_type='coder')" --> COD["coder（工作区读写 + Shell）<br/>代码分析 · 脚本编写 · 测试验证"]
    SUP -- "task(subagent_type='writer')" --> WRI["writer（工作区读写 + 归档）<br/>素材整合 · 撰写 Markdown 报告"]
    SUP -- "task(subagent_type='reviewer')" --> REV["reviewer（只读，无 Shell）<br/>独立质检 · PASS / NEEDS_REVISION"]
    SUP -. "可选 CompiledSubAgent" .-> QA["qa_checklist（自定义 LangGraph）<br/>零 Token 确定性结构质检"]

    RES <--> BOARD["共享黑板<br/>outputs/mas/board/"]
    COD <--> BOARD
    WRI <--> BOARD
    REV <--> BOARD
    WRI --> OUT["最终交付物<br/>outputs/mas/"]
```

### 2. 核心设计机制

#### （1）Supervisor 自动任务委派（`deepagents` 原生 `task` 工具）
- 通过 `create_deep_agent(..., subagents=[...])` 注册子 Agent 后，`deepagents` 会自动向总控 `mas_supervisor` 注入 `task(subagent_type, description)` 工具。
- 总控根据 `SUPERVISOR_SYSTEM_PROMPT` 拆解复杂需求：
  - **并行协作**：互不依赖的子任务（如“联网查资料”与“分析本地代码”）会在同一轮中发出多个 `task` 工具调用并发执行。
  - **串行接力**：下游专家（`writer`、`reviewer`）按顺序消费上游产出，形成「调研/实现 → 撰写 → 审校 → 修订」闭环。

#### （2）上下文隔离 + 共享黑板（Shared Blackboard）
- `deepagents` 的子 Agent 默认运行在 `mode="isolated"` 隔离模式，仅接收总控传入的 `description`，避免冗长对话历史污染子 Agent 上下文并降低 Token 消耗。
- 为解决跨专家之间大段结构化数据交接问题，[tools.py](file:///Users/chenxiang/Downloads/Git/research-cli/mas/tools.py) 提供了基于文件系统的共享黑板工具：
  - `shared_board_write(note_key, content, author)`：写入带作者与时间戳元信息的 Markdown 笔记到 `outputs/mas/board/`。
  - `shared_board_read(note_key)` / `shared_board_list()`：下游专家按需读取或列举黑板笔记。
  - 所有文件名均经过正则清洗（`_safe_filename`），防止路径穿越。

#### （3）最小权限隔离（Tool-Level Sandboxing）
- `LocalShellBackend` 具备命令执行能力，在 `deepagents` 中不直接支持路径级 `FilesystemPermission` 与 `execute` 并存。
- 因此在 [subagents.py](file:///Users/chenxiang/Downloads/Git/research-cli/mas/subagents.py) 中，对只读角色（`researcher`、`reviewer`）显式注入定制化的 `FilesystemMiddleware`：
  ```python
  FilesystemMiddleware(
      backend=readonly_backend,
      tools=["ls", "read_file", "glob", "grep"],
  )
  ```
  在工具注册层面彻底移除 `write_file`、`edit_file`、`delete` 与 `execute`，确保只读专家不会意外修改代码或执行命令；而 `coder` 保留完整工作区读写与 Shell 执行能力。

#### （4）双范式子 Agent：`SubAgent` 与 `CompiledSubAgent`
- **声明式 `SubAgent`**：适合常规 LLM 驱动的专家角色，只需声明 `name`、`description`、`system_prompt`、`model`、`tools`、`middleware` 即可自动装配。
- **自定义 `CompiledSubAgent`**：[subagents.py](file:///Users/chenxiang/Downloads/Git/research-cli/mas/subagents.py) 内置了 `build_compiled_qa_subagent()`（`qa_checklist`），展示如何将任意自定义 LangGraph `StateGraph`（状态包含 `messages` 键）接入 `deepagents`，实现零 Token 消耗的确定性结构质检（长度、标题层级、列表结构）。

#### （5）分级模型路由与本地 MLX 兼容
- [config.py](file:///Users/chenxiang/Downloads/Git/research-cli/mas/config.py) 中的 `build_chat_model(tier)` 支持三级模型配置：
  - `brain`（`BRAIN_*`）：用于总控 `Supervisor`、`coder`、`writer`。
  - `lite` / `small`（`LITE_*` / `SMALL_*`）：用于 `researcher`、`reviewer`，未配置时自动平滑回退到 `BRAIN_*`。
  - **本地推理模式**：传入 `--local-url`（例如 `http://127.0.0.1:8080/v1`）即可无缝切换至 Apple Silicon 本地 `Qwen3.5` MLX 服务。

#### （6）多轮状态持久化与产物归档
- [orchestrator.py](file:///Users/chenxiang/Downloads/Git/research-cli/mas/orchestrator.py) 默认挂载 LangGraph `MemorySaver`，支持通过 `thread_id` 在多轮交互中保留完整上下文（也可替换为 `SqliteSaver` 实现落盘持久化）。
- 最终交付物通过 `save_mas_report` 统一归档至 `outputs/mas/`，遵循项目根目录产物归置规范。

---

### 3. 模块清单

| 文件 | 核心职责 |
|---|---|
| `mas/__init__.py` | 对外统一导出 `MASConfig`、`build_chat_model`、`build_default_subagents`、`build_compiled_qa_subagent`、`create_mas_agent` |
| `mas/config.py` | 环境变量加载、分级 LLM 工厂、本地 OpenAI 兼容服务配置 |
| `mas/tools.py` | `web_search`（安全封装 Tavily）、共享黑板工具组、产物归档工具 `save_mas_report` |
| `mas/subagents.py` | 4 个默认声明式专家（`researcher`/`coder`/`writer`/`reviewer`）+ 1 个 `CompiledSubAgent` 示例（`qa_checklist`） |
| `mas/orchestrator.py` | `SUPERVISOR_SYSTEM_PROMPT` 与 `create_mas_agent()` 图编译入口 |
| `mas/run.py` & `mas/__main__.py` | Rich 终端 CLI，支持单次执行、实时流式追踪、多轮 REPL、角色表查看与离线 `--dry-run` |
| `tests/test_mas.py` | 离线单元测试（含黑板读写、路径清洗、角色权限校验、Supervisor→SubAgent 委派端到端测试） |

---

## 二、使用说明

### 1. 前置准备

1. 确认已安装主虚拟环境 `.venv`（项目已内置 `deepagents`、`langgraph`、`langchain-openai`、`rich`）。
2. 在仓库根目录 `.env` 中配置 LLM 参数（参考 `.env.example`）：
   ```env
   # 必填：主控与默认模型
   BRAIN_API_KEY=your_api_key
   BRAIN_API_URL=https://your-openai-compatible-endpoint/v1
   BRAIN_MODEL_NAME=your_model_name

   # 可选：轻量模型（供 researcher / reviewer 使用，不填则自动复用 BRAIN_*）
   LITE_API_KEY=
   LITE_API_URL=
   LITE_MODEL_NAME=

   # 可选：联网搜索（不填时 web_search 会优雅降级提示）
   TAVILY_API_KEY=
   ```

### 2. CLI 命令行用法

所有命令请在仓库根目录 `/Users/chenxiang/Downloads/Git/research-cli` 下使用 `.venv/bin/python` 运行：

```bash
# 1. 查看所有已注册的子 Agent 角色、类型与权限
.venv/bin/python -m mas --list-agents --include-compiled-qa

# 2. 离线校验配置与图编译（不发起任何 LLM 请求，不消耗 Token）
.venv/bin/python -m mas --dry-run --include-compiled-qa

# 3. 执行单次多 Agent 协同任务（汇总展示完整委派树）
.venv/bin/python -m mas --task "分析本仓库 servers/ 目录的微服务架构，输出简明评审报告并保存到 outputs/mas/"

# 4. 流式模式：实时打印 Supervisor 委派了哪个子 Agent 及其返回结果
.venv/bin/python -m mas --stream --task "对比 TimesFM 3.0 与 Chronos-2 的优缺点，并归档对比报告"

# 5. 多轮交互 REPL 模式（支持同一 thread_id 上下文记忆，输入 exit 退出）
.venv/bin/python -m mas --interactive --stream --thread-id my-session-01

# 6. 启用确定性结构质检子 Agent（CompiledSubAgent）
.venv/bin/python -m mas --stream --include-compiled-qa --task "撰写一份多 Agent 改造方案并用 qa_checklist 校验格式"

# 7. 关闭分级模型，强制所有子 Agent 统一使用 BRAIN_*
.venv/bin/python -m mas --no-tiered-models --task "检查 agent.py 的代码结构"

# 8. 对接本地 Apple Silicon MLX Qwen3.5 服务
.venv/bin/python -m mas \
  --local-url http://127.0.0.1:8080/v1 \
  --local-model qwen3.5 \
  --stream \
  --task "梳理 mas/ 目录下的模块依赖关系"
```

#### CLI 参数速查

| 参数 | 说明 |
|---|---|
| `--task`, `-t` | 单次执行的任务提示词 |
| `--interactive`, `-i` | 进入多轮交互 REPL 模式 |
| `--stream`, `-s` | 实时流式输出委派与工具调用过程 |
| `--thread-id` | 指定会话线程 ID，用于多轮状态记忆 |
| `--list-agents` | 打印子 Agent 角色清单并退出 |
| `--dry-run` | 使用假模型离线编译检查图结构，不消耗 API |
| `--include-compiled-qa` | 额外注册 `qa_checklist`（`CompiledSubAgent` 示例） |
| `--no-tiered-models` | 禁用 `LITE_*` 分级路由，统一使用 `BRAIN_*` |
| `--local-url` / `--local-model` | 指定本地 OpenAI 兼容推理服务地址与模型名 |

### 3. Python 代码集成

#### 方式 A：独立调用 `mas` 编排器

```python
from langchain_core.messages import HumanMessage
from mas import MASConfig, create_mas_agent

cfg = MASConfig(include_compiled_qa=True)
mas_agent = create_mas_agent(config=cfg)

result = mas_agent.invoke(
    {"messages": [HumanMessage(content="调研本地 MLX 推理优化方案并输出报告")]},
    config={"configurable": {"thread_id": "demo-001"}},
)
print(result["messages"][-1].content)
```

#### 方式 B：一键接入现有根目录 `agent.py`

根目录 [agent.py](file:///Users/chenxiang/Downloads/Git/research-cli/agent.py) 已使用 `create_deep_agent`，只需将 `subagents=[]` 替换为 `build_default_subagents()`：

```python
from mas.subagents import build_default_subagents

agent = create_deep_agent(
    model=model,
    memory=["./memory/AGENTS.md"],
    skills=["./skills/"],
    tools=custom_tools,
    subagents=build_default_subagents(),  # 接入多 Agent 团队
    backend=LocalShellBackend(root_dir=base_dir, virtual_mode=False, inherit_env=True),
)
```

#### 方式 C：自定义扩展新的专家子 Agent

```python
from deepagents import SubAgent
from mas import build_chat_model, build_default_subagents, create_mas_agent

translator: SubAgent = {
    "name": "translator",
    "description": "专业中英技术文档翻译专家，负责术语准确、流畅的双语翻译。",
    "system_prompt": "你是技术翻译专家，保留专有名词与代码块格式，准确翻译技术文档。",
    "model": build_chat_model("lite", temperature=0.2),
    "tools": [],
}

subagents = [*build_default_subagents(), translator]
agent = create_mas_agent(subagents=subagents)
```

### 4. 运行单元测试

```bash
.venv/bin/pytest -v tests/test_mas.py
```

测试完全离线运行（不依赖外部 API 或网络），会依次验证：
1. 共享黑板读写与列表功能；
2. 产物归档路径安全清洗；
3. 默认 4 个子 Agent 角色与只读权限配置；
4. `qa_checklist`（`CompiledSubAgent`）确定性结构质检；
5. Supervisor 通过 `task` 工具委派 `qa_checklist` 的端到端执行闭环；
6. CLI `--list-agents` 与 `--dry-run`。
