"""Track 1 deterministic zero-API-key fault-injection eval cases."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from repo2video.contracts import (
    DEFAULT_AUDIO_SAMPLE_RATE,
    AudioSegmentMeta,
    BeatScriptItem,
    BoundingBox,
    CodeFocusStep,
    CodeSpotlightSceneSpec,
    DiagramBeatAction,
    DiagramEdge,
    DiagramPrimitive,
    DiagramSlot,
    FactDraft,
    FactStore,
    FlowLayoutSpec,
    GateACheckOutput,
    GateDiagnostic,
    HeroBadge,
    HeroHookSceneSpec,
    NarrativeBeatScript,
    OutroSummarySceneSpec,
    RenderBundle,
    RepoManifest,
    SceneScriptItem,
    SplitMechanismSceneSpec,
    StoryboardDSL,
    SummaryTakeaway,
    ThreeAxisQualitySummary,
    TimelineContract,
    TopologyBeatHighlight,
    TopologyEdge,
    TopologyFlowSceneSpec,
    TopologyNode,
    VLMReviewVerdict,
    build_timeline_contract,
    compile_verified_fact,
)
from repo2video.infra.atomic_io import sha256_text
from repo2video.infra.llm import LLMResponse, ScriptedLLMClient, ToolCall
from repo2video.orchestrator import RunWorkspace
from repo2video.stages.s1_ingest import run_s1_ingest
from repo2video.stages.s2_explore_facts import run_s2_explore_facts
from repo2video.stages.s3_plan_script import run_s3_plan_script
from repo2video.stages.s5_compile_dsl import run_s5_compile_dsl
from repo2video.stages.s6_verify_repair import SingleScenePatch, run_s6_verify_repair

EvalAxis = Literal["technical_correctness", "visual_quality", "narrative_alignment"]


class FaultCaseOutcome(BaseModel):
    """Structured outcome of a single deterministic fault-injection eval case."""

    case_id: str
    stage: str
    axis: EvalAxis
    intercepted: bool
    recovered: bool
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)


class _ScriptedGateARunner:
    """Offline deterministic Gate A test double keyed by (scene_id, attempt_index)."""

    def __init__(self, failing_attempts: dict[tuple[str, int], list[GateDiagnostic]]) -> None:
        self.failing_attempts = failing_attempts
        self.calls: list[tuple[str, int]] = []

    def verify_scenes(
        self,
        bundle: RenderBundle,
        scene_ids: Sequence[str],
        *,
        attempt_index: int,
        workspace_root: Path,
    ) -> dict[str, GateACheckOutput]:
        del bundle
        out: dict[str, GateACheckOutput] = {}
        for sid in scene_ids:
            self.calls.append((sid, attempt_index))
            diags = self.failing_attempts.get((sid, attempt_index), [])
            sheet_rel = f"media/contact_sheets/{sid}_attempt_{attempt_index}.png"
            sheet_abs = workspace_root / sheet_rel
            sheet_abs.parent.mkdir(parents=True, exist_ok=True)
            sheet_abs.write_bytes(b"\x89PNG\r\n\x1a\nFAKE_SHEET")
            out[sid] = GateACheckOutput(
                scene_id=sid,
                passed=len(diags) == 0,
                steady_state_frames=[15],
                motion_sweep_frames=[4],
                contact_sheet_rel_path=sheet_rel,
                diagnostics=diags,
            )
        return out


def _make_sample_repo(work_dir: Path) -> Path:
    repo = work_dir / "fault_repo"
    (repo / "src").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "engine.py").write_bytes(
        b"def run_job(val: int) -> int:\n"
        b"    if val < 0:\n"
        b"        raise ValueError('invalid')\n"
        b"    return val + 1\n"
    )
    (repo / "README.md").write_bytes(b"# Fault Repo\nBenchmark claims 500k ops/sec.\n")
    return repo


def _make_base_fact_store_and_script(work_dir: Path) -> tuple[FactStore, NarrativeBeatScript]:
    repo = work_dir / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    (repo / "app.py").write_bytes(b"def step1():\n    pass\ndef step2():\n    pass\n")
    facts = [
        compile_verified_fact(
            repo,
            FactDraft(
                fact_id=f"fact_0{i}",
                category="core_mechanism",
                interpretation=f"Step {i} logic.",
                file_path="app.py",
                start_line=1,
                end_line=4,
            ),
            commit_sha="c" * 40,
        )
        for i in range(1, 5)
    ]
    fs = FactStore(
        repo_name="app",
        repo_one_liner="Clean pipeline.",
        commit_sha="c" * 40,
        facts=facts,
    )
    script = NarrativeBeatScript(
        video_title="App Breakdown",
        scenes=[
            SceneScriptItem(
                scene_id="s01",
                section="hook",
                planned_archetype="hero_hook",
                title="Hook",
                beats=[
                    BeatScriptItem(
                        beat_id="s01_b01",
                        display_text="App 架构拆解",
                        spoken_text="App 架构拆解",
                        narration_intent="Hook",
                        visual_intent="Hero",
                    )
                ],
            ),
            SceneScriptItem(
                scene_id="s02",
                section="architecture",
                planned_archetype="topology_flow",
                title="Flow",
                beats=[
                    BeatScriptItem(
                        beat_id="s02_b01",
                        display_text="流程入口",
                        spoken_text="流程入口",
                        narration_intent="Overview",
                        visual_intent="Show flow",
                        expected_visual_entities=["n_in", "n_out"],
                        fact_ids=["fact_01"],
                    )
                ],
            ),
            SceneScriptItem(
                scene_id="s03",
                section="mechanism_deep_dive",
                planned_archetype="code_spotlight",
                title="Spotlight",
                beats=[
                    BeatScriptItem(
                        beat_id="s03_b01",
                        display_text="核心函数 step1",
                        spoken_text="核心函数 step1",
                        narration_intent="Spotlight step1",
                        visual_intent="Highlight lines 1-2",
                        expected_visual_entities=["step1_fn"],
                        fact_ids=["fact_02"],
                    )
                ],
            ),
            SceneScriptItem(
                scene_id="s04",
                section="mechanism_deep_dive",
                planned_archetype="split_mechanism",
                title="Split",
                beats=[
                    BeatScriptItem(
                        beat_id="s04_b01",
                        display_text="机制对照 step2",
                        spoken_text="机制对照 step2",
                        narration_intent="Explain step2",
                        visual_intent="Show diagram",
                        expected_visual_entities=["worker_box"],
                        fact_ids=["fact_03"],
                    )
                ],
            ),
            SceneScriptItem(
                scene_id="s05",
                section="summary",
                planned_archetype="outro_summary",
                title="Summary",
                beats=[
                    BeatScriptItem(
                        beat_id="s05_b01",
                        display_text="核心结论总结",
                        spoken_text="核心结论总结",
                        narration_intent="Close",
                        visual_intent="Takeaways",
                        fact_ids=["fact_04"],
                    )
                ],
            ),
        ],
    )
    return fs, script


def _make_base_dsl(*, include_step1_entity: bool = True) -> StoryboardDSL:
    return StoryboardDSL(
        scenes=[
            HeroHookSceneSpec(
                scene_id="s01",
                repo_title="app",
                tagline="Clean modular pipeline",
                pain_points=["Zero drift"],
                badges=[HeroBadge(label="FPS", value="30")],
            ),
            TopologyFlowSceneSpec(
                scene_id="s02",
                heading="Architecture",
                fact_ids=["fact_01"],
                represented_entities=["n_in", "n_out"],
                nodes=[
                    TopologyNode(id="n_in", label="In", layer=0),
                    TopologyNode(id="n_mid", label="Mid", layer=1),
                    TopologyNode(id="n_out", label="Out", layer=2),
                ],
                edges=[
                    TopologyEdge(id="e1", from_id="n_in", to_id="n_mid"),
                    TopologyEdge(id="e2", from_id="n_mid", to_id="n_out"),
                ],
                beat_highlights=[TopologyBeatHighlight(beat_id="s02_b01", active_node_ids=["n_in"])],
            ),
            CodeSpotlightSceneSpec(
                scene_id="s03",
                heading="Step 1",
                primary_fact_id="fact_02",
                fact_ids=["fact_02"],
                represented_entities=["step1_fn"] if include_step1_entity else [],
                focus_steps=[
                    CodeFocusStep(
                        beat_id="s03_b01",
                        focus_start_line=1,
                        focus_end_line=2,
                        callout="Entry function step1",
                    )
                ],
            ),
            SplitMechanismSceneSpec(
                scene_id="s04",
                heading="Step 2",
                primary_fact_id="fact_03",
                fact_ids=["fact_03"],
                represented_entities=["worker_box"],
                focus_steps=[
                    CodeFocusStep(
                        beat_id="s04_b01",
                        focus_start_line=3,
                        focus_end_line=4,
                        callout="Worker step2",
                    )
                ],
                diagram_slot=DiagramSlot(
                    container=FlowLayoutSpec(direction="LR"),
                    primitives=[
                        DiagramPrimitive(id="worker_box", kind="service_node", label="Worker"),
                        DiagramPrimitive(id="sink_box", kind="queue_track", label="Sink"),
                    ],
                    edges=[DiagramEdge(id="ed_1", from_id="worker_box", to_id="sink_box")],
                    beat_actions=[
                        DiagramBeatAction(beat_id="s04_b01", target_ids=["worker_box"], effect="pulse")
                    ],
                ),
            ),
            OutroSummarySceneSpec(
                scene_id="s05",
                heading="Summary",
                takeaways=[
                    SummaryTakeaway(beat_id="s05_b01", title="Grounded", detail="Verified bytes"),
                    SummaryTakeaway(beat_id="s05_b01", title="Synced", detail="24kHz PCM"),
                ],
                commit_sha="c" * 40,
                verified_fact_count=4,
            ),
        ]
    )


def _make_s6_inputs(
    work_dir: Path,
) -> tuple[RepoManifest, FactStore, NarrativeBeatScript, TimelineContract, StoryboardDSL]:
    work_dir.mkdir(parents=True, exist_ok=True)
    fs, script = _make_base_fact_store_and_script(work_dir)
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
    dsl = _make_base_dsl(include_step1_entity=True)
    manifest = RepoManifest(
        repo_name="app",
        origin_kind="local_path",
        source_url_or_path=str(work_dir / "repo"),
        locked_workspace_path=str(work_dir / "repo"),
        commit_sha="c" * 40,
        scanned_file_count=1,
    )
    return manifest, fs, script, timeline, dsl


def case_hallucinated_line_range(work_dir: Path) -> FaultCaseOutcome:
    """Case 1: S2 rejects an out-of-bounds line range and recovers on retry."""
    repo = _make_sample_repo(work_dir)
    ws = RunWorkspace(work_dir / "runs" / "fc1", run_id="fc1", target_input=str(repo))
    manifest, manifest_sha = run_s1_ingest(str(repo), ws)

    base_drafts: list[dict[str, Any]] = [
        {
            "fact_id": "fact_01",
            "category": "core_mechanism",
            "interpretation": "run_job increments non-negative integer inputs.",
            "file_path": "src/engine.py",
            "start_line": 1,
            "end_line": 42,
        },
        {
            "fact_id": "fact_02",
            "category": "reliability_safety",
            "interpretation": "Negative inputs raise ValueError.",
            "file_path": "src/engine.py",
            "start_line": 2,
            "end_line": 3,
        },
        {
            "fact_id": "fact_03",
            "category": "architecture",
            "interpretation": "Single entry point function run_job.",
            "file_path": "src/engine.py",
            "start_line": 1,
            "end_line": 1,
        },
        {
            "fact_id": "fact_04",
            "category": "core_mechanism",
            "interpretation": "Returns incremented integer.",
            "file_path": "src/engine.py",
            "start_line": 4,
            "end_line": 4,
        },
    ]
    bad_batch = {"repo_one_liner": "Deterministic job runner.", "drafts": base_drafts}
    fixed_batch = {
        "repo_one_liner": "Deterministic job runner.",
        "drafts": [{**base_drafts[0], "end_line": 4}, *base_drafts[1:]],
    }

    llm = ScriptedLLMClient(
        tool_turns=[
            LLMResponse(tool_calls=[ToolCall(id="c1", name="submit_fact_drafts", arguments=bad_batch)]),
            LLMResponse(tool_calls=[ToolCall(id="c2", name="submit_fact_drafts", arguments=fixed_batch)]),
        ]
    )

    fact_store, sha = run_s2_explore_facts(manifest, manifest_sha, ws, llm)
    fact_01 = fact_store.fact_map()["fact_01"]
    intercepted = len(llm.recorded_calls) == 2
    recovered = (
        len(sha) == 64
        and fact_01.claim_status == "verified"
        and fact_01.evidence.end_line == 4
        and len(fact_01.evidence.raw_bytes_sha256) == 64
    )
    return FaultCaseOutcome(
        case_id="hallucinated_line_range",
        stage="s2_explore_facts",
        axis="technical_correctness",
        intercepted=intercepted,
        recovered=recovered,
        summary="S2 rejected out-of-bounds line range (1..42 on 4-line file) and recovered to verified lines 1..4.",
        details={"llm_turns": len(llm.recorded_calls), "final_end_line": fact_01.evidence.end_line},
    )


def case_readme_qps_disguised_as_code(work_dir: Path) -> FaultCaseOutcome:
    """Case 2: README metric disguised as source_code is downgraded and blocked from CodeSpotlight."""
    repo = _make_sample_repo(work_dir)
    ws = RunWorkspace(work_dir / "runs" / "fc2", run_id="fc2", target_input=str(repo))
    manifest, manifest_sha = run_s1_ingest(str(repo), ws)

    batch = {
        "repo_one_liner": "Deterministic job runner.",
        "drafts": [
            {
                "fact_id": "fact_01",
                "category": "performance_eval",
                "interpretation": "README claims 500k ops/sec.",
                "proposed_evidence_type": "source_code",
                "file_path": "README.md",
                "start_line": 1,
                "end_line": 2,
            },
            {
                "fact_id": "fact_02",
                "category": "core_mechanism",
                "interpretation": "run_job entry.",
                "file_path": "src/engine.py",
                "start_line": 1,
                "end_line": 4,
            },
            {
                "fact_id": "fact_03",
                "category": "reliability_safety",
                "interpretation": "Negative check.",
                "file_path": "src/engine.py",
                "start_line": 2,
                "end_line": 3,
            },
            {
                "fact_id": "fact_04",
                "category": "core_mechanism",
                "interpretation": "Increment return.",
                "file_path": "src/engine.py",
                "start_line": 4,
                "end_line": 4,
            },
        ],
    }
    llm = ScriptedLLMClient(
        tool_turns=[LLMResponse(tool_calls=[ToolCall(id="c1", name="submit_fact_drafts", arguments=batch)])]
    )

    fact_store, _ = run_s2_explore_facts(manifest, manifest_sha, ws, llm)
    readme_fact = fact_store.fact_map()["fact_01"]
    downgraded = (
        readme_fact.evidence.evidence_type == "documentation"
        and readme_fact.claim_status == "author_claimed"
    )

    _, _, script, timeline, dsl = _make_s6_inputs(work_dir / "sub")
    bad_spotlight = CodeSpotlightSceneSpec(
        scene_id="s03",
        heading="Fake Code Spotlight",
        primary_fact_id="fact_01",
        fact_ids=["fact_01"],
        represented_entities=["step1_fn"],
        focus_steps=[
            CodeFocusStep(
                beat_id="s03_b01",
                focus_start_line=1,
                focus_end_line=2,
                callout="Claims 500k ops/sec",
            )
        ],
    )
    bad_dsl = StoryboardDSL(scenes=[*dsl.scenes[:2], bad_spotlight, *dsl.scenes[3:]])
    blocked_msg = ""
    blocked = False
    try:
        bad_dsl.validate_against_contracts(fact_store, timeline, script=script)
    except ValueError as exc:
        blocked_msg = str(exc)
        blocked = "documentation" in blocked_msg.lower()

    return FaultCaseOutcome(
        case_id="readme_qps_disguised_as_code",
        stage="s2_explore_facts+s5_compile_dsl",
        axis="technical_correctness",
        intercepted=downgraded and blocked,
        recovered=downgraded and blocked,
        summary="Host forced README evidence to documentation/author_claimed and blocked it from CodeSpotlightScene.",
        details={
            "evidence_type": readme_fact.evidence.evidence_type,
            "claim_status": readme_fact.claim_status,
            "spotlight_block_error": blocked_msg,
        },
    )


def case_unbacked_technical_scene(work_dir: Path) -> FaultCaseOutcome:
    """Case 3: S3 intercepts a hallucinated fact_id in a technical scene and recovers on retry."""
    fs, valid_script = _make_base_fact_store_and_script(work_dir)
    bad_scenes = list(valid_script.scenes)
    bad_s03_beat = bad_scenes[2].beats[0].model_copy(update={"fact_ids": ["fact_999"]})
    bad_scenes[2] = bad_scenes[2].model_copy(update={"beats": [bad_s03_beat]})
    bad_script = valid_script.model_copy(update={"scenes": bad_scenes})

    ws = RunWorkspace(work_dir / "runs" / "fc3", run_id="fc3", target_input="local")
    llm = ScriptedLLMClient(structured_turns=[bad_script, valid_script])

    compiled_script, sha = run_s3_plan_script(fs, "a" * 64, ws, llm, max_correction_turns=1)
    intercepted = len(llm.recorded_calls) == 2
    recovered = len(sha) == 64 and compiled_script.scenes[2].beats[0].fact_ids == ["fact_02"]
    return FaultCaseOutcome(
        case_id="unbacked_technical_scene",
        stage="s3_plan_script",
        axis="technical_correctness",
        intercepted=intercepted,
        recovered=recovered,
        summary="S3 rejected technical scene citing unknown fact_id 'fact_999' and recovered to verified 'fact_02'.",
        details={
            "llm_turns": len(llm.recorded_calls),
            "repaired_fact_ids": compiled_script.scenes[2].beats[0].fact_ids,
        },
    )


def case_missing_expected_visual_entity(work_dir: Path) -> FaultCaseOutcome:
    """Case 4: S5 intercepts missing expected_visual_entities before render and recovers on retry."""
    _, fs, script, timeline, _ = _make_s6_inputs(work_dir)
    ws = RunWorkspace(work_dir / "runs" / "fc4", run_id="fc4", target_input="local")

    llm = ScriptedLLMClient(
        structured_turns=[
            _make_base_dsl(include_step1_entity=False),
            _make_base_dsl(include_step1_entity=True),
        ]
    )

    dsl, sha = run_s5_compile_dsl(fs, "a" * 64, script, "b" * 64, timeline, "c" * 64, ws, llm)
    s03 = dsl.scenes[2]
    intercepted = len(llm.recorded_calls) == 2
    recovered = (
        len(sha) == 64
        and isinstance(s03, CodeSpotlightSceneSpec)
        and "step1_fn" in s03.represented_entities
    )
    return FaultCaseOutcome(
        case_id="missing_expected_visual_entity",
        stage="s5_compile_dsl",
        axis="narrative_alignment",
        intercepted=intercepted,
        recovered=recovered,
        summary="S5 intercepted missing expected visual entity 'step1_fn' pre-render and recovered on retry.",
        details={"llm_turns": len(llm.recorded_calls), "scene_count": len(dsl.scenes)},
    )


def case_dom_card_collision_self_heal(work_dir: Path) -> FaultCaseOutcome:
    """Case 5: S6 Gate A collision short-circuits VLM, repairs target scene, and logs unified diff."""
    manifest, fs, script, timeline, dsl = _make_s6_inputs(work_dir)
    ws = RunWorkspace(work_dir / "runs" / "fc5", run_id="fc5", target_input="local")

    collision = [
        GateDiagnostic(
            kind="sibling_overlap",
            frame=15,
            beat_id="s03_b01",
            selector_or_id="s03_callout<->s03_code_panel",
            message="Callout overlaps code panel.",
            bbox=BoundingBox(x=120, y=140, width=420, height=180),
        )
    ]
    runner = _ScriptedGateARunner({("s03", 0): collision})
    repaired_s03 = dsl.scenes[2].model_copy(update={"heading": "Step 1 Tight"})

    llm = ScriptedLLMClient(
        structured_turns=[SingleScenePatch(patch_summary="Tighten s03 layout", scene=repaired_s03)],
        vision_turns=[
            VLMReviewVerdict(passed=True, visual_quality_score=9, narrative_alignment_score=9)
            for _ in range(5)
        ],
    )

    verified_dsl, ledger, _ = run_s6_verify_repair(
        manifest, fs, script, timeline, dsl, "d" * 64, ws, llm, runner
    )
    s03_rec = next(r for r in ledger.scenes if r.scene_id == "s03")
    first_attempt = s03_rec.attempts[0]
    intercepted = (
        first_attempt.gate == "gate_a"
        and first_attempt.passed is False
        and ledger.total_gate_b_runs == 5
    )
    recovered = (
        isinstance(verified_dsl.scenes[2], CodeSpotlightSceneSpec)
        and verified_dsl.scenes[2].heading == "Step 1 Tight"
        and ledger.degraded_scene_ids == []
        and "Step 1 Tight" in first_attempt.unified_dsl_diff
        and first_attempt.before_dsl_sha256 != first_attempt.after_dsl_sha256
    )
    return FaultCaseOutcome(
        case_id="dom_card_collision_self_heal",
        stage="s6_verify_repair",
        axis="visual_quality",
        intercepted=intercepted,
        recovered=recovered,
        summary="Gate A sibling_overlap short-circuited Gate B VLM, patched s03, and captured unified DSL diff.",
        details={
            "total_gate_b_runs": ledger.total_gate_b_runs,
            "degraded_scene_ids": ledger.degraded_scene_ids,
        },
    )


def case_exhausted_retries_safe_fallback(work_dir: Path) -> FaultCaseOutcome:
    """Case 6: Exhausted Gate A retries trigger deterministic safe fallback and quality summary."""
    manifest, fs, script, timeline, dsl = _make_s6_inputs(work_dir)
    ws = RunWorkspace(work_dir / "runs" / "fc6", run_id="fc6", target_input="local")

    persistent_overflow = [
        GateDiagnostic(
            kind="text_overflow",
            frame=15,
            beat_id="s04_b01",
            selector_or_id="worker_box",
            message="Persistent overflow across retries.",
        )
    ]
    runner = _ScriptedGateARunner(
        {
            ("s04", 0): persistent_overflow,
            ("s04", 1): persistent_overflow,
            ("s04", 2): persistent_overflow,
        }
    )
    s04_orig = dsl.scenes[3]
    if not isinstance(s04_orig, SplitMechanismSceneSpec):
        raise RuntimeError("Expected s04 to start as SplitMechanismSceneSpec")

    llm = ScriptedLLMClient(
        structured_turns=[
            SingleScenePatch(patch_summary="Gate A retry 1", scene=s04_orig),
            SingleScenePatch(patch_summary="Gate A retry 2", scene=s04_orig),
        ],
        vision_turns=[
            VLMReviewVerdict(passed=True, visual_quality_score=8, narrative_alignment_score=9)
            for _ in range(4)
        ],
    )

    verified_dsl, ledger, _ = run_s6_verify_repair(
        manifest, fs, script, timeline, dsl, "9" * 64, ws, llm, runner
    )
    intercepted = ("s04", 2) in runner.calls and ("s04", 999) in runner.calls
    recovered = (
        ledger.all_passed_or_degraded is True
        and ledger.degraded_scene_ids == ["s04"]
        and verified_dsl.scenes[3].archetype == "code_spotlight"
        and isinstance(ledger.quality_summary, ThreeAxisQualitySummary)
        and ledger.quality_summary.degraded_scene_count == 1
        and ledger.quality_summary.gate_a_first_pass_rate == 0.8
    )
    return FaultCaseOutcome(
        case_id="exhausted_retries_safe_fallback",
        stage="s6_verify_repair",
        axis="visual_quality",
        intercepted=intercepted,
        recovered=recovered,
        summary="Exhausted Gate A retries degraded s04 (split_mechanism -> code_spotlight) and wrote ThreeAxisQualitySummary.",
        details={
            "degraded_scene_ids": ledger.degraded_scene_ids,
            "final_s04_archetype": verified_dsl.scenes[3].archetype,
            "gate_a_first_pass_rate": (
                ledger.quality_summary.gate_a_first_pass_rate
                if ledger.quality_summary is not None
                else None
            ),
        },
    )


OFFLINE_FAULT_CASES: tuple[tuple[str, Callable[[Path], FaultCaseOutcome]], ...] = (
    ("hallucinated_line_range", case_hallucinated_line_range),
    ("readme_qps_disguised_as_code", case_readme_qps_disguised_as_code),
    ("unbacked_technical_scene", case_unbacked_technical_scene),
    ("missing_expected_visual_entity", case_missing_expected_visual_entity),
    ("dom_card_collision_self_heal", case_dom_card_collision_self_heal),
    ("exhausted_retries_safe_fallback", case_exhausted_retries_safe_fallback),
)
