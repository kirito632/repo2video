# Implementation Plan: repo2video v1.2 (Optimization & Agent Engineering Upgrade)

> **Status**: `Active`
> **Design & Root-Cause Audit**: [design.md](design.md)
> **Predecessor**: [../mvp-v1/tasks.md](../mvp-v1/tasks.md)（MVP v1.1，`M0`–`M5` 共 24 项已 100% 闭环）

## Optimization Goals & Traceability Index

- **O1 (Token & Cost Observability + OpenAI Protocol Hardening)**: 在 `infra/llm` 与 `infra/tracing` 贯通线程安全的真实 `prompt / completion / cached tokens` 与 `cost_usd` 采集，修正 `resume` 追加日志统计口径，修复 `OpenAIProvider` 工具消息转换与推理模型参数兼容（关联不变量 #5, #7）。
- **O2 (S2 Context Engineering & Compaction)**: 在 `S2_EXPLORE_FACTS` 实现无死锁、KV Prefix Cache 友好的分层上下文压缩（源头探测限流 + 活跃窗口重复读拦截 + 带 `symbol@L<line>` 锚点的高水位折叠），并通过隔离工作区 Ablation 验证成本下降与召回保持（关联不变量 #1, #4, #5, #7）。
- **O3 (Gate A 布局根治 & Gate B 多模态闭环)**: 修复 Remotion 字幕隔离与 `655px` 垂直高度预算、双行节点防溢出及保底真过检，将前端单测纳入主验证门禁；基于热 Chromium 零新原生依赖合成多帧 Contact Sheet，消除 `--skip-gate-b` 硬编码 `9.0` 假分数并跑通 Gate B（关联不变量 #3, #5, #6）。
- **O4 (端到端性能砍半：预打包复用 + 有界并发)**: 封装跨线程传播 `CancellationToken` 的有界并发执行器；消除 S6 逐镜重复打包与冷启 Chromium，打通 S6→S7 含音频预打包产物复用与多核并发渲染，并在 S4 落地逐句并发 TTS；在固定基准工作负载上，相对配对的 v1.1 基线将端到端墙钟耗时中位数降低至少 50%，不使用统一绝对秒数（关联不变量 #2, #4, #5）。
- **O5 (MCP Server 暴露 & S2 Map-Reduce 分治探索)**: 在 `cli` 层暴露零 `stdout` 污染、带路径白名单围栏的 `repo2video mcp-serve`；为中大型仓库提供上下文隔离的只读 Explorer Sub-agent 均衡分片与宿主确定性配额归并（关联不变量 #1, #4, #5, #7）。
- **O6 (跨语种 Benchmark 成绩单与多仓静态 Showroom)**: 补齐第 3 语种开源仓库实测 Benchmark（零 `n/a` 指标），升级 Showroom 支持可选 `demos_manifest.json` 多仓库切换与精简静态站点一键导出（关联不变量 #6, #7）。

---

## Tasks

### P0 — 真实瓶颈根治与量化成绩单（`M6`–`M7`）

