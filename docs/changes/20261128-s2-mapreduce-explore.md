# 实现 S2 Map-Reduce 分治探索（目录均衡分片与并发子 Agent）

- **日期**：2026-11-28
- **类型**：`feature`
- **关联任务**：`specs/v1.2/tasks.md#6.1`
- **涉及模块/文件**：`repo2video/stages/s2_mapreduce.py`、`repo2video/stages/s2_explore_facts.py`、`repo2video/orchestrator/state_machine.py`、`repo2video/cli/__init__.py`、`tests/test_s2_explore_facts.py`、`ai-workflow/STATES.md`
- **标签**：`#s2` `#mapreduce` `#concurrency` `#tracing`

## 1. 问题 / 需求背景
- **目标**：在中大型仓库（文件数 `>= 60`）上避免单 Agent 多轮探索导致的上下文膨胀与注意力稀释，通过分治子 Agent 隔离上下文并并发提取可验真事实。
- **必要性**：既有全局 `FactSubmissionBatch(4..20)` 与 `FactStore(4..25)` 上下界直接套用到单目录分片时会产生冲突（小子目录不足 4 条会误报失败，4 路合并又会超过 25 条上限），需要专用局部契约与宿主确定性归并机制。

## 2. 现状与约束分析
- **现状**：`S2_EXPLORE_FACTS` 原先仅支持单轮串行工具循环。
- **核心约束**：
  1. 单一顶层目录（如 `src/`）占仓库文件 `> 60%` 时，按顶层目录切分会导致负载严重倾斜，必须自动下钻二级子目录均衡聚类为 2–4 个分片。
  2. 并发子 Agent 共享同一 `TraceWriter` 时，必须通过 `parent_id` 与 `update_head=False` 挂载分治子树，避免多线程竞争覆盖主链 `head_id`。
  3. 局部子分片失败不应导致整阶段直接崩溃（只要归并有效事实 `>= 4` 即放行），但 `OperationCancelledError` 必须继续上抛。

## 3. 解决方案与设计依据
- **核心改动思路**：
  1. **专用局部契约与分片规划**（`repo2video/stages/s2_mapreduce.py`）：定义 `SubAgentFactBatch(module_summary, drafts: 1..8)`；`plan_repo_shards` 在单一顶层目录占比 `> 0.60` 时展开二级目录，按文件数贪心均衡聚合成 2–4 个只读分片。
  2. **并发探索与子树追踪**：`run_s2_mapreduce_explore` 经 `run_bounded_parallel` 并发执行 `_run_shard_explorer`，以 `s2_mapreduce_started -> s2_shard_started -> llm_call / tool_call / s2_shard_completed|s2_shard_failed` 挂载 `parent_id` 分治树。
  3. **宿主确定性验真与优先级归并**：宿主统一调用 `compile_verified_fact` 验真，容忍局部失败（有效事实 `>= 4` 即放行），按 `(posix_path, start_line, end_line)` 去重并按 `source_code > benchmark > test_case > config > documentation > external_claim` 排序截断至 `<= 25` 条。
  4. **模式路由与指纹**：`s2_explore_facts.py`、`state_machine.py` 与 `cli/__init__.py` 接入 `--s2-mode {auto,single,mapreduce}`（`auto` 在 `scanned_file_count >= 60` 触发 `mapreduce`），并将 `s2_mode` 与 `effective_s2_mode` 写入 `StageFingerprint.config_hash`。
- **备选方案与取舍（Why Not）**：未在子 Agent 内启用二次上下文压缩（分片粒度已小且上限 12 步），将上下文隔离边界保持在分片级以降低复杂度；未修改 `FactStore` 既有结构，保持下游 `S3–S7` 100% 兼容。
- **兼容性与不变量核对**：遵循不变量 #1（宿主切片验真）、#5（指纹隔离）与 #7（离线确定性单测）；同步更新 `ai-workflow/STATES.md`。

## 4. 前后效果与数据对比
| 维度 / 指标 | 改动前 (Before) | 改动后 (After) | 数据来源 / 验证条件 |
|---|---|---|---|
| 大仓探索策略 | 仅单 Agent 串行探索 | `>= 60` 文件自动 2–4 路分片并发 | `tests/test_s2_explore_facts.py::test_s2_mapreduce_sharding_multi_top_dirs_and_src_drilldown` |
| 归并上限与去重 | 无多路归并 | `(path, start, end)` 去重 + 证据等级排序截断 `<= 25` | `tests/test_s2_explore_facts.py::test_s2_mapreduce_deterministic_merge_dedup_and_cap_25` |
| 容错与 Trace 结构 | 单点失败即终止 | 容忍局部失败（`>= 4` 放行）+ `parent_id` 树 | `tests/test_s2_explore_facts.py::test_s2_mapreduce_partial_failure_tolerance_auto_threshold_and_trace_tree` |

## 5. 验证证据与防回归
- **守护测试**：`tests/test_s2_explore_facts.py`（新增 3 个 Map-Reduce 离线用例）、`tests/test_ai_workflow_sync.py`
- **交付验证**：`scripts/ai_verify.py delivery --task task-6-1 --scope full` -> `OK`（`pytest` 72 cases 全过，`ruff`、`mypy`、`export_schemas`、3 套 `tsc`、2 套 `tsx` 全部 `PASS`）
- **衍生沉淀**：已同步更新 `ai-workflow/STATES.md`
