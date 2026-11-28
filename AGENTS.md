# AGENTS.md

Guidance for coding agents working in `repo2video`.

## Engineering Invariants (v1.1 / M0.1)

1. **Evidence vs. Interpretation Separation**: The LLM may only propose `(file_path, start_line, end_line, interpretation)` in `FactDraft`. The Python host deterministically reads the locked repository bytes, computes exact slice `raw_bytes_sha256` and `file_blob_sha256`, enforces path-based `evidence_type` (`source_code`, `test_case`, `benchmark`, `documentation`, `config`, `external_claim`), downgrades unverified documentation/README metrics to `claim_status="author_claimed"`, and blocks `documentation` from `CodeSpotlightScene`.
2. **Sample-Accurate Audio Master Clock + Nearest-Frame Visual Projection**: Audio segments are mixed on a continuous sample clock (`24kHz` PCM `master_audio.wav` + per-beat `AudioSegmentMeta`), while visual events project via `round(sample * 30 / sample_rate)` with zero cumulative drift and bounded quantization offset `<= 16.67ms` (`0.5` frame).
3. **Two-Layer Storyboard DSL (4 P0 Heavy Archetypes + 1 Lightweight Closure)**: Diagrams separate **Layout Containers** (`flow`, `tree`, `grid`) from **Controlled Primitives** (`service_node`, `queue_track`, `stack_frames`, `data_packet`, `highlight_region`). Models never hand-write pixel coordinates or raw `<svg path>` / TSX.
4. **Untrusted Repository Security Boundary**: Target repositories are strictly untrusted data. Enforce HTTPS GitHub allowlist, `--depth 1 --no-recurse-submodules -c core.symlinks=false -c core.autocrlf=false`, symlink rejection, file/size quotas, `<untrusted_repo_data>` prompt fencing, and default secret env-var scrubbing (`build_sanitized_subprocess_env`) for child processes.
5. **Four-Dimensional `StageFingerprint` & Crash Reconciliation**: Stage cache reuse requires matching `input_hashes + config_hash + stage_version + provider/model_version`, backed by `artifact_manifest.json` reconciliation from atomic stage envelopes.
6. **Three-Axis Quality Evaluation**: Evaluate **Technical Correctness** (deterministic rules only), **Visual Quality** (Gate A steady-state + motion-sweep with `audit_group`/`overlap_policy` + Gate B visual score), and **Narrative Alignment** (pre-render `expected_visual_entities` check + Gate B alignment score).
7. **Offline Deterministic Tests**: Default `pytest` suites and fault-injection `evals` must pass with zero network calls and zero API keys.

## Unidirectional Layering

```text
infra -> contracts -> tts -> stages -> orchestrator -> evals -> cli
```

Enforced via Ruff `TID251` and `tests/test_layering.py`.

## Implementation Spec & Task Checklist

Track active milestone progress via [specs/README.md](specs/README.md) (currently [specs/v1.2/tasks.md](specs/v1.2/tasks.md); historical MVP v1.1 frozen in [specs/mvp-v1/tasks.md](specs/mvp-v1/tasks.md)).

## Verification Commands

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

## AI Workflow

AI 结对开发流程见 [ai-workflow/CORE.md](ai-workflow/CORE.md)（闸门、红线、证据标签）；项目命令与状态契约见 [ai-workflow/MEMORY.md](ai-workflow/MEMORY.md)、[ai-workflow/STATES.md](ai-workflow/STATES.md)；基线/交付证据由 `scripts/ai_verify.py` 生成。冲突时以本文件的不变量与验证命令为准。进度主记录见 [specs/README.md](specs/README.md) 指向的活跃 `tasks.md`。

- **按需加载与闸门 2 回调**：禁止在编码阶段提前读取 `ai-workflow/reference/` 或 `record-change`；任务交付时停在闸门 2，附上 `ai_verify.py delivery` 证据与待落盘清单（待回勾的 `tasks.md` 编号 + 待归档 `docs/changes/YYYYMMDD-<slug>.md` 路径），**禁止在用户回复 `验收通过` 前提前回勾 `tasks.md` 或写归档正文**，收到 `验收通过` 后再回调回勾并按需加载 `record-change` 落盘。
