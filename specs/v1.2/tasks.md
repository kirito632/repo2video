# Implementation Plan: repo2video v1.2 (Optimization & Agent Engineering Upgrade)

> 前置版本 [specs/mvp-v1/tasks.md](../mvp-v1/tasks.md)（MVP v1.1，M0–M5 共 24 项）已 100% 闭环。  
> 本清单基于对当前实际代码与两份真实仓库 E2E 产物（`dm_code_agent_m4_e2e`、`esp32_s3_edge_gateway_e2e`）的逐行审计，聚焦**真实瓶颈修复、量化指标拉升与 Agent 工程深化**。  
> **v1.2.1 代码对齐修订**：已对照真实代码实现逐项排查并修正初版任务设计中的**线程安全/上下文传播缺陷、前端垂直高度连锁裁剪、Schema 可空改动破坏面、S7 性能账本缺口、S2 去重死锁边界与架构分层门禁冲突**（每处均以 `> **[设计修正]**` 显式标注“原设计问题 → 改为……”）。

## Optimization Goals & Traceability Index

- **O1 (Token & Cost Observability + OpenAI Protocol Hardening)**: 在 `infra/llm` 与 `infra/tracing` 贯通线程安全的真实 `prompt_tokens / completion_tokens / cached_tokens / cost_usd` 采集，修正追加式日志重复累加口径，消灭 Benchmark 报告中的 `Tokens: n/a`；同时修复 `OpenAIProvider` 历史 `tool_calls` 消息格式转换与推理模型参数兼容隐患。
- **O2 (S2 Context Engineering & Compaction)**: 在 `S2_EXPLORE_FACTS` 引入无死锁的分层上下文压缩（活跃窗口读取去重、保留符号行号锚点的 Observation Masking、Token Budget 软硬阈值折叠），并通过隔离工作区 Ablation 对比验证 Token 降幅与 Fact 召回率保持。
- **O3 (Gate A 布局根因修复 → 首过率 80%+ & 跑通 Gate B 多模态闭环)**: 修复 Remotion 前端确定性布局缺陷及字幕区抬高后的连锁高度预算（代码窗口动态行数、`DiagramSlotCanvas` 内边距对齐与双行标签、`TopologyFlow` 自适应高度、`HeroHook` 标题容差、保底降级 100% 过检），基于热 Chromium 零新原生依赖合成多帧 Contact Sheet，实测跑通 Gate B VLM 双维审查，并全链路修正 `skip_gate_b` 硬编码 `9.0` 假分数问题。
- **O4 (端到端性能砍半：S6/S7 预打包复用 + S4/S6 有界并发)**: 消除 S6 逐镜重复 Webpack 打包与冷启 Chromium，并将预打包产物跨阶段复用于 S7 MP4 渲染（配合有界多核 `concurrency`）；在 S4 TTS 与 S6 场景修复引入跨线程传播 `CancellationToken` 的有界并发，将端到端总耗时从 ~13 分钟实打实压至 5 分钟以内。
- **O5 (S2 Map-Reduce 分治探索 & MCP Server 暴露)**: 为中大型仓库提供上下文隔离的只读 Explorer Sub-agent 均衡分片探索与宿主确定性配额归并；新增零 `stdout` 污染、符合单向分层门禁的 `repo2video mcp-serve` 标准 MCP Server，复用全部不可信仓库安全边界与目录围栏。
- **O6 (跨语言 Benchmark 补齐与多仓库在线静态 Showroom)**: 补跑第 3 个跨语言仓库（TypeScript / Go / Rust），产出包含真实 Token/Cost、Gate A 80%+ 首过率与 Gate B VLM 评分的完整 `docs/benchmark_report.md`，并升级 Showroom 支持多仓库 Demo 切换与 GitHub Pages 一键静态发布。

---

## Tasks

### P0 — 真实瓶颈根治与量化成绩单（必做）

