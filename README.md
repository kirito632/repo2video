# repo2video

简体中文 | [English](README.en.md)

**repo2video** 是一个**可审计的代码仓库转视频编译 Agent（Repository-to-Video Compiler Agent）**，可将任意 GitHub 仓库或本地代码库编译为两份交付产物：

1. **60–90 秒 1080p@30fps 技术拆解视频（`dist/video.mp4`）**：由 Remotion 渲染，基于 `24kHz` PCM 采样级绝对主时钟驱动音画同步；
2. **零后端静态可审计源码展厅（`dist/showroom/index.html`）**：将视频播放进度与经过宿主 SHA-256 校验的源码切片、`[VERIFIED]` / `[AUTHOR CLAIMED]` 证据徽章、Gate A/B 自愈 Diff 以及三轴质量评分卡实时联动。

---

## 系统架构

### 1. 七阶段可恢复编译管线

`repo2video` 将视频生成建模为确定性的 **7 阶段状态机**，每阶段读取上游经过 Pydantic 校验的产物，并以原子写入（`temp + os.replace`）提交 `StageEnvelope`：

```mermaid
flowchart LR
    S1["S1_INGEST<br/>安全锁定仓库清单"] --> S2["S2_EXPLORE_FACTS<br/>源码探索与宿主核验"]
    S2 --> S3["S3_PLAN_SCRIPT<br/>叙事节拍脚本"]
    S3 --> S4["S4_SYNTH_TIMELINE<br/>24kHz PCM 主时钟"]
    S4 --> S5["S5_COMPILE_DSL<br/>双层受控分镜 DSL"]
    S5 --> S6["S6_VERIFY_REPAIR<br/>Gate A DOM + Gate B VLM"]
    S6 --> S7["S7_RENDER_BUNDLE<br/>MP4 与静态展厅"]
```

| 阶段 | 模块 | 核心产物 | 职责说明 |
|---|---|---|---|
| `S1_INGEST` | `stages/s1_ingest.py` | `artifacts/01_repo_manifest.json` | 校验本地路径或 GitHub HTTPS URL，安全浅克隆/锁定 Commit，执行文件数与体积配额检查及语言分布扫描。 |
| `S2_EXPLORE_FACTS` | `stages/s2_explore_facts.py` | `artifacts/02_fact_store.json` | 只读工具探索代码库（大仓库自动启用 Map-Reduce 分治 + 无死锁上下文压缩），模型仅提交 `FactDraft`，由 Python 宿主读取原始字节并计算 SHA-256 与证据类型。 |
| `S3_PLAN_SCRIPT` | `stages/s3_plan_script.py` | `artifacts/03_beat_script.json` | 生成 5–7 个场景的叙事脚本，分离字幕文本（`display_text`）与口播文本（`spoken_text`），绑定 `fact_ids` 与 `expected_visual_entities`。 |
| `S4_SYNTH_TIMELINE` | `stages/s4_synth_timeline.py` | `artifacts/04_timeline.json` + `media/master_audio.wav` | 逐句合成 TTS，在 `24kHz` 整数采样时钟上无缝混音并投影为 30fps 整数帧边界。 |
| `S5_COMPILE_DSL` | `stages/s5_compile_dsl.py` | `artifacts/05_storyboard_init.json` | 注入时间轴契约编译强约束分镜 DSL，前置校验视觉实体覆盖率并拦截把文档冒充源码塞入代码聚光灯场景。 |
| `S6_VERIFY_REPAIR` | `stages/s6_verify_repair.py` | `artifacts/06_storyboard_verified.json` + `06_gate_ledger.json` | 先运行 **Gate A**（Chromium DOM 几何双模检测），通过后再进入 **Gate B**（VLM 视觉质量与语义对齐双维评审）；支持局部 JSON Patch 自愈与保底降级。 |
| `S7_RENDER_BUNDLE` | `stages/s7_render_bundle.py` | `artifacts/07_render_bundle.json` + `dist/` | 组装统一数据包，调用 Remotion 渲染 H.264 `dist/video.mp4` 并打包零后端静态展厅 `dist/showroom/`。 |