- [x] 1. Token 成本可观测性与 LLM 协议加固 (`M6`: `O1`)
  - [x] 1.1 在 `LLMClientProtocol` / `BaseSDKClient` 扩展线程安全 `LLMUsage` 采集与协议兼容加固
    - Meta: `Track: R | Redlines: #4, #6 | Verify: full | Depends on: none`
    - Files: `repo2video/infra/llm/base.py`, `repo2video/infra/llm/providers.py`, `repo2video/infra/llm/scripted.py`, `tests/test_infra.py`
    - Spec: 定义不可变 `LLMUsage` 与按 `model` 前缀匹配的估算单价表，统一通过线程安全 `usage_callback` 采集 OpenAI（含 DeepSeek 与 JSON fallback）/ Gemini（含 `cached` 与 `thoughts`）/ Claude（含 cache 读写）真实 Token；补齐 `OpenAIProvider._convert_messages()` 规范化历史 `tool_calls` 与推理模型无 `temperature` 回退重试。
    - Offline Gate: OpenAI/Gemini/Claude usage 提取、并发 `usage_callback` 零丢账、`tool_calls` 转换与 `ScriptedLLMClient` 回放单测全部通过。
    - Archive: [20261127-llm-usage-tracing-and-openai-hardening.md](../../docs/changes/20261127-llm-usage-tracing-and-openai-hardening.md)

  - [x] 1.2 为 `TraceWriter` 补齐线程安全锁与树分支 `parent_id`，接入全阶段 `llm_call` 并修正 Benchmark 统计口径
    - Meta: `Track: R | Redlines: #2, #6 | Verify: full | Depends on: 1.1`
    - Files: `repo2video/infra/tracing/writer.py`, `repo2video/orchestrator/state_machine.py`, `repo2video/stages/s2_explore_facts.py`, `repo2video/stages/s3_plan_script.py`, `repo2video/stages/s5_compile_dsl.py`, `repo2video/stages/s6_verify_repair.py`, `repo2video/evals/benchmark_report.py`, `tests/test_infra.py`, `tests/test_benchmark_report.py`, `tests/test_eval_harness.py`
    - Spec: `TraceWriter` 引入 `RLock` 与可选显式 `parent_id` / `update_head` 支持并发子树挂载，新增 `record_llm_call` 并在编排器自动绑定活跃阶段回调；`benchmark_report.py` 改为按各阶段最后一次成功区间统计有效 Token/Cost，排除 `resume` 作废轮次重复累加。
    - Offline Gate: 多线程 `TraceWriter` 行完整性与分支树单测、含 `resume` 历史日志去重统计单测全部通过。
    - Archive: [20261127-llm-usage-tracing-and-openai-hardening.md](../../docs/changes/20261127-llm-usage-tracing-and-openai-hardening.md)

- [x] 2. `S2_EXPLORE_FACTS` 上下文工程与分层压缩 (`M6`: `O2`)
  - [x] 2.1 实现无死锁、KV Cache 友好的确定性上下文压缩器
    - Meta: `Track: R | Redlines: #2, #3, #6 | Verify: full | Depends on: 1.2`
    - Files: `repo2video/stages/s2_context_compactor.py` (new), `repo2video/infra/repo_tools.py`, `repo2video/stages/s2_explore_facts.py`, `tests/test_s2_explore_facts.py`
    - Spec: 实现探测工具源头预算限流、仅针对未折叠活跃窗口的重复读拦截（宿主校验驳回后自动放行防死锁）、保留 `<untrusted_repo_data>` 围栏与 `symbol@L<line>` 锚点的高水位批量折叠（绝不折叠当步观测）及步数收敛提示；将 `compaction_enabled` 纳入 `S2` `StageFingerprint.config_hash`。
    - Offline Gate: `ScriptedLLMClient` 单测验证活跃窗口去重、折叠后重读零死锁、符号行号锚点保留与宿主 SHA-256 切片 100% 编译通过。
    - Archive: [20261127-s2-context-compaction.md](../../docs/changes/20261127-s2-context-compaction.md)（实测采用源头限流 + `80k` 高水位 + 2 步冷却，避免击穿自动前缀 KV Cache）

  - [x] 2.2 全链路透传 `--no-s2-compaction` 开关并产出隔离工作区 Ablation 对比数据
    - Meta: `Track: R | Redlines: #1, #4 | Verify: full | Depends on: 2.1`
    - Files: `repo2video/cli/__init__.py`, `repo2video/orchestrator/state_machine.py`, `docs/benchmark_report.md`, `tests/test_cli_init_env.py`
    - Spec: 在 CLI `build` / `resume` 至 `OrchestratorStateMachine.run()` 全链路透传 `--no-s2-compaction`；使用独立 `run_id` 对比压缩开关前后的 Uncached Prompt、KV 缓存命中率、单条事实成本与验真召回率并记入 `docs/benchmark_report.md`。
    - Offline Gate: CLI 参数透传与配置哈希隔离单测通过。
    - Live Gate: 真实仓库隔离 Ablation 完成（Uncached Prompt `-13.3%`、KV 命中率 `69.4%`、单条事实成本 `-6.0%`、验真事实 `10 -> 12`）。
    - Archive: [20261127-s2-context-compaction.md](../../docs/changes/20261127-s2-context-compaction.md)