- [x] 1. Token 成本可观测性与 LLM 协议加固 (`M6`: `O1`)
  - [x] 1.1 在 `LLMClientProtocol` / `BaseSDKClient` 扩展线程安全 `LLMUsage` 采集与协议兼容加固
    - Files: `repo2video/infra/llm/base.py`, `repo2video/infra/llm/providers.py`, `repo2video/infra/llm/scripted.py`, `tests/test_infra.py`
    - > **[设计修正]**
      > - **原设计问题**：① 备选了实例级可变属性 `last_usage`，在 S6/S2 多线程共享同一 `llm` 实例并发调用时会发生跨线程覆盖丢账；② 未考虑 `--llm deepseek` 在 `cli/__init__.py` 中实际复用了 `OpenAIProvider`，若按 Provider 类名匹配单价会算错；③ 未处理三家 SDK 的 Token 口径差异（Claude 的 `input_tokens` 不含 `cache_read_input_tokens` / `cache_creation_input_tokens`；Gemini 2.5 思考模型含 `thoughts_token_count`；OpenAI 走 `_call_structured_json_fallback` 时有两次请求）以及推理模型（如 `o3` / `gpt-5` 系列）传非默认 `temperature` 触发 HTTP 400 的问题。
      > - **改为**：**禁用实例级可变 `last_usage`**，统一通过线程安全的 `usage_callback: Callable[[LLMUsage], None]`（或调用上下文钩子）传递每次底层 API 调用的不可变 `LLMUsage`；定价表严格按 `model` 名称前缀匹配；显式对齐三端缓存/思考 Token 计算公式，并为不支持自定义 `temperature` 的推理模型增加省略该参数的兼容回退。
    - Details:
      - 定义不可变 `LLMUsage(model, prompt_tokens, completion_tokens, cached_tokens, total_tokens, estimated_cost_usd, latency_ms)` 与按 `model` 前缀匹配的轻量 `pricing` 估算表（覆盖 `gpt-4.1` / `gpt-5` / `deepseek-` / `gemini-` / `claude-`，未知模型返回 `None` 而不报错）；
      - 在 `OpenAIProvider`（含 `_call_structured_json_fallback`）、`GeminiProvider`（计入 `cached_content_token_count` 与 `thoughts_token_count`）、`ClaudeProvider`（`prompt_tokens = input_tokens + cache_read_input_tokens + cache_creation_input_tokens`）统一提取真实 usage 并触发 `usage_callback`，确保 `respond_with_tools` / `respond_structured` / `respond_vision_structured` 零遗漏；同时对 `self.total_respond_retries` 加锁或改为原子累加；
      - 修复 `OpenAIProvider._call_with_tools` 直接透传内部 `assistant.tool_calls` 字典导致严格 OpenAI API 报错的协议隐患：补齐 `OpenAIProvider._convert_messages()`，将内部 `{"id", "name", "arguments": dict}` 规范转换为 `{"id", "type": "function", "function": {"name": ..., "arguments": json_str}}`（无文本时 `content: None`），并将 `role="tool"` 消息规范化为 `{"role": "tool", "tool_call_id": ..., "content": ...}`；若端点因推理模型拒绝 `temperature` 参数则自动不带 `temperature` 重试一次。
    - Acceptance: 单元测试验证 OpenAI/Gemini/Claude（含 DeepSeek 模型前缀与 fallback 路径）usage 解析、多线程并发调用 `usage_callback` 零丢账、OpenAI `tool_calls` 历史消息转换、`ScriptedLLMClient` 零网络 usage 回放。
    - _Goals: O1_

  - [x] 1.2 为 `TraceWriter` 补齐线程安全锁与树分支 `parent_id`，接入全阶段 `llm_call` 并修正 Benchmark 统计口径
    - Files: `repo2video/infra/tracing/writer.py`, `repo2video/orchestrator/state_machine.py`, `repo2video/stages/s2_explore_facts.py`, `repo2video/stages/s3_plan_script.py`, `repo2video/stages/s5_compile_dsl.py`, `repo2video/stages/s6_verify_repair.py`, `repo2video/evals/benchmark_report.py`, `tests/test_infra.py`, `tests/test_benchmark_report.py`, `tests/test_eval_harness.py`
    - > **[设计修正]**
      > - **原设计问题**：① `TraceWriter.record()` 无锁操作 `self._seq`、`self._handle` 与单一线性指针 `self._last_entry_id`，在后续 S6/S2 多线程并发写入时会导致 JSONL 行交错损坏，且把并发分支的 `parent_id` 串成错误伪链；② `benchmark_report.py` 的 `_parse_trace_metrics()` 对追加式 `trace.jsonl` 从头到尾无脑累加所有 `llm_call` 与 `tool_call`，一旦工作区执行过 `resume` 或失败重跑，历史作废轮次的 Token 会被重复计入单次管线成本并污染 Ablation 对比。
      > - **改为**：为 `TraceWriter` 增加 `threading.RLock` 与可选显式 `parent_id: str | None = None` 参数（默认延续主线，并发子任务可固定锚定分叉父节点且不篡改主线 `_last_entry_id`）；重构 `benchmark_report.py` 按每个 `stage` 最后一次成功完成区间（`started -> completed`）统计单次有效 `effective_tokens / effective_cost_usd / tool_call_count`，同时保留工作区累计值供审计。
    - Details:
      - 在 `TraceWriter` 引入线程锁保护序号分配、脱敏与文件写入，支持 `record(..., parent_id=..., update_head=...)` 以便并发任务挂载清晰的子树；新增 `record_llm_call(stage, call_kind, model, prompt_tokens, completion_tokens, cached_tokens, total_tokens, latency_ms, estimated_cost_usd, parent_id=None)`，写入 `event="llm_call"`；
      - 通过 `OrchestratorStateMachine`（及单阶段调用入口）将当前活跃 `stage` 上下文绑定到 `llm` 的 `usage_callback`，自动记录 S2/S3/S5/S6 全部 LLM/VLM 调用；
      - 升级 `BenchmarkRunMetrics` 与 Markdown 报表，展示 `Prompt / Completion / Cached Tokens`、`Est. LLM ($)` 与 `Total Cost ($)`，消灭 `n/a`。
    - Acceptance: 多线程并发写入 `TraceWriter` 单元测试验证 JSONL 行完整性与 `parent_id` 树结构正确；包含多次 `resume` 记录的 `trace.jsonl` 测试验证 `benchmark_report` 不重复累加作废轮次 Token，不再出现 `n/a`。
    - _Goals: O1_

