"""Stage 6 (S6_VERIFY_REPAIR): Gate A (DOM 几何双模检测) + Gate B (VLM 视觉与语义对齐双维审查) 局部自愈与保底降级。"""

from __future__ import annotations

import difflib
import json
import shutil
from collections.abc import Sequence
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from repo2video.contracts import (
    FactStore,
    GateACheckOutput,
    GateSceneAttempt,
    GateVerificationLedger,
    NarrativeBeatScript,
    RenderBundle,
    RepoManifest,
    SceneArchetypeId,
    SceneSpec,
    SceneVerificationRecord,
    StageFingerprint,
    StageWorkspaceProtocol,
    StoryboardDSL,
    ThreeAxisQualitySummary,
    TimelineContract,
    VLMReviewVerdict,
    degrade_scene_to_safe_archetype,
)
from repo2video.infra.atomic_io import (
    atomic_write_json,
    canonical_json_sha256,
    sha256_file,
    sha256_text,
)
from repo2video.infra.concurrency import run_bounded_parallel
from repo2video.infra.llm import LLMClientProtocol
from repo2video.infra.process_control import run_managed_command
from repo2video.infra.tracing import TraceWriter

S6_STAGE_VERSION = "1.2"


class SingleScenePatch(BaseModel):
    """Gate A / Gate B 局部修复时 LLM 返回的单镜替换结构。"""

    model_config = ConfigDict(extra="forbid")

    patch_summary: str
    scene: SceneSpec


class GateARunnerProtocol(Protocol):
    """Gate A 浏览器几何校验器协议（支持真实 Playwright Chromium CLI 与离线故障注入测试替身）。"""

    def verify_scenes(
        self,
        bundle: RenderBundle,
        scene_ids: Sequence[str],
        *,
        attempt_index: int,
        workspace_root: Path,
    ) -> dict[str, GateACheckOutput]: ...


class RemotionPlaywrightGateARunner:
    """通过受控无密钥子进程调用 `@repo2video/remotion-studio` 单实例热 Chromium 校验器。"""

    def __init__(self, studio_dir: Path | None = None) -> None:
        self.studio_dir = studio_dir or (
            Path(__file__).resolve().parent.parent.parent / "packages" / "remotion-studio"
        )

    def verify_scenes(
        self,
        bundle: RenderBundle,
        scene_ids: Sequence[str],
        *,
        attempt_index: int,
        workspace_root: Path,
    ) -> dict[str, GateACheckOutput]:
        tmp_bundle = workspace_root / "artifacts" / f".gate_a_bundle_attempt_{attempt_index}.json"
        atomic_write_json(tmp_bundle, bundle.model_dump(mode="json"))

        tsx_bin = self.studio_dir / "node_modules" / ".bin" / (
            "tsx.cmd" if Path("C:/").exists() else "tsx"
        )
        cli_script = self.studio_dir / "cli" / "verify-scenes.ts"
        out_json = workspace_root / "artifacts" / f".gate_a_out_attempt_{attempt_index}.json"
        bundle_cache_dir = workspace_root / "artifacts" / ".remotion_bundle"
        master_audio_path = workspace_root / bundle.timeline.master_audio_rel_path
        audio_sha_marker = bundle_cache_dir / ".audio_sha256"
        current_audio_sha = (
            sha256_file(master_audio_path) if master_audio_path.exists() else ""
        )
        if bundle_cache_dir.exists() and current_audio_sha:
            cached_audio_sha = (
                audio_sha_marker.read_text(encoding="utf-8").strip()
                if audio_sha_marker.exists()
                else ""
            )
            if cached_audio_sha != current_audio_sha:
                shutil.rmtree(bundle_cache_dir, ignore_errors=True)

        cmd = [
            str(tsx_bin),
            str(cli_script),
            "--bundle",
            str(tmp_bundle),
            "--scenes",
            ",".join(scene_ids),
            "--attempt",
            str(attempt_index),
            "--sheets-dir",
            str(workspace_root / "media" / "contact_sheets"),
            "--out",
            str(out_json),
            "--bundle-cache-dir",
            str(bundle_cache_dir),
        ]
        if master_audio_path.exists():
            cmd.extend(["--audio", str(master_audio_path)])

        res = run_managed_command(
            cmd,
            cwd=self.studio_dir,
            timeout_seconds=120.0,
            scrub_secrets=True,
        )
        if res.returncode != 0:
            raise RuntimeError(
                f"Gate A Chromium verify CLI failed (exit={res.returncode}): {res.stderr.strip()}"
            )
        if current_audio_sha and bundle_cache_dir.exists():
            audio_sha_marker.write_text(current_audio_sha, encoding="utf-8")
        raw_list = json.loads(out_json.read_text(encoding="utf-8"))
        outputs = [GateACheckOutput.model_validate(item) for item in raw_list]
        return {o.scene_id: o for o in outputs}


