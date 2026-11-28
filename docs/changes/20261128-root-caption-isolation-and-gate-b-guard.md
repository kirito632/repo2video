# 隔离 Root 字幕叠层容器并加固 Gate B 补丁契约驳回

- **日期**：2026-11-28
- **类型**：`bugfix`
- **关联任务**：`specs/v1.2/tasks.md#4.4`（Live E2E 实测暴露）
- **涉及模块/文件**：`packages/remotion-studio/src/Root.tsx`、`repo2video/stages/s6_verify_repair.py`
- **标签**：`#bugfix` `#gate-a` `#gate-b` `#remotion` `#caption`

## 1. 问题 / 需求背景
- **现象或目标**：在 `DM-Code-Agent` 真实仓库（`dm_code_agent_v12_m7_live`）跑通 `S1 -> S6` 实测时发现两个问题：
  1. Gate A 连续报告 `caption` 与 `code_panel`、`callout`、`diagram_node` 发生 `sibling_overlap` 碰撞（如 `s03_callout` 底边在 `y=823px` 仍被字幕覆盖）；
  2. Gate B VLM 修复补丁丢失 `expected_visual_entities` 时，`s6_verify_repair.py` 直接抛出未捕获 `ValueError` 中断整条管线。
- **为何判定为问题 / 必要性**：违背 `AGENTS.md` 不变量 #3（字幕区与内容区严格隔离）与 #6（Gate B 异常不得绕过保底机制导致管线崩溃）。

## 2. 排查过程与根因
- **排查链路**：分析 `runs/dm_code_agent_v12_m7_live/trace.jsonl` 中的 `bbox` 坐标与异常栈，回溯 `Root.tsx` 与 `s6_verify_repair.py`。
- **根本原因**：
  1. `Root.tsx` 将 `<SyncedCaptionOverlay />` 放在 `<VideoCanvas>` 的 `children` 内（即 `y = 56..848px` 的内层内容容器），导致 `bottom: 56px` 相对 `848px` 上移至 `y <= 792px` 与内容区重叠；
  2. `s6_verify_repair.py` 仅对 Gate B 补丁的 Gate A 几何复检做了拒绝回退，未捕获 `candidate_dsl.validate_against_contracts()` 的 `ValueError`，且 `_patch_scene_for_gate_b` Prompt 未显式提醒保留 `expected_visual_entities`。

## 3. 解决方案与设计依据
- **核心改动思路**：
  1. 在 `Root.tsx` 中用 `1920x1080` `position: relative` 容器将 `<SyncedCaptionOverlay />` 移至 `<VideoCanvas>` 外层作为兄弟节点，使字幕严格锚定在 `y = 876..1024px`（`176px` 预留区内）。
  2. 在 `_patch_scene_for_gate_b` Prompt 补充保留 `expected_visual_entities / represented_entities` 约束，并在 `run_s6_verify_repair` Phase 2 捕获 `validate_against_contracts()` 的 `ValueError`，记录诊断后驳回该补丁并流转至 Phase 3 保底降级。
- **备选方案与取舍（Why Not）**：未通过修改 `SyncedCaptionOverlay` 的 `bottom` 负偏移补偿嵌套错位，选择在 `Root.tsx` 恢复正确 DOM 层级隔离，语义清晰且无 `overflow: hidden` 裁剪风险。
- **兼容性与不变量核对**：符合 `AGENTS.md` 不变量 #3、#6、#7。

## 4. 前后效果与数据对比
| 维度 / 指标 | 改动前 (Before) | 改动后 (After) | 数据来源 / 验证条件 |
|---|---|---|---|
| 字幕叠层位置 | 嵌套在 `VideoCanvas` 内，与内容区碰撞 | `1920x1080` 外层兄弟节点，Gate A 实测全场景通过 | `runs/dm_code_agent_v12_m7_live/trace.jsonl` |
| Gate B 补丁违反前置实体契约 | 抛出未捕获 `ValueError` 中断管线 | 捕获并驳回补丁，回退原场景流转保底降级 | `repo2video/stages/s6_verify_repair.py` |

## 5. 验证证据与防回归
- **守护测试**：`packages/remotion-studio/tests/domAudit.test.ts`、`tests/test_s6_verify_repair.py`、`repo2video eval --offline`（6/6 `passed`）
- **交付验证**：`full`（`.venv\Scripts\python.exe scripts/ai_verify.py delivery --task task-4-4 --scope full`，`case_diff.md` 总判定 `OK`，9 项命令与 65 条 `pytest` 用例全部 `PASS`）
- **衍生沉淀**：无（Task `4.4` 待外部 `OPENAI_BASE_URL` 恢复后补跑 `resume dm_code_agent_v12_m7_live` 完成 S7 `< 300s` Live Gate 验收）