- [x] 2. `S2_EXPLORE_FACTS` 上下文工程与分层压缩 (`M6`: `O2`)
  - [x] 2.1 实现无死锁的确定性上下文压缩器（活跃窗口去重 + 带符号行号锚点的 Observation Masking + Token Budget 阈值）
    - Files: `repo2video/stages/s2_context_compactor.py` (new), `repo2video/infra/repo_tools.py`, `repo2video/stages/s2_explore_facts.py`, `tests/test_s2_explore_facts.py`
    - > **[设计修正]**
      > - **原设计问题**：① “重复读取去重”原定无条件拦截本轮所有已读区间，但当早期 `read_repo_file` 观测已被分层 Observation Masking 折叠（逐行源码已从上下文抹除），或宿主校验拒绝引用后提示模型 `Re-read the exact files with read_repo_file and resubmit` 时，去重器若仍拒绝返回源码会导致模型**既看不到旧观测又读不到新源码的死锁**；② `read_repo_file` 单次最多返回 250 行，而 `FactDraft` 强制跨度 `<= 80` 行，若折叠摘要只留文件首尾行号，模型在提交时无法切出合法的 `<= 80` 行函数子区间。
      > - **改为**：去重拦截**仅对当前仍处于未折叠（unmasked）完整保留窗口内的观测生效**，已被 Masking 折叠的历史区间或处于宿主校验纠错轮次（`correction_turns > 0` 刚触发拒绝后）的重读请求一律放行并刷新窗口；同时在折叠 `read_repo_file` 观测时，提取并保留该行区间内的函数/类/结构体定义行号锚点（`symbol_anchors: name@Lstart`），确保模型即使不重读也能精确引用合法行号。
    - Details:
      - **活跃窗口重复读取去重**：追踪当前上下文中**尚未被折叠**的 `(relative_path, line_start, line_end)` 区间；仅当重复请求的区间已被某个未折叠观测完全覆盖且未发生宿主引用驳回时，返回紧凑提示（`Already present in full at step <k> (<path>:<start>-<end>); reuse it or read another range`）；
      - **带符号锚点的分层 Observation Masking**：保留最近 `K=3` 轮完整工具观测；当累计消息估算超过软阈值（如 `24k` chars / `6k` tokens）时，将更早期的 `read_repo_file` / `search_repo_files` / `list_repo_files` 观测确定性折叠为结构化占位摘要（保留 `<untrusted_repo_data>` 围栏、文件路径、精确起止行号、区间内提取的 `symbol@line` 锚点列表、首尾行预览与观测 SHA-256）；
      - **硬阈值收敛保护**：接近上下文或步数硬上限时注入收敛提示要求模型立即调用 `submit_fact_drafts`，并在 `trace.jsonl` 记录 `context_compaction` 事件（压缩前后 chars/tokens 估算、折叠条数、活跃窗口去重次数）；
      - 将 `compaction_enabled` 纳入 `S2` `StageFingerprint.config_hash` 并递增阶段配置指纹，支持 A/B 对比且不污染缓存。
    - Acceptance: 离线 `ScriptedLLMClient` 测试证明：① 未折叠窗口内重复读取被拦截；② 超过软阈值触发折叠后再次读取同一文件**不会死锁**而能正常放行；③ 压缩后摘要保留精确符号行号且 100% 通过宿主 SHA-256 切片编译。
    - _Goals: O2_

  - [x] 2.2 全链路透传压缩开关并产出隔离工作区 S2 Ablation 对比实验数据
    - Files: `repo2video/cli/__init__.py`, `repo2video/orchestrator/state_machine.py`, `docs/benchmark_report.md`, `tests/test_cli_init_env.py`
    - > **[设计修正]**
      > - **原设计问题**：原 Files 清单漏掉了 `repo2video/orchestrator/state_machine.py`，导致 CLI 新增的 `--no-s2-compaction` 无法传入 `run_s2_explore_facts()`；且未要求 `resume` 子命令对齐该参数及实验工作区隔离。
      > - **改为**：补齐 `CLI (build & resume) -> OrchestratorStateMachine.run(s2_compaction=...) -> run_s2_explore_facts(enable_compaction=...)` 全链路透传，并在两个独立 `run_id` 工作区上运行开启 vs. 关闭对比实验。
    - Details: 为 CLI `build` 与 `resume` 子命令增加 `--no-s2-compaction` 开关（默认开启压缩），在同一真实仓库使用独立 `run_id` 对比开启前 vs. 开启后的 S2 `prompt_tokens`、`cached_tokens`、S2 耗时与 `verified_fact_count` 召回率，将结果写入 `docs/benchmark_report.md` 的 Ablation 章节。
    - Acceptance: CLI 参数透传单测通过；形成可复现的量化对比表（Token 消耗显著下降、Fact 召回率保持不降）。
    - _Goals: O2_

