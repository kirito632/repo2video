# Architecture Guide (`repo2video`)

This document describes the internal architecture, data contracts, and engineering invariants of `repo2video`.

---

## 1. Monorepo Layout & Unidirectional Layering

`repo2video` is organized as a Python + TypeScript monorepo:

- `repo2video/` — Python compiler backend, contracts, TTS providers, 7-stage pipeline, orchestrator, evals, and CLI.
- `packages/schema/` — Exported JSON Schemas and shared TypeScript types/theme tokens (`dark_engineering_v1`).
- `packages/remotion-studio/` — Remotion 1080p@30fps composition, 5 scene archetype renderers, two-layer diagram layout engine, Gate A DOM verifier CLI (`verify-scenes.ts`), and MP4 renderer CLI (`render-mp4.ts`).
- `packages/showroom-web/` — Zero-backend React 19 + Vite 6 static Audit Showroom SPA (`base: "./"`).

### Enforced Python Layering

```text
infra -> contracts -> tts -> stages -> orchestrator -> evals -> cli
```

Reverse or cross-layer imports are forbidden and statically enforced via Ruff `TID251` and `tests/test_layering.py`.

---

## 2. 7-Stage Resumable State Machine

The orchestrator (`repo2video/orchestrator/state_machine.py`) executes 7 deterministic stages in order. Each stage reads upstream validated artifacts and commits its output atomically (`temp + os.replace`) wrapped in a `StageEnvelope`.

| Stage | Module | Primary Artifact | Responsibility |
|---|---|---|---|
| `S1_INGEST` | `stages/s1_ingest.py` | `artifacts/01_repo_manifest.json` | Validate local path or HTTPS GitHub URL, clone/lock repo safely, scan files & language breakdown. |
| `S2_EXPLORE_FACTS` | `stages/s2_explore_facts.py` | `artifacts/02_fact_store.json` | Tool-calling exploration producing `FactDraft`s; Python host reads raw bytes, computes SHA-256 digests, enforces `evidence_type` and `claim_status`. |
| `S3_PLAN_SCRIPT` | `stages/s3_plan_script.py` | `artifacts/03_beat_script.json` | Generate 5–7 scene `NarrativeBeatScript` separating `display_text` and `spoken_text`, binding `fact_ids` and `expected_visual_entities`. |
| `S4_SYNTH_TIMELINE` | `stages/s4_synth_timeline.py` | `artifacts/04_timeline.json` | Synthesize per-beat TTS audio, mix continuous `24kHz` PCM `media/master_audio.wav`, and project beat boundaries to 30fps frames. |
| `S5_COMPILE_DSL` | `stages/s5_compile_dsl.py` | `artifacts/05_storyboard_init.json` | Compile timeline-locked `StoryboardDSL`, enforcing pre-render `expected_visual_entities` coverage and blocking `documentation` from `CodeSpotlightScene`. |
| `S6_VERIFY_REPAIR` | `stages/s6_verify_repair.py` | `artifacts/06_storyboard_verified.json` + `06_gate_ledger.json` | Run Dual-Gate verification (Gate A DOM geometry -> Gate B VLM review), scene-local JSON patches with unified diffs, safe fallback, and `ThreeAxisQualitySummary`. |
| `S7_RENDER_BUNDLE` | `stages/s7_render_bundle.py` | `artifacts/07_render_bundle.json` + `dist/` | Assemble `RenderBundle`, render H.264 `dist/video.mp4` via Remotion, and copy static Showroom + contact sheets into `dist/showroom/`. |

### Four-Dimensional `StageFingerprint` & Crash Reconciliation

A stage cache entry is reused only when all four dimensions match:
1. `input_hashes` (SHA-256 of all upstream artifacts / target input)
2. `config_hash` (canonical JSON hash of stage parameters & prompt/normalizer versions)
3. `stage_version`
4. `provider` + `model_version`

`RunWorkspace` (`repo2video/orchestrator/run_workspace.py`) reconciles `artifact_manifest.json` against committed atomic stage envelopes on disk, allowing safe `repo2video resume <run_id> --from-stage <stage>` after interruptions or config changes.

---

## 3. Evidence vs. Interpretation Separation

LLMs never author code snippets or SHA-256 hashes directly:

1. In `S2_EXPLORE_FACTS`, the model submits `FactDraft(fact_id, category, file_path, start_line, end_line, interpretation)`.
2. The host (`repo2video/contracts/fact_store.py`) deterministically slices the locked file bytes, rejects out-of-bounds line ranges, and computes `raw_bytes_sha256` and `file_blob_sha256`.
3. `evidence_type` (`source_code`, `test_case`, `benchmark`, `documentation`, `config`, `external_claim`) is inferred from the repository path—never trusted from the LLM.
4. Documentation/README claims are automatically downgraded to `claim_status="author_claimed"` and rejected if referenced as `primary_fact_id` in `CodeSpotlightScene` or `SplitMechanismScene`.

---

## 4. Sample-Accurate Audio Master Clock

To eliminate cumulative frame rounding drift across beats and scenes:

1. Every beat is synthesized to `24kHz` mono PCM WAV (`AudioSegmentMeta.duration_samples`).
2. `S4_SYNTH_TIMELINE` concatenates beats + deterministic silence padding on the integer sample clock into `media/master_audio.wav`.
3. Every visual boundary projects directly from cumulative sample indices via `round(sample * 30 / sample_rate)`.
4. The maximum audio-visual quantization error is mathematically bounded to `<= 0.5` frame (`<= 16.67 ms` at 30fps) and recorded in `TimelineContract.max_abs_sync_error_ms`.

---

## 5. Two-Layer Storyboard DSL

The Storyboard DSL (`repo2video/contracts/storyboard.py` & `packages/schema/`) strictly constrains visual generation:

- **5 Scene Archetypes**: `hero_hook`, `topology_flow`, `code_spotlight`, `split_mechanism`, `outro_summary`.
- **Two-Layer `DiagramSlot`** (used in `split_mechanism`):
  - **Layout Containers**: `flow` (`LR`/`TB`), `tree` (`root_id`), or `grid` (`12x8` with non-overlapping `grid_box`).
  - **Controlled Primitives**: `service_node`, `queue_track`, `stack_frames`, `data_packet`, `highlight_region`.
- All layout geometry is computed deterministically in `packages/remotion-studio/src/diagrams/`; the LLM never emits raw pixel coordinates or `<svg path>` strings.

---

## 6. Dual-Gate Visual Verification & Safe Fallback

```mermaid
flowchart TD
    A["Render Scene Frames<br/>Steady-State + Motion-Sweep"] --> B["Gate A: Chromium DOM Geometry<br/>overflow / overlap / safe-zone / blank"]
    B -- "Fail (short-circuit)" --> C{"Retries left?"}
    C -- "Yes" --> D["Scene-Local LLM Patch<br/>Record Unified JSON Diff"] --> A
    C -- "No" --> E["Deterministic Safe Fallback<br/>split_mechanism -> code_spotlight"] --> F["Final Gate A Confirm<br/>attempt_index=999"]
    B -- "Pass" --> G["Gate B: VLM Contact Sheet Review<br/>(optional via --skip-gate-b)"]
    G -- "Pass" --> H["Scene Verified"]
    G -- "Fail" --> I["Scene-Local Patch"] --> J["Mandatory Gate A Re-check<br/>attempt_index=100"]
    J -- "Pass" --> G
    J -- "Fail" --> E
```

- **Gate A** inspects `[data-audit-id]` bounding boxes relative to the `1920x1080` composition root, catching `text_overflow`, `sibling_overlap`, `safe_zone_breach`, `motion_viewport_clip`, and `blank_frame`.
- **Gate B** receives a multi-frame Contact Sheet PNG and scores both `visual_quality_score` and `narrative_alignment_score`. Any Gate B patch must pass Gate A re-verification before acceptance.
- Every attempt, diagnostic, contact sheet path, and unified JSON diff is persisted in `artifacts/06_gate_ledger.json` and surfaced in the static Showroom.

---

## 7. Three-Axis Quality Evaluation

Quality is tracked across three orthogonal axes in `ThreeAxisQualitySummary` and audited by two eval tracks:

1. **Technical Correctness** (deterministic rules): `verified_fact_count`, `author_claimed_fact_count`, `fact_citation_coverage_ratio`.
2. **Visual Quality**: `gate_a_first_pass_rate`, `degraded_scene_count`, `mean_visual_quality_score`.
3. **Narrative Alignment**: `deterministic_entity_coverage_ratio`, `max_audio_sync_error_ms`, `mean_narrative_alignment_score`.

- **Track 1 (`repo2video eval --offline`)**: 6 zero-API-key deterministic fault-injection cases in `repo2video/evals/fault_cases.py`.
- **Track 2 (`repo2video benchmark`)**: Multi-repository scoreboard generator in `repo2video/evals/benchmark_report.py`.
