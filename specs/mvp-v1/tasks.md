# Implementation Plan: repo2video MVP v1.1 (Spec Tasklist)

> **Status**: `Completed (Frozen)` — M0–M5 共 24 项子任务已 100% 闭环；当前活跃演进计划见 [specs/v1.2/tasks.md](../v1.2/tasks.md)（总索引见 [specs/README.md](../README.md)）。

## Requirements & Invariants Traceability Index

- **R1 (Untrusted Repo Security)**: HTTPS GitHub allowlist, `--depth 1 --no-recurse-submodules -c core.symlinks=false -c core.autocrlf=false`, symlink & size quotas, `<untrusted_repo_data>` prompt boundary, and child-process secret env scrubbing.
- **R2 (Epistemic Fact Store)**: Host-only raw byte slice extraction (`raw_bytes_sha256` + `file_blob_sha256`), `Evidence` vs `Interpretation` separation, path-enforced `evidence_type`, and automatic `author_claimed` downgrade for documentation/unverified metrics.
- **R3 (Resumable FSM & StageFingerprint)**: 7-stage state machine with 4D `StageFingerprint` (`input_hashes + config_hash + stage_version + provider/model_version`) and crash-consistent `artifact_manifest.json` reconciliation.
- **R4 (Sample-Accurate Master Timeline)**: Spoken/display text separation, per-beat `AudioSegmentMeta` caching, `24kHz` PCM `master_audio.wav` synthesis with BGM ducking, and nearest-frame `30fps` visual projection (`<= 16.67ms` quantization bound, zero cumulative drift).
- **R5 (Two-Layer Storyboard DSL & 4+1 P0 Scenes)**: 4 heavy P0 archetypes (`HeroHook`, `TopologyFlow`, `CodeSpotlight`, `SplitMechanism`) + lightweight `OutroSummary`, two-layer `DiagramSlot` (`flow | tree | grid` containers + controlled primitives), typography-first tokens, `>6s` beat stepping, and non-prose code spotlight gate.
- **R6 (Dual-Gate Verification & Safe Fallback)**: Single warm Chromium CLI running Gate A (`audit_group` + `overlap_policy` across steady-state & motion-sweep frames, max 2 patches) -> Gate B (single-call VLM Visual Quality + Narrative Alignment review, max 2 patches + mandatory Gate A re-check) -> deterministic safe-mode fallback.
- **R7 (Static Auditable Showroom)**: Zero-backend SPA (`dist/showroom/`) bundling MP4, frame-synced `VerifiedFact` cards (`verified` vs `author_claimed` badges), raw source slice viewer, and Gate A/B diff & fallback ledger.
- **R8 (Three-Axis Quality & Offline Evals)**: Zero-API-key fault-injection regression suite + 3-axis quality evaluation scoreboard (`Technical Correctness`, `Visual Quality`, `Narrative Alignment`).

---

## Tasks

