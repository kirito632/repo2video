# S4 TTS 逐句有界并发合成与 EdgeTTS 瞬断指数退避重试

- **日期**：2026-11-28
- **类型**：`perf`
- **关联任务**：`specs/v1.2/tasks.md#4.2`
- **涉及模块/文件**：`repo2video/stages/s4_synth_timeline.py`、`repo2video/tts/edge_provider.py`、`tests/test_s4_and_orchestrator.py`、`tests/test_tts_providers.py`、`ai-workflow/STATES.md`
- **标签**：`#perf` `#tts` `#concurrency` `#s4` `#edge-tts`

## 1. 问题 / 需求背景
- **现象或目标**：`S4_SYNTH_TIMELINE` 原为纯串行逐句调用 `synthesize_or_load_beat_audio`，每个 Beat 的网络 TTS 往返累加导致阶段耗时偏长；同时 `EdgeTTSProvider.synthesize_wav` 对 WebSocket/网络瞬断无重试，易因偶发网络抖动直接中断整条管线。
- **为何判定为问题 / 必要性**：违背 v1.2 `O4` 端到端性能目标，且缺乏与主音轨采样时钟一致的并发安全保证。

## 2. 排查过程与根因
- **排查链路**：审计 `repo2video/stages/s4_synth_timeline.py`、`repo2video/tts/edge_provider.py` 与 `repo2video/infra/concurrency.py`。
- **核心瓶颈**：
  1. `run_s4_synth_timeline` 在双层 `for scene / for beat` 循环内串行合成，未利用各 Beat 文件路径独立与单句缓存特性。
  2. `EdgeTTSProvider.synthesize_wav` 直接单次执行 `asyncio.run(_save_mp3())`，网络瞬断与不可重试的鉴权/参数错误未区分处理。

## 3. 解决方案与设计依据
- **核心改动思路**：
  1. 在 `run_s4_synth_timeline` 中将全部 Beat 展平为有序列表，经 `run_bounded_parallel(ordered_beats, _synth_beat, max_workers=4)` 并发合成（自动传播 `CancellationToken`），再按原始顺序写入 `segments_by_beat` 混音生成 `master_audio.wav` 与 `04_timeline.json`。
  2. 在 `EdgeTTSProvider.synthesize_wav` 中新增 `_is_transient_edge_error()`，仅对网络/WebSocket/超时瞬断异常执行最多 2 次指数退避重试（退避前检查 `is_cancelled()`），对 `401`/`403`/`400`/`ValueError` 等错误零重试快速失败。
- **备选方案与取舍（Why Not）**：放弃使用无序 `as_completed` 直接拼接音频，坚持按 `ordered_beats` 确定性顺序归并，确保并发与串行输出 `master_audio.wav` 字节级一致。
- **兼容性与不变量核对**：严格满足 `AGENTS.md` 不变量 #2（`max_abs_sync_error_ms <= 16.67`）与 #7（离线单测零网络）；已同步更新 `ai-workflow/STATES.md`。

## 4. 前后效果与数据对比
| 维度 / 指标 | 改动前 (Before) | 改动后 (After) | 数据来源 / 验证条件 |
|---|---|---|---|
| S4 Beat TTS 合成方式 | 串行逐句合成 | `run_bounded_parallel(max_workers=4)` 并发 | `repo2video/stages/s4_synth_timeline.py` |
| 并发 vs 串行 `master_audio.wav` | — | SHA-256 完全一致，`max_abs_sync_error_ms <= 16.67` | `tests/test_s4_and_orchestrator.py::test_s4_parallel_synthesis_matches_serial_sha256_and_propagates_cancellation` |
| EdgeTTS 网络瞬断容错 | 单次失败即中断 | 瞬断最多 2 次指数退避重试，鉴权/参数错误快速失败 | `tests/test_tts_providers.py::test_edge_tts_retries_transient_errors_and_fast_fails_on_auth_error` |

## 5. 验证证据与防回归
- **守护测试**：`tests/test_s4_and_orchestrator.py`、`tests/test_tts_providers.py`
- **交付验证**：`full`（`.venv\Scripts\python.exe scripts/ai_verify.py delivery --task task-4-2 --scope full`，全部 9 项命令 `rc=0`，64 条 `pytest` 用例全部 `pass`）
- **衍生沉淀**：`ai-workflow/STATES.md` 已同步登记 `s4_synth_timeline` 并发合成契约