### 2. Monorepo 结构与单向分层

本项目采用 **Python + TypeScript Monorepo** 架构，通过 `scripts/export_schemas.py` 从权威 Pydantic v2 契约自动同步 JSON Schema 与 TypeScript 类型：

```text
repo2video/
├── repo2video/                 # Python 后端（编译器、契约、TTS、7 阶段管线、状态机、评测、CLI/MCP）
│   ├── infra/                  # 底层基础设施（LLM/VLM 客户端、仓库安全围栏、子进程控制、原子 IO、JSONL 追踪）
│   ├── contracts/              # 跨语言权威 Pydantic v2 数据契约（导出 JSON Schema / TS 类型）
│   ├── tts/                    # 语音合成适配器（Edge / OpenAI / Mock）、术语口播归一化、24kHz PCM 混音器
│   ├── stages/                 # S1 ~ S7 阶段处理器（含 S2 Map-Reduce 与上下文压缩器）
│   ├── orchestrator/           # 状态机调度、四维 StageFingerprint 缓存与防崩溃自愈恢复
│   ├── evals/                  # Track 1 离线故障注入评测与 Track 2 实测 Benchmark 报表
│   └── cli/                    # 命令行入口与 stdio MCP Server
├── packages/
│   ├── schema/                 # 导出的 JSON Schema 与共享 TypeScript 类型 / 主题 Token
│   ├── remotion-studio/        # Remotion 1080p@30fps 组合、5 类场景渲染器、双层图表布局引擎、Gate A 验证器
│   └── showroom-web/           # React 19 + Vite 6 零后端静态可审计展厅 SPA
├── scripts/                    # Schema 导出、多仓库展厅打包、验证脚本
├── tests/                      # 零网络、零 API Key 的离线确定性测试套件
└── docs/                       # 架构文档、安全模型与实测 Benchmark 报表
```

Python 侧通过 Ruff `TID251` 与 `tests/test_layering.py` 强制执行严格单向依赖，禁止跨层或反向引用：

```text
infra -> contracts -> tts -> stages -> orchestrator -> evals -> cli
```

### 3. 核心工程设计

- **证据与解释分离（Evidence vs. Interpretation）**：LLM 只能提出 `(file_path, start_line, end_line, interpretation)`，所有源码切片字节、`raw_bytes_sha256`、`file_blob_sha256` 与路径级 `evidence_type` 均由 Python 宿主确定性生成；未验证的 README/文档声明自动降级为 `claim_status="author_claimed"`，并禁止进入 `CodeSpotlightScene`。
- **采样级主时钟与有界同步误差**：所有台词在 `24kHz` PCM 主音轨上按采样数无缝拼接，视觉帧边界通过 `round(sample * 30 / sample_rate)` 投影，全局零累积漂移，任意单点量化偏差严格 `<= 16.67ms`（0.5 帧）。
- **双层受控分镜 DSL**：将**布局容器**（`flow` / `tree` / `grid`）与**受控图元**（`service_node`、`queue_track`、`stack_frames`、`data_packet`、`highlight_region`）分离，覆盖 5 种场景原型（`hero_hook`、`topology_flow`、`code_spotlight`、`split_mechanism`、`outro_summary`）。模型无需手写像素坐标、`<svg path>` 或 TSX。
- **双闸门验证与保底降级**：Gate A（稳态帧 + 动效扫描帧 DOM 几何检测）在 Gate B（多模态 VLM 视觉与叙事对齐评审）前短路过滤；任何 Gate B 补丁必须重新通过 Gate A；重试耗尽后自动确定性降级（如 `split_mechanism -> code_spotlight`）并记录完整 JSON Diff。
- **四维指纹缓存与崩溃自愈**：每阶段缓存由 `input_hashes + config_hash + stage_version + provider/model_version` 四维 `StageFingerprint` 决定；进程中断后下次启动会自动从磁盘原子信封恢复 `artifact_manifest.json`，支持断点续跑与按阶段局部重算。
- **不可信仓库安全边界**：目标仓库全程视为不可信输入，强制 GitHub HTTPS 白名单、加固浅克隆（禁用子模块与符号链接）、文件/体积配额、`<untrusted_repo_data>` Prompt 围栏，以及子进程密钥环境变量自动剥离。

