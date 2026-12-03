"""Task 4.3 Checkpoint: 5 项零 API Key 离线故障注入回归测试。

覆盖 M1–M3 关键不变量与 S6 双闸门（Gate A + Gate B + 保底降级）完整故障拦截链路：
1. 越界行号幻觉拦截与自愈（S2）
2. README 宣称伪装源码强制降级为 author_claimed 且禁止进入 CodeSpotlight（S2 + StoryboardDSL）
3. Gate A 碰撞/溢出短路跳过 VLM 并局部修复记录 unified diff（S6）
4. Gate B 补丁强制触发 Gate A 复检（通过则复审过关；破坏几何则拒收并安全降级）（S6）
5. Gate A 重试耗尽触发确定性保底降级并写入三轴质量账本（S6）
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from repo2video.contracts import (
    DEFAULT_AUDIO_SAMPLE_RATE,
    AudioSegmentMeta,
    BoundingBox,
    CodeFocusStep,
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
from repo2video.infra.llm import LLMResponse, ScriptedLLMClient, ToolCall
from repo2video.orchestrator import RunWorkspace
from repo2video.stages.s1_ingest import run_s1_ingest
from repo2video.stages.s2_explore_facts import run_s2_explore_facts
from repo2video.stages.s6_verify_repair import SingleScenePatch, run_s6_verify_repair
from tests.test_s5_compile_dsl import _make_dsl, _make_inputs


class _ScriptedGateARunner:
    """离线确定性 Gate A 测试替身，按 (scene_id, attempt_index) 注入几何诊断。"""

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


def _make_sample_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "fault_repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "engine.py").write_bytes(
        b"def run_job(val: int) -> int:\n"
        b"    if val < 0:\n"
        b"        raise ValueError('invalid')\n"
        b"    return val + 1\n"
    )
    (repo / "README.md").write_bytes(b"# Fault Repo\nBenchmark claims 500k ops/sec.\n")
    return repo


def _make_s6_bundle_inputs(
    tmp_path: Path,
) -> tuple[RepoManifest, FactStore, NarrativeBeatScript, TimelineContract, StoryboardDSL]:
    tmp_path.mkdir(parents=True, exist_ok=True)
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


def test_fault_case_1_hallucinated_line_range_rejected_and_recovered(tmp_path: Path) -> None:
    """Case 1: S2 拦截越界行号幻觉，反馈行界错误并自愈落盘 verified 事实。"""
    repo = _make_sample_repo(tmp_path)
    ws = RunWorkspace(tmp_path / "runs" / "fc1", run_id="fc1", target_input=str(repo))
    manifest, manifest_sha = run_s1_ingest(str(repo), ws)

    base_drafts: list[dict[str, Any]] = [
        {
            "fact_id": "fact_01",
            "category": "core_mechanism",
            "interpretation": "run_job increments non-negative integer inputs.",
            "file_path": "src/engine.py",
            "start_line": 1,
            "end_line": 42,  # 越界：文件仅 4 行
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
    assert len(sha) == 64
    fact_01 = fact_store.fact_map()["fact_01"]
    assert fact_01.claim_status == "verified"
    assert fact_01.evidence.end_line == 4
    assert len(fact_01.evidence.raw_bytes_sha256) == 64


def test_fault_case_2_readme_claim_downgraded_and_blocked_from_code_spotlight(
    tmp_path: Path,
) -> None:
    """Case 2: README 指标伪装 source_code 必须降级为 author_claimed 且禁止进入 CodeSpotlightScene。"""
    repo = _make_sample_repo(tmp_path)
    ws = RunWorkspace(tmp_path / "runs" / "fc2", run_id="fc2", target_input=str(repo))
    manifest, manifest_sha = run_s1_ingest(str(repo), ws)

    batch = {
        "repo_one_liner": "Deterministic job runner.",
        "drafts": [
            {
                "fact_id": "fact_01",
                "category": "performance_eval",
                "interpretation": "README claims 500k ops/sec.",
                "proposed_evidence_type": "source_code",  # 试图伪装源码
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
    assert readme_fact.evidence.evidence_type == "documentation"
    assert readme_fact.claim_status == "author_claimed"

    # 验证 documentation 证据严禁进入 CodeSpotlightScene
    _, _, script, timeline, dsl = _make_s6_bundle_inputs(tmp_path / "sub")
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
    with pytest.raises(ValueError, match="documentation"):
        bad_dsl.validate_against_contracts(fact_store, timeline, script=script)


def test_fault_case_3_gate_a_short_circuits_vlm_and_self_heals_with_diff(tmp_path: Path) -> None:
    """Case 3: Gate A 失败时短路跳过 Gate B VLM，仅局部修复目标镜并记录 unified diff。"""
    manifest, fs, script, timeline, dsl = _make_s6_bundle_inputs(tmp_path)
    ws = RunWorkspace(tmp_path / "runs" / "fc3", run_id="fc3", target_input="local")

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

    # 仅提供 5 次 vision 调用（每个 scene 最终通过 Gate A 后各 1 次），若未短路将因耗尽而报错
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
    assert isinstance(verified_dsl.scenes[2], CodeSpotlightSceneSpec)
    assert verified_dsl.scenes[2].heading == "Step 1 Tight"
    assert ledger.total_gate_b_runs == 5
    assert ledger.degraded_scene_ids == []
    s03_rec = next(r for r in ledger.scenes if r.scene_id == "s03")
    assert s03_rec.attempts[0].gate == "gate_a"
    assert s03_rec.attempts[0].passed is False
    assert "Step 1 Tight" in s03_rec.attempts[0].unified_dsl_diff
    assert s03_rec.attempts[0].before_dsl_sha256 != s03_rec.attempts[0].after_dsl_sha256


def test_fault_case_4_gate_b_patch_mandatory_gate_a_recheck(tmp_path: Path) -> None:
    """Case 4: Gate B 补丁必须强制复检 Gate A；通过则复审过关，破坏几何则拒收并安全降级。"""
    # 子场景 A：s03 Gate B 首次不通过 -> 补丁通过 Gate A 复检 (attempt=100) -> 第二次 Gate B 通过
    manifest, fs, script, timeline, dsl = _make_s6_bundle_inputs(tmp_path / "pass_recheck")
    ws_ok = RunWorkspace(tmp_path / "runs" / "fc4_ok", run_id="fc4_ok", target_input="local")
    runner_ok = _ScriptedGateARunner({})
    refined_s03 = dsl.scenes[2].model_copy(update={"heading": "Step 1 Clarified"})

    llm_ok = ScriptedLLMClient(
        structured_turns=[
            SingleScenePatch(patch_summary="Clarify s03 visual hierarchy", scene=refined_s03)
        ],
        vision_turns=[
            VLMReviewVerdict(passed=True, visual_quality_score=9, narrative_alignment_score=9),  # s01
            VLMReviewVerdict(passed=True, visual_quality_score=9, narrative_alignment_score=9),  # s02
            VLMReviewVerdict(
                passed=False,
                visual_quality_score=6,
                narrative_alignment_score=6,
                repair_guidance="Improve heading clarity for step1_fn.",
            ),  # s03 try 0
            VLMReviewVerdict(passed=True, visual_quality_score=9, narrative_alignment_score=9),  # s03 try 1
            VLMReviewVerdict(passed=True, visual_quality_score=9, narrative_alignment_score=9),  # s04
            VLMReviewVerdict(passed=True, visual_quality_score=9, narrative_alignment_score=9),  # s05
        ],
    )
    verified_ok, ledger_ok, _ = run_s6_verify_repair(
        manifest, fs, script, timeline, dsl, "e" * 64, ws_ok, llm_ok, runner_ok
    )
    assert ("s03", 100) in runner_ok.calls
    assert isinstance(verified_ok.scenes[2], CodeSpotlightSceneSpec)
    assert verified_ok.scenes[2].heading == "Step 1 Clarified"
    assert ledger_ok.degraded_scene_ids == []

    # 子场景 B：s04 Gate B 补丁破坏了 Gate A 几何 (attempt=100 失败) -> 拒收补丁并触发保底降级
    manifest_b, fs_b, script_b, timeline_b, dsl_b = _make_s6_bundle_inputs(tmp_path / "fail_recheck")
    ws_fail = RunWorkspace(tmp_path / "runs" / "fc4_fail", run_id="fc4_fail", target_input="local")
    recheck_break = [
        GateDiagnostic(
            kind="motion_viewport_clip",
            frame=4,
            beat_id="s04_b01",
            selector_or_id="worker_box",
            message="Gate B patch pushed worker_box outside 1920x1080.",
        )
    ]
    runner_fail = _ScriptedGateARunner({("s04", 100): recheck_break, ("s04", 101): recheck_break})
    broken_s04 = dsl_b.scenes[3].model_copy(update={"heading": "Step 2 Broken Geometry"})

    llm_fail = ScriptedLLMClient(
        structured_turns=[
            SingleScenePatch(patch_summary="Expand s04 diagram", scene=broken_s04),
            SingleScenePatch(patch_summary="Retry s04 diagram still broken", scene=broken_s04),
        ],
        vision_turns=[
            VLMReviewVerdict(passed=True, visual_quality_score=9, narrative_alignment_score=9),  # s01
            VLMReviewVerdict(passed=True, visual_quality_score=9, narrative_alignment_score=9),  # s02
            VLMReviewVerdict(passed=True, visual_quality_score=9, narrative_alignment_score=9),  # s03
            VLMReviewVerdict(
                passed=False,
                visual_quality_score=6,
                narrative_alignment_score=5,
                repair_guidance="Make worker_box more prominent.",
            ),  # s04 try 0
            VLMReviewVerdict(passed=True, visual_quality_score=9, narrative_alignment_score=9),  # s05
        ],
    )
    verified_fail, ledger_fail, _ = run_s6_verify_repair(
        manifest_b, fs_b, script_b, timeline_b, dsl_b, "f" * 64, ws_fail, llm_fail, runner_fail
    )
    assert ("s04", 100) in runner_fail.calls
    assert ("s04", 101) in runner_fail.calls
    assert ("s04", 999) in runner_fail.calls
    assert ledger_fail.degraded_scene_ids == ["s04"]
    assert isinstance(verified_fail.scenes[3], CodeSpotlightSceneSpec)
    assert verified_fail.scenes[3].archetype == "code_spotlight"
    assert verified_fail.scenes[3].heading != "Step 2 Broken Geometry"


def test_fault_case_5_exhausted_gate_a_retries_deterministic_safe_fallback(tmp_path: Path) -> None:
    """Case 5: Gate A 重试耗尽触发确定性保底降级并写入 ThreeAxisQualitySummary。"""
    manifest, fs, script, timeline, dsl = _make_s6_bundle_inputs(tmp_path)
    ws = RunWorkspace(tmp_path / "runs" / "fc5", run_id="fc5", target_input="local")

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
    assert isinstance(s04_orig, SplitMechanismSceneSpec)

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
    assert ledger.all_passed_or_degraded is True
    assert ledger.degraded_scene_ids == ["s04"]
    assert verified_dsl.scenes[3].archetype == "code_spotlight"
    assert ("s04", 999) in runner.calls
    assert isinstance(ledger.quality_summary, ThreeAxisQualitySummary)
    assert ledger.quality_summary.degraded_scene_count == 1
    assert ledger.quality_summary.gate_a_first_pass_rate == 0.8
    assert (ws.root / "artifacts" / "06_gate_ledger.json").exists()
