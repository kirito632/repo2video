# repo2video

An auditable **Repository-to-Video Compiler Agent** that transforms a GitHub repository or local codebase into:
1. A polished **60–90s 1080p@30fps Remotion technical breakdown & promo video (`MP4`)**, and
2. A **zero-backend static Auditable Source Evidence Showroom** linking every spoken beat to SHA-256 verified source code slices and Gate A/B self-healing diffs.

## Architecture Highlights

- **7-Stage Resumable State Machine**: `S1_INGEST -> S2_EXPLORE_FACTS -> S3_PLAN_SCRIPT -> S4_SYNTH_TIMELINE -> S5_COMPILE_DSL -> S6_VERIFY_REPAIR -> S7_RENDER_BUNDLE` with atomic `temp + os.replace` stage artifacts and append-only JSONL v2.1 session traces.
- **Dual Anti-Hallucination Fact Store**: Host-backfilled verbatim code slices with SHA-256 digests; non-intro/outro scenes require verified `fact_ids`.
- **Audio-First Frame Contract**: Spoken/display text separation -> sentence-level TTS duration measurement -> exact 30fps integer frame timeline.
- **Dual-Gate Verification & Safe Fallback**: Warm Chromium DOM geometry verification (Gate A) short-circuits before VLM Contact Sheet review (Gate B), with bounded scene-local JSON patches and deterministic safe-mode template fallback.