---

## 快速开始

### 前置依赖

- **Python** `3.11+`
- **Node.js** `20+` 与 **pnpm** `9+`（可通过 `corepack enable` 启用）
- **FFmpeg**（需在 `PATH` 中可用，用于 Edge-TTS 音频转码与视频混流）

### 1. 安装依赖

```powershell
# 创建 Python 虚拟环境并安装项目及开发依赖
python -m venv .venv
.venv\Scripts\pip.exe install -e ".[dev]"

# 安装前端 Workspace 依赖并构建静态展厅
corepack pnpm install
corepack pnpm --filter @repo2video/showroom-web build
```

> Linux / macOS 下将 `.venv\Scripts\python.exe` 替换为 `.venv/bin/python` 即可。

### 2. 配置 API Key（隐藏输入）

```powershell
.venv\Scripts\python.exe -m repo2video init-env
```

交互式向导会将密钥写入本地 `.env`（已加入 `.gitignore`，输入过程不回显）。支持以下服务商：

| `--llm` 选项 | 环境变量 | 说明 |
|---|---|---|
| `openai`（默认） | `OPENAI_API_KEY`、`OPENAI_BASE_URL`（可选） | 支持 OpenAI 官方及兼容协议中转站 |
| `deepseek` | `DEEPSEEK_API_KEY`、`DEEPSEEK_BASE_URL`（默认 `https://api.deepseek.com`） | 纯文本模型默认跳过 Gate B，支持多模态模型时自动启用 |
| `gemini` | `GEMINI_API_KEY`（或 `GOOGLE_API_KEY`） | Google Gemini 原生客户端 |
| `claude` | `ANTHROPIC_API_KEY` | Anthropic Claude 原生客户端 |

### 3. 编译视频与静态展厅

```powershell
# 完整执行 S1 -> S7（默认使用免费 Edge-TTS，零 TTS API 费用）
.venv\Scripts\python.exe -m repo2video build D:\path\to\repo --llm openai --model gpt-5.5 --tts edge

# 也支持直接传入 GitHub HTTPS 仓库地址，并指定英文输出
.venv\Scripts\python.exe -m repo2video build https://github.com/owner/repo --llm gemini --model gemini-2.5-pro --tts edge --lang en
```

常用 `build` 参数：
- `--lang zh|en`：口播、字幕与画面文案语言（默认 `zh`）
- `--tts edge|openai|mock`：语音合成器（默认 `edge`，`mock` 用于零网络离线调试）
- `--s2-mode auto|single|mapreduce`：S2 探索策略（默认 `auto`，仓库文件数 `>= 60` 时自动启用 Map-Reduce 并发探索）
- `--until-stage <stage_id>`：执行到指定阶段后停止（如 `s4_synth_timeline`）
- `--skip-gate-b`：跳过 Gate B 多模态 VLM 评审
- `--run-id <id>` / `--runs-dir <dir>`：自定义运行 ID 与工作区根目录（默认 `runs/`）

#### 断点续跑与状态查看

```powershell
# 从指定阶段失效重算（上游未变更阶段自动命中 StageFingerprint 缓存）
.venv\Scripts\python.exe -m repo2video resume <run_id> --from-stage s4_synth_timeline --tts edge

# 查看运行状态、已缓存阶段、三轴质量摘要与产物路径
.venv\Scripts\python.exe -m repo2video inspect <run_id>

# 仅执行本地仓库确定性结构扫描（不调用 LLM）
.venv\Scripts\python.exe -m repo2video inspect-repo D:\path\to\repo
```

#### 输出目录结构

产物保存在 `runs/<run_id>/` 下：
- `dist/video.mp4`：可直接播放的 1080p@30fps H.264 视频（已混入 `master_audio.wav`）
- `dist/showroom/index.html`：零后端静态可审计展厅（可直接双击打开或通过任意静态文件服务器托管）
- `artifacts/01_*.json` ~ `07_render_bundle.json`：各阶段完整可审计契约与 Gate 账本
- `trace.jsonl`：Append-only 运行级审计日志