- [x] 3. 根治 Gate A 布局缺陷、补齐热 Chromium 多帧拼图并闭环 Gate B (`M7`: `O3`)
  - [x] 3.1 修复画布/字幕隔离与 `DiagramSlotCanvas` 节点溢出，并将前端单测接入主验证门禁
    - Meta: `Track: R | Redlines: #1, #5, #7 | Verify: full | Depends on: none`
    - Files: `packages/remotion-studio/src/chrome/VideoCanvas.tsx`, `packages/remotion-studio/src/chrome/SyncedCaptionOverlay.tsx`, `packages/remotion-studio/src/primitives/DiagramSlotCanvas.tsx`, `packages/remotion-studio/tests/domAudit.test.ts`, `packages/remotion-studio/package.json` (+ gate sync: `AGENTS.md`, `ai-workflow/MEMORY.md`, `scripts/ai_verify.py`, `tests/test_ai_verify.py`)
    - Spec:
      - `VideoCanvas` 底部字幕预留区提升至 `176px`（内容安全下沿严守 `y <= 848px`），`SyncedCaptionOverlay` 限制最多 2 行 + `maxHeight` 约束，消除内容区与字幕碰撞；
      - `DiagramSlotCanvas` 调用 `computeDiagramPrimitiveRects(slot, innerW, innerH)` 时扣除两侧 `padding * 2` 与内层画布严格对齐；节点 `label` 改为紧凑字号 + 最多 2 行折行，消除窄节点 `nowrap + ellipsis` 引起的 `scrollWidth > clientWidth` 溢出；
      - 修复 `packages/remotion-studio/package.json` 的 `"test"` 同时执行 `tests/layout.test.ts` 与 `tests/domAudit.test.ts`，并将 `remotion-studio` 与 `showroom-web` 的离线 `tsx --test` 命令纳入 `AGENTS.md`、`MEMORY.md` 与 `ai_verify.py` 命令键映射（详参 [design.md §2.2](design.md)）。
    - Offline Gate: `ai_verify.py --scope full`（含新增前端 `tsx --test` 门禁）全绿；新增几何单测覆盖 2 行中英文字幕安全边界与 4 节点 `LR` 窄宽折行零溢出。

  - [x] 3.2 适配四大场景 `655px` 垂直高度预算、焦点行滑动窗口与 S6 保底降级真过检
    - Meta: `Track: R | Redlines: #1, #6 | Verify: full | Depends on: 3.1`
    - Files: `packages/remotion-studio/src/scenes/HeroHookScene.tsx`, `packages/remotion-studio/src/scenes/TopologyFlowScene.tsx`, `packages/remotion-studio/src/scenes/CodeSpotlightScene.tsx`, `packages/remotion-studio/src/scenes/SplitMechanismScene.tsx`, `repo2video/stages/s6_verify_repair.py` (+ test: `tests/test_s6_verify_repair.py`)
    - Spec:
      - 调优 `HeroHookScene` `<h1>` `lineHeight` / `paddingBottom` 容差，消除 `scrollHeight > clientHeight` 像素级误报；
      - `TopologyFlowScene` 与 `SplitMechanismScene` 右侧 `DiagramSlotCanvas` 取消硬编码 `620px`，改为按 `~655px` 主内容区剩余高度弹性自适应；
      - `CodeSpotlightScene` 可见窗口调为 `14` 行、`SplitMechanismScene` 左栏调为 `10` 行（并为左侧底部 `callout` 补挂 `auditProps`），基于 `activeStep.focus_start_line..focus_end_line` 计算居中滑动窗口，确保焦点代码与 `callout` 完整可见不裁剪；
      - 在 `s6_verify_repair.py` 中将 `all_passed_or_degraded` 改为依据每镜最终状态（通过或 `attempt_999` 保底实测 `final_ga.passed == True`）如实计算，杜绝假阳性。
    - Offline Gate: 前后端单测与三套 `tsc` 全通过；`test_s6_verify_repair.py` 验证保底镜失败时 `all_passed_or_degraded == False`、正常保底模板 100% 通过几何校验。
    - Live Gate: 在既有真实仓库 DSL 上复测 Gate A 首过率 `>= 80%`，触发保底降级的场景 `final_ga.passed == True`（于 Task `4.4` Checkpoint 实测核验）。

  - [x] 3.3 基于热 Chromium 零新原生依赖合成多 Beat 标注 Contact Sheet
    - Meta: `Track: R | Redlines: #1, #6 | Verify: full | Depends on: 3.2`
    - Files: `packages/remotion-studio/cli/verify-scenes.ts`, `packages/remotion-studio/tests/domAudit.test.ts`
    - Spec:
      - 在 `verify-scenes.ts` 中采集同一 Scene 各 Beat 的代表性 `steadyStateFrames`（最多 6 帧），复用当前已打开的 Chromium 实例通过内存 HTML Grid 排版渲染带 `scene_id`、`beat_id` 与全局/局部帧号水印条的 2x2 或 3x2 网格拼图，一次性截图输出为 `media/contact_sheets/<scene_id>_attempt_<k>.png`；
      - 严禁引入 `sharp` / `canvas` 等需编译原生二进制的新 npm 依赖。
    - Offline Gate: 网格排版布局纯函数与 `tsc` 校验通过；单场景 1 Beat / 多 Beat 拼图尺寸与标签元数据单测通过。
    - Live Gate: 实测生成的 Contact Sheet PNG 清晰包含多 Beat 演进画面与帧标签（于 Task `4.4` Checkpoint 核验）。

  - [x] 3.4 演进 `ThreeAxisQualitySummary` 可空分值契约，全链路消除 `skip_gate_b` 假 `9.0` 分
    - Meta: `Track: R | Redlines: #1, #2, #4 | Verify: full | Depends on: 3.3`
    - Files: `repo2video/contracts/verification.py`, `repo2video/stages/s6_verify_repair.py`, `repo2video/evals/benchmark_report.py`, `packages/showroom-web/src/components/ThreeAxisScorecard.tsx`, `packages/showroom-web/tests/auditContext.test.ts` (+ generated: `packages/schema/src/generated.ts`, `packages/schema/schemas/*.json`, `packages/showroom-web/dist/**`; tests & sync: `tests/test_s6_verify_repair.py`, `tests/test_benchmark_report.py`, `ai-workflow/STATES.md`)
    - Spec:
      - 将 `ThreeAxisQualitySummary` 的 `mean_visual_quality_score` 与 `mean_narrative_alignment_score` 改为 `float | None = Field(default=None, ge=0.0, le=10.0)`；当 `skip_gate_b=True` 或无有效 Gate B 评分时写入 `None`，绝不硬编码 `9.0`；
      - 递增 `S6_STAGE_VERSION = "1.1"` 并同步更新 `ai-workflow/STATES.md`；运行 `scripts/export_schemas.py` 导出 Schema 与 TS 类型；
      - 更新 `ThreeAxisScorecard.tsx` 对 `null` 渲染 `Skipped` 并执行 `vite build` 更新静态包；在 `benchmark_report.py` 质量总表新增 `Visual (VLM)` 与 `Align (VLM)` 列（空值渲染 `skipped`）。
    - Offline Gate: `export_schemas.py --check`、三套 `tsc`、Showroom 单测与 Python 单测验证 `skip_gate_b=True` 产出 `None` / `Skipped` / `skipped`，开启 Gate B 时准确计算均分。
    - Live Gate: 使用多模态模型（Gemini / OpenAI Vision）跑通真实 Gate B 审查并产出非空评分（于 Task `4.4` / `7.1` 实测）。

