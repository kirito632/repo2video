---
name: plan-tasks
description: >-
  Plans, splits, audits, or refactors version-level engineering specs and task
  checklists under specs/<version>/ (design.md + tasks.md). Load ONLY when
  creating a new milestone roadmap, auditing existing specs/<version>/tasks.md
  for granularity, redlines, or code alignment, or splitting oversized tasks.
  Do NOT load during routine single-task implementation.
---

# 版本级 Spec 与 Task 清单规划规范 (Plan Tasks)

本 Skill 规范 **`specs/<version>/` 里程碑级需求拆解与任务清单编写**，补齐「版本规划期 → 单任务执行期 → 验收归档期」三段式闭环的上游入口。日常编码期间**不加载**，仅在新建版本计划、审计既有 `tasks.md` 或拆解复杂里程碑时按需读取。

## 1. 体系分工与单一事实源

| 层级 | 载体路径 | 职责边界 | 生命周期 |
|---|---|---|---|
| **活跃版本索引** | `specs/README.md` | 声明唯一当前活跃 `Active Spec` 与历史冻结版本台账 | 随大版本切换更新（Git 追踪） |
| **版本设计文档** | `specs/<ver>/design.md` | 问题背景、代码级根因分析、备选方案取舍（Why Not）、跨模块排雷推演 | 规划期编写，重大方案演进时补充（Git 追踪） |
| **版本任务清单** | `specs/<ver>/tasks.md` | 纯目标态执行 Checklist（原子边界、元数据、双层验收门禁、完成勾选） | 随子任务验收逐项回勾，完结后冻结（Git 追踪） |
| **单任务运行卡** | `.ai-tasks/<id>/task.md` | 单次对话闸门 1 调查快照、基线、澄清与冻结文件清单（引用 `tasks.md` 编号） | 单任务临时状态（已 gitignore） |
| **验收改动归档** | `docs/changes/YYYYMMDD-<slug>.md` | 验收通过后记录真实排查链路与实测前后对比数据（见 `record-change` Skill） | 验收通过后落盘（Git 追踪） |

## 2. 规划前必做的代码对齐调查（禁止凭空拆任务）

落笔编写或修订 `specs/<ver>/tasks.md` 前，必须对照真实代码核验以下 5 项约束：

1. **单向分层合规**：拟新增模块必须落在 `infra -> contracts -> tts -> stages -> orchestrator -> evals -> cli` 既有 7 层内（受 `tests/test_layering.py` 与 Ruff `TID251` 强约束），严禁未核对分层检查器就随意新建顶层子包。
2. **契约与缓存指纹影响**：
   - 修改 `repo2video/contracts/**` 时，必须识别属「向后兼容可选字段（告知级）」还是「破坏性变更（红线 #2）」，并把 `scripts/export_schemas.py` 生成物与下游 TS 消费组件（`remotion-studio`、`showroom-web`）纳入计划；
   - 改变任一阶段产物结构或行为语义时，必须明确递增对应 `S*_STAGE_VERSION` 或更新 `StageFingerprint.config_hash`，并检查 `ai-workflow/STATES.md` 是否需同步。
3. **并发、子进程与安全边界**：
   - 多线程并发必须核对 `ContextVar`（如 `CancellationToken`）传播与共享组件（如 `TraceWriter`、`LLMClient`）线程锁；
   - 新增外部命令或服务入口（CLI / MCP）必须核对 `run_managed_command(scrub_secrets=True)`、路径白名单围栏与 `<untrusted_repo_data>` 隔离。
4. **验证链路可达性**：检查新增测试（尤其是前端 `tsx --test` 或新 CLI）是否已被 `AGENTS.md` 的 `Verification Commands` 覆盖；若未覆盖，须安排子任务接入主验证链。
5. **跨阶段资源耦合**：跨阶段复用缓存/构建产物（如 S4 音频 → S6 校验 → S7 渲染）时，必须核对静态资源注入时机与单阶段 `--from-stage` 回退路径。

## 3. 子任务编写 6 条硬约束

1. **设计推演与执行指令彻底分离**：
   - `tasks.md` **只写最终确定的目标态与边界约束**，严禁堆叠 `> [设计修正] 原方案问题 → 改为……` 等历史纠偏过程；所有根因分析与方案对比一律放入同目录 `design.md` 并用相对链接指向。
