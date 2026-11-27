# 高风险任务与无 Git 快照补充（按需读取）

触发条件（与 R/N 轨道正交，叠加执行）：**改持久化格式/缓存对账/并发取消逻辑**、**破坏性契约变更**、**改 ≥5 个手写文件**，或 **无 Git 项目**。

## 1. 高风险任务（Git 项目）
- **必须建 `task.md`**，状态、`plan_version`、`approved_version` 只记在 `task.md` 元信息中（不另建 `status.json`）。每次闸门 1 方案变更 `plan_version` +1；开发者批准后令 `approved_version = plan_version`，二者相等方可进入 Step 5。
- **基线与交付一律 full**：`scripts/ai_verify.py baseline|delivery --task <id> --scope full`，产物 `baseline.json`、`delivery.json`、`case_diff.md` 自动落在 `.ai-tasks/<id>/`。
- **快照**：目标文件开始前不干净 → 必须有 `pre_task.patch` + `git stash create` SHA（见 CORE Step 2.6）；干净 → `HEAD` 即还原点，不做副本与手工 SHA-256。
- **持久化/缓存类改动额外验收**：说明旧 `runs/` 产物在新代码下的行为（被复用 / 被判失效重算 / 报错），并至少有 1 条用例覆盖"旧信封 + 新代码"。

## 2. 测试命令一致性
基线与交付由 `ai_verify.py` 从 `AGENTS.md` 读取同一命令集（运行器、参数、cwd 固定为项目根）。pytest 选择集可以是基线的超集（新增用例在 `case_diff.md` 标"新增"），不得缩小；非 pytest 命令必须逐条一致，否则判 `UNKNOWN`。

## 3. 无 Git 项目快照（本仓库不适用，保留以备移植；优先建议 `git init`）
- 目标文件副本放 `.ai-tasks/<task_id>/baseline/files/<相对路径>`；排除依赖目录、构建输出、数据库、缓存、>50MB 二进制、敏感文件（只记路径与哈希）。
- `baseline/manifest.json`：
  ```json
  {"task_id":"…","files":[{"path":"src/a.py","exists":true,"sha256_pre":"…","sha256_ai_edit":"…","copy":true},
                          {"path":"src/new.py","exists":false,"sha256_pre":null,"sha256_ai_edit":"…"}]}
  ```
- 每写完一个目标文件更新 `sha256_ai_edit`；新增文件记 `exists:false`，回滚时按记录删除。

## 4. 清理
任务 `complete` 后由开发者确认清理 `.ai-tasks/<id>/`；AI 不得自动递归删除任务目录或 `_baselines/`。