- [ ] 4. 端到端性能砍半：预打包复用与跨线程安全有界并发 (`M7`: `O4`)
  - [x] 4.1 抽取跨线程取消辅助器，消除 S6 逐镜重复打包/冷启 Chromium 并实现有界并发修复
    - Meta: `Track: R | Redlines: #6 | Verify: full | Depends on: 3.3, 3.4`
    - Files: `repo2video/infra/concurrency.py` (new), `packages/remotion-studio/cli/verify-scenes.ts`, `repo2video/stages/s6_verify_repair.py`, `repo2video/evals/fault_cases.py`, `tests/test_s6_verify_repair.py` (+ sync: `ai-workflow/STATES.md`)
    - Spec:
      - 新增 `repo2video/infra/concurrency.py::run_bounded_parallel()`，强制通过 `contextvars.copy_context().run` 向工作线程传播 `CancellationToken` 并在派发前检查取消标志短路；
      - 为 `verify-scenes.ts` 支持预打包目录复用参数（`--serve-url <bundle_dir>` / `--bundle-cache-dir <dir>`），单次运行最多执行 1 次 Webpack `bundleProject()`；
      - 重构 `run_s6_verify_repair` 为“Attempt 0 全量 `scene_ids` 批量热 Chromium 初检 → 失败子集经 `run_bounded_parallel(max_workers=4)` 并发 LLM/VLM 修复 → 仅对变更子集批量复检”，按原始 `scene_id` 顺序确定性归并账本，保持离线 `_ScriptedGateARunner` 兼容并同步 `STATES.md`。
    - Offline Gate: 全通过路径仅调用 1 次 `verify_scenes`；工作线程内 `CancellationToken` 取消生效单测通过；`repo2video eval --offline` 全量故障注入零回归。
    - Live Gate: 记录 S6 阶段耗时及机器/工作负载信息；性能验收统一归口至 Task `4.5` 的配对基准，不设未经配对实测的绝对秒数。

  - [x] 4.2 S4 TTS 逐句有界并发合成与 EdgeTTS 瞬断指数退避重试
    - Meta: `Track: R | Redlines: #4, #6 | Verify: full | Depends on: 4.1`
    - Files: `repo2video/stages/s4_synth_timeline.py`, `repo2video/tts/edge_provider.py`, `tests/test_s4_and_orchestrator.py`, `tests/test_tts_providers.py` (+ sync: `ai-workflow/STATES.md`)
    - Spec:
      - 在 `s4_synth_timeline.py` 复用 `run_bounded_parallel(max_workers=4)` 并发合成未命中缓存的 Beat 语音片段，完成后严格按 `script.scenes -> beats` 原始顺序拼接 `master_audio.wav` 与 `04_timeline.json`，确保与串行产物采样级一致；
      - 为 `EdgeTTSProvider.synthesize_wav` 增加最多 2 次指数退避重试（仅针对网络/WebSocket 瞬断异常，参数/鉴权错误快速失败）。
    - Offline Gate: 并发合成与串行输出 SHA-256 完全一致（`max_abs_sync_error_ms <= 16.67`），取消传播与瞬断重试单测通过。
    - Live Gate: 实测 EdgeTTS 并发合成耗时较串行显著下降且无瞬断挂死（于 Task `4.4` Checkpoint 验证）。

  - [x] 4.3 打通 S6→S7 含音频 Remotion 预打包复用与 MP4 有界多核并发渲染
    - Meta: `Track: R | Redlines: #2, #6 | Verify: full | Depends on: 4.1`
    - Files: `packages/remotion-studio/cli/render-mp4.ts`, `repo2video/stages/s6_verify_repair.py`, `repo2video/stages/s7_render_bundle.py`, `repo2video/orchestrator/state_machine.py`, `tests/test_s7_render_bundle.py`
    - Spec:
      - 解决预打包静态音频可达性（详参 [design.md §2.3](design.md)）：在工作区缓存 Remotion Webpack bundle 时将 S4 已产出的 `master_audio.wav` 一并注入 bundle `publicDir`，使 S6 `verify-scenes.ts` 与 S7 `render-mp4.ts --serve-url <bundle_dir>` 直接复用同一预打包目录，彻底省去 S7 二次 Webpack 打包；当 `--from-stage s7_render_bundle` 缺失预打包目录或音频变更时自动回退现场打包；
      - 扩展 `VideoRendererProtocol.render_mp4` 支持可选预打包目录参数并递增 `S7_STAGE_VERSION = "1.1"`；
      - 在 `render-mp4.ts` 为 `renderMedia` 配置有界多核 `concurrency`（按 CPU 核心数自动有界计算并支持 `REMOTION_CONCURRENCY` 环境变量覆盖防 OOM）。
    - Offline Gate: 预打包命中复用（含音频校验）与缺失自动回退两条路径单测及 `tsc` 全部通过。
    - Live Gate: 记录 S7 阶段耗时、输出帧数、编码参数及机器信息；性能验收统一归口至 Task `4.5` 的配对基准，不设未经配对实测的绝对秒数。

  - [x] 4.4 Checkpoint — `M7` 全量离线门禁与端到端性能/Gate B 实测验收
    - Offline Gate: `scripts/ai_verify.py --scope full`（含前后端单测、Schema 检查、`ruff`、`mypy`、三套 `tsc`）与 `.venv\Scripts\python.exe -m repo2video eval --offline` 100% 通过。
    - Live Gate: 在 1 个真实标杆仓库跑通完整 `S1 -> S7`（开启 Gate B），确认 Gate A 首过率 `>= 80%`、Gate B 产出真实 VLM 评分、MP4 音画同步正常；性能结论使用真实单次 `run_end.duration_seconds`，历史 `4.4` 耗时数据不作为新配对基线。

  - [ ] 4.5 建立可复现的 v1.1/v1.2 配对端到端性能基准
    - Meta: `Track: R | Redlines: #5, #6 | Verify: full | Depends on: 4.1, 4.2, 4.3`
    - Files: `repo2video/evals/benchmark_report.py`, `tests/test_benchmark_report.py`, `docs/benchmark_report.md`, `docs/benchmark_report.json`
    - Spec:
      - Benchmark 总耗时必须读取同一完整运行的 `run_end.payload.duration_seconds`；保留各阶段耗时作为诊断指标，不得将跨 resume 轮次的阶段耗时求和并标为端到端墙钟时间。
      - 对固定的三语言标杆仓库，以相同仓库 commit、机器配置、模型/TTS 配置、Gate 设置和目标视频时长，分别运行 v1.1 与 v1.2；每个版本/仓库至少 3 次完整运行，报告中位数、单次结果和运行环境。
      - Live Gate: 对每个仓库分别计算 v1.1 与 v1.2 三次运行的端到端墙钟耗时中位数，v1.2 中位数均须不高于配对 v1.1 中位数的 50%；Gate A/B、音画同步和成片规格继续满足既定质量契约。若基线条件不匹配或样本不足，结果标记为 `UNKNOWN`，不得判定性能目标完成。