- [x] 1. Establish Monorepo Foundation, Security Fence & v1.1 Contracts (`M0` + `M0.1`)
  - [x] 1.1 Initialize `uv` + `pnpm` workspace, unidirectional AST layering test (`tests/test_layering.py`), Ruff `TID251`, and strict `mypy` + `pydantic.mypy` configuration
    - Files: `pyproject.toml`, `pnpm-workspace.yaml`, `package.json`, `tsconfig.base.json`, `AGENTS.md`, `tests/test_layering.py`
    - Acceptance: `pytest tests/test_layering.py`, `ruff check .`, and `mypy --strict` exit 0.
    - _Requirements: R1, R8_
  - [x] 1.2 Migrate & harden `infra/` process control, cooperative cancellation, atomic JSON I/O, and default child-process secret env scrubbing
    - Files: `repo2video/infra/_win_job.py`, `repo2video/infra/process_control.py`, `repo2video/infra/cancellation.py`, `repo2video/infra/atomic_io.py`
    - Acceptance: Unit tests verifying secret env scrubbing, grandchild process-tree termination on timeout, cancellation token wakeup, and crash-safe atomic JSON writes.
    - _Requirements: R1, R3_
  - [x] 1.3 Implement hardened repository fence, GitHub HTTPS clone builder, symlink blocker, raw-byte slice SHA-256 extractor, and polyglot symbol outline tools
    - Files: `repo2video/infra/regex_engine.py`, `repo2video/infra/repo_tools.py`, `tests/test_infra.py`
    - Acceptance: Offline tests blocking path traversal/symlinks/non-GitHub URLs and verifying exact raw-byte SHA-256 slice extraction.
    - _Requirements: R1, R2_
  - [x] 1.4 Migrate JSONL v2.1 session trace tree with automatic secret redaction and upgrade `LLMClientProtocol` (native tool calling + Pydantic structured output + multimodal vision + `ScriptedLLMClient`)
    - Files: `repo2video/infra/tracing/session.py`, `repo2video/infra/tracing/writer.py`, `repo2video/infra/llm/base.py`, `repo2video/infra/llm/providers.py`, `repo2video/infra/llm/scripted.py`
    - Acceptance: Offline trace redaction tests and `ScriptedLLMClient` deterministic replay tests pass with zero API keys.
    - _Requirements: R3, R6, R8_
  - [x] 1.5 Implement v1.1 Pydantic contracts (`StageFingerprint`, `FactStore` with `Evidence/Interpretation/ClaimStatus`, `NarrativeBeatScript` with alignment intents, sample-accurate `TimelineContract`, two-layer `DiagramSlot` `StoryboardDSL`, and `ThreeAxisQualitySummary`)
    - Files: `repo2video/contracts/envelope.py`, `repo2video/contracts/repo_manifest.py`, `repo2video/contracts/fact_store.py`, `repo2video/contracts/beat_script.py`, `repo2video/contracts/timeline.py`, `repo2video/contracts/storyboard_dsl.py`, `repo2video/contracts/verification.py`, `repo2video/contracts/render_bundle.py`
    - Acceptance: Contract validation tests enforcing `extra="forbid"`, `FactDraft` snippet rejection, and `<= 16.67ms` sample-to-frame sync bound.
    - _Requirements: R2, R3, R4, R5, R6, R8_
  - [x] 1.6 Implement crash-consistent `RunWorkspace` (`artifact_manifest.json` reconciliation + `--from-stage` invalidation) and cross-stack Pydantic -> JSON Schema / TypeScript generator + typography-first tokens & frontend layout solvers
    - Files: `repo2video/orchestrator/run_workspace.py`, `scripts/export_schemas.py`, `packages/schema/src/theme.ts`, `packages/remotion-studio/src/index.ts`, `packages/showroom-web/src/index.ts`, `tests/test_contracts_and_workspace.py`
    - Acceptance: Crash reconciliation tests and `export_schemas.py --check` + `tsc` across all 3 frontend packages pass.
    - _Requirements: R3, R5, R6, R7_
  - [x] 1.7 Checkpoint — Verify `export_schemas.py --check`, `pytest`, `ruff`, `mypy --strict`, and `tsc` across all 3 frontend packages pass with zero errors

