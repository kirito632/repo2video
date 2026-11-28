# 升级 Showroom 支持可选 demos_manifest.json 多仓库切换与精简静态打包

- **日期**：2026-11-28
- **类型**：`feature`
- **关联任务**：`specs/v1.2/tasks.md#7.2`
- **涉及模块/文件**：`packages/showroom-web/src/index.ts`、`packages/showroom-web/src/App.tsx`、`packages/showroom-web/src/components/GateSelfHealingDrawer.tsx`、`packages/showroom-web/src/styles.css`、`packages/showroom-web/tests/auditContext.test.ts`、`packages/showroom-web/dist/**`、`scripts/publish_showroom_demo.py`、`tests/test_publish_showroom_demo.py`、`README.md`
- **标签**：`#showroom` `#multi-repo` `#static-publish`

## 1. 问题 / 需求背景
- **现象或目标**：原有 `showroom-web` 仅支持单次运行的固定路径 `./render_bundle.json` 与 `./video.mp4`，无法在一个静态站点中展示多个语种仓库的审计结果；同时直接全量拷贝 `media/contact_sheets/*.png` 会包含大量已作废的中间修复截图，膨胀静态站点体积。
- **必要性**：实现多仓库可审计展厅一键导出能力（`M9 / O6`），同时 100% 向下兼容单仓库 `runs/<run_id>/dist/showroom/` 零配置打开行为。

## 2. 现状与约束分析
- **单仓兼容约束**：`s7_render_bundle.py` 产出的 `dist/showroom/` 不含 `demos_manifest.json`，前端在探测失败时必须静默回退到 `./render_bundle.json`、`./video.mp4` 与 `./contact_sheets/...`。
- **路径前缀与体积约束**：多仓库模式下每个 demo 位于 `./demos/<slug>/`，`GateSelfHealingDrawer` 渲染 Contact Sheet 时必须按当前 demo 的 `base_path` 拼接图片路径；打包脚本需仅拷贝 `06_gate_ledger.json` 实际引用的 PNG。

## 3. 解决方案与设计依据
- **前端清单探测与路由同步**：在 `packages/showroom-web/src/index.ts` 新增 `parseDemoSlugFromSearch`、`resolveDemoSelection`、`resolveDemoAssetPaths` 并扩展 `normalizeContactSheetPath(rawPath, basePath = ".")`；`App.tsx` 启动时先探测 `./demos_manifest.json`，存在时渲染顶栏 Demo 选择器并同步 `?demo=<slug>` URL 参数与 `GateSelfHealingDrawer` 的 `assetBasePath`。
- **精简静态打包脚本**：新增 `scripts/publish_showroom_demo.py`，通过 `collect_referenced_contact_sheets` 解析 `06_gate_ledger.json` 中各 attempt 实际引用的 `contact_sheet_rel_path`（拒绝绝对路径与 `..` 穿越），仅拷贝有效 PNG 到 `demos/<slug>/contact_sheets/` 并生成 `demos_manifest.json`。
- **备选方案与取舍**：未采用后端路由或单独构建多套 HTML，而是复用同一份 `showroom-web/dist` 配合可选 `demos_manifest.json`，保持零后端纯静态托管特性。
- **兼容性与不变量核对**：不触及 Python 7 层核心模块依赖；单仓 `dist/showroom/` 无需重新打包即可继续工作。

## 4. 前后效果与数据对比
| 维度 / 指标 | 改动前 (Before) | 改动后 (After) | 数据来源 / 验证条件 |
|---|---|---|---|
| 多仓库切换 | 仅支持单仓 `./render_bundle.json` | 探测 `./demos_manifest.json` 与 `?demo=<slug>` 动态切换，无清单时静默回退单仓 | `packages/showroom-web/tests/auditContext.test.ts` |
| Contact Sheet 体积控制 | 无多仓精简导出脚本 | 仅拷贝 `06_gate_ledger.json` 引用 PNG，单测中 5 张 PNG 剔除 3 张未引用截图仅拷贝 2 张 | `tests/test_publish_showroom_demo.py` |

## 5. 验证证据与防回归
- **守护测试**：`packages/showroom-web/tests/auditContext.test.ts`、`tests/test_publish_showroom_demo.py`（均为新增/扩展测试）
- **交付验证**：`.venv\Scripts\python.exe scripts/ai_verify.py delivery --task task-7-2 --scope full` -> `OK`（75 pytest cases + 前端 tsx + 3 套 tsc + ruff + mypy + schema check 全通过）
- **衍生沉淀**：无
