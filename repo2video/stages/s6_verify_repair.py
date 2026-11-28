"""Stage 6 (S6_VERIFY_REPAIR): Gate A (DOM 几何双模检测) + Gate B (VLM 视觉与语义对齐双维审查) 局部自愈与保底降级。"""

from __future__ import annotations

import difflib
import json
from collections.abc import Sequence
from contextlib import nullcontext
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
from repo2video.infra.atomic_io import atomic_write_json, canonical_json_sha256, sha256_text
from repo2video.infra.llm import LLMClientProtocol
from repo2video.infra.process_control import run_managed_command
from repo2video.infra.tracing import TraceWriter

S6_STAGE_VERSION = "1.1"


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

        res = run_managed_command(
            [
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
            ],
            cwd=self.studio_dir,
            timeout_seconds=120.0,
            scrub_secrets=True,
        )
        if res.returncode != 0:
            raise RuntimeError(
                f"Gate A Chromium verify CLI failed (exit={res.returncode}): {res.stderr.strip()}"
            )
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
    llm: LLMClientProtocol,
) -> tuple[SceneSpec, str]:
    messages = [
        {
            "role": "system",
            "content": (
                "You are refining a single SceneSpec after Gate B multimodal visual + narrative alignment review. "
                "Preserve scene_id, beat_ids, and valid fact_ids while addressing the VLM's visual/semantic guidance."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Current SceneSpec:\n{scene.model_dump_json(indent=2)}\n\n"
                f"VLM Verdict:\n{verdict.model_dump_json(indent=2)}"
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
                "You are Gate B reviewer evaluating a rendered scene Contact Sheet on TWO dimensions:\n"
                "1. Visual Quality (hierarchy, spacing, contrast, readability)\n"
                "2. Narrative Alignment (do the rendered visuals actually depict the expected_visual_entities "
                "and visual_intent for each beat?)\n"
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

    for idx, scene in enumerate(working_dsl.scenes):
        initial_arch = scene.archetype
        current_scene = scene
        attempts: list[GateSceneAttempt] = []
        degraded = False
        degrade_reason = ""
        gate_a_passed = False
        latest_sheet_rel: str | None = None

        # --- Phase 1: Gate A (Deterministic DOM Geometry, max_gate_a_retries=2) ---
        for a_try in range(max_gate_a_retries + 1):
            working_dsl.scenes[idx] = current_scene
            gate_a_map = gate_a_runner.verify_scenes(
                _build_bundle(working_dsl),
                [current_scene.scene_id],
                attempt_index=a_try,
                workspace_root=workspace.root,
            )
            total_gate_a_runs += 1
            ga = gate_a_map[current_scene.scene_id]
            latest_sheet_rel = ga.contact_sheet_rel_path
            if trace is not None:
                trace.record_gate_check(
                    scene_id=current_scene.scene_id,
                    gate="gate_a",
                    attempt=a_try,
                    passed=ga.passed,
                    issue_count=len(ga.diagnostics),
                    issues=[d.model_dump(mode="json") for d in ga.diagnostics],
                )

            if ga.passed:
                if a_try == 0:
                    first_pass_a_count += 1
                attempts.append(
                    GateSceneAttempt(
                        attempt_index=a_try,
                        gate="gate_a",
                        passed=True,
                        contact_sheet_rel_path=ga.contact_sheet_rel_path,
                    )
                )
                gate_a_passed = True
                break

            if a_try >= max_gate_a_retries:
                attempts.append(
                    GateSceneAttempt(
                        attempt_index=a_try,
                        gate="gate_a",
                        passed=False,
                        contact_sheet_rel_path=ga.contact_sheet_rel_path,
                        diagnostics=ga.diagnostics,
                    )
                )
                break

            with trace.llm_stage_scope("s6_verify_repair") if trace is not None else nullcontext():
                patched, summary = _patch_scene_for_gate_a(
                    current_scene, ga, fact_store, timeline, script, llm
                )
            candidate_dsl = working_dsl.model_copy(deep=True)
            candidate_dsl.scenes[idx] = patched
            candidate_dsl.validate_against_contracts(fact_store, timeline, script=script)

            attempts.append(
                GateSceneAttempt(
                    attempt_index=a_try,
                    gate="gate_a",
                    passed=False,
                    contact_sheet_rel_path=ga.contact_sheet_rel_path,
                    diagnostics=ga.diagnostics,
                    patch_summary=summary,
                    unified_dsl_diff=_unified_diff(current_scene, patched, current_scene.scene_id),
                    before_dsl_sha256=sha256_text(current_scene.model_dump_json()),
                    after_dsl_sha256=sha256_text(patched.model_dump_json()),
                )
            )
            current_scene = patched

        # --- Phase 2: Gate B (VLM Visual + Narrative Alignment, only if Gate A passed) ---
        gate_b_passed = skip_gate_b or not gate_a_passed
        if gate_a_passed and not skip_gate_b and latest_sheet_rel:
            for b_try in range(max_gate_b_retries + 1):
                if latest_sheet_rel is None:
                    break
                sheet_abs = workspace.root / latest_sheet_rel
                with trace.llm_stage_scope("s6_verify_repair") if trace is not None else nullcontext():
                    verdict = _run_gate_b_review(current_scene, script, sheet_abs, llm)
                total_gate_b_runs += 1
                visual_scores.append(verdict.visual_quality_score)
                alignment_scores.append(verdict.narrative_alignment_score)

                if trace is not None:
                    trace.record_gate_check(
                        scene_id=current_scene.scene_id,
                        gate="gate_b",
                        attempt=b_try,
                        passed=verdict.passed,
                        issue_count=len(verdict.issues),
                        issues=[d.model_dump(mode="json") for d in verdict.issues],
                    )

                if verdict.passed:
                    attempts.append(
                        GateSceneAttempt(
                            attempt_index=b_try,
                            gate="gate_b",
                            passed=True,
                            visual_quality_score=verdict.visual_quality_score,
                            narrative_alignment_score=verdict.narrative_alignment_score,
                            contact_sheet_rel_path=latest_sheet_rel,
                        )
                    )
                    gate_b_passed = True
                    break

                if b_try >= max_gate_b_retries:
                    attempts.append(
                        GateSceneAttempt(
                            attempt_index=b_try,
                            gate="gate_b",
                            passed=False,
                            visual_quality_score=verdict.visual_quality_score,
                            narrative_alignment_score=verdict.narrative_alignment_score,
                            contact_sheet_rel_path=latest_sheet_rel,
                            diagnostics=verdict.issues,
                        )
                    )
                    break

                with trace.llm_stage_scope("s6_verify_repair") if trace is not None else nullcontext():
                    patched_b, summary_b = _patch_scene_for_gate_b(current_scene, verdict, llm)
                candidate_dsl = working_dsl.model_copy(deep=True)
                candidate_dsl.scenes[idx] = patched_b
                candidate_dsl.validate_against_contracts(fact_store, timeline, script=script)

                # Mandatory Gate A re-check after any Gate B patch!
                working_dsl.scenes[idx] = patched_b
                recheck_map = gate_a_runner.verify_scenes(
                    _build_bundle(working_dsl),
                    [patched_b.scene_id],
                    attempt_index=100 + b_try,
                    workspace_root=workspace.root,
                )
                total_gate_a_runs += 1
                recheck = recheck_map[patched_b.scene_id]
                latest_sheet_rel = recheck.contact_sheet_rel_path

                attempts.append(
                    GateSceneAttempt(
                        attempt_index=b_try,
                        gate="gate_b",
                        passed=False,
                        visual_quality_score=verdict.visual_quality_score,
                        narrative_alignment_score=verdict.narrative_alignment_score,
                        contact_sheet_rel_path=latest_sheet_rel,
                        diagnostics=verdict.issues if recheck.passed else recheck.diagnostics,
                        patch_summary=summary_b,
                        unified_dsl_diff=_unified_diff(current_scene, patched_b, current_scene.scene_id),
                        before_dsl_sha256=sha256_text(current_scene.model_dump_json()),
                        after_dsl_sha256=sha256_text(patched_b.model_dump_json()),
                    )
                )
                if not recheck.passed:
                    # Reject Gate B patch that broke Gate A geometry
                    working_dsl.scenes[idx] = current_scene
                    gate_b_passed = False
                    break
                current_scene = patched_b

        # --- Phase 3: Deterministic Safe Fallback on Exhaustion ---
        if not gate_a_passed or not gate_b_passed:
            degraded_scene, reason = degrade_scene_to_safe_archetype(
                current_scene, fact_store, timing_map[current_scene.scene_id]
            )
            degraded = True
            degrade_reason = reason
            working_dsl.scenes[idx] = degraded_scene
            working_dsl.validate_against_contracts(fact_store, timeline, script=script)

            final_ga = gate_a_runner.verify_scenes(
                _build_bundle(working_dsl),
                [degraded_scene.scene_id],
                attempt_index=999,
                workspace_root=workspace.root,
            )[degraded_scene.scene_id]
            total_gate_a_runs += 1
            attempts.append(
                GateSceneAttempt(
                    attempt_index=999,
                    gate="gate_a",
                    passed=final_ga.passed,
                    contact_sheet_rel_path=final_ga.contact_sheet_rel_path,
                    diagnostics=final_ga.diagnostics,
                    patch_summary=f"SafeFallback: {reason}",
                    unified_dsl_diff=_unified_diff(
                        current_scene, degraded_scene, current_scene.scene_id
                    ),
                    before_dsl_sha256=sha256_text(current_scene.model_dump_json()),
                    after_dsl_sha256=sha256_text(degraded_scene.model_dump_json()),
                )
            )
            if trace is not None:
                trace.record_scene_degraded(
                    scene_id=degraded_scene.scene_id,
                    from_archetype=initial_arch,
                    to_archetype=degraded_scene.archetype,
                    reason=reason,
                )
            current_scene = degraded_scene

        working_dsl.scenes[idx] = current_scene
        scene_records.append(
            SceneVerificationRecord(
                scene_id=current_scene.scene_id,
                initial_archetype=initial_arch,
                final_archetype=current_scene.archetype,
                degraded=degraded,
                degrade_reason=degrade_reason,
                attempts=attempts,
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