- [ ] 3. 根治 Gate A 布局缺陷、补齐零新原生依赖多帧 Contact Sheet 并跑通 Gate B (`M7`: `O3`)
  - [ ] 3.1 修复 Remotion 前端确定性布局缺陷、高度预算连锁裁剪与保底降级假阳性
    - Files: `packages/remotion-studio/src/chrome/VideoCanvas.tsx`, `packages/remotion-studio/src/chrome/SyncedCaptionOverlay.tsx`, `packages/remotion-studio/src/primitives/DiagramSlotCanvas.tsx`, `packages/remotion-studio/src/scenes/HeroHookScene.tsx`, `packages/remotion-studio/src/scenes/CodeSpotlightScene.tsx`, `packages/remotion-studio/src/scenes/SplitMechanismScene.tsx`, `packages/remotion-studio/src/scenes/TopologyFlowScene.tsx`, `packages/remotion-studio/tests/domAudit.test.ts`, `packages/remotion-studio/package.json`, `repo2video/stages/s6_verify_repair.py`
    - > **[设计修正]**
      > - **原设计问题**：
      >   1. **垂直空间连锁裁剪**：`VideoCanvas` 底部预留从 `112px` 增至 `176px` 后，主内容区可用高度从 `~719px` 骤降至 `~655px`；若不缩减 `CodeSpotlight`（原 18 行需 `~718px`）与 `SplitMechanism` 左栏（原 14 行代码 + 底部未挂 `auditProps` 的 `callout` 共需 `~666px`）的可见行数，代码窗口底部与 `callout` 会被 `overflow: hidden` 硬腰斩；
      >   2. **漏改 `TopologyFlowScene.tsx`**：该组件硬编码 `canvasH = 620`，标题折行时同样会突破 `655px` 下界；
      >   3. **椭圆截断触发二次 `text_overflow`**：`DiagramSlotCanvas` 节点 `label` 写了 `nowrap + ellipsis`，在 Chromium 中省略号截断依然令 `scrollWidth > clientWidth`，4 节点 `LR` 窄宽（`~175px`）修完 `safe_zone_breach` 后会立刻改爆 `text_overflow`；
      >   4. **前端单测漏跑 & 保底降级假阳性**：`packages/remotion-studio/package.json` 的 `"test"` 仅执行了 `layout.test.ts` 而漏跑 `domAudit.test.ts`；同时真实 E2E 账本中 `attempt_999`（SafeFallback）实际全部 `passed: false`，但 `s6_verify_repair.py` 硬编码了 `all_passed_or_degraded = True`。
      > - **改为**：同步按 `~655px` 新安全高度重算各场景内部预算与可见代码行数，为 `SplitMechanism` 的 `callout` 补挂 `auditProps`，将 `TopologyFlowScene` 纳入弹性高度改造，`DiagramSlotCanvas` 节点标题允许 2 行折行，修复 `package.json` 测试脚本，并要求保底降级版式 100% 真过 Gate A 且如实计算 `all_passed_or_degraded`。
    - Details:
      - **修复 1（字幕区严格隔离）**：`VideoCanvas` 底部预留高度提升至 `176px` 使安全内容区下沿严守 `y <= 848px`，`SyncedCaptionOverlay` 限制最大 2 行 + `maxHeight` 约束，彻底消除 `code_win` / `code_panel` / `diagram_node` 与 `caption` 的重叠碰撞；
      - **修复 2（DiagramSlot 与 TopologyFlow 弹性尺寸 + 节点防溢出）**：`DiagramSlotCanvas` 调用 `computeDiagramPrimitiveRects(slot, innerW, innerH)`（扣除 `padding * 2`）与内层画布严格对齐，节点 `label` 支持最多 2 行折行与紧凑字号避免窄节点 `scrollWidth > clientWidth`；`SplitMechanismScene` 右侧 `DiagramSlotCanvas` 与 `TopologyFlowScene` 画布均改为根据剩余容器高度自适应（不再硬编码 `620px`）；
      - **修复 3（HeroHook 标题 3px 溢出）**：调优 `HeroHookScene` `<h1>` `lineHeight` / `paddingBottom` 容差，消除 `scrollHeight(95) > clientHeight(92)` 误报；
      - **修复 4（焦点行居中滑动窗口 + 适配 `655px` 高度的行数预算）**：`CodeSpotlightScene` 可见窗口调整为 `14` 行、`SplitMechanismScene` 调整为 `10` 行（并为左侧 `callout` 补挂 `auditProps`），基于 `activeStep.focus_start_line..focus_end_line` 计算居中滑动窗口，确保长源码切片任意焦点行与底部 `callout` 均完整可见且不裁剪；
      - **修复 5（测试脚本与保底真过检）**：将 `packages/remotion-studio/package.json` 的 `"test"` 改为运行 `tests/layout.test.ts` 与 `tests/domAudit.test.ts`；在 `s6_verify_repair.py` 中将 `all_passed_or_degraded` 改为基于每镜最终状态（通过或 `attempt_999` 实测 `final_ga.passed`）如实判定。
    - Acceptance: `remotion-studio` 全部单测通过；新增 DOM 几何回归测试覆盖 2 行中英文字幕 + `655px` 内容高 + 长代码切片焦点平移 + 4 节点 `LR` `split_mechanism`；在已有真实仓库 DSL 上重跑 Gate A 首过率达到 `>= 80%`，且任何触发 `degrade_scene_to_safe_archetype` 的保底镜 `final_ga.passed == True`。
    - _Goals: O3_

  - [ ] 3.2 基于热 Chromium 合成多帧 Contact Sheet 并全链路修复 Gate B 假分数问题
    - Files: `packages/remotion-studio/cli/verify-scenes.ts`, `repo2video/contracts/verification.py`, `repo2video/stages/s6_verify_repair.py`, `repo2video/evals/benchmark_report.py`, `packages/schema/src/generated.ts`, `packages/schema/schemas/*.json`, `packages/showroom-web/src/components/ThreeAxisScorecard.tsx`, `packages/showroom-web/tests/auditContext.test.ts`, `tests/test_s6_verify_repair.py`, `tests/test_s7_render_bundle.py`, `tests/test_benchmark_report.py`, `ai-workflow/STATES.md`
    - > **[设计修正]**
      > - **原设计问题**：① 将 `mean_visual_quality_score` / `mean_narrative_alignment_score` 改为 `float | None` 时，原 Files 漏掉了前端 `ThreeAxisScorecard.tsx`（直接调用 `.toFixed(1)` 会导致 `tsc` 编译报错及静态 Showroom 白屏崩溃）与静态包重构建；② `benchmark_report.py` 的 Markdown 表 1 原本根本没有 Gate B 视觉与叙事对齐评分列，改了契约也无法在报表中体现评分或 `skipped`；③ `remotion-studio` 未安装 `sharp` / `canvas` 等原生图像库，盲目引入易在 Windows + pnpm 环境引发二进制编译问题；④ 未递增 `S6_STAGE_VERSION` 与同步 `ai-workflow/STATES.md`。
      > - **改为**：直接复用 `verify-scenes.ts` 已启动的热 Chromium 实例，用内存 HTML Grid/Canvas 将多帧 `renderStill` 截图连同清晰的 `frame` + `beat_id` 标签排版后一次性 `page.screenshot` 输出高清 2x2 / 3x2 Contact Sheet PNG（**零新增 npm 原生依赖**）；补齐 `ThreeAxisScorecard.tsx` 空值渲染（显示 `Skipped (Gate B off)`）并重新构建 `packages/showroom-web/dist`；在 `benchmark_report.py` 表 1 新增 `Visual (VLM)` 与 `Align (VLM)` 列；递增 `S6_STAGE_VERSION = "1.1"` 并同步更新 `ai-workflow/STATES.md`。
    - Details:
      - `verify-scenes.ts` 采集同一 Scene 各 Beat 的代表性 `steadyStateFrames`（最多 6 帧），在复用 Chromium Page 中渲染带帧号、`beat_id` 与场景 ID 水印条的 2x2 / 3x2 网格拼图保存为 Contact Sheet PNG，供 Gate B VLM 审查跨 Beat 视觉演进与 `expected_visual_entities`；
      - 将 `ThreeAxisQualitySummary` 的 `mean_visual_quality_score` 与 `mean_narrative_alignment_score` 类型改为 `float | None = Field(default=None, ge=0.0, le=10.0)`；当 `skip_gate_b=True` 或未执行 Gate B 时写入 `None`（绝不硬编码 `9.0`）；
      - 运行 `scripts/export_schemas.py` 同步 JSON Schema 与 `generated.ts`；更新 `ThreeAxisScorecard.tsx` 对 `null` 显示 `Skipped` 并重新执行 `vite build` 更新 `packages/showroom-web/dist`；在 `benchmark_report.py` 的质量总表与 `aggregate` 中新增 VLM 双维均分字段（无数据时渲染 `skipped`）。
    - Acceptance: `export_schemas.py --check`、三套 `tsc` 与前后端单测全部通过；真实多模态模型（Gemini / OpenAI Vision）端到端跑通 Gate B 审查并产出真实评分，`--skip-gate-b` 模式下 Showroom 与 Benchmark 报表均如实显示 `Skipped` / `skipped`；Contact Sheet PNG 含多 Beat 标注画面。
    - _Goals: O3_

