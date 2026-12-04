# repo2video

[简体中文](README.md) | English

**repo2video** is an auditable **Repository-to-Video Compiler Agent** that compiles any GitHub repository or local codebase into two deliverables:

1. A **60–90s 1080p@30fps technical breakdown video (`dist/video.mp4`)** rendered with Remotion and driven by a sample-accurate `24kHz` PCM audio master clock;
2. A **zero-backend static Auditable Source Evidence Showroom (`dist/showroom/index.html`)** that synchronizes video playback with host-verified SHA-256 source code slices, `[VERIFIED]` vs. `[AUTHOR CLAIMED]` badges, Gate A/B self-healing diffs, and a Three-Axis Quality Scorecard.

---

## Architecture

### 1. 7-Stage Resumable Compiler Pipeline

`repo2video` models video generation as a deterministic **7-stage state machine**. Each stage reads validated upstream artifacts and commits its output atomically (`temp + os.replace`) wrapped in a `StageEnvelope`:

```mermaid
flowchart LR
    S1["S1_INGEST<br/>Locked Repo Manifest"] --> S2["S2_EXPLORE_FACTS<br/>Host-Verified FactStore"]
    S2 --> S3["S3_PLAN_SCRIPT<br/>Narrative Beat Script"]
    S3 --> S4["S4_SYNTH_TIMELINE<br/>24kHz PCM Master Clock"]
    S4 --> S5["S5_COMPILE_DSL<br/>Two-Layer Storyboard DSL"]
    S5 --> S6["S6_VERIFY_REPAIR<br/>Gate A DOM + Gate B VLM"]
    S6 --> S7["S7_RENDER_BUNDLE<br/>MP4 + Static Showroom"]
```

| Stage | Module | Primary Artifact | Responsibility |
|---|---|---|---|
| `S1_INGEST` | `stages/s1_ingest.py` | `artifacts/01_repo_manifest.json` | Validate local path or HTTPS GitHub URL, safely shallow-clone/lock commit, enforce file/size quotas, and scan language breakdown. |
| `S2_EXPLORE_FACTS` | `stages/s2_explore_facts.py` | `artifacts/02_fact_store.json` | Read-only tool exploration (auto Map-Reduce sharding + deadlock-free context compaction for larger repos). The LLM proposes `FactDraft`s while the Python host slices raw bytes and computes SHA-256 digests and `evidence_type`. |
| `S3_PLAN_SCRIPT` | `stages/s3_plan_script.py` | `artifacts/03_beat_script.json` | Generate a 5–7 scene `NarrativeBeatScript` separating `display_text` from `spoken_text`, binding `fact_ids` and `expected_visual_entities`. |
| `S4_SYNTH_TIMELINE` | `stages/s4_synth_timeline.py` | `artifacts/04_timeline.json` + `media/master_audio.wav` | Synthesize per-beat TTS audio, mix on a continuous `24kHz` integer PCM sample clock, and project beat boundaries to 30fps frames. |
| `S5_COMPILE_DSL` | `stages/s5_compile_dsl.py` | `artifacts/05_storyboard_init.json` | Compile timeline-locked `StoryboardDSL`, enforcing pre-render `expected_visual_entities` coverage and blocking `documentation` from `CodeSpotlightScene`. |
| `S6_VERIFY_REPAIR` | `stages/s6_verify_repair.py` | `artifacts/06_storyboard_verified.json` + `06_gate_ledger.json` | Run **Gate A** (Chromium DOM geometry steady-state + motion-sweep) before **Gate B** (multimodal VLM visual & alignment review), with scene-local JSON patches and deterministic safe fallback. |
| `S7_RENDER_BUNDLE` | `stages/s7_render_bundle.py` | `artifacts/07_render_bundle.json` + `dist/` | Assemble `RenderBundle`, render H.264 `dist/video.mp4` via Remotion, and package the static Showroom in `dist/showroom/`. |

### 2. Monorepo Layout & Unidirectional Layering

`repo2video` is organized as a **Python + TypeScript monorepo**, with `scripts/export_schemas.py` keeping JSON Schemas and TypeScript definitions synchronized from authoritative Pydantic v2 contracts:

```text
repo2video/
├── repo2video/                 # Python backend (contracts, TTS, 7-stage pipeline, orchestrator, evals, CLI/MCP)
│   ├── infra/                  # Core primitives (LLM/VLM clients, repo security fence, process control, atomic IO, JSONL tracing)
│   ├── contracts/              # Authoritative cross-language Pydantic v2 contracts
│   ├── tts/                    # TTS providers (Edge / OpenAI / Mock), spoken-term normalizer, 24kHz PCM mixer
│   ├── stages/                 # S1–S7 stage handlers (including S2 Map-Reduce & context compactor)
│   ├── orchestrator/           # State machine scheduler, 4D StageFingerprint cache, crash reconciliation
│   ├── evals/                  # Track 1 offline fault-injection evals & Track 2 benchmark scoreboard
│   └── cli/                    # CLI entry point & stdio MCP server
├── packages/
│   ├── schema/                 # Exported JSON Schemas and shared TypeScript types / theme tokens
│   ├── remotion-studio/        # Remotion 1080p@30fps composition, 5 scene renderers, diagram layout engine, Gate A verifier
│   └── showroom-web/           # Zero-backend React 19 + Vite 6 static Audit Showroom SPA
├── scripts/                    # Schema export, multi-repo Showroom publisher, verification helpers
├── tests/                      # Zero-network, zero-API-key deterministic test suite
└── docs/                       # Architecture guide, security model, and benchmark reports
```

Python module dependencies are strictly unidirectional and statically enforced via Ruff `TID251` and `tests/test_layering.py`:

```text
infra -> contracts -> tts -> stages -> orchestrator -> evals -> cli
```

### 3. Key Engineering Invariants

- **Evidence vs. Interpretation Separation**: The LLM only proposes `(file_path, start_line, end_line, interpretation)` in `FactDraft`. The Python host deterministically reads the locked repository bytes, computes exact slice `raw_bytes_sha256` and `file_blob_sha256`, enforces path-based `evidence_type`, downgrades unverified README/documentation claims to `claim_status="author_claimed"`, and blocks `documentation` from `CodeSpotlightScene`.
- **Sample-Accurate Audio Master Clock**: Audio beats are mixed on a continuous `24kHz` PCM sample clock (`master_audio.wav`), and visual boundaries project to 30fps via `round(sample * 30 / sample_rate)` with zero cumulative drift and bounded quantization error `<= 16.67ms` (`0.5` frame).
- **Two-Layer Storyboard DSL**: Separates **Layout Containers** (`flow`, `tree`, `grid`) from **Controlled Primitives** (`service_node`, `queue_track`, `stack_frames`, `data_packet`, `highlight_region`) across 5 archetypes (`hero_hook`, `topology_flow`, `code_spotlight`, `split_mechanism`, `outro_summary`). Models never hand-write pixel coordinates, raw `<svg path>`, or TSX.
- **Dual-Gate Verification & Safe Fallback**: Deterministic Chromium DOM geometry checks (**Gate A**) short-circuit before multimodal VLM review (**Gate B**). Any Gate B patch must pass a mandatory Gate A re-check; exhausted retries fall back deterministically (`split_mechanism -> code_spotlight`) and record unified JSON diffs.
- **4D `StageFingerprint` Cache & Crash Reconciliation**: Stage cache reuse requires matching `input_hashes + config_hash + stage_version + provider/model_version`. On startup, `RunWorkspace` reconciles `artifact_manifest.json` from committed atomic envelopes on disk for safe resumption.
- **Untrusted Repository Security Boundary**: Target repositories are treated strictly as untrusted data, enforcing an HTTPS GitHub allowlist, hardened shallow clone flags (no submodules, no symlinks), file/size quotas, `<untrusted_repo_data>` prompt fencing, and default secret env-var scrubbing for all child processes.

---

## Quick Start

### Prerequisites

- **Python** `3.11+`
- **Node.js** `20+` and **pnpm** `9+` (via `corepack enable`)
- **FFmpeg** available on `PATH` (used for Edge-TTS transcoding and video muxing)

### 1. Install Dependencies

```powershell
# Python virtual environment & dev dependencies
python -m venv .venv
.venv\Scripts\pip.exe install -e ".[dev]"

# Node.js / pnpm workspace & static Showroom build
corepack pnpm install
corepack pnpm --filter @repo2video/showroom-web build
```

> On Linux/macOS, replace `.venv\Scripts\python.exe` with `.venv/bin/python`.

### 2. Configure API Keys (Hidden Input)

```powershell
.venv\Scripts\python.exe -m repo2video init-env
```

The interactive wizard writes credentials to a gitignored `.env` file without echoing secrets. Supported providers:

| `--llm` Provider | Environment Variables | Notes |
|---|---|---|
| `openai` (default) | `OPENAI_API_KEY`, `OPENAI_BASE_URL` (optional) | Supports official OpenAI API and OpenAI-compatible relays |
| `deepseek` | `DEEPSEEK_API_KEY`, `DEEPSEEK_BASE_URL` (default `https://api.deepseek.com`) | Auto-skips Gate B for text-only models; enables Gate B when multimodal is supported |
| `gemini` | `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) | Native Google Gemini client |
| `claude` | `ANTHROPIC_API_KEY` | Native Anthropic Claude client |

### 3. Build Video & Static Showroom

```powershell
# Full 7-stage build with Microsoft Edge-TTS (zero TTS API cost)
.venv\Scripts\python.exe -m repo2video build D:\path\to\repo --llm openai --model gpt-5.5 --tts edge

