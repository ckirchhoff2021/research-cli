# Local Skills 体检报告

> 审计范围：`skills/`（17 个目录）与 `.agents/skills/`（6 个目录）

## 1. 现状概览
- `skills/` 中有 **16 个标准 Skill** 具备完整的 YAML frontmatter（`name` + `description`）。
- `.agents/skills/` 仅镜像了 6 个高频技能（`drama-video-creator`、`image-generator`、`qwen35-mlx-local`、`speech-generator`、`video-generator`、`zhihu`）。

## 2. 发现的 3 个关键问题与建议

| 优先级 | 问题项 | 现状说明 | 建议处理方式 |
|---|---|---|---|
| P1 | `skills/tech-reports-skills/` 嵌套层级过深 | 该目录无顶层 `SKILL.md`，内部嵌套了 6 个独立子技能（`architecture-design-doc`、`architecture-diagram`、`svg-diagram-verification`、`tech-report-writing`、`tech-research-report`、`zhihu`），扁平扫描无法自动发现。 | 如需全局自动触发，可将 6 个子目录平铺软链至 `skills/` 或 `.agents/skills/`。 |
| P2 | `picture-book` 与 `picture-book-creator` 触发词重叠 | 两者均声明触发“绘本/图文”，但前者偏重“考据+HTML精排知识图册”，后者偏重“故事改编+Markdown儿童绘本”。 | 已在 `AGENTS.md` 明确路由分工；后续可细化各自 `description` 的负向排除条件。 |
| P3 | `skills/` 与 `.agents/skills/` 同步偏差 | `zhihu` 仅存在于 `.agents/skills/`（源在 `skills/tech-reports-skills/zhihu`），其余 12 个 `skills/` 技能未镜像至 `.agents/skills/`。 | 按需维护同步脚本，只把希望 IDE/Agent 自动暴露的技能放入 `.agents/skills/` 以控管上下文长度。 |