- [ ] 4. 端到端性能砍半：S6/S7 预打包复用与 S4/S6 跨线程安全有界并发 (`M7`: `O4`)
  - [ ] 4.1 抽取跨线程取消辅助器，消除 S6 重复打包/冷启 Chromium 并实现有界并发修复
    - Files: `repo2video/infra/concurrency.py` (new), `packages/remotion-studio/cli/verify-scenes.ts`, `repo2video/stages/s6_verify_repair.py`, `repo2video/evals/fault_cases.py`, `tests/test_s6_verify_repair.py`, `ai-workflow/STATES.md`
    - > **[设计修正]**
      > - **原设计问题**：① `CancellationToken` 保存在 Python `ContextVar` 中，标准库 `ThreadPoolExecutor.submit()` 默认不拷贝父线程 `Context`，工作线程内 `is_cancelled()` 永远为 `False`，导致 Ctrl-C 取消失效；② S6 重构为按轮次批量调用 `gate_a_runner.verify_scenes(...)` 时，原 Files 漏列了离线故障注入 `repo2video/evals/fault_cases.py` 与状态契约文档 `ai-workflow/STATES.md`。
      > - **改为**：新增轻量 `repo2video/infra/concurrency.py` 封装 `run_bounded_parallel()`，内部强制通过 `contextvars.copy_context().run` 向工作线程传播 `CancellationToken`，并在任务派发前检查取消标志快速短路；重构 S6 为“每轮批量 Gate A 校验 + 失败子集有界并发 LLM/VLM 修复”，保持与 `_ScriptedGateARunner` `(scene_id, attempt_index)` 契约兼容并同步登记至 `STATES.md`。
    - Details:
      - 为 `verify-scenes.ts` 增加 `--serve-url <bundle_dir_or_url>` 与独立预打包入口（如 `cli/prepare-bundle.ts` 或 `--emit-bundle-dir`），使单次运行仅执行 **1 次** Webpack `bundleProject()` 并在所有重试轮次复用；
      - 重构 `run_s6_verify_repair`：Attempt 0 **一次性传入全部 `scene_ids`** 单次热 Chromium 完成全片初检；后续重试轮次仅批量传入未通过的 `scene_ids`（以及 Gate B 打补丁后的待复检集合），将 Chromium 启动次数从 15–19 次压至 1–3 次；
      - 使用 `run_bounded_parallel(max_workers=4)` 并发执行多场景 Gate A LLM 修补与 Gate B VLM 审查，完成后按原始 `scene_id` 顺序确定性归并至 `GateVerificationLedger`。
    - Acceptance: `s6_verify_repair` 在全通过路径下仅调用 1 次 `verify_scenes`；取消令牌在并发工作线程内验证生效；`repo2video eval --offline` 全部故障注入用例零回归通过；实测 S6 耗时从 250–301s 降至 `< 60s`。
    - _Goals: O4_

  - [ ] 4.2 S4 TTS 逐句有界并发合成与 EdgeTTS 瞬断退避重试
    - Files: `repo2video/stages/s4_synth_timeline.py`, `repo2video/tts/edge_provider.py`, `tests/test_s4_and_orchestrator.py`, `tests/test_tts_providers.py`, `ai-workflow/STATES.md`
    - > **[设计修正]**
      > - **原设计问题**：① 同样受 `ThreadPoolExecutor` 丢失 `ContextVar` 取消令牌问题影响；② `EdgeTTSProvider.synthesize_wav` 目前零重试，4 路并发连接微软免费 WebSocket 端点极易偶发瞬断或 403 导致整阶段直接失败。
      > - **改为**：复用 `run_bounded_parallel(max_workers=4)` 传播 `CancellationToken`，并为 `EdgeTTSProvider.synthesize_wav` 增加 2 次指数退避重试（仅对网络/WebSocket 瞬断重试，配置错误快速失败）。
    - Details: 并发合成所有唯一 Beat 语音片段，严格按 `script.scenes -> beats` 原始顺序组装 `segments_by_beat` 与 `master_audio.wav`，保证输出字节与采样级时间轴 100% 确定性一致（音频同步误差 `<= 16.67ms`）。
    - Acceptance: 离线并发测试验证与串行输出 SHA-256 字节完全一致，取消传播与 EdgeTTS 瞬断重试单测通过；实测 S4 耗时显著下降。
    - _Goals: O4_

  - [ ] 4.3 S6→S7 跨阶段复用 Remotion 预打包产物与 MP4 有界多核渲染加速
    - Files: `packages/remotion-studio/cli/render-mp4.ts`, `repo2video/stages/s6_verify_repair.py`, `repo2video/stages/s7_render_bundle.py`, `repo2video/orchestrator/state_machine.py`, `tests/test_s7_render_bundle.py`
    - > **[设计修正（新增子任务）]**
      > - **原设计问题**：O4 目标要求“端到端总耗时压至 5 分钟（300s）以内”，但实测 `docs/benchmark_report.md` 中 `S7` 单阶段即耗时 **`165–234s`**（`render-mp4.ts` 又重复跑了一次 Webpack `bundleProject` 且 `renderMedia` 未显式调优多核 `concurrency`）；若不优化 S7，即便 S6 降至 45s、S4 降至 20s，全流程仍需 `~540s`（9 分钟），时间账本无法闭合。
      > - **改为**：打通 S6→S7 预打包目录复用（或将 `master_audio.wav` 注入共享/预构建 bundle 的静态资源），消除 S7 二次 Webpack 打包开销，并在 `render-mp4.ts` 支持可配置的合理渲染并发度（`REMOTION_CONCURRENCY` / 自动按 CPU 核心数有界设定），将 S7 耗时压至 `60–90s` 区间。
    - Details:
      - 支持在工作区临时目录缓存当前代码版本的 Remotion Webpack bundle，供同一运行内的 S6 `verify-scenes.ts` 与 S7 `render-mp4.ts` 共同复用（当 `--from-stage s7_render_bundle` 单独运行且无预打包目录时自动回退现场打包）；
      - 在 `render-mp4.ts` 为 `renderMedia` 配置有界多核 `concurrency`（默认 `Math.max(2, Math.min(6, Math.floor(os.cpus().length / 2)))`，支持环境变量覆盖以防内存受限机器 OOM）。
    - Acceptance: 单测覆盖预打包复用与缺失回退两条路径；实测全流程（S1→S7）端到端总耗时降至 **5 分钟（300s）以内**。
    - _Goals: O4_

  - [ ] 4.4 Checkpoint — 运行全套静态与单测门禁验证零回归
    - Details: 依次通过 `.venv\Scripts\python.exe scripts/export_schemas.py --check`、`.venv\Scripts\pytest.exe`、`.venv\Scripts\ruff.exe check .`、`.venv\Scripts\mypy.exe repo2video scripts tests`、三套 `tsc.cmd`、`packages/remotion-studio` 与 `packages/showroom-web` 的 `tsx --test` 前端单测、`.venv\Scripts\python.exe -m repo2video eval --offline`，以及 `scripts/ai_verify.py` 校验。

