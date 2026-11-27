# 证据细则（按需读取：测试结果有歧义、`case_diff.md` 出现非 PASS 时）

标签定义见 CORE.md §二。下表已由 `scripts/ai_verify.py`（`classify_cases`）实现并有单元测试；修改本表须同步修改脚本与测试（红线 7）。

## 用例级差分（pytest，用例 ID = junit `classname::name`）

| 基线 | 交付 | 判定 |
|---|---|---|
| pass | pass | PASS |
| pass | fail / error | REGRESSION |
| pass | skip | 本次相关用例（`--related` 命中）→ NOT_RUN；其他 → REGRESSION（新增 skip 违反守则 7） |
| fail | fail | PRE_EXISTING（仅当检索证明本任务未触碰该用例逻辑且开发者确认；触碰过 → 人工改判 UNKNOWN） |
| fail | skip | UNKNOWN（疑似用 skip 掩盖失败） |
| fail | pass | PASS（附带修复） |
| skip | fail | REGRESSION |
| skip | pass | PASS（由 skip 转通过） |
| skip | skip | 相关用例 → NOT_RUN；无关旧 skip 忽略 |
| 无 | pass | PASS（新增） |
| 无 | fail | REGRESSION（新增用例失败） |
| 无 | skip | NOT_RUN（新增用例被 skip） |
| 有 | 缺失 / ID 变化 | UNKNOWN（不允许静默消失） |

## 命令级差分（`export_schemas.py --check`、`ruff`、`mypy`、`tsc`，按退出码）

| 基线 | 交付 | 判定 |
|---|---|---|
| 0 | 0 | PASS |
| 0 | 非 0 | REGRESSION |
| 非 0 | 非 0 | PRE_EXISTING（需人工确认错误条目未增加；增加 → REGRESSION） |
| 非 0 | 0 | PASS（附带修复） |
| 无此命令 | 任意 | UNKNOWN（无同范围基线） |
| 有 | 交付未运行 | UNKNOWN（缩小了验证范围） |
| 任意 | 超时 | NOT_RUN |

pytest 命令本身：退出码不在 {0,1}（中断/内部错误/用法错误/未收集到用例）或 junit 中 0 条用例 → NOT_RUN。

## 其他规则
- `error`（用例报错）按 fail 处理；环境错误（缺依赖、端口占用）不算失败，修复后重跑，无法修复记 NOT_RUN。
- **flaky**：同命令重跑结果不一致 → 附两次结果，先修稳定性或按豁免处理，不直接判回归。
- **缓存口径**：pytest 由脚本以 `-p no:cacheprovider` 运行并以 junit 为准；禁止缩小选择集的参数（守则 7）。mypy/ruff/tsc 增量缓存不影响正确性，可保留；怀疑缓存导致失败时实际清理并重跑，记录前后输出，不得口头甩锅给缓存。
- **结果有效性**：`delivery.json` 的 `started_at` 必须晚于最后一次代码修改；否则重跑。
- **无自动化覆盖场景**：仅在无法自动化时记 `MANUAL`（真实 LLM/VLM 调用、真实商用 TTS、Remotion 渲染画面与听感、Showroom 浏览器交互），不得伪造 PASS。`MANUAL` 只能由人执行并记录执行人、环境、观察结果与证据路径。
- **非确定性输出**（VLM 评分、真实 TTS 音频）不得作为 `PASS` 证据；离线替身（`ScriptedLLMClient`、`MockSineTTS`）通过只证明确定性路径，真实服务验证记 `MANUAL` 或 `NOT_RUN`。
- **无基线交付**：交付说明必须写明"无基线，不能证明无回归"，开发者确认后放行。
