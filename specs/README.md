# Specifications & Milestone Roadmaps (`specs/`)

本目录管理 `repo2video` 各里程碑版本的架构设计演进（`design.md`）与可执行任务清单（`tasks.md`）。

- **Active Spec**: [specs/v1.2/tasks.md](v1.2/tasks.md)
- **Task Planning Convention**: [.agents/skills/plan-tasks/SKILL.md](../.agents/skills/plan-tasks/SKILL.md)（新建、拆分或审计 `specs/<ver>/` 时按需加载）

## 版本台账

| 版本目录 | 状态 | 任务清单 (`tasks.md`) | 设计与排雷 (`design.md`) | 里程碑范围 |
|---|---|---|---|---|
| `v1.2` | `Active` | [v1.2/tasks.md](v1.2/tasks.md) | [v1.2/design.md](v1.2/design.md) | `M6`–`M9`：Token 成本可观测性、S2 上下文工程、Gate A/B 根治闭环、端到端性能砍半、MCP Server 与跨语种 Benchmark |
| `mvp-v1` | `Completed (Frozen)` | [mvp-v1/tasks.md](mvp-v1/tasks.md) | — | `M0`–`M5`：安全围栏、验真事实库、采样级音频时间轴、两层 Storyboard DSL、双闸门自愈与静态可审计 Showroom（24/24 已闭环） |

## 维护守则

1. **单一活跃入口**：`AGENTS.md` 与 `ai-workflow/` 统一通过本文件的 `Active Spec` 定位当前进度主记录（由 `tests/test_ai_workflow_sync.py` 自动守护）。
2. **职责分离**：方案背景、根因排查与备选取舍写进 `<ver>/design.md`；`<ver>/tasks.md` 仅保留纯目标态原子任务（手写文件 ≤5 个、标明 `Track / Redlines / Verify / Depends on`、分离 `Offline Gate` 与 `Live Gate`）。