---

### P1 — 高价值 Agent 架构演进（精准命中 JD 关键词）

- [ ] 5. 暴露标准 MCP Server (`repo2video mcp-serve`) (`M8`: `O5`)
  - [ ] 5.1 实现符合单向分层门禁、零 `stdout` 污染与路径围栏的 MCP Server 适配层
    - Files: `pyproject.toml`, `uv.lock`, `repo2video/cli/mcp_server.py` (new), `repo2video/cli/__init__.py`, `repo2video/orchestrator/state_machine.py`, `tests/test_mcp_server.py` (new), `README.md`
    - > **[设计修正]**
      > - **原设计问题**：
      >   1. **单向分层门禁逃逸与锁文件遗漏**：原计划新建顶层 `repo2video/mcp/`，但 `tests/test_layering.py` 的 `LAYER_RANKS` 仅登记了 7 层（未登记目录会被 AST 检查静默跳过），且若修改 7 层定义字符串会直接触发 `tests/test_ai_workflow_sync.py` 报错；同时修改 `pyproject.toml` 漏列了红线要求的 `uv.lock`；
      >   2. **MCP `stdio` 帧损坏与信号劫持**：MCP `stdio` 传输独占 `sys.stdout` 收发 JSON-RPC，而 `OrchestratorStateMachine.run()` 是同步阻塞方法且会调用 `GracefulInterruptHandler().install()` 劫持进程 `SIGINT` 信号，若直接在异步事件循环主线程调用会卡死心跳并污染信号/标准输出；
      >   3. **本地路径越界扫描风险**：现有 `inspect-repo` 直接调用 `build_repo_overview()` 未跑 `enforce_repo_safety_quotas` 亦无工作目录限制，暴露为 MCP Tool 后可能被诱导扫描宿主机任意敏感目录。
      > - **改为**：① 将 MCP Server 实现在组装层 `repo2video/cli/mcp_server.py`（天然处于 `cli` 层受 `test_layering.py` 与 `TID251` 监管，无需破坏 7 层架构不变量），并同步更新 `uv.lock`；② 为 `OrchestratorStateMachine.run()` 新增 `install_signal_handlers: bool = True` 参数（MCP 模式传 `False`），在 MCP Handler 内使用 `anyio.to_thread.run_sync` 后台线程运行同步管线，并重定向内部标准输出至 `sys.stderr` 确保 `stdout` 纯净；③ 对本地仓库路径入参强制执行 `--allowed-roots` 目录白名单（默认当前工作目录）+ `enforce_repo_safety_quotas` 安全配额校验。
    - Details:
      - 引入官方 `mcp` Python SDK（stdio transport）并同步锁文件 `uv.lock`，新增 CLI 子命令 `repo2video mcp-serve [--runs-dir runs] [--allowed-root <dir>]`；
      - 暴露 4 个核心 MCP Tools：
        1. `inspect_repo(repo_path)` — 经允许根目录与 `enforce_repo_safety_quotas` 校验后的确定性只读结构扫描（零 LLM 消耗）；
        2. `verify_repo_facts(target, max_steps=15)` — 后台线程运行 `S1->S2`（支持 GitHub HTTPS 白名单 URL 或受控本地目录），返回经宿主 SHA-256 切片验真的 `FactStore` JSON；
        3. `inspect_run(run_id)` — 只读查询已有运行的三维质量评分、Token/Cost、缓存状态与产物路径（严防 `run_id` 路径穿越 `..`）；
        4. `build_repo_video(target, lang="zh", until_stage="s7_render_bundle", skip_gate_b=False)` — 触发完整或阶段性视频编译；
      - 复用全部不可信仓库安全边界（HTTPS GitHub 白名单、symlink 拦截、子进程环境变量脱敏）。
    - Acceptance: `test_layering.py` 与 `test_ai_workflow_sync.py` 100% 通过；离线测试使用 `ScriptedLLMClient` 端到端验证 MCP `list_tools`、`call_tool`（含路径穿越拦截、`stdout` 零杂音、后台线程无信号冲突）返回合法结构化结果，并在 `README.md` 附带 Cursor / Claude Desktop / Antigravity MCP 配置示例。
    - _Goals: O5_