2. **控制爆炸半径（≤ 5 个手写文件）**：
   - 单个叶子子任务修改/新增的**手写源文件原则上不超过 5 个**（`export_schemas.py` 导出的 Schema/TS 生成物、`uv.lock`/`pnpm-lock.yaml` 与纯文档同步单列说明，不计入手写配额）；
   - 若一项能力同时涉及「底层基础设施/破坏性契约改造」与「多组件业务消费」，必须拆分为前后有序的两个子任务，确保每步可独立通过 `ai_verify.py` 验证与安全回滚。
3. **重机制不变量，禁锁死未经实测的魔法常数**：
   - 在 `Spec` 与验收条件中规定**机制不变量与方向性业务指标**（如“Uncached Prompt 下降且验真事实召回不降”），禁止将未经真实 Ablation 验证的启发式阈值（如具体字符数 `24k`）写死为硬性验收标准。
4. **对齐 `ai-workflow` 元数据**：
   - 每个叶子任务必须显式声明：`Track`（`N` 或 `R`）、`Redlines`（命中的 `CORE.md` §三红线编号 `#1`–`#7`，无则写 `none`）、`Verify`（`smoke` 或 `full`）以及 `Depends on`（前置子任务编号，无则写 `none`）。
5. **严格分离 `Offline Gate` 与 `Live Gate`**：
   - **`Offline Gate`（必过门禁）**：零网络、零 API Key（遵守 `AGENTS.md` 不变量 #7），绑定确定性单测、类型检查或离线故障注入命令，作为单任务 `CORE.md` 闸门 2 的 `PASS` 判据；
   - **`Live Gate`（实测门禁，按需）**：涉及真实 LLM/VLM/TTS 调用、多模态评分或端到端耗时压测的目标，单独列在 `Live Gate` 行并注明归口节点（如“在本里程碑 Checkpoint 或 Benchmark 任务统一实测”），避免阻塞日常离线交付。
6. **里程碑收口 Checkpoint**：
   - 每个里程碑（或每 3–4 个强耦合子任务后）设置一个轻量 `Checkpoint` 项，集中执行全套静态门禁、离线回归套件与该阶段必要的 `Live Gate` 核验。

## 4. 标准 `specs/<ver>/tasks.md` 模板

```markdown
# Implementation Plan: repo2video <Version> (<Theme>)

> **Status**: `Active` | `Completed (Frozen)`
> **Design & Architecture Notes**: [design.md](design.md)
> **Predecessor**: [../<prev>/tasks.md](../<prev>/tasks.md)

## Goals & Traceability Index

- **G1 (<Short Title>)**: <一句话量化或机制目标，注明关联 AGENTS.md 不变量 #N>

---

## Tasks

- [ ] 1. <Milestone / Epic Title> (`M<X>`: `G1`)
  - [ ] 1.1 <动词开头的原子子任务标题>
    - Meta: `Track: R | Redlines: #2, #6 | Verify: full | Depends on: none`
    - Files: `repo2video/.../foo.py`, `tests/test_foo.py` (+ generated: `packages/schema/src/generated.ts`; sync: `ai-workflow/STATES.md`)
    - Spec:
      - <核心机制、契约边界与兼容性要求 1>
      - <核心机制、契约边界与兼容性要求 2>
    - Offline Gate: <零网络零 Key 的确定性单测 / 类型检查 / schema 校验条件>
    - Live Gate: <无则省略；有则写明实测指标与归口验证节点>

  - [ ] 1.2 Checkpoint — <里程碑全量门禁与实测收口说明>
```

## 5. 版本切换与完结规范

1. **新建版本计划时**：
   - 创建 `specs/<new_ver>/design.md` 与 `specs/<new_ver>/tasks.md`（顶部标 `Status: Active`）；
   - 将上一完结版本的 `tasks.md` 顶部标为 `Status: Completed (Frozen)`；
   - 更新 `specs/README.md` 中的 `Active Spec` 链接与版本台账表。
2. **执行演进偏离原描述时**：
   - 子任务验收通过并回勾 `[x]` 时，若实测方案相对原 `Spec` 有重要调优演进（如缓存策略调整），可在该任务末尾追加一行 `- Archive: [YYYYMMDD-slug.md](../../docs/changes/YYYYMMDD-slug.md)（简述实测落地口径）`，保持任务清单与工程事实一致。
3. **规范自检**：
   - 每次修改 `specs/` 后运行 `.venv\Scripts\pytest.exe tests/test_ai_workflow_sync.py`，确保活跃指针有效且全仓规范文档无控制字符。
