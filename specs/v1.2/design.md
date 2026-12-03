# Design & Technical Audit Notes: repo2video v1.2

> 配套执行清单：[specs/v1.2/tasks.md](tasks.md)
> 本文档承接 v1.2 规划期的代码级瓶颈审计、备选方案取舍（Why Not）与跨模块排雷结论，使 `tasks.md` 保持纯粹的目标态执行指令。

---

## 1. 背景与 E2E 瓶颈基线

基于 MVP v1.1 在两份真实仓库（`dm_code_agent_m4_e2e` Python、`esp32_s3_edge_gateway_e2e` C）上的端到端运行产物审计，定位出四大核心工程短板：

1. **Token 与成本盲区（`O1`）**：`trace.jsonl` 未采集真实 `prompt / completion / cached tokens`，且追加式日志在 `resume` 后被重复累加，导致 `docs/benchmark_report.md` 出现 `Tokens: n/a`；同时 `OpenAIProvider` 在多轮工具调用与推理模型参数（`temperature`）上存在协议兼容隐患。
2. **S2 多轮探索上下文膨胀（`O2`）**：`S2_EXPLORE_FACTS` 工具观测随轮次累积，但若盲目做全局读去重或低阈值逐轮原地改写，既可能造成“旧观测已折叠 + 重读被拦截”的死锁，也会击穿现代 LLM 的自动前缀 KV Cache。
3. **Gate A 首过率偏低（42.9%–50.0%）与 Gate B 未闭环（`O3`）**：字幕叠层与内容区下沿冲突、`DiagramSlotCanvas` 内边距未扣除、`nowrap + ellipsis` 触发二次 `text_overflow`；且 `--skip-gate-b` 时 `ThreeAxisQualitySummary` 硬编码写入 `9.0` 假分，`attempt_999` 保底降级亦存在未过检假阳性。
4. **端到端耗时过长（历史记录约 758s–802s）（`O4`）**：`S6`（250s–302s）每次场景校验均冷启 Webpack 打包与 Chromium；`S7`（165s–234s）再次重复 Webpack 打包且未显式调优多核渲染并发度；`S4` TTS 与 `S6` 修补均为纯串行。历史 benchmark 同时包含失败、resume 和不同阶段重跑，阶段耗时合计不能直接当成一次完整运行的端到端时间。

---

## 2. 各里程碑关键设计决策与排雷记录

### 2.1 `M6`（`O1` + `O2`）：可观测性加固与 KV Cache 友好型上下文压缩（已落地复盘）

- **禁用实例级可变 `last_usage`（Why Not）**：
  - *放弃方案*：在 `LLMClient` 实例挂载可变属性 `self.last_usage` 供调用方事后读取。
  - *原因与定案*：后续 `S6` 与 `S2 Map-Reduce` 存在多线程共享同一 `llm` 实例并发调用，可变属性会发生跨线程覆盖丢账；且 `--llm deepseek` 复用了 `OpenAIProvider`，按类名计价会算错。最终采用线程安全 `usage_callback: Callable[[LLMUsage], None]` + 按 `model` 前缀匹配单价表，并对 `TraceWriter` 加 `threading.RLock` 与显式 `parent_id` 分支挂载（详参 [20261127-llm-usage-tracing-and-openai-hardening.md](../../docs/changes/20261127-llm-usage-tracing-and-openai-hardening.md)）。
- **S2 上下文压缩：从激进原地折叠演进为「源头限流 + 高水位批量折叠」**：
  - *实测证伪*：初版 `24k–48k` chars 逐轮原地折叠早期工具消息，使 OpenAI 自动前缀缓存命中率从 `52.5%` 暴跌至 `20.7%`，并因折叠 `list_repo_files` 诱发额外探测轮次（总成本反增至 `$0.1816`）。
  - *最终定案*：① 探测工具源头预算限流（`list_repo_files <= 120`、`search_repo_files <= 35 / 6k chars`、`outline_repo_symbols <= 30 / 6k chars`）零缓存破坏；② 活跃未折叠窗口内重复读取拦截（宿主驳回后自动放行防死锁，折叠摘要保留 `symbol@L<line>` 行号锚点）；③ `80k` chars 高水位批量折叠 + `2` 步冷却期且保留轻量目录清单，实测缓存命中率升至 `69.4%`、Uncached Prompt 降 `13.3%`、单条验真事实成本降 `6.0%`（详参 [20261127-s2-context-compaction.md](../../docs/changes/20261127-s2-context-compaction.md)）。

### 2.2 `M7`（`O3`）：Remotion 垂直空间预算账本、前端测试门禁与 Gate B 真分值