- [x] 2. Implement Ingestion, Read-Only Fact Agent, Beat Script & Master Audio Timeline (`M1`: `S1`–`S4`)
  - [x] 2.1 Implement `S1_INGEST` stage handler for local paths and hardened GitHub shallow clones
    - Files: `repo2video/stages/s1_ingest.py`, `tests/test_s1_ingest.py`
    - Details: Validate input via `validate_github_https_url` or local directory check; clone into `runs/<run_id>/repo_snapshot/` using `build_hardened_git_clone_args` under `run_managed_command(scrub_secrets=True)`; resolve `HEAD` commit SHA (or deterministic file-tree digest for non-git local folders); run `enforce_repo_safety_quotas` and `build_repo_overview` to emit `RepoManifest`.
    - Acceptance: Unit tests covering local git repo, non-git folder, quota violation, and blocked malicious URLs.
    - _Requirements: R1, R3_
  - [x] 2.2 Implement `S2_EXPLORE_FACTS` bounded read-only tool-calling loop and deterministic `FactStore` compiler
    - Files: `repo2video/stages/s2_explore_facts.py`, `tests/test_s2_explore_facts.py`
    - Details: Provide `build_readonly_exploration_tool_defs()` + `submit_fact_drafts` termination tool; enforce `max_steps=25`; wrap every tool observation with `wrap_untrusted_repo_observation`; pass `FactSubmissionBatch` through `compile_verified_fact`; if any draft has invalid path or out-of-bounds lines, feed structured line-bound error back to the loop (up to 2 correction turns) before committing `02_fact_store.json` and logging `record_fact_verified` in `trace.jsonl`.
    - Acceptance: Offline `ScriptedLLMClient` tests proving out-of-range lines are rejected/corrected and `README.md` claims become `claim_status="author_claimed"`.
    - _Requirements: R1, R2, R8_
  - [x] 2.3 Implement technical spoken-text normalizer and `S3_PLAN_SCRIPT` structured generator
    - Files: `repo2video/tts/normalizer.py`, `repo2video/stages/s3_plan_script.py`, `tests/test_s3_plan_script.py`
    - Details: Build versioned deterministic identifier normalizer (`NORMALIZER_VERSION = "1.0"`, expanding snake_case, paths, `SHA-256`, `JSONL`, `AST`, `CLI`, `FPS`); prompt `respond_structured(..., NarrativeBeatScript)` requiring `narration_intent`, `visual_intent`, and `expected_visual_entities`; run `validate_against_fact_store` with 1 automatic validation-feedback retry if an unknown `fact_id` is cited.
    - Acceptance: Unit tests verifying `spoken_text` normalization determinism and rejection of unbacked technical scenes.
    - _Requirements: R2, R4, R8_
  - [x] 2.4 Implement `TTSProvider` protocol with `MockSineTTS`, `EdgeTTSProvider`, and 1 commercial provider (`OpenAITTSProvider`)
    - Files: `repo2video/tts/base.py`, `repo2video/tts/mock_provider.py`, `repo2video/tts/edge_provider.py`, `repo2video/tts/openai_provider.py`, `tests/test_tts_providers.py`
    - Details: Output `24,000 Hz` 16-bit mono PCM `.wav` segments (using stdlib `wave` for `MockSineTTS` so zero external FFmpeg binary is required in offline CI, and `ffmpeg` resampling when available for MP3 responses); persist per-beat `.meta.json` (`AudioSegmentMeta`) keyed by `(provider, model_version, voice, speed, normalizer_version, spoken_text_sha256)` for per-sentence cache reuse.
    - Acceptance: Offline tests verifying `MockSineTTS` exact sample counts and per-beat cache invalidation when voice/speed/text changes.
    - _Requirements: R3, R4, R8_
  - [x] 2.5 Implement `S4_SYNTH_TIMELINE` PCM master track mixer (`master_audio.wav`) and `OrchestratorStateMachine` (`S1`–`S4` CLI runner)
    - Files: `repo2video/tts/mixer.py`, `repo2video/stages/s4_synth_timeline.py`, `repo2video/orchestrator/state_machine.py`, `repo2video/cli/__init__.py`, `tests/test_s4_and_orchestrator.py`
    - Details: Concatenate beat PCM buffers at exact `audio_start_sample` offsets with procedural/bundled ambient BGM ducking envelope (`bgm_base_volume` -> `bgm_ducked_volume` smooth cosine ramp) into `media/master_audio.wav`; build `04_timeline.json` via `build_timeline_contract`; wire `repo2video build <target> --until-stage s4_synth_timeline` and `repo2video resume <run_id> [--from-stage ...]`.
    - Acceptance: End-to-end offline test (`S1`->`S4`) + live smoke run on `D:\works\DM-Code-Agent` producing verified `02_fact_store.json`, `master_audio.wav`, and `04_timeline.json` with `max_abs_sync_error_ms <= 16.67`.
    - _Requirements: R3, R4_
  - [x] 2.6 Checkpoint — Run full Python & TS test/lint/typecheck suite and verify `resume` / `--from-stage` cache behavior on `DM-Code-Agent`

