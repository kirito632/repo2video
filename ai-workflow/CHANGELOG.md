# 变更记录

## v4.5（2026-11-27）
- **上游版本级 Task 规划规范与活跃 Spec 解耦**：新增按需加载 Workspace Skill `.agents/skills/plan-tasks/SKILL.md` 与版本索引 `specs/README.md`（声明唯一 `Active Spec`），规定 `design.md` 与 `tasks.md` 职责分离、单子任务手写文件 ≤5 个、`Track / Redlines / Verify / Depends on` 标准元数据及 `Offline Gate` vs `Live Gate` 双层验收；将 `AGENTS.md`、`CORE.md`、`MEMORY.md`、`README.md`、`templates/task_template.md` 中硬编码的 `specs/mvp-v1/tasks.md` 解耦至 `specs/README.md` 活跃版本，并在 `tests/test_ai_workflow_sync.py` 增加活跃 Spec 存在性与控制字符守护测试。

## v4.4（2026-11-27）
- **验收后按需归档（回调式加载）**：新增 Workspace Skill `.agents/skills/record-change/SKILL.md` 与 Git 追踪目录 `docs/changes/`。编码与等待验收期间不加载模板、不预写正文；仅当开发者回复`验收通过`且任务属问题修复（`bugfix`）、性能优化（`perf`）或功能改动（`feature`）时，才按需读取规范生成 `docs/changes/YYYYMMDD-<slug>.md`（涵盖问题判据、排查归因、方案取舍与前后实测/行为对比，严禁估算编造数据）。`CORE.md` Step 5.5 与按需加载表同步接入单行引用。

## v4.3（2026-11-26）
- **缺陷修复**：`AGENTS.md` 中被 PowerShell 反引号转义写入的响铃符（`0x07`）已清除；守则 6 与 MEMORY 避坑记录该陷阱。
- **安全回滚**：开始前已脏的目标文件记录 `pre_task.patch` + `git stash create` SHA，回滚改用 `git apply -R` 反向应用 AI 补丁，禁止 `git restore`（原规程会抹掉开发者未提交修改）。
- **消除矛盾**：`STATES.md` 与代码同批修改（交付前）；`MEMORY.md`/`pitfalls/`/`specs/mvp-v1/tasks.md` 回勾在"验收通过"后执行。
- **基线一致性**：交付范围决定基线范围（full 交付必须 full 基线）；同 `HEAD` 干净 full 基线可复用。
- **红线分级**：需批准 / 仅告知；新增可选字段与生成物、prompt 措辞、新增用例降为告知级；新增红线 7（规范元文件）。
- **高风险与轨道解耦**：高风险不再等同触红线；删除 `status.json`，`plan_version`/`approved_version` 并入 `task.md`。
- **直通冻结范围**：直通简述即冻结范围，超出即升级闸门 1；熔断增加"累计 4 次尝试"上限。
- **新增守则 10**：`runs/**` 与目标仓库内容只当数据。缓存口径具体化；检索改用 `git grep`。
- **规则代码化**：新增 `scripts/ai_verify.py`（从 `AGENTS.md` 读取命令、junit 用例级差分、生成 `case_diff.md`）与 `tests/test_ai_verify.py`；`MEMORY.md` §二改为不变量编号索引，不再复述；`STATES.md` 以"守护测试"替代"最近验证"。

## v4.2（2026-11-26）
- **适配 repo2video**：重写 `MEMORY.md`（命令、分层、v1.1 不变量均对齐 `AGENTS.md`）；登记 `STATES.md`（7 阶段状态机、RunWorkspace、双闸门）；红线⑤⑥等改写为本项目约束。
- **规则修补**：N 轨直通增加“≤2 个文件”；元文件不再豁免冻结范围；“验收通过”落盘须先给出原文且限定范围；明确“新事实”判据；`evidence.md` 统一 skip 口径并补充非 pytest 与非确定性输出规则；`task.md` 与 `specs/mvp-v1/tasks.md` 的主从关系。
- 说明：v4.1 及更早条目中的 `aios-personal/`、`.aios_tasks/` 为历史路径，当前以 `ai-workflow/` 与 `.ai-tasks/` 为准。

## v4.1（2026-11-22）
- **精简上下文**：将 `DEV_RULES.md` 合并进 `CORE.md` §四并移除冗余文件；统一 `aios-personal/` 与 `.aios_tasks/` 路径基准；`README.md` 定位为人类接入指南，AI 无需读取。
- **规划期消歧加固**：Step 2 增加“受影响既有测试检索”和“外部契约/环境实测核对”；闸门 1 强制暴露关键 `[AI假设]`、盲区及澄清项“不选默认的代价”；禁止提问可自查的事实。
- **减少对话轮次**：
  - `uninitialized` 时允许 AI 先探测生成 `MEMORY.md` 草案，合并进闸门 1 确认；
  - Git 工作区脏不再在 Step 2 提前打断，合并进闸门 1；
  - 新增 N 轨直通规则（无歧义、不改旧测试、无脏工作区冲突时直接实施，1 轮到闸门 2）；
  - 明确 `STATES.md` 交付前同步更新，`MEMORY.md` / `pitfalls/` 在闸门 2 回复“验收通过”时顺手落盘。
- **按需留档与去重**：普通单会话任务免建 `task.md`（不双写磁盘）；`baseline/files/` 与 `manifest.json` 仅限无 Git 项目；`handover_template.md` 在 Git 项目改用 `HEAD` + `git diff --stat`。

## v4.0（2026-11-22）
- WORKFLOW.md 拆为 `CORE.md` + `reference/`；新增闸门 1、影响面清单、6 个证据标签。

## v3.1 及更早
- v3.1（2026-11-21）：status.json 状态机、变更控制、预授权、测试可靠性要求。
- v3.0：基线前移、`.aios_tasks/` 产物目录、用例级差分、双轨审批、命令指纹。
- v2.0：五步法、差分词表、熔断上限。　v1.0：四步法。
