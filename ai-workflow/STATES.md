# 项目状态机与契约库 (STATES.md) v4.5

> Step 1 只读下方索引，命中模块再读对应登记块。只记录本项目真实存在的状态机、生命周期、错误码、跨模块契约。复杂模式参考 `examples/STATES_EXAMPLE.md`（范例，非本项目契约）。
> 状态/错误码增删改名或语义变化时，本文件登记块与索引**与代码同一批修改**（CORE Step 4.2），否则交付阻断。
> 契约的正确性由"守护测试"证明，本文件不单独标注 PASS；新增契约须同时指明守护测试，没有则写"无（风险）"。

## 索引

| 模块 | 状态所有者 | 守护测试 | 最近变更 |
|---|---|---|---|
| 阶段状态机 `PipelineStages` | `repo2video/contracts/envelope.py`（`STAGE_ORDER`）、`repo2video/orchestrator/state_machine.py` | `tests/test_s4_and_orchestrator.py::test_orchestrator_s1_to_s4_resume_and_from_stage_invalidation`、`tests/test_s7_render_bundle.py::test_orchestrator_full_s1_to_s7_and_inspect_cli`、`tests/test_s2_explore_facts.py` | 接入 S2 Map-Reduce / 2026-11-28 |
| 运行工作区与缓存对账 `RunWorkspace` | `repo2video/orchestrator/run_workspace.py` | `tests/test_contracts_and_workspace.py::test_stage_fingerprint_invalidation_and_crash_reconciliation` | 初始登记 / 2026-11-26 |
| 双闸门验证 `GateVerification` | `repo2video/stages/s6_verify_repair.py` | `tests/test_s6_verify_repair.py`（`test_s6_gate_a_short_circuits_*`、`test_s6_exhausted_retries_*`） | 初始登记 / 2026-11-26 |

## 登记块

### 模块: 阶段状态机 PipelineStages
- Owner: `repo2video/contracts/envelope.py`（`StageId`、`STAGE_ORDER`）；调度 `repo2video/orchestrator/state_machine.py::OrchestratorStateMachine`
- States（阶段，顺序固定）: `s1_ingest` → `s2_explore_facts` → `s3_plan_script` → `s4_synth_timeline` → `s5_compile_dsl`（`1.1`）→ `s6_verify_repair`（`1.2`）→ `s7_render_bundle`（`1.2`，S6 预打包复用，编码 profile 参与缓存指纹）
- S7 预打包复用：检查 bundle 的 `index.html`、`public/<主音轨文件名>` 和与当前主音轨匹配的 `.audio_sha256`。守护测试为 `tests/test_s7_render_bundle.py::test_s7_reuses_prebundled_dir_when_audio_matches_and_falls_back_when_stale_or_missing`。
- Run 状态（`RunStateManifest.status`）: `running` / `completed` / `failed` / `cancelled`
- 并发/防重/取消/幂等: 单进程顺序调度各阶段；`s2_explore_facts` 在 `--s2-mode mapreduce`（或 `auto` 且 `scanned_file_count >= 60`）下经 `s2_mapreduce.py` + `run_bounded_parallel` 并发运行 2-4 个上下文隔离分片子 Agent（`TraceWriter` `parent_id` 树，单分片异常容错，总事实 `>= 4` 放行，按证据等级排序截断至 `<= 25`）；`s4_synth_timeline` 内部经 `run_bounded_parallel(max_workers=4)` 并发合成未命中缓存 Beat 并按原始顺序拼接主音轨；`CancellationToken` + `GracefulInterruptHandler` 协作取消；阶段产物由指纹保证幂等复用
- 恢复: 重启后 `RunWorkspace.initialize()` 对账磁盘产物与 `artifact_manifest.json`；`--from-stage X` 清除 X 及全部下游登记与产物后重算；默认 `until_stage = s7_render_bundle`（`state_machine.py` 与 CLI `--until-stage` 默认值一致）
- 跃迁: `running` + 目标阶段全部完成 → `completed`；`running` + 阶段异常 → `failed`；`running` + token 已取消 → `cancelled`（异常继续上抛）
- 错误码: 暂无统一错误码枚举；失败以异常上抛并写入 `trace.jsonl`。新增错误码须在此登记。

### 模块: 运行工作区与缓存对账 RunWorkspace
- Owner: `repo2video/orchestrator/run_workspace.py`；契约 `StageFingerprint`/`StageEnvelope`/`ArtifactManifest`（`contracts/envelope.py`）
- States: 每个阶段为 `未登记` / `已登记(manifest entry + 完好信封)`
- 并发/防重/取消/幂等: 先原子写带指纹的阶段信封，再更新 `artifact_manifest.json` 与 `run_state.json`（崩溃在两步之间可由对账修复）
- 恢复: `initialize()` 逐阶段校验文件存在、字节 SHA-256、`raw["stage"]` 与指纹；损坏条目被移除，重复登记被去重
- 缓存命中: 仅当磁盘文件存在、SHA-256 完好、Schema 合法且 `StageFingerprint.matches_reuse_policy` 全字段匹配（`stage_name/stage_version/input_hashes/config_hash/provider/model_version/dependency_versions`）
- 错误: 指纹的 `stage_name` 与目标阶段不一致 → `ValueError`

### 模块: 双闸门验证 GateVerification
- Owner: `repo2video/stages/s6_verify_repair.py`（`S6_STAGE_VERSION = "1.2"`）；契约 `contracts/verification.py`；并发器 `infra/concurrency.py::run_bounded_parallel`
- States: `Gate A`（全量批量稳态 + 动效扫描，`audit_group`/`overlap_policy`，失败子集经 `run_bounded_parallel(max_workers=4)` 并发修复 + 仅变更子集复检，最多 2 次补丁）→ `Gate B`（并发 VLM：视觉质量 + 叙事对齐，最多 2 次补丁，且必须批量重跑 Gate A；跳过时均分为 `None`）→ `safe-mode`（确定性回退模板）
- 并发/防重/取消/幂等: `run_bounded_parallel` 经 `contextvars.copy_context().run` 跨线程传播 `CancellationToken`，结果按原始 `scene_id` 顺序确定性归并；`verify-scenes.ts` 复用 `--bundle-cache-dir` / `--serve-url` 最多打包一次
- 跃迁: `Gate A` + 通过 → `Gate B`；`Gate A/B` + 补丁耗尽仍失败 → `safe-mode`
- 恢复: 以 `GateVerificationLedger` 为事实源；补丁仅限场景局部 JSON
- 错误码: 暂无

## 登记模板（按需追加）

```markdown
### 模块: [名称]
- Owner: [文件路径/单例]
- States: `A`(说明) `B`(说明)
- 并发/防重/取消/幂等: [一句话]
- 恢复: [中断时如何还原]
- 跃迁: `A` + [触发] -> `B`；`A` + [失败] -> `FAIL`(`ERR_XXX`)
- 错误码: `ERR_XXX`: 触发条件；调用方/界面表现；日志级别
- 守护测试: `tests/...::test_...`（无则写"无（风险）"并同步到索引）
```

> 状态切片是实现依据，不是正确性证明；正确性仍由测试与运行证据证明。
