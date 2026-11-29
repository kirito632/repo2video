# 适配 DeepSeek 多模态 Gate B 与 M7 端到端实测验收

- **日期**：2026-11-29
- **类型**：`feature`
- **关联任务**：`specs/v1.2/tasks.md#4.4`
- **涉及模块/文件**：`repo2video/cli/__init__.py`、`repo2video/infra/llm/providers.py`、`repo2video/stages/s3_plan_script.py`、`specs/v1.2/tasks.md`
- **标签**：`#deepseek` `#multimodal` `#gate-b` `#m7-live`

## 1. 问题 / 需求背景
- **现象或目标**：在 `M7` Live Gate 端到端实测中，需使用支持多模态视觉的 `deepseek-flash` 模型跑通包含 Gate B 在内的完整 `S1 -> S7` 管线并产出真实 VLM 评分与 MP4 产物。
- **必要性**：原有 CLI 强制将所有 `--llm deepseek` 请求视为纯文本模型并自动开启 `--skip-gate-b`，且 DeepSeek 接口拒绝 `json_schema` 类型的 `response_format`，在回退至 `json_object` 时偶发多出 `{"type": "json_object"}` 字段导致 S3 直接失败。

## 2. 现状与约束分析
- **CLI 自动跳过过宽**：`repo2video/cli/__init__.py` 原先对 `args.llm == "deepseek"` 无条件启用 `--skip-gate-b`，阻塞多模态模型（如 `deepseek-flash`）进入 Gate B。
- **结构化回退与自愈缺口**：`OpenAIProvider._call_structured` 仅对 `oneOf`/`Invalid schema` 触发 `json_object` 回退，未覆盖 DeepSeek 的 `This response_format type is unavailable now`；`s3_plan_script.py` 未捕获 `respond_structured` 的 `LLMError` 校验异常进行自愈重试。

## 3. 解决方案与设计依据
- **精确识别纯文本模型**：在 `repo2video/cli/__init__.py` 中仅当 `resolved_model in {"", "deepseek-chat", "deepseek-reasoner"}` 时自动开启 `--skip-gate-b`，传入 `deepseek-flash` 等多模态模型时保留 Gate B。
- **扩展结构化回退与 S3 自愈**：在 `repo2video/infra/llm/providers.py` 将 `"response_format" in msg` 纳入 `_call_structured_json_fallback`，并在回退提示中明确禁止输出 `{"type": "json_object"}` 包装键；在 `repo2video/stages/s3_plan_script.py` 将 `LLMError`（schema validation failed）纳入 `max_correction_turns` 自愈循环。
- **兼容性与不变量核对**：保持 `deepseek-chat` 默认行为不变；不改变 7 层单向依赖与四维缓存指纹契约。

## 4. 前后效果与数据对比
| 维度 / 指标 | 改动前 (Before) | 改动后 (After) | 数据来源 / 验证条件 |
|---|---|---|---|
| DeepSeek 多模态 Gate B | `--llm deepseek` 强制跳过 Gate B | `deepseek-flash` 正常执行 Gate B（12 次 VLM 评审，Visual 5.83 / Alignment 4.33） | `runs/dm_code_agent_v12_m7_live` |
| DeepSeek 结构化输出 | 报 `response_format` 400 或 `extra_forbidden` 中断 | 自动回退 `json_object` 并完成 `S1 -> S7`（`video.mp4` `8.99 MB`，同步误差 `13.333 ms`） | `repo2video inspect dm_code_agent_v12_m7_live` |

## 5. 验证证据与防回归
- **守护测试**：`tests/test_cli_init_env.py`（3 passed）、`tests/test_infra.py`（9 passed）、`tests/test_s3_plan_script.py`（3 passed）
- **交付验证**：`scripts/ai_verify.py delivery --task task-4-4 --scope full` -> `OK`（75 pytest + 前端 tsx + 3 套 tsc + ruff + mypy），`repo2video eval --offline` 6/6 PASS；实测 `S3 -> S7` 总耗时 `596.172s`（超 `< 300s` 目标，用户确认先验收通过后续统一优化）
- **衍生沉淀**：无