1. **`655px` 主内容高度连锁预算（防裁剪）**：
   - 将 `VideoCanvas` 底部字幕预留区从 `112px` 抬升至 `176px`（内容安全下沿 `y <= 848px`）后，主内容区可用净高从 `~719px` 降至 `~655px`。
   - 必须同步下调各场景内部预算：`CodeSpotlightScene` 可见代码窗口调为 `14` 行、`SplitMechanismScene` 左栏调为 `10` 行（并为底部 `callout` 补挂 `auditProps` 纳入几何监管），同时基于 `activeStep.focus_start_line..focus_end_line` 计算居中滑动窗口；`TopologyFlowScene` 与 `SplitMechanismScene` 右栏画布取消硬编码 `620px`，改为按容器剩余高度自适应。
2. **`DiagramSlotCanvas` 内边距与双行标签**：
   - 调用 `computeDiagramPrimitiveRects(slot, innerW, innerH)` 时扣除两侧 `padding * 2`；节点 `label` 取消单行 `nowrap + ellipsis`（Chromium 下省略号截断仍令 `scrollWidth > clientWidth` 触发 `text_overflow`），改为紧凑字号 + 最多 2 行折行。
3. **前端测试脚本漏跑与主验证链闭环**：
   - 现状 `packages/remotion-studio/package.json` 的 `"test"` 仅执行了 `layout.test.ts` 而漏跑 `domAudit.test.ts`；同时 `AGENTS.md` 的 `Verification Commands` 仅含 `tsc.cmd` 而未执行前端单测。因此 Task `3.1` 需修复 `package.json` 并将 `remotion-studio` 与 `showroom-web` 的 `tsx --test` 同步纳入 `AGENTS.md`、`ai-workflow/MEMORY.md` 与 `scripts/ai_verify.py` 命令键映射。
4. **保底降级真过检与 Gate B 可空分值**：
   - `s6_verify_repair.py` 不再硬编码 `all_passed_or_degraded = True`，而是依据每镜最终状态（通过或 `attempt_999` 保底实测 `final_ga.passed == True`）如实计算；
   - Contact Sheet 直接复用 `verify-scenes.ts` 已启动的热 Chromium 页面，用内存 HTML Grid 将同一 Scene 多 Beat 代表帧（最多 6 帧）排版截图合成高清 PNG，**零新增 `sharp`/`canvas` 等原生二进制依赖**；
   - `ThreeAxisQualitySummary` 的两项 VLM 均分改为 `float | None = None`，彻底清除 `--skip-gate-b` 硬编码 `9.0` 假分，同步更新 `ThreeAxisScorecard.tsx` 空值渲染（`Skipped`）、重构建 `showroom-web/dist`、扩展 `benchmark_report.py` VLM 列并递增 `S6_STAGE_VERSION = "1.1"`。

### 2.3 `M7`（`O4`）：跨线程取消传播与 S6→S7 预打包音频共享架构

1. **`ContextVar` 取消令牌跨线程传播**：
   - `CancellationToken` 存于 Python `ContextVar`，标准库 `ThreadPoolExecutor.submit()` 默认不拷贝父线程上下文，会导致工作线程内 `is_cancelled()` 恒为 `False`。统一封装 `repo2video/infra/concurrency.py::run_bounded_parallel()`，内部强制使用 `contextvars.copy_context().run` 并在任务派发前检查取消标志短路。
2. **S6→S7 复用 Remotion Webpack 预打包时的 `master_audio.wav` 静态资源陷阱**：
   - *问题根因*：`Root.tsx` 通过 `<Audio src={staticFile(audioSrc)} />` 加载音轨，`render-mp4.ts` 原先在每次渲染前创建临时 `publicDir` 拷入 `master_audio.wav` 再执行 `bundleProject({ publicDir })`；而 `verify-scenes.ts` 打包时未传 `publicDir`。若 S7 直接复用无音频的 S6 Webpack bundle 目录，`staticFile("master_audio.wav")` 会 404 报错。
   - *解决方案*：由于 `S4` 在 `S6` 之前早已生成 `runs/<run_id>/media/master_audio.wav`，预打包步骤在构建共享 bundle（如 `runs/<run_id>/artifacts/.remotion_bundle/`）时，直接将 `master_audio.wav` 拷入预打包 `publicDir` 一并构建（或提供独立 `prepare-bundle.ts --public-dir`），使 S6 多次 `verify-scenes.ts --serve-url <bundle_dir>` 与 S7 `render-mp4.ts --serve-url <bundle_dir>` 共享同一份含完整静态资源的 bundle；当用户使用 `--from-stage s7_render_bundle` 且缓存 bundle 不存在或音频哈希变化时，`render-mp4.ts` 自动回退现场打包，保证 100% 独立可恢复。

