# 抽取跨线程取消并发器并重构 S6 批量检测与预打包复用

- **日期**：2026-11-28
- **类型**：`perf`
- **关联任务**：`specs/v1.2/tasks.md#4.1`
- **涉及模块/文件**：`repo2video/infra/concurrency.py`、`packages/remotion-studio/cli/verify-scenes.ts`、`repo2video/stages/s6_verify_repair.py`、`tests/test_s6_verify_repair.py`、`ai-workflow/STATES.md`
- **标签**：`#perf` `#concurrency` `#cancellation` `#s6` `#remotion`

## 1. 问题 / 需求背景
- **现象或目标**：`S6_VERIFY_REPAIR` 原按场景串行循环调用 `gate_a_runner.verify_scenes(..., [scene_id])`，每个场景在每轮尝试均独立触发 Webpack `bundleProject()` 与冷启 Chromium，且 Gate A/B 修复与 VLM 审查全为纯串行。
- **为何判定为问题 / 必要性**：违背 v1.2 `O4` 性能目标；同时 `CancellationToken` 存于 `ContextVar`，若直接用 `ThreadPoolExecutor` 并发会导致工作线程内 `is_cancelled()` 失效。

## 2. 排查过程与根因
- **排查链路**：审计 `repo2video/infra/cancellation.py`、`repo2video/stages/s6_verify_repair.py` 与 `packages/remotion-studio/cli/verify-scenes.ts`。
- **核心瓶颈**：
  1. `run_s6_verify_repair` 按单场景串行跑 Phase 1–3，全通过路径仍会触发 `N` 次（`N = len(scenes)`）`verify_scenes` 子进程与打包。
  2. `verify-scenes.ts` 无 `--serve-url` / `--bundle-cache-dir` 参数，每次调用无条件执行 `bundleProject()`。
  3. 缺少跨线程传播 `ContextVar` 取消令牌的统一有界并发封装。

## 3. 解决方案与设计依据
- **核心改动思路**：
  1. 新增 `repo2video/infra/concurrency.py::run_bounded_parallel()` 与 `OperationCancelledError`，派发前检查 `is_cancelled()`，并通过 `contextvars.copy_context().run` 将 `CancellationToken` 传播至工作线程，按输入顺序返回结果。
  2. 为 `verify-scenes.ts` 增加 `--serve-url` 与 `--bundle-cache-dir`，命中 `index.html` 时直接复用；`RemotionPlaywrightGateARunner` 自动传入 `.remotion_bundle` 缓存目录。
  3. 重构 `run_s6_verify_repair` 为「Attempt 0 全量 `scene_ids` 批量 Gate A → 失败子集经 `run_bounded_parallel(max_workers=4)` 并发 LLM/VLM 修复 → 仅变更子集批量复检 → 批量 `attempt_999` 保底降级」，按原始 `scene_id` 顺序归并账本。
- **备选方案与取舍（Why Not）**：放弃直接调用 `ThreadPoolExecutor.submit`，避免丢失 `ContextVar` 取消上下文；保持单线程按序校验 `validate_against_contracts` 与写入 `state.attempts`，规避共享状态竞态。
- **兼容性与不变量核对**：符合 `AGENTS.md` 不变量 #6、#7 及单向分层 `infra -> ... -> stages`；已同步更新 `ai-workflow/STATES.md`。

## 4. 前后效果与数据对比
| 维度 / 指标 | 改动前 (Before) | 改动后 (After) | 数据来源 / 验证条件 |
|---|---|---|---|
| 全通过路径 `verify_scenes` 调用 | 每场景 1 次（共 `N` 次） | 全量批量 1 次 | `tests/test_s6_verify_repair.py::test_s6_all_pass_calls_verify_scenes_once` |
| 工作线程取消传播 | 原生线程池不传播 `ContextVar` | `copy_context().run` 传播并中断 | `tests/test_s6_verify_repair.py::test_run_bounded_parallel_propagates_cancellation_and_preserves_order` |
| Webpack 打包复用 | 每次 CLI 调用必重新打包 | `--bundle-cache-dir` 命中即复用 | `packages/remotion-studio/cli/verify-scenes.ts` + `tsc` |

## 5. 验证证据与防回归
- **守护测试**：`tests/test_s6_verify_repair.py`、`tests/test_fault_injection_m3.py`、`repo2video eval --offline`（6/6 `passed`）
- **交付验证**：`full`（`.venv\Scripts\python.exe scripts/ai_verify.py delivery --task task-4-1 --scope full`，全部 9 项命令 `rc=0`，62 条 `pytest` 用例全部 `pass`）
- **衍生沉淀**：`ai-workflow/STATES.md` 已同步登记 `run_bounded_parallel` 与批量验证契约
