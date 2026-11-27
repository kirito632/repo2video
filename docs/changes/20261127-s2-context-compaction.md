# 实现 S2 无死锁上下文压缩与 KV Cache 友好型源头限流调优

- **日期**：2026-11-27
- **类型**：`feature` + `perf`
- **关联任务**：`specs/v1.2/tasks.md#2.1`、`specs/v1.2/tasks.md#2.2`
- **涉及模块/文件**：`repo2video/stages/s2_context_compactor.py`（新增）、`repo2video/stages/s2_explore_facts.py`、`repo2video/orchestrator/state_machine.py`、`repo2video/cli/__init__.py`、`docs/benchmark_report.md`
- **标签**：`#context-engineering` `#s2` `#kv-cache` `#ablation` `#perf`

## 1. 问题 / 需求背景
- **现象或目标**：在 `S2_EXPLORE_FACTS` 多轮只读探索循环中，工具返回的大体积目录/搜索/源码片段会随轮次线性累积并导致 Prompt Token 膨胀；需要引入确定性、无死锁的上下文压缩能力与 `--no-s2-compaction` 全链路 A/B 开关，并在真实仓库上验证量化收益。
- **为何判定为问题 / 必要性**：若简单做“全局读去重”或“激进每步原地折叠”，既可能引发“观测被折叠又被去重拦截”的死锁，也可能在现代 LLM API 上击穿自动 Prompt Prefix KV Cache，反而推高真实账单。

## 2. 排查过程与根因（真实仓库 Ablation 实测暴露的问题）
- **排查链路**：在当前仓库（`repo2video`，`gpt-5.5`）隔离工作区依次对比 `ablation_repo2video_s2_off`、`s2_on`、`s2_on_v2`、`s2_on_v3` 与 `s2_on_v4` 的 `trace.jsonl` 每步 `llm_call / tool_call / context_compaction` 事件。
- **核心瓶颈与根因**：
  1. **并行多工具突发提前折叠（v2）**：按固定观测条数裁剪曾将同一步并行读取的 5 个文件中的第 1 个在模型尚未看到前就折叠，诱发反复重读（23 轮）。
  2. **激进原地改写击穿 KV Prefix Cache（v3）**：在 `24k–48k` chars 阈值下于 Step 2/4/5/6 连续原地改写早期工具消息，使 OpenAI 自动前缀缓存命中率从 `52.5%` 暴跌至 `20.7%`（提交轮跌至 `0%`），且过早折叠 `list_repo_files` 诱发 Step 3 重复探测（总成本反升至 `$0.1816`）。
  3. **真实膨胀源头在工具单次返回体过大**：`search_repo_files` 默认 `max_results=200` 单次吐出 `23.8k` chars，`list_repo_files` 吐出 `14.4k` chars，`outline_repo_symbols` 吐出 `11.7k` chars。

## 3. 解决方案与设计依据
- **核心改动思路**：
  1. `s2_context_compactor.py` 实现 `S2ContextCompactor`：活跃窗口重复读取去重（仅拦截当前未折叠观测，且宿主 Schema/行号校验驳回后自动放行防死锁）；保留 `<untrusted_repo_data>` 围栏与 `symbol@L<line>` 锚点的 Observation Masking；严守“绝不折叠 `current_step` 观测”不变量。
  2. **KV Cache 友好型两级策略（v4）**：在 `s2_explore_facts.py` 对探测工具实施源头预算限流（`list_repo_files<=120`、`search_repo_files<=35/6k chars`、`outline_repo_symbols<=30/6k chars`），将原地批量折叠抬至 `80k` chars 高水位并引入 `2` 步冷却期，同时保留轻量目录清单不折叠。
  3. 在 `cli/__init__.py`（`build` & `resume`）与 `state_machine.py` 透传 `--no-s2-compaction`，并写入 `S2` `StageFingerprint.config_hash` 隔离缓存。
- **设计依据**：源头限流在信息进入上下文前即削减噪音且 100% 不破坏前缀缓存；高水位 + 冷却期避免短程任务击穿 1/10 低价 Cached Input，同时为大仓库长程探索保留防 O(T²) 膨胀与防死锁兜底。
- **备选方案与取舍（Why Not）**：放弃了 `24k–48k` 激进逐轮原地折叠（v3 实测证伪：缓存命中率腰斩、成本反增 2.8 倍）。
- **兼容性与不变量核对**：严格遵守不变量 #1（宿主 SHA-256 切片编译）、#4（折叠摘要保留 `<untrusted_repo_data>` 围栏）、#5（`compaction_enabled` 纳入 `config_hash`）、#7（离线单测零网络）；`STATES.md` 无需更新。

## 4. 前后效果与数据对比
| 版本 / 策略 | S2 耗时 | 轮数 / 工具 | Prompt Tokens | Uncached Prompt | KV 缓存命中率 | 单轮均值 Prompt | Est. LLM ($) | 单条事实成本 | 验真事实 |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|
| `s2_off`（关闭） | 35.30s | 4 / 16 | 72,879 | 34,607 | 52.5% | 18,220 | $0.0638 | $0.00638 | 10/10 |
| `s2_on_v3`（激进原地折叠） | 157.40s | 8 / 33 | 139,202 | 110,402 | 20.7% | 17,400 | $0.1816 | $0.01397 | 13/13 |
| **`s2_on_v4`（源头限流+80k高水位）** | **59.93s** | **6 / 17** | 98,174 | **30,018 (-13.3%)** | **69.4%** | **16,362 (-10.2%)** | **$0.0720 (-60.4% vs v3)** | **$0.00600 (-6.0%)** | **12/12 (+20%)** |

数据来源：`runs/ablation_repo2video_s2_{off,on_v3,on_v4}/trace.jsonl` 与 `docs/benchmark_report.md` §4（目标仓库 `repo2video` `HEAD=6c77d17`，模型 `gpt-5.5`）。

## 5. 验证证据与防回归
- **守护测试**：`tests/test_s2_explore_facts.py::test_s2_context_compaction_dedup_masking_anchors_and_no_deadlock`、`tests/test_cli_init_env.py::test_build_llm_deepseek_and_skip_gate_b_cli_flags`
- **交付验证**：`full`（`PASS` — `ai_verify.py delivery --task 20261127-v12-m6-s2 --scope full` 全 7 项命令通过，56/56 `pytest` PASS）
- **衍生沉淀**：无
