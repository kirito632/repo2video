"""单元测试：验证 S6_VERIFY_REPAIR Gate A 局部自愈、Gate B->Gate A 强制复检、Diff 保留与超限保底降级。"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from repo2video.contracts import (
    DEFAULT_AUDIO_SAMPLE_RATE,
    AudioSegmentMeta,
    BoundingBox,
    CodeSpotlightSceneSpec,
    FactStore,
    GateACheckOutput,
    GateDiagnostic,
    NarrativeBeatScript,
    RenderBundle,
    RepoManifest,
    SplitMechanismSceneSpec,
    StoryboardDSL,
    ThreeAxisQualitySummary,
    TimelineContract,
    VLMReviewVerdict,
    build_timeline_contract,
)
from repo2video.infra.atomic_io import sha256_text
from repo2video.infra.cancellation import (
    CancellationToken,
    is_cancelled,
    reset_current_token,
    set_current_token,
)
from repo2video.infra.concurrency import OperationCancelledError, run_bounded_parallel
from repo2video.infra.llm import ScriptedLLMClient
from repo2video.orchestrator import RunWorkspace
from repo2video.stages.s6_verify_repair import SingleScenePatch, run_s6_verify_repair
from tests.test_s5_compile_dsl import _make_dsl, _make_inputs


class _FakeGateARunner:
    def __init__(self, failing_scene_attempts: dict[tuple[str, int], list[GateDiagnostic]]) -> None:
        self.failing_scene_attempts = failing_scene_attempts
        self.calls: list[tuple[str, int]] = []
        self.batch_calls: list[tuple[list[str], int]] = []

    def verify_scenes(
        self,
        bundle: RenderBundle,
        scene_ids: Sequence[str],
        *,
        attempt_index: int,
        workspace_root: Path,
    ) -> dict[str, GateACheckOutput]:
        self.batch_calls.append((list(scene_ids), attempt_index))
        out: dict[str, GateACheckOutput] = {}
        for sid in scene_ids:
            self.calls.append((sid, attempt_index))
            diags = self.failing_scene_attempts.get((sid, attempt_index), [])
            sheet_rel = f"media/contact_sheets/{sid}_attempt_{attempt_index}.png"
            sheet_abs = workspace_root / sheet_rel
            sheet_abs.parent.mkdir(parents=True, exist_ok=True)
            sheet_abs.write_bytes(b"PNG_FAKE_SHEET")
            out[sid] = GateACheckOutput(
                scene_id=sid,
                passed=len(diags) == 0,
                steady_state_frames=[15],
                motion_sweep_frames=[4],
                contact_sheet_rel_path=sheet_rel,
                diagnostics=diags,
            )
        return out


def _build_stage_inputs(
    tmp_path: Path,
) -> tuple[RepoManifest, FactStore, NarrativeBeatScript, TimelineContract, StoryboardDSL]:
    fs, script = _make_inputs(tmp_path)
    segments = {
        b.beat_id: AudioSegmentMeta(
            beat_id=b.beat_id,
            provider="mock",
            model_version="mock-v1",
            voice="mock",
            spoken_text_sha256=sha256_text(b.beat_id),
            audio_rel_path=f"media/audio/{b.beat_id}.wav",
            audio_sha256=sha256_text(b.beat_id),
            sample_rate=DEFAULT_AUDIO_SAMPLE_RATE,
            duration_samples=48_000,
        )
        for s in script.scenes
        for b in s.beats
    }
    timeline = build_timeline_contract(script, segments)
    dsl = _make_dsl(include_step1_entity=True)
    manifest = RepoManifest(
        repo_name="app",
        origin_kind="local_path",
        source_url_or_path=str(tmp_path / "repo"),
        locked_workspace_path=str(tmp_path / "repo"),
        commit_sha="c" * 40,
        scanned_file_count=1,
    )
    return manifest, fs, script, timeline, dsl


def test_s6_gate_a_short_circuits_repairs_with_diff_and_passes_gate_b(tmp_path: Path) -> None:
    manifest, fs, script, timeline, dsl = _build_stage_inputs(tmp_path)
    ws = RunWorkspace(tmp_path / "runs" / "s6_ok", run_id="s6_ok", target_input="local")

    # s03 在 attempt 0 触发文本溢出，在 attempt 1 修复通过后才进入 Gate B
    overflow_diag = [
        GateDiagnostic(
            kind="text_overflow",
            frame=15,
            beat_id="s03_b01",
            selector_or_id="s03_callout",
            message="Callout overflows container.",
            bbox=BoundingBox(x=100, y=100, width=400, height=200),
        )
    ]
    runner = _FakeGateARunner({("s03", 0): overflow_diag})

    repaired_s03 = dsl.scenes[2].model_copy(update={"heading": "Step 1 Compact"})
    llm = ScriptedLLMClient(
        structured_turns=[SingleScenePatch(patch_summary="Shortened s03 heading", scene=repaired_s03)],
        vision_turns=[
            VLMReviewVerdict(passed=True, visual_quality_score=9, narrative_alignment_score=9)
            for _ in range(5)
        ],
    )

    verified_dsl, ledger, _ = run_s6_verify_repair(
        manifest, fs, script, timeline, dsl, "d" * 64, ws, llm, runner
    )
    assert isinstance(verified_dsl.scenes[2], CodeSpotlightSceneSpec)
    assert verified_dsl.scenes[2].heading == "Step 1 Compact"
    assert ledger.degraded_scene_ids == []
    assert isinstance(ledger.quality_summary, ThreeAxisQualitySummary)
    s03_rec = next(r for r in ledger.scenes if r.scene_id == "s03")
    assert "Shortened s03 heading" in s03_rec.attempts[0].patch_summary
    assert "Step 1 Compact" in s03_rec.attempts[0].unified_dsl_diff


def test_s6_exhausted_retries_triggers_deterministic_safe_fallback(tmp_path: Path) -> None:
    manifest, fs, script, timeline, dsl = _build_stage_inputs(tmp_path)
    ws = RunWorkspace(tmp_path / "runs" / "s6_deg", run_id="s6_deg", target_input="local")

    # s04 (split_mechanism) 连续 3 次 Gate A 均碰撞，触发保底降级 -> code_spotlight
    collision = [
        GateDiagnostic(
            kind="sibling_overlap",
            frame=15,
            beat_id="s04_b01",
            selector_or_id="worker_box<->sink_box",
            message="Overlap",
        )
    ]
    runner = _FakeGateARunner({("s04", 0): collision, ("s04", 1): collision, ("s04", 2): collision})
    s04_orig = dsl.scenes[3]
    assert isinstance(s04_orig, SplitMechanismSceneSpec)

    llm = ScriptedLLMClient(
        structured_turns=[
            SingleScenePatch(patch_summary="Retry 1", scene=s04_orig),
            SingleScenePatch(patch_summary="Retry 2", scene=s04_orig),
        ],
        vision_turns=[
            VLMReviewVerdict(passed=True, visual_quality_score=8, narrative_alignment_score=9)
            for _ in range(4)
        ],
    )

    verified_dsl, ledger, _ = run_s6_verify_repair(
        manifest, fs, script, timeline, dsl, "d" * 64, ws, llm, runner
    )
    assert ledger.degraded_scene_ids == ["s04"]
    assert verified_dsl.scenes[3].archetype == "code_spotlight"
    assert ledger.quality_summary.degraded_scene_count == 1
    assert ledger.all_passed_or_degraded is True


def test_s6_degraded_fallback_failure_marks_ledger_not_passed(tmp_path: Path) -> None:
    manifest, fs, script, timeline, dsl = _build_stage_inputs(tmp_path)
    ws = RunWorkspace(tmp_path / "runs" / "s6_deg_fail", run_id="s6_deg_fail", target_input="local")

    collision = [
        GateDiagnostic(
            kind="sibling_overlap",
            frame=15,
            beat_id="s04_b01",
            selector_or_id="worker_box<->sink_box",
            message="Overlap",
        )
    ]
    runner = _FakeGateARunner(
        {
            ("s04", 0): collision,
            ("s04", 1): collision,
            ("s04", 2): collision,
            ("s04", 999): collision,
        }
    )
    s04_orig = dsl.scenes[3]
    assert isinstance(s04_orig, SplitMechanismSceneSpec)

    llm = ScriptedLLMClient(
        structured_turns=[
            SingleScenePatch(patch_summary="Retry 1", scene=s04_orig),
            SingleScenePatch(patch_summary="Retry 2", scene=s04_orig),
        ],
        vision_turns=[
            VLMReviewVerdict(passed=True, visual_quality_score=8, narrative_alignment_score=9)
            for _ in range(4)
        ],
    )

    _, ledger, _ = run_s6_verify_repair(
        manifest, fs, script, timeline, dsl, "d" * 64, ws, llm, runner
    )
    assert ledger.degraded_scene_ids == ["s04"]
    assert ledger.all_passed_or_degraded is False
    s04_rec = next(r for r in ledger.scenes if r.scene_id == "s04")
    assert s04_rec.attempts[-1].attempt_index == 999
    assert s04_rec.attempts[-1].passed is False


def test_s6_skip_gate_b_records_none_vlm_scores(tmp_path: Path) -> None:
    manifest, fs, script, timeline, dsl = _build_stage_inputs(tmp_path)
    ws = RunWorkspace(tmp_path / "runs" / "s6_skip_b", run_id="s6_skip_b", target_input="local")
    runner = _FakeGateARunner({})
    llm = ScriptedLLMClient()

    _, ledger, _ = run_s6_verify_repair(
        manifest,
        fs,
        script,
        timeline,
        dsl,
        "d" * 64,
        ws,
        llm,
        runner,
        skip_gate_b=True,
    )
    assert ledger.all_passed_or_degraded is True
    assert ledger.total_gate_b_runs == 0
    assert ledger.quality_summary.mean_visual_quality_score is None
    assert ledger.quality_summary.mean_narrative_alignment_score is None


def test_s6_all_pass_calls_verify_scenes_once(tmp_path: Path) -> None:
    manifest, fs, script, timeline, dsl = _build_stage_inputs(tmp_path)
    ws = RunWorkspace(tmp_path / "runs" / "s6_batch_ok", run_id="s6_batch_ok", target_input="local")
    runner = _FakeGateARunner({})
    llm = ScriptedLLMClient()

    _, ledger, _ = run_s6_verify_repair(
        manifest,
        fs,
        script,
        timeline,
        dsl,
        "d" * 64,
        ws,
        llm,
        runner,
        skip_gate_b=True,
    )
    assert len(runner.batch_calls) == 1
    assert runner.batch_calls[0][1] == 0
    assert len(runner.batch_calls[0][0]) == len(dsl.scenes)
    assert ledger.total_gate_a_runs == 1
    assert [r.scene_id for r in ledger.scenes] == [s.scene_id for s in dsl.scenes]


def test_run_bounded_parallel_propagates_cancellation_and_preserves_order() -> None:
    import pytest

    token = CancellationToken()
    handle = set_current_token(token)
    try:
        # 1. Preserves input order across worker threads
        results = run_bounded_parallel([1, 2, 3, 4], lambda x: x * 10, max_workers=4)
        assert results == [10, 20, 30, 40]

        # 2. Propagates ContextVar CancellationToken into worker threads
        def _worker(x: int) -> int:
            if x == 0:
                token.cancel("stop")
            if is_cancelled():
                raise OperationCancelledError("worker saw cancellation")
            return x

        with pytest.raises(OperationCancelledError):
            run_bounded_parallel([0, 1, 2, 3], _worker, max_workers=2)
    finally:
        reset_current_token(handle)


def test_s6_gate_b_recovers_after_contract_rejection_without_immediate_degrade(
    tmp_path: Path,
) -> None:
    manifest, fs, script, timeline, dsl = _build_stage_inputs(tmp_path)
    ws = RunWorkspace(
        tmp_path / "runs" / "s6_gb_recover", run_id="s6_gb_recover", target_input="local"
    )
    runner = _FakeGateARunner({})

    s03_orig = dsl.scenes[2]
    assert isinstance(s03_orig, CodeSpotlightSceneSpec)
    # Attempt 0 Gate B patch violates focus line bounds -> rejected, then retried with error feedback
    invalid_step = s03_orig.focus_steps[0].model_copy(
        update={"focus_start_line": 999, "focus_end_line": 1005}
    )
    bad_s03 = s03_orig.model_copy(update={"focus_steps": [invalid_step]})
    good_s03 = s03_orig.model_copy(update={"heading": "Recovered Step 1"})

    # 5 scenes in attempt 0 (s03 fails VLM); attempt 1 reuses s03's verdict (no extra VLM call)
    # and patches good_s03; attempt 2 re-reviews s03 and passes.
    llm = ScriptedLLMClient(
        structured_turns=[
            SingleScenePatch(patch_summary="Bad out-of-range line", scene=bad_s03),
            SingleScenePatch(patch_summary="Fixed within fact bounds", scene=good_s03),
        ],
        vision_turns=[
            VLMReviewVerdict(passed=True, visual_quality_score=8, narrative_alignment_score=8),
            VLMReviewVerdict(passed=True, visual_quality_score=8, narrative_alignment_score=8),
            VLMReviewVerdict(passed=False, visual_quality_score=6, narrative_alignment_score=5),
            VLMReviewVerdict(passed=True, visual_quality_score=8, narrative_alignment_score=8),
            VLMReviewVerdict(passed=True, visual_quality_score=8, narrative_alignment_score=8),
            VLMReviewVerdict(passed=True, visual_quality_score=8, narrative_alignment_score=8),
        ],
    )

    verified_dsl, ledger, _ = run_s6_verify_repair(
        manifest, fs, script, timeline, dsl, "d" * 64, ws, llm, runner
    )
    assert ledger.degraded_scene_ids == []
    assert isinstance(verified_dsl.scenes[2], CodeSpotlightSceneSpec)
    assert verified_dsl.scenes[2].heading == "Recovered Step 1"
    # Only 6 VLM calls total (5 initial + 1 post-recovery), no wasted call on rejected patch
    assert ledger.total_gate_b_runs == 6