def _unified_diff(before: SceneSpec, after: SceneSpec, scene_id: str) -> str:
    before_lines = before.model_dump_json(indent=2).splitlines(keepends=True)
    after_lines = after.model_dump_json(indent=2).splitlines(keepends=True)
    return "".join(
        difflib.unified_diff(
            before_lines,
            after_lines,
            fromfile=f"{scene_id}_before.json",
            tofile=f"{scene_id}_after.json",
        )
    )


def _patch_scene_for_gate_a(
    scene: SceneSpec,
    gate_a_out: GateACheckOutput,
    fact_store: FactStore,
    timeline: TimelineContract,
    script: NarrativeBeatScript,
    llm: LLMClientProtocol,
) -> tuple[SceneSpec, str]:
    diag_text = json.dumps(
        [d.model_dump(mode="json") for d in gate_a_out.diagnostics],
        indent=2,
        ensure_ascii=False,
    )
    messages = [
        {
            "role": "system",
            "content": (
                "You are repairing a single SceneSpec in StoryboardDSL after Gate A DOM geometry failure. "
                "Keep the same scene_id, beat_ids, and expected_visual_entities, but shorten overflowing text, "
                "simplify crowded nodes, or adjust layout container so all elements fit cleanly inside 1920x1080 safe zone."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Current SceneSpec:\n{scene.model_dump_json(indent=2)}\n\n"
                f"Gate A Diagnostics:\n{diag_text}"
            ),
        },
    ]
    patch = llm.respond_structured(messages, SingleScenePatch, temperature=0.2)
    return patch.scene, patch.patch_summary


