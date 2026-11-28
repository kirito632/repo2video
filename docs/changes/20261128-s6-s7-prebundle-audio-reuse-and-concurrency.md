# 打通 S6→S7 含音频 Remotion 预打包复用与 MP4 有界多核并发渲染

- **日期**：2026-11-28
- **类型**：`perf`
- **关联任务**：`specs/v1.2/tasks.md#4.3`
- **涉及模块/文件**：`packages/remotion-studio/cli/verify-scenes.ts`、`packages/remotion-studio/cli/render-mp4.ts`、`repo2video/stages/s6_verify_repair.py`、`repo2video/stages/s7_render_bundle.py`、`tests/test_s7_render_bundle.py`、`ai-workflow/STATES.md`
- **标签**：`#perf` `#remotion` `#s6` `#s7` `#concurrency`

## 1. 问题 / 需求背景
- **现象或目标**：S6 已在工作区执行 Webpack `bundleProject()`，但 S7 `render-mp4.ts` 每次仍重新创建一个包含 `master_audio.wav` 的临时 `publicDir` 并再次执行完整的 Webpack 打包；且 `renderMedia` 未显式配置有界多核并发度。
- **为何判定为问题 / 必要性**：违背 v1.2 `O4` 性能目标；同时 `Root.tsx` 依赖 `staticFile(audioSrc)`，若直接复用无音频的 S6 bundle 会导致音频 404。

## 2. 排查过程与根因
- **排查链路**：审计 `specs/v1.2/design.md §2.3`、`verify-scenes.ts`、`render-mp4.ts`、`s6_verify_repair.py` 与 `s7_render_bundle.py`。
- **核心瓶颈**：
  1. `verify-scenes.ts` 打包时未将 S4 已生成的 `master_audio.wav` 注入 `publicDir`。
  2. `VideoRendererProtocol.render_mp4` 与 `render-mp4.ts` 不支持 `--serve-url` 复用参数，也未配置有界 `concurrency`。

## 3. 解决方案与设计依据
- **核心改动思路**：
  1. 为 `verify-scenes.ts` 增加 `--audio <wav>`，在构建 `.remotion_bundle` 时将 `master_audio.wav` 注入 `publicDir`，并由 `RemotionPlaywrightGateARunner` 写入 `.audio_sha256` 校验标记。
  2. 扩展 `VideoRendererProtocol.render_mp4(..., serve_url_dir=...)` 并递增 `S7_STAGE_VERSION = "1.1"`；在 `run_s7_render_bundle` 中校验 `.remotion_bundle/index.html`、`master_audio.wav` 与 `.audio_sha256`，命中即透传 `--serve-url` 复用，缺失或音频变更时自动回退现场打包。
  3. 在 `render-mp4.ts` 中支持 `--serve-url` 跳过重复打包，并新增 `resolveRenderConcurrency()` 为 `renderMedia` 配置有界多核并发（支持 `REMOTION_CONCURRENCY` 覆盖）。
- **备选方案与取舍（Why Not）**：放弃在 S7 强行依赖 S6 产物而不做音频哈希校验，避免 `--from-stage s7_render_bundle` 或重配音后出现旧音轨错配。
- **兼容性与不变量核对**：符合 `AGENTS.md` 不变量 #2、#5、#7；已同步更新 `ai-workflow/STATES.md`。

## 4. 前后效果与数据对比
| 维度 / 指标 | 改动前 (Before) | 改动后 (After) | 数据来源 / 验证条件 |
|---|---|---|---|
| S7 Webpack 打包 | 每次必重跑 `bundleProject()` | 命中 S6 含音频 `.remotion_bundle` 时零打包复用；缺失/变更自动回退 | `tests/test_s7_render_bundle.py::test_s7_reuses_prebundled_dir_when_audio_matches_and_falls_back_when_stale_or_missing` |
| `renderMedia` 并发度 | 未显式配置 | `resolveRenderConcurrency()` 有界多核 + `REMOTION_CONCURRENCY` 覆盖 | `packages/remotion-studio/cli/render-mp4.ts` + `tsc` |

## 5. 验证证据与防回归
- **守护测试**：`tests/test_s7_render_bundle.py`
- **交付验证**：`full`（`.venv\Scripts\python.exe scripts/ai_verify.py delivery --task task-4-3 --scope full`，全部 9 项命令 `rc=0`，65 条 `pytest` 用例全部 `pass`）
- **衍生沉淀**：`ai-workflow/STATES.md` 已同步登记 `s7_render_bundle (1.1)` 预打包复用与回退契约
