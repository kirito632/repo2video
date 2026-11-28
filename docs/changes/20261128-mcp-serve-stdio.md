# 新增标准 stdio MCP Server（repo2video mcp-serve）

- **日期**：2026-11-28
- **类型**：`feature`
- **关联任务**：`specs/v1.2/tasks.md#5.1`
- **涉及模块/文件**：`pyproject.toml`、`uv.lock`、`repo2video/cli/mcp_server.py`、`repo2video/cli/__init__.py`、`repo2video/orchestrator/state_machine.py`、`tests/test_mcp_server.py`、`README.md`
- **标签**：`#mcp` `#cli` `#security` `#stdio`

## 1. 问题 / 需求背景
- **目标**：为外部 Agent 客户端（如 Claude Desktop、Cursor、Antigravity）提供标准的 Model Context Protocol (`stdio`) 服务入口 `repo2video mcp-serve`，支持只读结构扫描、SHA-256 事实核验、运行态查询与完整视频编译。
- **必要性**：若直接通过子进程 CLI 调用，Agent 无法发现结构化工具 Schema；而将同步编排管线接入 `stdio` MCP Server 时，必须解决 `sys.stdout` JSON-RPC 帧污染、非主线程安装 `signal.signal()` 冲突，以及任意本地路径探测/`run_id` 路径穿越安全风险。

## 2. 现状与约束分析
- **分层约束**：`AGENTS.md` 规定单向分层 `infra -> contracts -> tts -> stages -> orchestrator -> evals -> cli`，MCP 适配层必须落在 `repo2video/cli/`，不得引入反向依赖。
- **核心约束**：
  1. `OrchestratorStateMachine.run()` 原先无条件执行 `GracefulInterruptHandler().install()`，在后台工作线程或被 MCP 宿主托管时会触发信号冲突。
  2. `mcp==2.3.0`（2.x SDK）已将 `FastMCP` 重命名为 `MCPServer`（`mcp.server.mcpserver`），同步管线需通过 `anyio.to_thread.run_sync` 卸载到工作线程避免阻塞事件循环。
  3. 目标仓库与 `run_id` 均为不可信输入，必须同时执行 `--allowed-root` 白名单、`..` 穿越拦截与 `enforce_repo_safety_quotas` 校验。

## 3. 解决方案与设计依据
- **核心改动思路**：
  1. **信号隔离**：在 `repo2video/orchestrator/state_machine.py` 为 `OrchestratorStateMachine.run()` 新增 `install_signal_handlers: bool = True`，MCP 调用传入 `False`。
  2. **MCP Server 组装**：在 `repo2video/cli/mcp_server.py` 基于 `MCPServer` 暴露 `inspect_repo`、`inspect_run`、`verify_repo_facts`、`build_repo_video` 4 个标准 Tools；在 `repo2video/cli/__init__.py` 注册 `mcp-serve [--runs-dir] [--allowed-root]`。
  3. **零 `stdout` 污染与路径围栏**：所有工作线程调用（含工厂初始化、阶段执行与只读扫描）统一包裹在 `contextlib.redirect_stdout(sys.stderr)` 内；`validate_allowed_local_repo` 与 `validate_run_id_path` 强制校验 `--allowed-root`、禁止 `..` 与非单层 `run_id`，并执行 `enforce_repo_safety_quotas`。
- **备选方案与取舍（Why Not）**：放弃固定 `mcp<2` 兼容旧版 `FastMCP`，直接采用官方 `mcp 2.3.0` 原生 `MCPServer` API，同步更新 `uv.lock`；同时在 `create_mcp_server` 保留 `llm_factory` / `tts_factory` 依赖注入点，确保离线可测。
- **兼容性与不变量核对**：`OrchestratorStateMachine.run()` 默认 `install_signal_handlers=True` 保持 CLI 行为不变；遵循不变量 #4（不可信仓库围栏）与 #7（离线确定性测试）。

## 4. 前后效果与数据对比
| 维度 / 指标 | 改动前 (Before) | 改动后 (After) | 数据来源 / 验证条件 |
|---|---|---|---|
| MCP 工具接入能力 | 仅支持命令行子命令 | 暴露 4 个标准 MCP Tools（`stdio`） | `tests/test_mcp_server.py::test_mcp_server_lists_four_standard_tools` |
| 路径安全围栏 | 无 `--allowed-root` 与 MCP `run_id` 校验 | 拦截越界目录、`..` 穿越与非法 `run_id` | `tests/test_mcp_server.py::test_mcp_server_enforces_allowed_roots_and_blocks_traversal` |
| `stdout` 纯净度与信号安全 | worker 输出可直写 `stdout` 且强制装信号 | `stdout` 零输出（重定向至 `stderr`）且跳过信号安装 | `tests/test_mcp_server.py::test_mcp_verify_repo_facts_keeps_stdout_clean_and_skips_signal_handlers` |

## 5. 验证证据与防回归
- **守护测试**：`tests/test_mcp_server.py`（新增 4 个离线用例）、`tests/test_layering.py`、`tests/test_ai_workflow_sync.py`
- **交付验证**：`scripts/ai_verify.py delivery --task task-5-1 --scope full` -> `OK`（`pytest` 69 cases 全过，`ruff`、`mypy`、`export_schemas`、3 套 `tsc`、2 套 `tsx` 全部 `PASS`）
- **衍生沉淀**：无