---

### P1 — 高价值 Agent 架构演进（`M8`）

- [x] 5. 暴露符合单向分层与安全围栏的标准 MCP Server (`M8`: `O5`)
  - [x] 5.1 在 `cli` 层实现零 `stdout` 污染、带路径白名单围栏的 `repo2video mcp-serve`
    - Meta: `Track: R | Redlines: #1, #3, #5, #6 | Verify: full | Depends on: none`
    - Files: `pyproject.toml`, `repo2video/cli/mcp_server.py` (new), `repo2video/cli/__init__.py`, `repo2video/orchestrator/state_machine.py`, `tests/test_mcp_server.py` (new) (+ lock & docs: `uv.lock`, `README.md`)
    - Spec:
      - 引入官方 `mcp` Python SDK（同步 `uv.lock`），在 `cli` 组装层实现 `repo2video mcp-serve [--runs-dir runs] [--allowed-root <dir>]`；
      - 为 `OrchestratorStateMachine.run()` 增加 `install_signal_handlers: bool = True`（MCP 模式传 `False`），后台工作线程执行同步管线并将内部日志/标准输出重定向至 `sys.stderr`，确保 `stdio` JSON-RPC 帧零污染；
      - 对本地路径强制执行 `--allowed-root` 白名单 + `enforce_repo_safety_quotas` 校验，拦截 `run_id` 路径穿越 `..`，暴露 `inspect_repo`、`verify_repo_facts`、`inspect_run`、`build_repo_video` 4 个标准 Tools 并在 `README.md` 补充接入示例。
    - Offline Gate: `test_layering.py`、`test_ai_workflow_sync.py` 与离线 MCP `list_tools` / `call_tool` 单测（覆盖路径穿越拦截、`stdout` 纯净度、无信号冲突、`ScriptedLLMClient` 验真返回）100% 通过。