#### 发布多仓库联合静态展厅

可将多个已完成的运行打包为一个多仓库静态展厅（仅复制 `06_gate_ledger.json` 实际引用的 Contact Sheet 截图）：

```powershell
.venv\Scripts\python.exe scripts/publish_showroom_demo.py --runs-dir runs --run code_agent=code_agent_e2e --run esp32=esp32_s3_edge_gateway_e2e --output-dir dist/showroom_multi
```

访问时支持 `?demo=<slug>` 直达指定仓库；不生成 `demos_manifest.json` 时自动保持单仓库零配置模式。

### 4. 运行离线故障注入评测与 Benchmark

```powershell
# Track 1：6 项确定性故障注入评测（零网络、零 API Key，< 1s）
.venv\Scripts\python.exe -m repo2video eval --offline

# Track 2：基于已完成运行目录生成 Markdown 与 JSON 综合成绩单
.venv\Scripts\python.exe -m repo2video benchmark --runs-dir runs --out-md docs/benchmark_report.md --out-json docs/benchmark_report.json
```

### 5. 作为标准 MCP Server 接入（`stdio`）

`repo2video mcp-serve` 通过 `stdio` 暴露 4 个工具（`inspect_repo`、`inspect_run`、`verify_repo_facts`、`build_repo_video`），内置 `--allowed-root` 路径沙箱且保证零 `stdout` 污染：

```json
{
  "mcpServers": {
    "repo2video": {
      "command": "D:\\works\\repo2video\\.venv\\Scripts\\python.exe",
      "args": [
        "-m",
        "repo2video",
        "mcp-serve",
        "--runs-dir",
        "D:\\works\\repo2video\\runs",
        "--allowed-root",
        "D:\\works"
      ]
    }
  }
}
```

---

## 质量评测与实测快照

- **Track 1 离线故障注入套件（`repo2video eval --offline`）**：**6/6 PASS（100%）**，耗时约 `0.45s`，覆盖 `hallucinated_line_range`、`readme_qps_disguised_as_code`、`unbacked_technical_scene`、`missing_expected_visual_entity`、`dom_card_collision_self_heal`、`exhausted_retries_safe_fallback`。
- **Track 2 多语言真实仓库端到端实测**：已跑通 Python（`Code-Agent`）、C（`esp32-s3-edge-gateway`）、TypeScript（`Lujie-Careerkit`）三语言真实仓库：
  - 引用覆盖率与视觉实体覆盖率均为 **100.00%**，Gate A 首过率 **100.0%**；
  - 音画最大同步量化偏差 `13.333–16.000 ms`（严格满足 `<= 16.67 ms` 物理上界）；
  - 完整耗时、Token/费用与可复现产物清单见 [docs/benchmark_report.md](docs/benchmark_report.md)。

---

## 开发与校验命令

```powershell
.venv\Scripts\python.exe scripts/export_schemas.py --check
.venv\Scripts\pytest.exe
.venv\Scripts\ruff.exe check .
.venv\Scripts\mypy.exe repo2video scripts tests
node_modules\.bin\tsc.cmd -p packages/schema/tsconfig.json
node_modules\.bin\tsc.cmd -p packages/remotion-studio/tsconfig.json
node_modules\.bin\tsc.cmd -p packages/showroom-web/tsconfig.json
packages\remotion-studio\node_modules\.bin\tsx.cmd --test packages/remotion-studio/tests/layout.test.ts packages/remotion-studio/tests/domAudit.test.ts
packages\showroom-web\node_modules\.bin\tsx.cmd --test packages/showroom-web/tests/auditContext.test.ts
```

---

## 更多文档

- [架构设计指南](docs/ARCHITECTURE.md) — 7 阶段编译器设计、单向分层、采样级主时钟、双层 DSL 与双闸门验证。
- [安全模型说明](docs/SECURITY.md) — 不可信仓库威胁模型、拉取配额、Prompt 围栏与子进程密钥剥离。
- [Track 2 实测 Benchmark 报表](docs/benchmark_report.md) — 多语言真实仓库质量、阶段耗时、缓存节省与可复现产物清单。
