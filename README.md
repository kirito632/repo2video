# repo2video

An auditable **Repository-to-Video Compiler Agent** that compiles any GitHub repository or local codebase into:

1. A **60–90s 1080p@30fps Remotion technical breakdown video (`dist/video.mp4`)** driven by a sample-accurate `24kHz` PCM audio master clock, and
2. A **zero-backend static Auditable Source Evidence Showroom (`dist/showroom/index.html`)** that synchronizes video playback with SHA-256 verified source code slices, `[VERIFIED]` vs. `[AUTHOR CLAIMED]` badges, Gate A/B self-healing diffs, and a Three-Axis Quality Scorecard.

---

## Engineering Highlights

- **Evidence vs. Interpretation Separation**: The LLM only proposes `(file_path, start_line, end_line, interpretation)` in `FactDraft`. The Python host deterministically reads the locked repository bytes, computes exact slice `raw_bytes_sha256` and `file_blob_sha256`, enforces path-based `evidence_type`, downgrades unverified README/documentation metrics to `claim_status="author_claimed"`, and blocks `documentation` from `CodeSpotlightScene`.
- **7-Stage Resumable State Machine**: `S1_INGEST -> S2_EXPLORE_FACTS -> S3_PLAN_SCRIPT -> S4_SYNTH_TIMELINE -> S5_COMPILE_DSL -> S6_VERIFY_REPAIR -> S7_RENDER_BUNDLE` with 4-dimensional `StageFingerprint` cache reuse (`input_hashes + config_hash + stage_version + provider/model_version`), atomic `temp + os.replace` writes, crash reconciliation via `artifact_manifest.json`, and append-only JSONL session traces.
- **Sample-Accurate Audio Master Clock**: Audio beats are mixed on a continuous `24kHz` PCM sample clock (`master_audio.wav`), and visual events project to 30fps via `round(sample * 30 / sample_rate)` with zero cumulative drift and bounded quantization error `<= 16.67ms` (`0.5` frame).
- **Two-Layer Storyboard DSL**: Separates **Layout Containers** (`flow`, `tree`, `grid`) from **Controlled Primitives** (`service_node`, `queue_track`, `stack_frames`, `data_packet`, `highlight_region`) across 5 archetypes (`hero_hook`, `topology_flow`, `code_spotlight`, `split_mechanism`, `outro_summary`). Models never hand-write pixel coordinates, raw `<svg path>`, or TSX.
- **Dual-Gate Self-Healing & Safe Fallback**: Deterministic Chromium DOM geometry checks (**Gate A**: steady-state + motion-sweep) short-circuit before multimodal VLM review (**Gate B**). Any Gate B patch must pass a mandatory Gate A re-check; exhausted retries fall back deterministically (`split_mechanism -> code_spotlight`) and record unified JSON diffs.
- **Untrusted Repository Security Boundary**: Enforces HTTPS GitHub allowlist, hardened shallow clone flags, symlink rejection, file/size quotas, `<untrusted_repo_data>` prompt fencing, and default secret env-var scrubbing for all child processes.

---

## Pipeline Overview

```mermaid
flowchart LR
    S1["S1_INGEST<br/>Locked Repo Manifest"] --> S2["S2_EXPLORE_FACTS<br/>Host-Verified FactStore"]
    S2 --> S3["S3_PLAN_SCRIPT<br/>Narrative Beat Script"]
    S3 --> S4["S4_SYNTH_TIMELINE<br/>24kHz PCM Master Clock"]
    S4 --> S5["S5_COMPILE_DSL<br/>Two-Layer Storyboard DSL"]
    S5 --> S6["S6_VERIFY_REPAIR<br/>Gate A DOM + Gate B VLM"]
    S6 --> S7["S7_RENDER_BUNDLE<br/>MP4 + Static Showroom"]
```

---

## Quick Start

### 1. Install Dependencies

```powershell
# Python 3.12+ virtual environment
python -m venv .venv
.venv\Scripts\pip.exe install -e ".[dev]"

# Node.js 20+ / pnpm 9+ workspace
corepack pnpm install
corepack pnpm --filter @repo2video/showroom-web build
```

### 2. Configure API Keys (Hidden Input)

```powershell
.venv\Scripts\python.exe -m repo2video init-env
```

Supports `openai` (including OpenAI-compatible relays via `OPENAI_BASE_URL`), `deepseek`, `gemini`, and `claude`. Keys are saved to gitignored `.env` and never echoed.

### 3. Build Video & Static Showroom

```powershell
# Full 7-stage build with Microsoft Edge-TTS (zero TTS API cost)
.venv\Scripts\python.exe -m repo2video build D:\path\to\repo --llm openai --model gpt-5.5 --tts edge

# Resume from a specific stage (upstream artifacts reused via StageFingerprint cache)
.venv\Scripts\python.exe -m repo2video resume <run_id> --from-stage s4_synth_timeline --tts edge

# Inspect workspace status, quality summary, and output paths
.venv\Scripts\python.exe -m repo2video inspect <run_id>
```

Outputs are written to `runs/<run_id>/dist/`:
- `dist/video.mp4` — playable 1080p@30fps H.264 video with muxed `master_audio.wav`
- `dist/showroom/index.html` — self-contained static Audit Showroom (open directly or serve with any static file server)

To publish multiple completed runs into a single static multi-repo Showroom (only copying Contact Sheet PNGs referenced by `06_gate_ledger.json`):

```powershell
.venv\Scripts\python.exe scripts/publish_showroom_demo.py --runs-dir runs --run dm_code_agent=dm_code_agent_m4_e2e --run esp32=esp32_s3_edge_gateway_e2e --output-dir dist/showroom_multi
```

Open with `?demo=<slug>` to deep-link directly to a specific repository, or omit `demos_manifest.json` to keep single-repo zero-config mode.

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
- **Track 2 Real-Repository E2E Run (`DM-Code-Agent`, Python)**:
  - Video: `78.1s` (`2343` frames, 1080p@30fps, Edge-TTS `zh-CN-YunxiNeural`, `$0.0000` TTS cost)
  - Technical Correctness: `8` verified source facts / `1` author-claimed fact, `100.00%` citation coverage
  - Narrative Alignment: `100.00%` deterministic visual entity coverage, `13.333 ms` max audio-visual sync offset (`<= 16.67 ms` bound)
  - Full report: [docs/benchmark_report.md](docs/benchmark_report.md)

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
```

---

## Documentation

- [Architecture Guide](docs/ARCHITECTURE.md) — 7-stage compiler design, unidirectional layering, sample-accurate audio clock, two-layer DSL, and Dual-Gate verification.
- [Security Model](docs/SECURITY.md) — untrusted repository threat model, ingestion quotas, prompt fencing, and subprocess secret scrubbing.
- [Track 2 Benchmark Report](docs/benchmark_report.md) — real-repository quality, stage latency, cache-hit savings, and reproducible artifact manifests.