- [x] 6. S2 Map-Reduce 分治探索（中大型仓库上下文隔离） (`M8`: `O5`)
  - [x] 6.1 实现支持二级目录均衡分片、专用子批次契约与宿主优先级归并的并发 Explorer Sub-agent
    - Meta: `Track: R | Redlines: #1, #4, #6 | Verify: full | Depends on: 4.1`
    - Files: `repo2video/stages/s2_mapreduce.py` (new), `repo2video/stages/s2_explore_facts.py`, `repo2video/orchestrator/state_machine.py`, `repo2video/cli/__init__.py`, `tests/test_s2_explore_facts.py` (+ sync: `ai-workflow/STATES.md`)
    - Spec:
      - 新增 `--s2-mode {auto,single,mapreduce}`（`auto` 在 `scanned_file_count >= 60` 时启用 `mapreduce`）并纳入 `S2` `StageFingerprint.config_hash`；
      - 定义 `SubAgentFactBatch(module_summary, drafts: min_length=1, max_length=8)`；单一顶层目录占比 `> 60%` 时自动下钻二级子目录均衡聚合成 2–4 个只读分片，通过 `run_bounded_parallel` 并发运行上下文隔离的子 Agent（挂载 `TraceWriter` `parent_id` 子树）；
      - 宿主统一执行 `compile_verified_fact` 切片验真、容忍局部子分片失败（总有效事实 `>= 4` 即放行），按 `(posix_path, start_line, end_line)` 去重并按证据等级确定性排序截断至 `<= 25` 条，同步登记 `ai-workflow/STATES.md`。
    - Offline Gate: 离线单测覆盖多顶层目录、单 `src/` 深层下钻、`> 25` 条候选事实确定性裁剪、单分片异常容错与 `trace.jsonl` `parent_id` 分治树结构校验。