def _patch_scene_for_gate_b(
    scene: SceneSpec,
    verdict: VLMReviewVerdict,
    fact_store: FactStore,
    script: NarrativeBeatScript,
    llm: LLMClientProtocol,
    *,
    prior_error: str | None = None,
) -> tuple[SceneSpec, str]:
    script_scene = next(s for s in script.scenes if s.scene_id == scene.scene_id)
    referenced_fact_ids: set[str] = set()
    for beat in script_scene.beats:
        referenced_fact_ids.update(beat.fact_ids)
    primary_fact_id = getattr(scene, "primary_fact_id", None)
    if isinstance(primary_fact_id, str):
        referenced_fact_ids.add(primary_fact_id)

    facts_context = [
        {
            "fact_id": f.fact_id,
            "evidence_type": f.evidence.evidence_type,
            "posix_path": f.evidence.posix_path,
            "start_line": f.evidence.start_line,
            "end_line": f.evidence.end_line,
        }
        for f in fact_store.facts
        if f.fact_id in referenced_fact_ids
    ]
    beats_context = [
        {
            "beat_id": b.beat_id,
            "fact_ids": b.fact_ids,
            "expected_visual_entities": b.expected_visual_entities,
            "visual_intent": b.visual_intent,
        }
        for b in script_scene.beats
    ]
    prior_error_section = (
        f"\n\nCRITICAL — Previous patch attempt was rejected:\n{prior_error}\n"
        "You MUST fix this exact error while addressing the VLM verdict."
        if prior_error
        else ""
    )

    messages = [
        {
            "role": "system",
            "content": (
                "You are refining a single SceneSpec after Gate B multimodal visual + narrative alignment review.\n"
                "HARD CONSTRAINTS:\n"
                f"1. KEEP the exact same `archetype` (`{scene.archetype}`), `scene_id`, and `beat_id` list. "
                "NEVER convert `code_spotlight` into `split_mechanism` or `hero_hook`/`outro_summary` into `topology_flow`.\n"
                "2. For `code_spotlight` / `split_mechanism`, every `focus_step`'s `focus_start_line..focus_end_line` "
                "MUST stay strictly within `primary_fact_id`'s `[start_line, end_line]` from Valid Facts Context.\n"
                "3. Keep ALL `expected_visual_entities` covered inside `represented_entities` or node/primitive IDs.\n"
                "4. Prevent Gate A DOM text overflow: keep `DiagramSlot` compact (at most 5 primitives, short labels/sublabels, "
                "avoid squeezing >= 6 rows into vertical `flow` or 1-row `grid` boxes)."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Current SceneSpec:\n{scene.model_dump_json(indent=2)}\n\n"
                f"Valid Facts Context:\n{json.dumps(facts_context, indent=2, ensure_ascii=False)}\n\n"
                f"Script Beats Context:\n{json.dumps(beats_context, indent=2, ensure_ascii=False)}\n\n"
                f"VLM Verdict:\n{verdict.model_dump_json(indent=2)}"
                f"{prior_error_section}"
            ),
        },
    ]
    patch = llm.respond_structured(messages, SingleScenePatch, temperature=0.2)
    return patch.scene, patch.patch_summary


def _run_gate_b_review(
    scene: SceneSpec,
    script: NarrativeBeatScript,
    contact_sheet_path: Path,
    llm: LLMClientProtocol,
) -> VLMReviewVerdict:
    script_scene = next(s for s in script.scenes if s.scene_id == scene.scene_id)
    beats_intent = [
        {
            "beat_id": b.beat_id,
            "narration_intent": b.narration_intent,
            "visual_intent": b.visual_intent,
            "expected_visual_entities": b.expected_visual_entities,
        }
        for b in script_scene.beats
    ]
    messages = [
        {
            "role": "system",
            "content": (
                "You are Gate B reviewer evaluating a rendered scene Contact Sheet (scaled 1920x1080 tiles; "
                "metadata footer sits below each frame) on TWO dimensions:\n"
                "1. Visual Quality (1-10): hierarchy, spacing, readability, contrast, balance.\n"
                "2. Narrative Alignment (1-10): do the rendered visuals accurately represent the key technical "
                "entities and structure in `expected_visual_entities` / `visual_intent`?\n\n"
                "CALIBRATION RULES:\n"
                "- This renderer uses strictly controlled engineering templates (`hero_hook`, `topology_flow`, "
                "`code_spotlight`, `split_mechanism` with `flow`/`tree`/`grid` + 5 schematic primitives, `outro_summary`). "
                "Do NOT penalize for lacking custom freehand illustrations, bespoke UI widgets, or hand-drawn metaphors.\n"
                "- `hero_hook` and `outro_summary` are intentionally static title/summary cards where only the bottom "
                "caption advances across beats; do NOT fail them merely because the card layout stays consistent.\n"
                "- Set `passed=true` whenever `visual_quality_score >= 7` AND `narrative_alignment_score >= 7` "
                "with no severe clipping, overlap, or semantic contradiction.\n"
                "Return structured VLMReviewVerdict."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Scene {scene.scene_id} ({scene.archetype}):\n"
                f"Expected Beats Intent:\n{json.dumps(beats_intent, indent=2, ensure_ascii=False)}"
            ),
        },
    ]
    return llm.respond_vision_structured(messages, [contact_sheet_path], VLMReviewVerdict, temperature=0.1)