- [ ] 6. S2 Map-Reduce 分治探索（大仓库 Context Isolation） (`M8`: `O5`)
  - [ ] 6.1 实现支持深层目录均衡分片、专用子批次契约与宿主配额归并的并发 Explorer Sub-agent
    - Files: `repo2video/stages/s2_mapreduce.py` (new), `repo2video/stages/s2_explore_facts.py`, `repo2video/orchestrator/state_machine.py`, `repo2video/cli/__init__.py`, `tests/test_s2_explore_facts.py`, `ai-workflow/STATES.md`
    - > **[设计修正]**
      > - **原设计问题**：① 直接让子 Agent 复用 `FactSubmissionBatch(min_length=4, max_length=20)` 并在归并后塞入 `FactStore(min_length=4, max_length=25)`，会导致小型子目录凑不够 4 条校验报错，而 3–4 个子 Agent 合并出 `> 25` 条事实又会直接撑爆 `FactStore` 上限崩溃；② 仅按 `top_directories` 拆分在单主目录仓库（如 90% 代码位于 `src/`）下会退化为单分片过载；③ 原 Files 漏掉了 `state_machine.py` / `cli/__init__.py` 参数透传、`StageFingerprint.config_hash` 模式隔离以及跨线程 `CancellationToken` / `TraceWriter` `parent_id` 树挂载。
      > - **改为**：定义局部专用契约 `SubAgentFactBatch(module_summary, drafts: min_length=1, max_length=8)`；分片器在单一顶层目录文件占比 `> 60%` 时自动下钻二级子目录并按文件数均衡聚合成 2–4 个互不重叠分片；宿主归并时统一执行 `compile_verified_fact`，按 `(posix_path, start_line, end_line)` 去重后依据证据优先级（`source_code > benchmark/test_case > config > documentation`）确定性排序截断至 `<= 25` 条并重排规范 `fact_id`；通过 `run_bounded_parallel` 传播取消令牌并用 `TraceWriter` 显式 `parent_id` 完整记录分治子任务树。
    - Details:
      - 在 CLI `build` / `resume` 与 `OrchestratorStateMachine.run()` 新增 `--s2-mode {auto,single,mapreduce}`（`auto` 模式下当 `manifest.scanned_file_count >= 60` 自动启用 `mapreduce`），并将生效模式写入 `S2` `StageFingerprint.config_hash`；
      - 确定性分片规划器将仓库文件树划分为 2–4 个均衡只读分片（保留根目录入口/README 概览供全局一句话总结合成），并发启动上下文完全隔离的只读 Explorer Sub-agent（各自拥有独立消息历史、独立 `s2_context_compactor` 与 `max_steps=10` 预算）；
      - 宿主汇总各分片草稿、过滤局部失败（只要有效验真事实总数 `>= 4` 即容错放行，否则清晰报错或回退），确定性归并为单一合法 `FactStore`，并在 `ai-workflow/STATES.md` 登记 S2 探索模式契约。
    - Acceptance: 离线测试覆盖多顶层目录仓库、单 `src/` 深层目录自动下钻分片、超过 25 条候选事实的确定性裁剪去重、单子任务异常全局容错，以及 `trace.jsonl` 中 `parent_id` 分治树完整性。
    - _Goals: O5_