- [x] 3. Implement `S5_COMPILE_DSL`, Remotion 4+1 Scene System & Two-Layer Diagram Engine (`M2`)
  - [x] 3.1 Implement `S5_COMPILE_DSL` compiler with pre-render `expected_visual_entities` and non-documentation spotlight enforcement
    - Files: `repo2video/stages/s5_compile_dsl.py`, `tests/test_s5_compile_dsl.py`
    - Details: Compile `StoryboardDSL` per scene or full script with locked `TimelineContract` `beat_id` list; run `validate_against_contracts(fact_store, timeline, script=script)` catching missing `expected_visual_entities`, static PPT violation (`>180f` without `>=2` beat steps), or prose documentation spotlighting, with up to 2 structured self-correction retries.
    - Acceptance: Unit tests covering valid compilation and automatic correction of missing `expected_visual_entities`.
    - _Requirements: R2, R5, R8_
  - [x] 3.2 Install Remotion & Shiki/Prism syntax highlighting in `packages/remotion-studio` and build global chrome (Canvas, Synced Caption Bar, Audit Attribute Helpers)
    - Files: `packages/remotion-studio/package.json`, `packages/remotion-studio/src/chrome/VideoCanvas.tsx`, `packages/remotion-studio/src/chrome/SyncedCaptionOverlay.tsx`, `packages/remotion-studio/src/audit/auditProps.ts`
    - Details: Standardize `data-audit-id`, `data-audit-group`, and `data-overlap-policy` helper props across every rendered primitive, card, connector, and caption; mount `master_audio.wav` once at root `<Audio>` frame 0.
    - Acceptance: `tsc --noEmit` + component unit test rendering root `<RepoVideoComposition>` with golden `RenderBundle` fixture.
    - _Requirements: R4, R5, R6_
  - [x] 3.3 Implement two-layer `DiagramSlotCanvas` (`Flow` / `Tree` / `Grid` containers + 5 controlled primitives + orthogonal/arc connector router)
    - Files: `packages/remotion-studio/src/primitives/DiagramSlotCanvas.tsx`, `packages/remotion-studio/src/primitives/ConnectorLayer.tsx`, `packages/remotion-studio/tests/layout.test.ts`
    - Details: Render `service_node`, `queue_track`, `stack_frames`, `data_packet`, and `highlight_region` using `computeDiagramPrimitiveRects`; mark SVG connector paths with `data-audit-group="connector"` and `data-overlap-policy="allow-connector_touch"`; bind `appear | highlight | pulse | move_token | dim` animations strictly to `BeatTiming.local_start_frame..local_end_frame`.
    - Acceptance: Layout unit tests verifying zero node-to-node rectangle overlap across `flow`, `tree`, and `grid` fixtures.
    - _Requirements: R5, R6_
  - [x] 3.4 Implement the 4 P0 Heavy Scene Archetypes + 1 Lightweight `OutroSummaryScene` and `render-mp4` CLI
    - Files: `packages/remotion-studio/src/scenes/HeroHookScene.tsx`, `TopologyFlowScene.tsx`, `CodeSpotlightScene.tsx`, `SplitMechanismScene.tsx`, `OutroSummaryScene.tsx`, `packages/remotion-studio/src/Root.tsx`, `packages/remotion-studio/cli/render-mp4.ts`
    - Details: Apply typography-first tokens (`DARK_ENGINEERING_THEME_V1`), smooth spring spotlight line-window panning in `CodeSpotlightScene` (displaying `[VERIFIED SOURCE]` vs `[AUTHOR CLAIMED]` badge from `VerifiedFact`), `TransitionSeries` 12-frame crossfades matching `TimelineContract`, and CLI `render-mp4 --bundle <path> --out <mp4>`.
    - Acceptance: Render a complete 60s `1920x1080@30fps` MP4 from golden fixture `RenderBundle` under sanitized `run_managed_command`.
    - _Requirements: R1, R4, R5_
  - [x] 3.5 Checkpoint — Verify golden MP4 output frame count, audio duration alignment, and full-stack static checks

- [x] 4. Implement Dual-Gate Verification (`Gate A` + `Gate B`) & Deterministic Safe Fallback (`M3`: `S6`)
  - [x] 4.1 Implement `remotion-studio verify` CLI with single warm Headless Chromium, `audit_group`/`overlap_policy` DOM geometry engine, and Contact Sheet stitcher
    - Files: `packages/remotion-studio/cli/verify-scenes.ts`, `packages/remotion-studio/src/audit/domGeometryAudit.ts`, `packages/remotion-studio/tests/domAudit.test.ts`
    - Details: Boot one Playwright Chromium page for the target scene list; seek across `computeGateASamplePlan`:
      - On `steadyStateFrames`: enforce `VIDEO_SPEC.safeZone`, `scrollWidth/scrollHeight` text overflow, and same-container `strict_no_overlap` AABB checks (exempting `allow_connector_touch` and `overlay_exempt`);
      - On `motionSweepFrames`: enforce hard `0..1920 x 0..1080` viewport clipping, `NaN` matrix guard, and non-blank root check;
      - Composite steady-state PNGs with frame & `beat_id` labels into `media/contact_sheets/<scene_id>_attempt_<k>.png` and emit `GateACheckOutput[]` JSON.
    - Acceptance: Automated Playwright tests catching injected text overflow, card collision, and mid-spring viewport clipping while allowing valid node-connector touches.
    - _Requirements: R1, R6_
  - [x] 4.2 Implement `S6_VERIFY_REPAIR` local repair loop, merged Gate B Visual+Semantic VLM review, Diff recorder, and Safe-Mode Fallback
    - Files: `repo2video/stages/s6_verify_repair.py`, `tests/test_s6_verify_repair.py`
    - Details:
      - Run Gate A first; if failed, short-circuit VLM and invoke `respond_structured` for scene-local DSL replacement (max 2 retries);
      - Once Gate A passes, invoke `respond_vision_structured` on the scene's Contact Sheet PNG + `BeatScriptItem.(narration_intent, visual_intent, expected_visual_entities)` returning `VLMReviewVerdict` (`visual_quality_score` + `narrative_alignment_score`);
      - Any Gate B patch MUST re-pass Gate A before acceptance;
      - Record unified JSON diffs in `GateSceneAttempt.unified_dsl_diff`; if retries exhaust, invoke `degrade_scene_to_safe_archetype`, run final Gate A confirmation, and compute `ThreeAxisQualitySummary` into `06_gate_ledger.json`.
    - Acceptance: Fault-injection unit tests verifying Gate A short-circuiting, Gate B -> Gate A re-verification, unified diff capture, and deterministic fallback (`split_mechanism -> code_spotlight`).
    - _Requirements: R6, R8_
  - [x] 4.3 Checkpoint — Pass all 5 offline fault-injection regression cases with zero API keys