@dataclass
class _SceneVerifyState:
    index: int
    scene_id: str
    initial_arch: SceneArchetypeId
    current_scene: SceneSpec
    attempts: list[GateSceneAttempt] = field(default_factory=list)
    degraded: bool = False
    degrade_reason: str = ""
    gate_a_passed: bool = False
    gate_b_passed: bool = False
    latest_sheet_rel: str | None = None
    last_verdict: VLMReviewVerdict | None = None
    last_patch_error: str | None = None


def run_s6_verify_repair(
    repo_manifest: RepoManifest,
    fact_store: FactStore,
    script: NarrativeBeatScript,
    timeline: TimelineContract,
    initial_dsl: StoryboardDSL,
    initial_dsl_sha256: str,
    workspace: StageWorkspaceProtocol,
    llm: LLMClientProtocol,
    gate_a_runner: GateARunnerProtocol,
    *,
    trace: TraceWriter | None = None,
    max_gate_a_retries: int = 2,
    max_gate_b_retries: int = 2,
    skip_gate_b: bool = False,
) -> tuple[StoryboardDSL, GateVerificationLedger, str]:
    """执行 Scene 级 Gate A + Gate B 串行短路局部修复闭环，超限触发保底降级并产出三维质量账本。"""
    fingerprint = StageFingerprint(
        stage_name="s6_verify_repair",
        stage_version=S6_STAGE_VERSION,
        input_hashes={"05_storyboard_init.json": initial_dsl_sha256},
        config_hash=canonical_json_sha256(
            {
                "max_gate_a_retries": max_gate_a_retries,
                "max_gate_b_retries": max_gate_b_retries,
                "skip_gate_b": skip_gate_b,
            }
        ),
        provider=type(llm).__name__,
        model_version=llm.model,
    )

    ledger_path = workspace.root / "artifacts" / "06_gate_ledger.json"
    cached = workspace.try_load_cached_stage(
        "s6_verify_repair", StoryboardDSL, expected_fingerprint=fingerprint
    )
    if cached is not None and ledger_path.exists():
        verified_dsl, entry = cached
        ledger = GateVerificationLedger.model_validate(
            json.loads(ledger_path.read_text(encoding="utf-8"))
        )
        if trace is not None:
            trace.record_stage_transition(
                stage="s6_verify_repair",
                phase="cache_hit",
                artifact_path=entry.rel_path,
                artifact_sha256=entry.sha256,
                reused_cache=True,
            )
        return verified_dsl, ledger, entry.sha256

    if trace is not None:
        trace.record_stage_transition(stage="s6_verify_repair", phase="started")

    working_dsl = initial_dsl.model_copy(deep=True)
    timing_map = timeline.scene_map()
    scene_records: list[SceneVerificationRecord] = []
    total_gate_a_runs = 0
    total_gate_b_runs = 0
    first_pass_a_count = 0
    visual_scores: list[int] = []
    alignment_scores: list[int] = []

    def _build_bundle(dsl_obj: StoryboardDSL) -> RenderBundle:
        empty_summary = ThreeAxisQualitySummary(
            verified_fact_count=0,
            author_claimed_fact_count=0,
            fact_citation_coverage_ratio=1.0,
            max_audio_sync_error_ms=timeline.max_abs_sync_error_ms,
            gate_a_first_pass_rate=1.0,
            mean_visual_quality_score=None,
            degraded_scene_count=0,
            deterministic_entity_coverage_ratio=1.0,
            mean_narrative_alignment_score=None,
        )
        return RenderBundle(
            run_id=workspace.root.name,
            repo_manifest=repo_manifest,
            fact_store=fact_store,
            timeline=timeline,
            storyboard=dsl_obj,
            gate_ledger=GateVerificationLedger(
                all_passed_or_degraded=False,
                total_gate_a_runs=0,
                total_gate_b_runs=0,
                quality_summary=empty_summary,
            ),
        )

    scene_order = [s.scene_id for s in working_dsl.scenes]
    states: dict[str, _SceneVerifyState] = {
        scene.scene_id: _SceneVerifyState(
            index=idx,
            scene_id=scene.scene_id,
            initial_arch=scene.archetype,
            current_scene=scene,
        )
        for idx, scene in enumerate(working_dsl.scenes)
    }

    # --- Phase 1: Batch Gate A (Attempt 0 all scenes -> parallel repair -> changed subset recheck) ---
    pending_a_ids = list(scene_order)
    for a_try in range(max_gate_a_retries + 1):
        if not pending_a_ids:
            break
        gate_a_map = gate_a_runner.verify_scenes(
            _build_bundle(working_dsl),
            pending_a_ids,
            attempt_index=a_try,
            workspace_root=workspace.root,
        )
        total_gate_a_runs += 1

        to_repair_a: list[tuple[str, GateACheckOutput]] = []
        for sid in pending_a_ids:
            state = states[sid]
            ga = gate_a_map[sid]
            state.latest_sheet_rel = ga.contact_sheet_rel_path
            if trace is not None:
                trace.record_gate_check(
                    scene_id=sid,
                    gate="gate_a",
                    attempt=a_try,
                    passed=ga.passed,
                    issue_count=len(ga.diagnostics),
                    issues=[d.model_dump(mode="json") for d in ga.diagnostics],
                )
            if ga.passed:
                if a_try == 0:
                    first_pass_a_count += 1
                state.attempts.append(
                    GateSceneAttempt(
                        attempt_index=a_try,
                        gate="gate_a",
                        passed=True,
                        contact_sheet_rel_path=ga.contact_sheet_rel_path,
                    )
                )
                state.gate_a_passed = True
            elif a_try >= max_gate_a_retries:
                state.attempts.append(
                    GateSceneAttempt(
                        attempt_index=a_try,
                        gate="gate_a",
                        passed=False,
                        contact_sheet_rel_path=ga.contact_sheet_rel_path,
                        diagnostics=ga.diagnostics,
                    )
                )
            else:
                to_repair_a.append((sid, ga))

        if to_repair_a:
            def _repair_a_worker(item: tuple[str, GateACheckOutput]) -> tuple[SceneSpec, str]:
                sid_w, ga_w = item
                with (
                    trace.llm_stage_scope("s6_verify_repair")
                    if trace is not None
                    else nullcontext()
                ):
                    return _patch_scene_for_gate_a(
                        states[sid_w].current_scene, ga_w, fact_store, timeline, script, llm
                    )

            patched_a_list = run_bounded_parallel(to_repair_a, _repair_a_worker, max_workers=2)
            for (sid, ga), (patched, summary) in zip(to_repair_a, patched_a_list, strict=True):
                state = states[sid]
                candidate_dsl = working_dsl.model_copy(deep=True)
                candidate_dsl.scenes[state.index] = patched
                candidate_dsl.validate_against_contracts(fact_store, timeline, script=script)
                state.attempts.append(
                    GateSceneAttempt(
                        attempt_index=a_try,
                        gate="gate_a",
                        passed=False,
                        contact_sheet_rel_path=ga.contact_sheet_rel_path,
                        diagnostics=ga.diagnostics,
                        patch_summary=summary,
                        unified_dsl_diff=_unified_diff(state.current_scene, patched, sid),
                        before_dsl_sha256=sha256_text(state.current_scene.model_dump_json()),
                        after_dsl_sha256=sha256_text(patched.model_dump_json()),
                    )
                )
                state.current_scene = patched
                working_dsl.scenes[state.index] = patched

        pending_a_ids = [sid for sid, _ in to_repair_a]

    # --- Phase 2: Bounded-Parallel Gate B + Batch Mandatory Gate A Recheck ---
    for sid in scene_order:
        state = states[sid]
        state.gate_b_passed = skip_gate_b or not state.gate_a_passed

    pending_b_ids = [
        sid
        for sid in scene_order
        if states[sid].gate_a_passed and not skip_gate_b and states[sid].latest_sheet_rel
    ]
    for b_try in range(max_gate_b_retries + 1):
        if not pending_b_ids:
            break

        def _review_b_worker(sid_w: str) -> VLMReviewVerdict:
            sheet_rel = states[sid_w].latest_sheet_rel
            assert sheet_rel is not None
            sheet_abs = workspace.root / sheet_rel
            with (
                trace.llm_stage_scope("s6_verify_repair")
                if trace is not None
                else nullcontext()
            ):
                return _run_gate_b_review(states[sid_w].current_scene, script, sheet_abs, llm)

        review_ids = [
            sid
            for sid in pending_b_ids
            if states[sid].last_patch_error is None or states[sid].last_verdict is None
        ]
        reused_ids = [sid for sid in pending_b_ids if sid not in review_ids]

        verdicts = (
            run_bounded_parallel(review_ids, _review_b_worker, max_workers=4)
            if review_ids
            else []
        )
        to_repair_b: list[tuple[str, VLMReviewVerdict]] = []

        for sid, verdict in zip(review_ids, verdicts, strict=True):
            state = states[sid]
            state.last_verdict = verdict
            state.last_patch_error = None
            total_gate_b_runs += 1
            visual_scores.append(verdict.visual_quality_score)
            alignment_scores.append(verdict.narrative_alignment_score)

            if trace is not None:
                trace.record_gate_check(
                    scene_id=sid,
                    gate="gate_b",
                    attempt=b_try,
                    passed=verdict.passed,
                    issue_count=len(verdict.issues),
                    issues=[d.model_dump(mode="json") for d in verdict.issues],
                )

            if verdict.passed:
                state.attempts.append(
                    GateSceneAttempt(
                        attempt_index=b_try,
                        gate="gate_b",
                        passed=True,
                        visual_quality_score=verdict.visual_quality_score,
                        narrative_alignment_score=verdict.narrative_alignment_score,
                        contact_sheet_rel_path=state.latest_sheet_rel,
                    )
                )
                state.gate_b_passed = True
            elif b_try >= max_gate_b_retries:
                state.attempts.append(
                    GateSceneAttempt(
                        attempt_index=b_try,
                        gate="gate_b",
                        passed=False,
                        visual_quality_score=verdict.visual_quality_score,
                        narrative_alignment_score=verdict.narrative_alignment_score,
                        contact_sheet_rel_path=state.latest_sheet_rel,
                        diagnostics=verdict.issues,
                    )
                )
            else:
                to_repair_b.append((sid, verdict))

        # Scenes whose previous Gate B patch failed contract validation or Gate A recheck
        # reuse their last VLM verdict and retry patching directly with concrete error feedback.
        if b_try < max_gate_b_retries:
            for sid in reused_ids:
                last_v = states[sid].last_verdict
                if last_v is not None:
                    to_repair_b.append((sid, last_v))

        next_pending_b: list[str] = []
        if to_repair_b:
            def _repair_b_worker(item: tuple[str, VLMReviewVerdict]) -> tuple[SceneSpec, str]:
                sid_w, verdict_w = item
                with (
                    trace.llm_stage_scope("s6_verify_repair")
                    if trace is not None
                    else nullcontext()
                ):
                    return _patch_scene_for_gate_b(
                        states[sid_w].current_scene,
                        verdict_w,
                        fact_store,
                        script,
                        llm,
                        prior_error=states[sid_w].last_patch_error,
                    )

            patched_b_list = run_bounded_parallel(to_repair_b, _repair_b_worker, max_workers=4)
            valid_b_items: list[tuple[str, VLMReviewVerdict, SceneSpec, str]] = []
            recheck_ids: list[str] = []
            for (sid, verdict), (patched_b, summary_b) in zip(
                to_repair_b, patched_b_list, strict=True
            ):
                state = states[sid]
                if patched_b.archetype != state.current_scene.archetype:
                    err_msg = (
                        f"Archetype mutation forbidden during Gate B repair: "
                        f"expected `{state.current_scene.archetype}`, got `{patched_b.archetype}`."
                    )
                    state.attempts.append(
                        GateSceneAttempt(
                            attempt_index=b_try,
                            gate="gate_b",
                            passed=False,
                            visual_quality_score=verdict.visual_quality_score,
                            narrative_alignment_score=verdict.narrative_alignment_score,
                            contact_sheet_rel_path=state.latest_sheet_rel,
                            diagnostics=verdict.issues,
                            patch_summary=f"Rejected invalid Gate B patch: {err_msg}",
                        )
                    )
                    working_dsl.scenes[state.index] = state.current_scene
                    state.last_patch_error = err_msg
                    next_pending_b.append(sid)
                    continue

                candidate_dsl = working_dsl.model_copy(deep=True)
                candidate_dsl.scenes[state.index] = patched_b
                try:
                    candidate_dsl.validate_against_contracts(fact_store, timeline, script=script)
                except ValueError as exc:
                    state.attempts.append(
                        GateSceneAttempt(
                            attempt_index=b_try,
                            gate="gate_b",
                            passed=False,
                            visual_quality_score=verdict.visual_quality_score,
                            narrative_alignment_score=verdict.narrative_alignment_score,
                            contact_sheet_rel_path=state.latest_sheet_rel,
                            diagnostics=verdict.issues,
                            patch_summary=f"Rejected invalid Gate B patch: {exc}",
                        )
                    )
                    working_dsl.scenes[state.index] = state.current_scene
                    state.last_patch_error = f"Contract validation failed: {exc}"
                    next_pending_b.append(sid)
                    continue
                working_dsl.scenes[state.index] = patched_b
                recheck_ids.append(sid)
                valid_b_items.append((sid, verdict, patched_b, summary_b))

            recheck_map = (
                gate_a_runner.verify_scenes(
                    _build_bundle(working_dsl),
                    recheck_ids,
                    attempt_index=100 + b_try,
                    workspace_root=workspace.root,
                )
                if recheck_ids
                else {}
            )
            if recheck_ids:
                total_gate_a_runs += 1

            for sid, verdict, patched_b, summary_b in valid_b_items:
                state = states[sid]
                recheck = recheck_map[sid]
                state.attempts.append(
                    GateSceneAttempt(
                        attempt_index=b_try,
                        gate="gate_b",
                        passed=False,
                        visual_quality_score=verdict.visual_quality_score,
                        narrative_alignment_score=verdict.narrative_alignment_score,
                        contact_sheet_rel_path=recheck.contact_sheet_rel_path,
                        diagnostics=verdict.issues if recheck.passed else recheck.diagnostics,
                        patch_summary=summary_b,
                        unified_dsl_diff=_unified_diff(state.current_scene, patched_b, sid),
                        before_dsl_sha256=sha256_text(state.current_scene.model_dump_json()),
                        after_dsl_sha256=sha256_text(patched_b.model_dump_json()),
                    )
                )
                if not recheck.passed:
                    working_dsl.scenes[state.index] = state.current_scene
                    overflow_summary = "; ".join(
                        f"{d.selector_or_id}: {d.message}" for d in recheck.diagnostics[:5]
                    )
                    state.last_patch_error = (
                        f"Gate A geometry recheck failed on previous patch ({overflow_summary}). "
                        "Shorten labels/sublabels or reduce primitives so all text fits inside its box."
                    )
                    next_pending_b.append(sid)
                else:
                    state.current_scene = patched_b
                    state.latest_sheet_rel = recheck.contact_sheet_rel_path
                    state.last_patch_error = None
                    next_pending_b.append(sid)

        pending_b_ids = next_pending_b

    # --- Phase 3: Batch Deterministic Safe Fallback on Exhaustion ---
    fallback_ids = [
        sid for sid in scene_order if not states[sid].gate_a_passed or not states[sid].gate_b_passed
    ]
    if fallback_ids:
        degraded_map: dict[str, tuple[SceneSpec, str]] = {}
        for sid in fallback_ids:
            state = states[sid]
            degraded_scene, reason = degrade_scene_to_safe_archetype(
                state.current_scene, fact_store, timing_map[sid]
            )
            degraded_map[sid] = (degraded_scene, reason)
            state.degraded = True
            state.degrade_reason = reason
            working_dsl.scenes[state.index] = degraded_scene

        working_dsl.validate_against_contracts(fact_store, timeline, script=script)
        final_ga_map = gate_a_runner.verify_scenes(
            _build_bundle(working_dsl),
            fallback_ids,
            attempt_index=999,
            workspace_root=workspace.root,
        )
        total_gate_a_runs += 1

        for sid in fallback_ids:
            state = states[sid]
            degraded_scene, reason = degraded_map[sid]
            final_ga = final_ga_map[sid]
            state.attempts.append(
                GateSceneAttempt(
                    attempt_index=999,
                    gate="gate_a",
                    passed=final_ga.passed,
                    contact_sheet_rel_path=final_ga.contact_sheet_rel_path,
                    diagnostics=final_ga.diagnostics,
                    patch_summary=f"SafeFallback: {reason}",
                    unified_dsl_diff=_unified_diff(state.current_scene, degraded_scene, sid),
                    before_dsl_sha256=sha256_text(state.current_scene.model_dump_json()),
                    after_dsl_sha256=sha256_text(degraded_scene.model_dump_json()),
                )
            )
            if trace is not None:
                trace.record_scene_degraded(
                    scene_id=sid,
                    from_archetype=state.initial_arch,
                    to_archetype=degraded_scene.archetype,
                    reason=reason,
                )
            state.current_scene = degraded_scene

    for sid in scene_order:
        state = states[sid]
        working_dsl.scenes[state.index] = state.current_scene
        scene_records.append(
            SceneVerificationRecord(
                scene_id=sid,
                initial_archetype=state.initial_arch,
                final_archetype=state.current_scene.archetype,
                degraded=state.degraded,
                degrade_reason=state.degrade_reason,
                attempts=state.attempts,
            )
        )

    verified_count = sum(1 for f in fact_store.facts if f.claim_status == "verified")
    claimed_count = sum(1 for f in fact_store.facts if f.claim_status == "author_claimed")
    degraded_ids = [r.scene_id for r in scene_records if r.degraded]
    scene_count = max(1, len(working_dsl.scenes))

    quality_summary = ThreeAxisQualitySummary(
        verified_fact_count=verified_count,
        author_claimed_fact_count=claimed_count,
        fact_citation_coverage_ratio=1.0,
        max_audio_sync_error_ms=timeline.max_abs_sync_error_ms,
        gate_a_first_pass_rate=round(first_pass_a_count / scene_count, 3),
        mean_visual_quality_score=round(sum(visual_scores) / len(visual_scores), 2)
        if visual_scores
        else None,
        degraded_scene_count=len(degraded_ids),
        deterministic_entity_coverage_ratio=1.0,
        mean_narrative_alignment_score=round(sum(alignment_scores) / len(alignment_scores), 2)
        if alignment_scores
        else None,
    )

    all_passed_or_degraded = bool(scene_records) and all(
        (r.attempts[-1].passed if (r.degraded and r.attempts) else not r.degraded)
        for r in scene_records
    )

    ledger = GateVerificationLedger(
        all_passed_or_degraded=all_passed_or_degraded,
        total_gate_a_runs=total_gate_a_runs,
        total_gate_b_runs=total_gate_b_runs,
        degraded_scene_ids=degraded_ids,
        quality_summary=quality_summary,
        scenes=scene_records,
    )

    atomic_write_json(ledger_path, ledger.model_dump(mode="json"))
    entry = workspace.save_stage_artifact(
        "s6_verify_repair", working_dsl, fingerprint=fingerprint
    )
    if trace is not None:
        trace.record_stage_transition(
            stage="s6_verify_repair",
            phase="completed",
            artifact_path=entry.rel_path,
            artifact_sha256=entry.sha256,
            reused_cache=False,
            detail={
                "total_gate_a_runs": total_gate_a_runs,
                "total_gate_b_runs": total_gate_b_runs,
                "degraded_scenes": degraded_ids,
            },
        )
    return working_dsl, ledger, entry.sha256
