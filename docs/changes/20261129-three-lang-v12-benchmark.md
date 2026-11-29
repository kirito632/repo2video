# 完成 3 语种 v1.2 Benchmark 成绩单与跨语言稳定性加固

- **日期**：2026-11-29
- **类型**：`feature`
- **关联任务**：`specs/v1.2/tasks.md#7.1`
- **涉及模块/文件**：`docs/benchmark_report.md`、`docs/benchmark_report.json`、`repo2video/stages/s2_mapreduce.py`、`repo2video/stages/s5_compile_dsl.py`、`repo2video/contracts/storyboard_dsl.py`、`repo2video/infra/llm/base.py`、`packages/schema/**`
- **标签**：`#benchmark` `#multi-language` `#v1.2` `#m9`

## 1. 问题 / 需求背景
- **现象或目标**：在 `M9` 阶段使用开启 S2 压缩与 Gate B 多模态视觉评审的 v1.2 管线，跑通 Python（`DM-Code-Agent`）、C（`esp32-s3-edge-gateway`）及 TypeScript（`Lujie-Careerkit`）3 种语言真实仓库，通过 `repo2video benchmark` 生成含真实 Token/Cost、Gate A 首过率与 VLM 双维均分的完整成绩单。
- **必要性**：验证跨语言工程代码库上的端到端稳健性、证据溯源率与双门禁指标，同时暴露并消除多语种实测中触发的边界缺陷。

## 2. 现状与约束分析
- **S2 分片步数与提交收敛**：大型 C 仓库（`esp32-s3-edge-gateway`，2000 扫描文件）4 个分片在 `max_steps=12` 时因未预留提交/纠错余量而全部耗尽步数。
- **语义实体上限与降级步进约束**：多节拍技术镜头（`s02`）聚合超过 10 个 `expected_visual_entities`，而 `represented_entities` 与 `degrade_scene_to_safe_archetype` 切片上限均为 `10`；同时 `split_mechanism -> code_spotlight` 降级未展开多节拍 `beat_id` 步进。
- **结构化 JSON 偶发格式毛刺**：`parse_structured_json` 遇到模型多输出冗余键（如 `bbox: null`）时默认 `retryable=False`，导致 Gate B 无法自动重试自愈。

## 3. 解决方案与设计依据
- **S2/S5 预算与提示加固**：`s2_mapreduce.py` 将 `max_steps_per_shard` 增至 `16` 并在 `step == max_steps - 2` 注入提交提醒；`s5_compile_dsl.py` 将 `max_correction_turns` 增至 `4` 并补充原样对齐 `represented_entities` 提示。
- **契约容量与降级完整性对齐**：`storyboard_dsl.py` 将 `represented_entities` 上限及 `degrade_scene_to_safe_archetype` 两处切片由 `10` 扩至 `20`（同步 `scripts/export_schemas.py`），并在 `split_mechanism -> code_spotlight` 降级路径对 `< 2` 步进的多节拍镜头自动展开 `beat_ids[:4]`。
- **可重试校验异常**：`base.py` 将 `parse_structured_json` 的 `ValidationError` 封装为 `retryable=True`，允许 `_execute_with_retry` 自动重试。
- **兼容性与不变量核对**：保持 7 层单向依赖、Evidence-vs-Interpretation 隔离及 30fps 音画同步上限不变量。

## 4. 前后效果与数据对比
| 维度 / 指标 | Python (`DM-Code-Agent`) | C (`esp32-s3-edge-gateway`) | TypeScript (`Lujie-Careerkit`) | 数据来源 |
|---|---|---|---|---|
| Gate A 首过率 / Sync 误差 | `100.0%` / `13.333 ms` | `100.0%` / `16.000 ms` | `100.0%` / `14.667 ms` | `docs/benchmark_report.md` |
| Gate B VLM (Visual / Align) | `5.83` / `4.33` | `5.88` / `4.12` | `6.40` / `5.20` | `docs/benchmark_report.md` |
| Tokens / 总成本 / 总耗时 | `636,519` / `$0.1512` / `622.96s` | `1,280,856` / `$0.2811` / `1068.74s` | `1,029,931` / `$0.1980` / `822.79s` | `docs/benchmark_report.json` |

## 5. 验证证据与防回归
- **守护测试**：`tests/test_benchmark_report.py`、`tests/test_contracts_and_workspace.py`、`tests/test_s2_explore_facts.py`、`tests/test_s5_compile_dsl.py`、`tests/test_s6_verify_repair.py`、`tests/test_infra.py`
- **交付验证**：`scripts/ai_verify.py delivery --task task-7-1 --scope full` -> `OK`（全量 Python/TS 检查通过）；`scripts/publish_showroom_demo.py` 成功打包 3 语种静态展厅至 `dist/showroom_v12_multi`
- **衍生沉淀**：无
