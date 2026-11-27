# 接入线程安全 LLM Token/成本采集、OpenAI 协议加固与有效 Benchmark 统计口径

- **日期**：2026-11-27
- **类型**：`feature` + `bugfix`
- **关联任务**：`specs/v1.2/tasks.md#1.1`、`specs/v1.2/tasks.md#1.2`
- **涉及模块/文件**：`repo2video/infra/llm/base.py`、`repo2video/infra/llm/providers.py`、`repo2video/infra/llm/scripted.py`、`repo2video/infra/tracing/writer.py`、`repo2video/stages/{s2_explore_facts,s3_plan_script,s5_compile_dsl,s6_verify_repair}.py`、`repo2video/evals/benchmark_report.py`
- **标签**：`#llm` `#observability` `#concurrency` `#tracing` `#benchmark`

## 1. 问题 / 需求背景
- **现象或目标**：Benchmark 报告中 `Tokens` 长期显示 `n/a` 且缺乏 LLM 成本估算；同时 `OpenAIProvider` 在多轮工具调用及推理模型下存在协议兼容隐患，`TraceWriter` 与 `benchmark_report` 尚未适配并发写入及 `resume` 统计口径。
- **为何判定为问题 / 必要性**：缺少真实 Token/Cost 采集无法量化后续上下文压缩（O2）与性能优化（O4）收益；直接透传内部 `tool_calls` 字典会触发严格 OpenAI API 报错；无锁 `TraceWriter` 在后续 S2/S6 多线程并发时会产生 JSONL 交错和伪父子链；`benchmark_report` 无脑累加全部 `llm_call` 会把 `resume` 作废轮次的 Token 重复计入单次成本。

## 2. 现状与约束分析
- **排查链路**：逐行审计 `infra/llm/providers.py`、`infra/tracing/writer.py`、`evals/benchmark_report.py` 及 `cli/__init__.py` 中 `--llm deepseek` 的复用路径。
- **核心瓶颈**：
  1. `OpenAIProvider` / `GeminiProvider` / `ClaudeProvider` 均未提取响应 `usage`，且三家 SDK 口径不同（Claude `input_tokens` 不含缓存读/写；Gemini 2.5 含 `thoughts_token_count`；DeepSeek 复用 `OpenAIProvider` 并以 `prompt_cache_hit_tokens` 上报缓存命中）。
  2. `OpenAIProvider._call_with_tools` 直接透传内部 `{"id","name","arguments":dict}`，未转换为 `{"type":"function","function":{"name","arguments":json_str}}`，且未处理推理模型拒绝自定义 `temperature` 的 HTTP 400。
  3. `TraceWriter.record()` 无锁读写 `_seq`/`_handle`/`_last_entry_id`；`benchmark_report._parse_trace_metrics()` 对追加式 `trace.jsonl` 从头累加所有事件，不区分 `started -> completed` 最终有效窗口。

## 3. 解决方案与设计依据
- **核心改动思路**：
  1. `infra/llm/base.py` 新增不可变 `LLMUsage`、按 `model` 前缀匹配的 `estimate_llm_cost_usd()`、`ContextVar` 驱动的 `bind_llm_usage_callback()` / `emit_llm_usage()`，并对 `BaseSDKClient.total_respond_retries` 加锁。
  2. `infra/llm/providers.py` 对齐三家 Provider（含 DeepSeek 与 `_call_structured_json_fallback`）usage 提取；补齐 `OpenAIProvider._convert_messages()` 与 `_call_with_temperature_fallback()`；`ScriptedLLMClient` 支持零网络 usage 回放。
  3. `infra/tracing/writer.py` 引入 `threading.RLock`、`record(..., parent_id=..., update_head=...)`、`record_llm_call()` 与 `llm_stage_scope()`，并在 S2/S3/S5/S6 接入。
  4. `evals/benchmark_report.py` 按每阶段最后一次 `started -> completed` 窗口汇总单次有效 Token/Cost/Tool Calls，同时保留工作区累计值字段并升级 Markdown 表 2。
- **设计依据**：通过不可变快照 + `ContextVar` 回调避免多线程共享客户端时覆盖丢账；定价按模型名前缀匹配避免 DeepSeek 复用 `OpenAIProvider` 误计价；所有改动严格遵守 `AGENTS.md` 单向分层 `infra -> ... -> evals`。
- **备选方案与取舍（Why Not）**：放弃了在客户端实例上挂可变 `last_usage` 属性的方案（多线程并发调用必然发生竞态覆盖丢账）。
- **兼容性与不变量核对**：满足不变量 #7（离线零网络单测）；`BenchmarkRunMetrics` 新增字段均带默认值，向后兼容无 `llm_call` 的历史 `runs/` 产物；未改动阶段状态机跃迁，`STATES.md` 无需更新。

## 4. 前后效果与数据对比
| 维度 / 指标 | 改动前 (Before) | 改动后 (After) | 数据来源 / 验证条件 |
|---|---|---|---|
| LLM Token / 成本采集 | 三家 Provider 均未采集，报表显示 `Tokens: n/a` | 统一采集 `prompt/completion/cached/total_tokens` 与 `estimated_cost_usd` 并写入 `trace.jsonl` | `tests/test_infra.py::test_llm_pricing_and_provider_usage_parsing_and_openai_hardening` |
| OpenAI 历史 `tool_calls` 与推理模型 | 直接透传内部 dict；非默认 `temperature` 直接失败 | 规范转换为 OpenAI function 格式且空文本置 `None`；拒绝 `temperature` 时自动省略重试一次 | 同上单测 |
| 并发写入 `TraceWriter` | 无锁且单头指针，并发写入存在交错与伪链风险 | `RLock` 保护序号与文件写，支持 `parent_id` + `update_head=False` 树分支 | `tests/test_infra.py::test_multithreaded_usage_callback_and_trace_writer_tree_integrity` |
| `resume` 后 Benchmark 统计 | 累加全部历史作废轮次 Token | 仅统计各阶段最后一次 `started -> completed` 有效窗口，同时保留累计审计字段 | `tests/test_benchmark_report.py::test_benchmark_report_excludes_discarded_resume_attempts_and_renders_cost` |

## 5. 验证证据与防回归
- **守护测试**：`tests/test_infra.py::test_llm_pricing_and_provider_usage_parsing_and_openai_hardening`、`tests/test_infra.py::test_multithreaded_usage_callback_and_trace_writer_tree_integrity`、`tests/test_benchmark_report.py::test_benchmark_report_excludes_discarded_resume_attempts_and_renders_cost`
- **交付验证**：`full`（`PASS` — `ai_verify.py delivery --task 20261127-v12-m6 --scope full` 全 7 项命令通过，55/55 `pytest` PASS；`repo2video eval --offline` 6/6 PASS）
- **衍生沉淀**：无