# Build directly from a GitHub HTTPS URL with English narration & subtitles
.venv\Scripts\python.exe -m repo2video build https://github.com/owner/repo --llm gemini --model gemini-2.5-pro --tts edge --lang en
```

Common `build` flags:
- `--lang zh|en`: Output language for narration, subtitles, and scene copy (default: `zh`)
- `--tts edge|openai|mock`: TTS provider (default: `edge`; `mock` for offline deterministic runs)
- `--s2-mode auto|single|mapreduce`: S2 exploration strategy (default: `auto`, uses Map-Reduce when `>= 60` files)
- `--until-stage <stage_id>`: Stop after completing a specific stage (e.g. `s4_synth_timeline`)
- `--skip-gate-b`: Skip Gate B multimodal VLM review
- `--run-id <id>` / `--runs-dir <dir>`: Customize run ID and workspace root (default: `runs/`)

#### Resume & Inspect

```powershell
# Resume from a specific stage (upstream stages reused via StageFingerprint cache)
.venv\Scripts\python.exe -m repo2video resume <run_id> --from-stage s4_synth_timeline --tts edge

# Inspect workspace status, cached stages, quality summary, and output paths
.venv\Scripts\python.exe -m repo2video inspect <run_id>

# Run deterministic read-only structural scan on a local repo (no LLM calls)
.venv\Scripts\python.exe -m repo2video inspect-repo D:\path\to\repo
```

#### Output Layout

Outputs are written under `runs/<run_id>/`:
- `dist/video.mp4` — playable 1080p@30fps H.264 video with muxed `master_audio.wav`
- `dist/showroom/index.html` — self-contained static Audit Showroom (open directly or host on any static file server)
- `artifacts/01_*.json` – `07_render_bundle.json` — validated per-stage artifacts and Gate A/B ledger
- `trace.jsonl` — append-only run audit trace

#### Publish a Multi-Repo Static Showroom

Package multiple completed runs into a single static Showroom (copying only Contact Sheet PNGs referenced by `06_gate_ledger.json`):

```powershell
.venv\Scripts\python.exe scripts/publish_showroom_demo.py --runs-dir runs --run code_agent=code_agent_e2e --run esp32=esp32_s3_edge_gateway_e2e --output-dir dist/showroom_multi
```

Open with `?demo=<slug>` to deep-link to a specific repository, or omit `demos_manifest.json` to keep single-repo zero-config mode.

### 4. Run Offline Fault-Injection Evals & Benchmarks

```powershell
# Track 1: 6 deterministic fault-injection cases (zero network, zero API keys, < 1s)
.venv\Scripts\python.exe -m repo2video eval --offline

# Track 2: Generate Markdown & JSON scoreboard from completed run workspaces
.venv\Scripts\python.exe -m repo2video benchmark --runs-dir runs --out-md docs/benchmark_report.md --out-json docs/benchmark_report.json
```

### 5. Expose as a Standard MCP Server (`stdio`)

`repo2video mcp-serve` exposes 4 tools (`inspect_repo`, `inspect_run`, `verify_repo_facts`, `build_repo_video`) over `stdio` with `--allowed-root` path sandboxing and zero `stdout` pollution:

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

## Quality & Benchmark Snapshot

- **Track 1 Offline Fault-Injection Suite (`repo2video eval --offline`)**: **6/6 PASS (100%)** in **~0.45s** with zero network access and zero API keys (`hallucinated_line_range`, `readme_qps_disguised_as_code`, `unbacked_technical_scene`, `missing_expected_visual_entity`, `dom_card_collision_self_heal`, `exhausted_retries_safe_fallback`).
- **Track 2 Real-Repository E2E Runs**: Evaluated across Python (`Code-Agent`), C (`esp32-s3-edge-gateway`), and TypeScript (`Lujie-Careerkit`):
  - **100.00%** fact citation coverage, **100.00%** deterministic visual entity coverage, and **100.0%** Gate A first-pass rate;
  - `13.333–16.000 ms` max audio-visual sync offset (within the `<= 16.67 ms` physical bound);
  - Full metrics, stage latency, token/cost breakdown, and artifact manifests: [docs/benchmark_report.md](docs/benchmark_report.md).

---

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

---

## Documentation

- [Architecture Guide](docs/ARCHITECTURE.md) — 7-stage compiler design, unidirectional layering, sample-accurate audio clock, two-layer DSL, and Dual-Gate verification.
- [Security Model](docs/SECURITY.md) — untrusted repository threat model, ingestion quotas, prompt fencing, and subprocess secret scrubbing.
- [Track 2 Benchmark Report](docs/benchmark_report.md) — real-repository quality, stage latency, cache-hit savings, and reproducible artifact manifests.