### 2.4 `M8`（`O5`）：MCP Server 分层安全边界与 S2 Map-Reduce 配额归并

1. **MCP Server 架构位置与 `stdio` 纯净度**：
   - 置于组装层 `repo2video/cli/mcp_server.py`，天然受 `tests/test_layering.py` 与 `TID251` 监管，无需改动 7 层架构定义；
   - MCP `stdio` 独占 `sys.stdout` 传输 JSON-RPC：为 `OrchestratorStateMachine.run()` 增加 `install_signal_handlers: bool = True`（MCP 模式传 `False` 免劫持宿主信号），通过后台线程执行同步管线并将内部输出重定向至 `sys.stderr`；
   - 本地目录入参强制校验 `--allowed-roots` 目录白名单（防 `..` 穿越与敏感目录探测）+ `enforce_repo_safety_quotas`。
2. **S2 Map-Reduce 分片与上下界契约**：
   - 全局 `FactSubmissionBatch(4..20)` 与 `FactStore(4..25)` 不适合直接套用至单子目录分片（小子目录不足 4 条会误报错，4 个子 Agent 合并超 25 条会撑爆上限）；
   - 定义局部契约 `SubAgentFactBatch(module_summary, drafts: 1..8)`；当单一顶层目录（如 `src/`）文件占比 `> 60%` 时自动下钻二级目录均衡聚合成 2–4 个分片；宿主统一调用 `compile_verified_fact` 验真后按 `(posix_path, start_line, end_line)` 去重，并按证据等级（`source_code > benchmark/test_case > config > documentation`）确定性排序截断至 `<= 25` 条。

### 2.5 `M9`（`O6`）：多仓库静态 Showroom 向下兼容设计

- 单次运行 `runs/<run_id>/dist/showroom/` 默认仍读取同目录 `./render_bundle.json` 与 `./video.mp4`；
- `showroom-web` 启动时先探测可选 `./demos_manifest.json`（或 `?demo=<slug>`），存在时启用顶栏多仓库切换器并按选定 Demo 的路径前缀加载视频、源码切片与 Contact Sheets，不存在时 100% 保持原单仓库零配置行为；
- `scripts/publish_showroom_demo.py` 打包多运行站点时仅拷贝 `06_gate_ledger.json` 实际引用的 Contact Sheet PNG，剔除作废中间截图控制静态站点体积。

### 2.6 `O4` 性能目标与可比性校准

现有规格把“性能砍半”“S6 < 60s”“S7 60–90s”和“端到端 < 300s”并列，但没有固定机器、输出帧数、缓存状态或配对基线。C 仓库的 S1–S5 已耗时约 `202s`，因此 S6 `< 60s` 与 S7 `60–90s` 也不能保证总耗时低于 `300s`。三个 v1.2 benchmark 最近成功完整运行的 `run_end.duration_seconds` 约为 `596s`、`867s`、`823s`，而报表阶段求和约为 `623s`、`1069s`、`823s`；差异说明阶段最近成功耗时可能来自不同 resume 轮次。

公开同类项目没有给出可直接比较的全流程视频完成时限。GitDiagram 的架构文档给出 `300s` 路由预算和更短的应用截止时间，这是云端请求生命周期预算，不是视频生成完成时间 SLA；它还通过有界仓库摘录、持久化成功产物及独立渲染容器控制成本。PaperView 文档提供可选视频长度、草稿模式和分辨率，但没有声明端到端时限。codebase-flow-video 使用 Tree-sitter 代码图、变更文件增量解析和定向查询，并在渲染前校验覆盖与布局，也没有公布完成时限。

- GitDiagram: <https://github.com/ahmedkhaleel2004/gitdiagram/blob/main/docs/architecture.md>
- PaperView: <https://github.com/ssrajadh/paperview/blob/main/README.md>
- codebase-flow-video: <https://github.com/faizankhan789/codebase-flow-video>

因此 `300s` 不能作为所有仓库、所有输出规格的统一目标，也不能据同类项目宣称行业惯例。`O4` 保留“性能减半”的产品意图，将可验收目标改为固定三语言工作负载上 v1.2 相对 v1.1 配对基线的端到端墙钟耗时中位数降低至少 50%，逐仓库计算而不以快仓库抵消慢仓库。绝对耗时仍须报告，但只作为工作负载结果，不能在缺少规模分档和机器约束时作为通用门槛。

配对基准必须使用完整运行记录中的 `run_end.payload.duration_seconds`，而不是把每阶段最近一次成功耗时拼成总数。每个版本/仓库至少运行三次，并固定仓库 commit、机器、模型/TTS、Gate 配置和目标成片时长；同时报告每次耗时、中位数、输出帧数与质量门禁结果。配对条件或样本不足时，性能判定为 `UNKNOWN`。
