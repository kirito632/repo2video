# 根治 Gate A 布局缺陷、合成多 Beat Contact Sheet 并闭环 Gate B 可空分值

- **日期**：2026-11-28
- **类型**：`bugfix`
- **关联任务**：`specs/v1.2/tasks.md#3.1` – `3.4`
- **涉及模块/文件**：`packages/remotion-studio/`、`packages/showroom-web/`、`packages/schema/`、`repo2video/contracts/verification.py`、`repo2video/stages/s6_verify_repair.py`、`repo2video/evals/benchmark_report.py`、`scripts/ai_verify.py`、`AGENTS.md`、`ai-workflow/MEMORY.md`、`ai-workflow/STATES.md`
- **标签**：`#gate-a` `#gate-b` `#remotion` `#showroom` `#contracts`

## 1. 问题 / 需求背景
- **现象或目标**：MVP v1.1 实测 Gate A 首过率偏低（42.9%–50.0%），存在字幕区与内容区碰撞、`DiagramSlotCanvas` 节点文本溢出、四大场景超垂直高度预算、`attempt_999` 保底降级未过检假阳性，且 `--skip-gate-b` 时硬编码写入 `9.0` 假分数；同时 `remotion-studio` 漏跑 `domAudit.test.ts` 且前端单测未接入主验证门禁。
- **为何判定为问题 / 必要性**：违背 `AGENTS.md` 不变量 #3（两层 DSL 确定性几何）与 #6（三轴质量评估不得伪造分数），并导致多 Beat 场景在 Gate B 仅能看到单帧截图。

## 2. 排查过程与根因
- **排查链路**：对照 `specs/v1.2/design.md §2.2` 审计 `VideoCanvas`、`SyncedCaptionOverlay`、`DiagramSlotCanvas`、四大场景组件、`verify-scenes.ts`、`s6_verify_repair.py` 与 `ai_verify.py`。
- **根本原因**：
  1. `VideoCanvas` 底部仅预留 `112px`，`SyncedCaptionOverlay` 无行数与 `maxHeight` 上限；`DiagramSlotCanvas` 调用 `computeDiagramPrimitiveRects` 未扣除 `40px` 内边距且节点 `label` 使用 `nowrap + ellipsis` 导致 `scrollWidth > clientWidth`。
  2. 四大场景硬编码 `620px` 图表高度与 `18`/`14` 行代码窗口，超出 `176px` 字幕预留后的 `~655px` 净高；`SplitMechanismScene` 左侧 `callout` 缺失 `auditProps`。
  3. `s6_verify_repair.py` 硬编码 `all_passed_or_degraded=True` 与缺省 `9.0`/`10.0` 分值；`verify-scenes.ts` 仅保存首帧稳态截图；`packages/remotion-studio/package.json` 漏跑 `domAudit.test.ts`。

## 3. 解决方案与设计依据
- **核心改动思路**：
  1. **布局与门禁闭环**：`VideoCanvas` 字幕预留区升至 `176px`（`y <= 848px`），`SyncedCaptionOverlay` 限 2 行 + `maxHeight: 148`；`DiagramSlotCanvas` 扣除 `padding * 2` 并改双行折行；四场景适配 `655px` 预算，抽取 `computeCodeWindowRange()` 实现 `14`/`10` 行焦点滑动窗口并为 `SplitMechanismScene` `callout` 补挂 `auditProps`；将 `remotion-studio` 与 `showroom-web` 的 `tsx --test` 纳入 `AGENTS.md`、`MEMORY.md` 与 `ai_verify.py`。
  2. **热 Chromium Contact Sheet**：在 `src/audit/contactSheet.ts` 实现 Beat 帧挑选（最多 6 帧）、`1x1`/`2x1`/`2x2`/`3x2` 网格计算与带帧号水印的 HTML 拼图，`verify-scenes.ts` 复用已开启浏览器 via `browser.newPage` + CDP `Page.captureScreenshot` 零原生依赖输出 PNG。
  3. **保底真过检与可空 Gate B 分值**：`s6_verify_repair.py` 按每镜最终状态（含 `attempt_999` `final_ga.passed`）计算 `all_passed_or_degraded`；`ThreeAxisQualitySummary` 两项 VLM 均分改为 `float | None = None`，递增 `S6_STAGE_VERSION = "1.1"`，同步导出 Schema/TS 类型、更新 `ThreeAxisScorecard.tsx`（`Skipped`）与 `benchmark_report.py`（`Visual (VLM)`/`Align (VLM)` 列）。
- **备选方案与取舍（Why Not）**：放弃引入 `sharp`/`canvas` 拼接 Contact Sheet，避免 Windows/Linux 原生二进制编译兼容风险，复用现有热 Chromium。
- **兼容性与不变量核对**：符合不变量 #3、#5、#6、#7；`S6_STAGE_VERSION` 递增至 `"1.1"` 并已同步 `ai-workflow/STATES.md` 与 `packages/showroom-web/dist/**`。

## 4. 前后效果与数据对比
| 维度 / 指标 | 改动前 (Before) | 改动后 (After) | 数据来源 / 验证条件 |
|---|---|---|---|
| 字幕预留区 / 内容下沿 | `112px` / `y <= 912px` | `176px` / `y <= 848px`，字幕限 2 行 | `packages/remotion-studio/tests/domAudit.test.ts` |
| 代码窗口 / 图表高度 | 固定 `18`/`14` 行、硬编码 `620px` | 焦点滑动 `14`/`10` 行、自适应 `610/560px` | `computeCodeWindowRange` 单测 + `tsc` |
| `attempt_999` 保底判定 | 硬编码 `all_passed_or_degraded=True` | 按 `final_ga.passed` 如实计算 | `tests/test_s6_verify_repair.py` |
| `skip_gate_b` VLM 均分 | 假 `9.0` / `10.0` | `None` / `Skipped` / `skipped` | `test_s6_skip_gate_b_*`、`auditContext.test.ts` |
| 前端单测门禁 | 仅 `tsc`，漏跑 `domAudit.test.ts` | `remotion-studio` + `showroom-web` `tsx --test` 入门禁 | `scripts/ai_verify.py`（`case_diff.md`） |

## 5. 验证证据与防回归
- **守护测试**：`packages/remotion-studio/tests/domAudit.test.ts`、`packages/showroom-web/tests/auditContext.test.ts`、`tests/test_s6_verify_repair.py`、`tests/test_benchmark_report.py`、`tests/test_ai_verify.py`
- **交付验证**：`full`（`.venv\Scripts\python.exe scripts/ai_verify.py delivery --task task-3-3 --scope full`，9 项命令全部 `PASS`，60 条 `pytest` 用例全部 `PASS`）
- **衍生沉淀**：`ai-workflow/STATES.md` 已同步 `S6_STAGE_VERSION = "1.1"`