---

### P2 — 跨语言 Benchmark 成绩单与在线作品集展示

- [ ] 7. 补齐第 3 个跨语言仓库 Benchmark 与多仓库在线 Showroom Demo (`M9`: `O6`)
  - [ ] 7.1 实测跑通 3 语种完整 Benchmark（含真实 Token/Cost、Gate A 80%+、Gate B VLM）
    - Files: `docs/benchmark_report.md`, `docs/benchmark_report.json`
    - Details:
      - 使用优化后的 v1.2 管线重跑 `DM-Code-Agent`（Python）、`esp32-s3-edge-gateway`（C），并新增第 3 个 TypeScript / Go / Rust 开源仓库；
      - 全程开启 Gate B（多模态 VLM 审查）与 S2 上下文压缩，生成含三轴质量分（含 VLM Visual & Alignment 实测均分）、真实 Token/Cost、S2 压缩 Ablation 与 S6/S7 加速前后对比的完整成绩单。
    - Acceptance: `docs/benchmark_report.md` 覆盖 3 种语言，零 `n/a` 指标，Gate A 首过率 `>= 80%`，Gate B 有真实评分数据，端到端单仓耗时 `< 5 分钟`。
    - _Goals: O6_

  - [ ] 7.2 升级 Showroom 支持多仓库 Demo 切换并配置一键静态托管发布
    - Files: `packages/showroom-web/src/App.tsx`, `packages/showroom-web/tests/auditContext.test.ts`, `scripts/publish_showroom_demo.py` (new), `tests/test_publish_showroom_demo.py` (new), `README.md`
    - > **[设计修正]**
      > - **原设计问题**：`packages/showroom-web/src/App.tsx` 硬编码仅请求同目录下的单份 `./render_bundle.json` 与 `./video.mp4`，导致部署到 GitHub Pages 后无法在同一个在线入口切换查看 Task 7.1 产出的 3 个跨语言标杆仓库；且若原样拷贝 `contact_sheets/` 全部历史未引用截图会无谓增大静态站点体积。
      > - **改为**：为 `showroom-web` 增加可选 `./demos_manifest.json` 探测与 `?demo=<slug>` URL 参数 / 顶栏仓库切换器（当单次运行 `dist/showroom/` 下不存在 `demos_manifest.json` 时，100% 保持原 `./render_bundle.json` 行为零破坏）；`publish_showroom_demo.py` 负责将多个指定 `run_id` 精简打包为统一静态站点（仅保留 `gate_ledger` 实际引用的 Contact Sheets 并生成 `demos_manifest.json`）。
    - Details:
      - 升级 `App.tsx` 支持多仓库索引清单切换（同步切换视频源、源码证据面板与 Gate 自愈抽屉的 Contact Sheet 相对路径前缀），重新构建 `packages/showroom-web/dist`；
      - 编写 `scripts/publish_showroom_demo.py` 支持指定多个 `--run-id` 输出可直接部署到 GitHub Pages / Cloudflare Pages 的精简静态目录（校验单文件体积限制与静态引用完整性）；
      - 在 `README.md` 顶部补充在线 Showroom 链接、v1.2 架构演进图、MCP Server 接入指南与 3 语种量化成绩单摘要。
    - Acceptance: 单仓库兼容模式与多仓库 `demos_manifest.json` 模式单测及本地静态 HTTP 预览零报错；静态包所有引用资源（MP4 / JSON / Contact Sheets）零 404，`README.md` 展示清晰直观。
    - _Goals: O6_