---

### P2 — 跨语种 Benchmark 成绩单与多仓库在线 Showroom（`M9`）

- [x] 7. 补齐 3 语种完整 Benchmark 与多仓库静态 Showroom 发布能力 (`M9`: `O6`)
  - [x] 7.1 跑通 3 语种标杆仓库完整 v1.2 Benchmark 成绩单
    - Meta: `Track: R | Redlines: #4 | Verify: smoke | Depends on: 3.4, 4.3`
    - Files: `docs/benchmark_report.md`, `docs/benchmark_report.json`
    - Spec: 使用优化后的 v1.2 管线（开启 S2 压缩与 Gate B 多模态审查）跑通 Python（`DM-Code-Agent`）、C（`esp32-s3-edge-gateway`）及第 3 个 TypeScript / Go / Rust 开源仓库，通过 `repo2video benchmark` 生成含真实 Token/Cost、Gate A 首过率与 VLM 双维均分的完整报表。
    - Offline Gate: `tests/test_benchmark_report.py` 校验生成的 JSON/Markdown 结构合法且零 `n/a` 缺失列。
    - Live Gate: 覆盖 3 种语言真实运行产物，Gate A 首过率 `>= 80%`，Gate B 含真实评分并报告真实单次运行耗时；端到端性能目标由 Task `4.5` 的配对基准验收。

  - [x] 7.2 升级 Showroom 支持可选 `demos_manifest.json` 多仓库切换与一键精简静态打包
    - Meta: `Track: R | Redlines: #1 | Verify: full | Depends on: 7.1`
    - Files: `packages/showroom-web/src/App.tsx`, `packages/showroom-web/tests/auditContext.test.ts`, `scripts/publish_showroom_demo.py` (new), `tests/test_publish_showroom_demo.py` (new), `README.md` (+ generated: `packages/showroom-web/dist/**`)
    - Spec:
      - 升级 `App.tsx` 探测可选 `./demos_manifest.json` 与 `?demo=<slug>` 参数启用顶栏多仓库切换器（同步切换 MP4、源码证据与 Contact Sheet 相对路径前缀；无 `demos_manifest.json` 时 100% 保持原单仓库零配置行为），重构建 `showroom-web/dist`；
      - 新增 `scripts/publish_showroom_demo.py` 将多个指定 `--run-id` 导出为可直接托管至 GitHub Pages / Cloudflare Pages 的精简静态目录（仅拷贝 `06_gate_ledger.json` 实际引用的 Contact Sheets 并校验引用完整性）；更新 `README.md` 架构图与成绩单摘要。
    - Offline Gate: 单仓兼容模式与多仓清单模式单测、`publish_showroom_demo.py` 资源完整性校验（零悬空引用 / 零 404）及全量 `ai_verify.py --scope full` 通过。
