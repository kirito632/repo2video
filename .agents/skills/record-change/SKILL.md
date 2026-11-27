---
name: record-change
description: >-
  Writes a structured engineering change or bugfix archive document to
  docs/changes/YYYYMMDD-<slug>.md ONLY AFTER the user explicitly confirms
  acceptance (e.g., "验收通过", "确认归档", "LGTM") for a bugfix, performance
  optimization, or feature change. Do NOT load or invoke during coding,
  debugging, or before user acceptance, and skip pure formatting, comment, or
  trivial doc tweaks.
---

# 验收后改动归档规范 (Record Change)

本 Skill 采用**验收回调式按需加载**：在编码、调试和等待用户验收期间**不读取、不预写正文**，仅在用户明确回复 **`验收通过`**（或同义确认词）后激活，将本次改动沉淀为可追溯的工程记录。

## 1. 触发与跳过规则

- **何时必须建档**：用户确认验收通过，且本次任务属于以下三类之一：
  - `bugfix`：缺陷、协议错误、并发竞态、边界异常、布局/渲染异常等修复；
  - `perf`：耗时、Token 消耗、缓存命中率、并发吞吐等量化优化；
  - `feature`：新增功能模块、CLI 子命令、阶段能力、契约扩展等。
- **何时跳过建档**（除非用户显式要求记录）：
  - 纯代码格式化、注释润色、拼写修正；
  - 仅修改工作流元规范、任务清单勾选或纯文档排版微调。

## 2. 路径与命名规范

- **存放路径**：`docs/changes/YYYYMMDD-<slug>.md`（纳入 Git 版本管理）。
- **命名要求**：
  - `YYYYMMDD` 取归档当天本地日期（如 `20261127`）；
  - `<slug>` 使用小写英文连字符（kebab-case），概括核心动作与对象（如 `s2-context-compaction`、`fix-openai-tool-calls`）；
  - 若同日已有同名文件，细化 `<slug>` 区分，禁止覆盖既有历史归档（除非是对同一未提交任务的修正）。

## 3. 编写守则（零注水 · 零编造 · 脱敏）

1. **重因果与证据，禁贴大段代码**：聚焦“现象 → 判据 → 归因 → 方案与取舍 → 实证”，单篇控制在 **40~80 行**；代码位置一律用文件路径 + 类/函数名引用（如 `repo2video/stages/s2_explore_facts.py`），不复制大段源码。
2. **严禁编造数据（对齐 CORE 守则 7）**：
   - 有实测指标（Token、耗时、通过率、文件体积等）时，填写真实运行数值并注明来源（如 `runs/<id>/trace.jsonl`、`docs/benchmark_report.md`、`pytest` 用例）；
   - 纯逻辑/协议/正确性修复无性能指标时，在表格中填写**「改动前行为表现 vs. 改动后行为表现」**及复现/验证用例，**绝对禁止估算或虚构数字**。
3. **安全脱敏（对齐 CORE 守则 3）**：不得写入真实 API Key、Token、密钥、内部私有地址或未脱敏的敏感环境变量。
4. **与 `pitfalls/` 职责分离**：本文件记录**本次改动的完整前因后果**；仅当排查中发现了跨任务极易重犯的通用陷阱时，才额外提炼 5 行规则写入 `ai-workflow/pitfalls/`，避免双写流水账。
5. **长会话省上下文可选策略**：若验收时当前对话已较长（≥15 轮），主 Agent 可调用 `invoke_subagent`（`self`）传入改动文件清单、根因摘要与验证结果代写归档文件，无需在主会话展开细节。

## 4. 标准文档模板

严格按以下章节结构生成 `docs/changes/YYYYMMDD-<slug>.md`：

```markdown
# [简明标题：动词 + 核心对象/问题]

- **日期**：YYYY-MM-DD
- **类型**：`bugfix` | `feature` | `perf`
- **关联任务**：`specs/v1.2/tasks.md#<编号>`（日常独立改动填 `ad-hoc`）
- **涉及模块/文件**：`repo2video/...`
- **标签**：`#tag1` `#tag2`

## 1. 问题 / 需求背景
- **现象或目标**：具体表现是什么（报错信息、异常产物、性能瓶颈，或本次新增能力的目标）。
- **为何判定为问题 / 必要性**：违背了哪条契约、工程不变量、外部 API 规范，或造成了什么实际影响。

## 2. 排查过程与根因（功能改动写：现状与约束分析）
- **排查链路**：通过什么日志、测试复现、代码追踪或外部文档核对定位到问题（简述关键推理步）。
- **根本原因 / 核心瓶颈**：定位到的代码级根因或架构限制（精确到模块/函数/状态流转）。

## 3. 解决方案与设计依据
- **核心改动思路**：怎么改的（分点简述关键机制变更）。
- **设计依据**：为什么这样设计能根治问题（引用的协议规范、不变量约束或架构分层要求）。
- **备选方案与取舍（Why Not）**：考虑过但放弃的做法及放弃原因（无明显备选写“无”）。
- **兼容性与不变量核对**：触及的 `AGENTS.md` 不变量（如有）、历史 `runs/` 产物兼容性、`STATES.md` 是否同步。

## 4. 前后效果与数据对比
| 维度 / 指标 | 改动前 (Before) | 改动后 (After) | 数据来源 / 验证条件 |
|---|---|---|---|
| ... | ... | ... | ... |

## 5. 验证证据与防回归
- **守护测试**：`tests/test_xxx.py::test_yyy`（新增 / 更新 / 既有）
- **交付验证**：`smoke` / `full`（`PASS`）
- **衍生沉淀**：是否同步写入 `ai-workflow/pitfalls/` 或 `MEMORY.md`（无则写“无”）
```