- [x] 5. Implement Static Auditable Source Evidence Showroom & `S7_RENDER_BUNDLE` (`M4`)
  - [x] 5.1 Build `packages/showroom-web` zero-backend React + Vite static audit application
    - Files: `packages/showroom-web/package.json`, `packages/showroom-web/vite.config.ts`, `packages/showroom-web/src/App.tsx`, `packages/showroom-web/src/components/SyncedPlayer.tsx`, `FactEvidencePanel.tsx`, `VerbatimCodeModal.tsx`, `GateSelfHealingDrawer.tsx`, `ThreeAxisScorecard.tsx`
    - Details: Load `./render_bundle.json` + `./video.mp4` via relative static paths; highlight active Beat & `VerifiedFact` cards in real time via `resolveActiveAuditContext`; render distinct `[VERIFIED: source_code / benchmark]` vs `[AUTHOR CLAIMED: documentation]` badges + `raw_bytes_sha256` fingerprint + GitHub Permalink; display Gate A/B Contact Sheets, unified DSL diffs, `degraded` notices, and `ThreeAxisQualitySummary`.
    - Acceptance: `vite build` produces self-contained static `dist/` with zero backend calls and clean TypeScript compilation.
    - _Requirements: R2, R7, R8_
  - [x] 5.2 Implement `S7_RENDER_BUNDLE` stage and full `repo2video build` / `resume` / `inspect` CLI commands
    - Files: `repo2video/stages/s7_render_bundle.py`, `repo2video/cli/__init__.py`, `tests/test_s7_render_bundle.py`
    - Details: Assemble `07_render_bundle.json`, invoke `remotion-studio render-mp4` (muxed with `master_audio.wav`), copy static `showroom-web` build + `render_bundle.json` + `video.mp4` + `contact_sheets/*.png` into `runs/<run_id>/dist/showroom/`.
    - Acceptance: Single command `repo2video build <repo>` produces playable `dist/video.mp4` and standalone `dist/showroom/index.html`.
    - _Requirements: R1, R3, R4, R7_
  - [x] 5.3 Checkpoint — End-to-end build on local `D:\works\DM-Code-Agent` and inspect generated video + static showroom

- [x] 6. Build Three-Axis Quality Eval Suite, Real-Repo Benchmarks & Portfolio Polish (`M5`)
  - [x] 6.1 Implement Track 1 zero-API-key deterministic fault-injection eval CLI (`repo2video eval --offline`)
    - Files: `repo2video/evals/fault_cases.py`, `repo2video/evals/runner.py`, `tests/test_eval_harness.py`
    - Details: Codify 6 deterministic fault cases (`hallucinated_line_range`, `readme_qps_disguised_as_code`, `unbacked_technical_scene`, `missing_expected_visual_entity`, `dom_card_collision_self_heal`, `exhausted_retries_safe_fallback`) and assert 100% deterministic interception/recovery.
    - Acceptance: `repo2video eval --offline` exits 0 in `< 30s` with zero network access and zero API keys.
    - _Requirements: R2, R6, R8_
  - [x] 6.2 Implement Track 2 real-repository E2E benchmark scoreboard generator (`repo2video benchmark`)
    - Files: `repo2video/evals/benchmark_report.py`
    - Details: Run across 3 cross-language target repositories (#1 `DM-Code-Agent` Python, #2 TypeScript library, #3 Go/Rust tool) and emit Markdown/JSON comparison tables covering all 3 quality axes, wall-clock stage latency, cache hit savings, and token/TTS cost.
    - Acceptance: Verified benchmark report committed with reproducible run manifests.
    - _Requirements: R8_
  - [x] 6.3 Finalize architecture documentation, security model documentation, and showcase README
    - Files: `README.md`, `docs/SECURITY.md`, `docs/ARCHITECTURE.md`
    - Acceptance: Documentation aligns with v1.1 architecture invariants, threat model boundaries, and CLI quickstart commands.
    - _Requirements: R1, R7, R8_
