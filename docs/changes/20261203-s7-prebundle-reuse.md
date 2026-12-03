# 修复 S7 Remotion 预打包复用音频路径判定并补齐渲染分段计时

- **日期**：2026-12-03
- **类型**：`bugfix`
- **关联任务**：`specs/v1.2/tasks.md#4.3`（已勾选补修）
- **涉及模块/文件**：`repo2video/stages/s7_render_bundle.py`、`tests/test_s7_render_bundle.py`、`packages/remotion-studio/cli/render-mp4.ts`、`ai-workflow/STATES.md`
- **标签**：`#s7` `#remotion` `#prebundle` `#perf`

## 1. 问题 / 需求背景
- **现象或目标**：在真实 ESP32 产物（`runs/esp32_quality_20261203`）上复现发现，`artifacts/.remotion_bundle/public/master_audio.wav` 与 `.audio_sha256` 均存在且与当前主音轨 SHA-256 完全一致，但 S7 的 `_resolve_reusable_prebundle` 仍返回 `None`，导致每次 S7 都会回退现场重新执行 Webpack 打包。
- **为何判定为问题 / 必要性**：违背 Task `4.3` 的 S6→S7 含音频预打包复用契约，使 S6 预打包缓存实际失效；且原单元测试夹具沿用错误的根目录音频路径，掩盖了该真实目录结构偏差。

## 2. 排查过程与根因
- **排查链路**：核对 Remotion 4.0.547 `bundleProject({ publicDir })` 在 `runs/esp32_quality_20261203/artifacts/.remotion_bundle/` 下的实际输出布局，并对照 `repo2video/stages/s7_render_bundle.py::_resolve_reusable_prebundle` 与 `tests/test_s7_render_bundle.py`。
- **根本原因**：Remotion 打包时将 `publicDir` 中的静态资产输出到 `<bundle_dir>/public/<filename>`（供 `staticFile()` 读取），而 `_resolve_reusable_prebundle` 原先校验的是 `(prebundle_dir / master_audio_path.name).exists()`（缺少 `public/` 子目录），同时 `tests/test_s7_render_bundle.py` 夹具也在根目录伪造了音频文件，导致测试假绿。

## 3. 解决方案与设计依据
- **核心改动思路**：
  - 在 `repo2video/stages/s7_render_bundle.py::_resolve_reusable_prebundle` 中改为校验 `(prebundle_dir / "index.html").is_file()` 与 `(prebundle_dir / "public" / master_audio_path.name).is_file()`，继续保留 `.audio_sha256` 强一致性校验；
  - 将 `tests/test_s7_render_bundle.py::test_s7_reuses_prebundled_dir_when_audio_matches_and_falls_back_when_stale_or_missing` 夹具改为真实 `public/` 结构，并新增“`.audio_sha256` 匹配但 `public/master_audio.wav` 缺失时回退 `None`”的断言；
  - 在 `packages/remotion-studio/cli/render-mp4.ts` 的成功 JSON 输出中新增 `bundleMs`、`compositionMs`、`renderMs` 分段耗时字段，便于隔离评估打包与逐帧渲染开销。
- **设计依据**：严格对齐 Remotion 4.0.547 真实打包契约与 `AGENTS.md` 不变量 #5（缓存命中必须建立在产物完整性与输入哈希一致性之上，缺失或失配自动回退现场打包）。
- **备选方案与取舍（Why Not）**：不采用“同时兼容根目录与 `public/` 双路径”的宽容判定，因为旧根目录结构并非 Remotion 真实产物，双路径兼容会模糊契约并可能放行残缺目录。
- **兼容性与不变量核对**：不改变 `StageFingerprint`、`RenderBundle` 契约及 `S7_STAGE_VERSION`；不触及不可信仓库边界与 7 层单向分层；已同步更新 `ai-workflow/STATES.md` 的 S7 预打包复用说明与守护测试登记。

## 4. 前后效果与数据对比

固定素材 `runs/esp32_quality_20261203`（2082 帧、69.4s、`1920x1080@30fps`），固定 Chrome、`REMOTION_CONCURRENCY=4`、`REMOTION_X264_PRESET=veryfast`、`jpegQuality=88`，在隔离工作区交替运行 3 组冷打包 vs 3 组预打包复用（完整记录见 `.ai-tasks/20261203-s7-prebundle-reuse/paired_render_benchmark.json`）：

| 维度 / 指标 | 改动前 / 冷打包 (Before) | 改动后 / 预打包复用 (After) | 数据来源 / 验证条件 |
|---|---|---|---|
| 真实目录复用判定 | 返回 `None`，`reusedBundle=false` | 命中 `.remotion_bundle`，`reusedBundle=true` | `runs/esp32_quality_20261203` 实测 |
| Webpack 打包耗时（中位数） | `4907 ms`（`4809–5202 ms`） | `0 ms`（3/3 均为 `0 ms`） | `render-mp4.ts` `bundleMs`（节省 `4.907 s`） |
| S7 总墙钟耗时（中位数） | `210.414 s`（`210.275 / 210.414 / 217.087`） | `205.745 s`（`205.071 / 205.745 / 205.937`） | 3×2 配对实测（节省 `4.669 s` / `2.22%`） |
| MP4 音画与规格一致性 | 2082 帧 / 69.419 s / AAC 48kHz 2ch / `6,062,455 B` | 2082 帧 / 69.419 s / AAC 48kHz 2ch / `6,062,455 B` | Remotion `ffprobe` 校验 6 支 MP4 全一致 |

## 5. 验证证据与防回归
- **守护测试**：`tests/test_s7_render_bundle.py::test_s7_reuses_prebundled_dir_when_audio_matches_and_falls_back_when_stale_or_missing`（更新：在 `HEAD` 旧实现上复现失败，修复后通过）
- **交付验证**：`scripts/ai_verify.py delivery --task 20261203-s7-prebundle-reuse --scope full` -> `OK`（9/9 命令 `PASS`，79/79 `pytest` `PASS`，0 `REGRESSION`）
- **衍生沉淀**：已同步 `ai-workflow/STATES.md`；无需新增 `ai-workflow/pitfalls/` 或 `MEMORY.md` 条目
