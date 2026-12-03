"""离线单元测试：验证 S7_RENDER_BUNDLE 打包/缓存复用、S1->S7 全链路状态机以及 inspect CLI。"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from repo2video.cli import main as cli_main
from repo2video.contracts import (
    CodeFocusStep,
    CodeSpotlightSceneSpec,
    DiagramBeatAction,
    DiagramEdge,
    DiagramPrimitive,
    DiagramSlot,
    FlowLayoutSpec,
    GateACheckOutput,
    HeroBadge,
    HeroHookSceneSpec,
    OutroSummarySceneSpec,
    RenderBundle,
    SplitMechanismSceneSpec,
    StoryboardDSL,
    SummaryTakeaway,
    TopologyBeatHighlight,
    TopologyEdge,
    TopologyFlowSceneSpec,
    TopologyNode,
    VLMReviewVerdict,
)
from repo2video.infra.llm import LLMResponse, ScriptedLLMClient, ToolCall
from repo2video.orchestrator import OrchestratorStateMachine, RunWorkspace
from repo2video.stages.s7_render_bundle import run_s7_render_bundle
from repo2video.tts import MockSineTTSProvider
from tests.test_s4_and_orchestrator import _build_demo_repo, _scripted_client
from tests.test_s6_verify_repair import _build_stage_inputs, _FakeGateARunner


class _FakeVideoRenderer:
    def __init__(self) -> None:
        self.calls: list[tuple[Path, Path, Path | None, Path | None]] = []

    def render_mp4(
        self,
        bundle_path: Path,
        out_mp4_path: Path,
        audio_path: Path | None,
        *,
        serve_url_dir: Path | None = None,
    ) -> None:
        self.calls.append((bundle_path, out_mp4_path, audio_path, serve_url_dir))
        # 验证传入渲染器的 JSON 是裸 RenderBundle（而非 StageEnvelope）
        raw = json.loads(bundle_path.read_text(encoding="utf-8"))
        RenderBundle.model_validate(raw)
        out_mp4_path.parent.mkdir(parents=True, exist_ok=True)
        out_mp4_path.write_bytes(b"\x00\x00\x00\x18ftypmp42FAKE_MP4")


def _make_fake_showroom_dist(tmp_path: Path) -> Path:
    dist = tmp_path / "showroom_dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(
        '<!doctype html><html><body><script type="module" src="./assets/app.js"></script></body></html>',
        encoding="utf-8",
    )
    (dist / "assets" / "app.js").write_text("console.log('showroom');", encoding="utf-8")
    return dist


def _make_demo_dsl() -> StoryboardDSL:
    return StoryboardDSL(
        scenes=[
            HeroHookSceneSpec(
                scene_id="s01",
                repo_title="demo_kernel",
                tagline="Deterministic modular kernel engine",
                pain_points=["Zero drift"],
                badges=[HeroBadge(label="FPS", value="30")],
            ),
            TopologyFlowSceneSpec(
                scene_id="s02",
                heading="Engine Architecture",
                fact_ids=["fact_01"],
                represented_entities=["engine_node"],
                nodes=[
                    TopologyNode(id="engine_node", label="Engine", layer=0),
                    TopologyNode(id="start_node", label="Start", layer=1),
                    TopologyNode(id="stop_node", label="Stop", layer=2),
                ],
                edges=[
                    TopologyEdge(id="e1", from_id="engine_node", to_id="start_node"),
                    TopologyEdge(id="e2", from_id="start_node", to_id="stop_node"),
                ],
                beat_highlights=[
                    TopologyBeatHighlight(beat_id="s02_b01", active_node_ids=["engine_node"])
                ],
            ),
            CodeSpotlightSceneSpec(
                scene_id="s03",
                heading="Start Mechanism",
                primary_fact_id="fact_02",
                fact_ids=["fact_02"],
                represented_entities=["start_method"],
                focus_steps=[
                    CodeFocusStep(
                        beat_id="s03_b01",
                        focus_start_line=2,
                        focus_end_line=3,
                        callout="Initialize runtime state",
                    )
                ],
            ),
            SplitMechanismSceneSpec(
                scene_id="s04",
                heading="Shutdown Safety",
                primary_fact_id="fact_03",
                fact_ids=["fact_03"],
                represented_entities=["stop_method"],
                focus_steps=[
                    CodeFocusStep(
                        beat_id="s04_b01",
                        focus_start_line=4,
                        focus_end_line=5,
                        callout="Clean shutdown",
                    )
                ],
                diagram_slot=DiagramSlot(
                    container=FlowLayoutSpec(direction="LR"),
                    primitives=[
                        DiagramPrimitive(id="stop_method", kind="service_node", label="Stop"),
                        DiagramPrimitive(id="cleanup_q", kind="queue_track", label="Cleanup"),
                    ],
                    edges=[DiagramEdge(id="ed_1", from_id="stop_method", to_id="cleanup_q")],
                    beat_actions=[
                        DiagramBeatAction(beat_id="s04_b01", target_ids=["stop_method"], effect="pulse")
                    ],
                ),
            ),
            OutroSummarySceneSpec(
                scene_id="s05",
                heading="Verified Summary",
                takeaways=[
                    SummaryTakeaway(beat_id="s05_b01", title="Verified", detail="SHA-256 slices"),
                    SummaryTakeaway(beat_id="s05_b01", title="Synced", detail="24kHz PCM"),
                ],
                commit_sha="c" * 40,
                verified_fact_count=4,
            ),
        ]
    )


def test_s7_render_bundle_packages_showroom_and_invalidates_cache_on_profile_change(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manifest, fs, script, timeline, dsl = _build_stage_inputs(tmp_path)
    ws = RunWorkspace(tmp_path / "runs" / "s7_unit", run_id="s7_unit", target_input="local")

    # 准备模拟主音轨与 contact sheet
    audio_path = ws.root / timeline.master_audio_rel_path
    audio_path.parent.mkdir(parents=True, exist_ok=True)
    audio_path.write_bytes(b"RIFF_FAKE_WAV")
    sheet_path = ws.root / "media" / "contact_sheets" / "s01_attempt_0.png"
    sheet_path.parent.mkdir(parents=True, exist_ok=True)
    sheet_path.write_bytes(b"\x89PNG\r\n\x1a\nSHEET")

    from repo2video.stages.s6_verify_repair import run_s6_verify_repair

    runner = _FakeGateARunner({})
    llm_s6 = ScriptedLLMClient(
        vision_turns=[
            VLMReviewVerdict(passed=True, visual_quality_score=9, narrative_alignment_score=9)
            for _ in range(5)
        ]
    )
    verified_dsl, ledger, verified_sha = run_s6_verify_repair(
        manifest, fs, script, timeline, dsl, "d" * 64, ws, llm_s6, runner
    )

    renderer = _FakeVideoRenderer()
    showroom_src = _make_fake_showroom_dist(tmp_path)

    bundle1, mp4_1, showroom_1, sha1 = run_s7_render_bundle(
        manifest,
        fs,
        timeline,
        verified_dsl,
        ledger,
        verified_sha,
        ws,
        renderer,
        showroom_dist_dir=showroom_src,
    )
    assert len(sha1) == 64
    assert len(renderer.calls) == 1
    assert mp4_1.exists()
    assert (showroom_1 / "index.html").exists()
    assert (showroom_1 / "video.mp4").exists()
    assert (showroom_1 / "render_bundle.json").exists()
    assert (showroom_1 / "contact_sheets" / "s01_attempt_0.png").exists()
    assert bundle1.run_id == "s7_unit"

    # 第二次相同输入必须命中指纹缓存，不重复调用视频渲染器
    bundle2, mp4_2, showroom_2, sha2 = run_s7_render_bundle(
        manifest,
        fs,
        timeline,
        verified_dsl,
        ledger,
        verified_sha,
        ws,
        renderer,
        showroom_dist_dir=showroom_src,
    )
    assert len(renderer.calls) == 1
    assert sha2 == sha1
    assert mp4_2 == mp4_1
    assert showroom_2 == showroom_1
    assert bundle2.run_id == bundle1.run_id

    monkeypatch.setenv("REMOTION_X264_PRESET", "fast")
    monkeypatch.setenv("REMOTION_CONCURRENCY", "2")
    run_s7_render_bundle(
        manifest,
        fs,
        timeline,
        verified_dsl,
        ledger,
        verified_sha,
        ws,
        renderer,
        showroom_dist_dir=showroom_src,
    )
    assert len(renderer.calls) == 2

    monkeypatch.setenv("REMOTION_X264_PRESET", "not-a-preset")
    monkeypatch.setenv("REMOTION_CONCURRENCY", "not-a-number")
    run_s7_render_bundle(
        manifest,
        fs,
        timeline,
        verified_dsl,
        ledger,
        verified_sha,
        ws,
        renderer,
        showroom_dist_dir=showroom_src,
    )
    assert len(renderer.calls) == 3


class _AlwaysPassGateARunner:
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
            rel = f"media/contact_sheets/{sid}_attempt_{attempt_index}.png"
            abs_path = workspace_root / rel
            abs_path.parent.mkdir(parents=True, exist_ok=True)
            abs_path.write_bytes(b"\x89PNG\r\n\x1a\nPASS")
            out[sid] = GateACheckOutput(
                scene_id=sid,
                passed=True,
                steady_state_frames=[10],
                motion_sweep_frames=[4],
                contact_sheet_rel_path=rel,
            )
        return out


def test_orchestrator_full_s1_to_s7_and_inspect_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _build_demo_repo(tmp_path)
    runs_dir = tmp_path / "runs"
    ws = RunWorkspace(runs_dir / "full_run", run_id="full_run", target_input=str(repo))

    base_client = _scripted_client()
    full_llm = ScriptedLLMClient(
        tool_turns=[
            LLMResponse(
                tool_calls=[
                    ToolCall(
                        id="c1",
                        name="submit_fact_drafts",
                        arguments=base_client._tool_queue[0].tool_calls[0].arguments,
                    )
                ]
            )
        ],
        structured_turns=[base_client._structured_queue[0], _make_demo_dsl()],
        vision_turns=[
            VLMReviewVerdict(passed=True, visual_quality_score=9, narrative_alignment_score=9)
            for _ in range(5)
        ],
    )

    renderer = _FakeVideoRenderer()
    showroom_src = _make_fake_showroom_dist(tmp_path)
    machine = OrchestratorStateMachine(
        ws,
        llm=full_llm,
        tts_provider=MockSineTTSProvider(speed=1.0),
        gate_a_runner=_AlwaysPassGateARunner(),
        video_renderer=renderer,
        showroom_dist_dir=showroom_src,
    )

    res = machine.run(str(repo))
    assert res.status == "completed"
    assert res.completed_until == "s7_render_bundle"
    assert res.render_bundle is not None
    assert res.video_path is not None and res.video_path.exists()
    assert res.showroom_dir is not None and (res.showroom_dir / "index.html").exists()
    assert (res.showroom_dir / "contact_sheets" / "s01_attempt_0.png").exists()

    # 验证 repo2video inspect <run_id> CLI
    rc = cli_main(["inspect", "full_run", "--runs-dir", str(runs_dir)])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["run_id"] == "full_run"
    assert payload["status"] == "completed"
    assert len(payload["completed_stages"]) == 7
    assert payload["quality_summary"]["verified_fact_count"] == 4
    assert payload["dist"]["video_mp4"].endswith("video.mp4")
    assert payload["dist"]["showroom_index"].endswith("index.html")

    # 缺失 run_id 应返回非 0 退出码
    rc_missing = cli_main(["inspect", "nonexistent_run", "--runs-dir", str(runs_dir)])
    assert rc_missing == 1


def test_s7_reuses_prebundled_dir_when_audio_matches_and_falls_back_when_stale_or_missing(
    tmp_path: Path,
) -> None:
    from repo2video.infra.atomic_io import sha256_file
    from repo2video.stages.s6_verify_repair import run_s6_verify_repair

    manifest, fs, script, timeline, dsl = _build_stage_inputs(tmp_path)
    ws = RunWorkspace(tmp_path / "runs" / "s7_reuse", run_id="s7_reuse", target_input="local")

    audio_path = ws.root / timeline.master_audio_rel_path
    audio_path.parent.mkdir(parents=True, exist_ok=True)
    audio_path.write_bytes(b"RIFF_AUDIO_V1")

    runner = _FakeGateARunner({})
    verified_dsl, ledger, verified_sha = run_s6_verify_repair(
        manifest, fs, script, timeline, dsl, "d" * 64, ws, ScriptedLLMClient(), runner, skip_gate_b=True
    )
    showroom_src = _make_fake_showroom_dist(tmp_path)

    # 1. Missing prebundle -> serve_url_dir=None (on-demand fallback)
    r_missing = _FakeVideoRenderer()
    run_s7_render_bundle(
        manifest, fs, timeline, verified_dsl, ledger, verified_sha, ws, r_missing, showroom_dist_dir=showroom_src
    )
    assert r_missing.calls[0][3] is None

    # 2. Valid prebundle with matching master_audio.wav & .audio_sha256 -> reuses prebundle
    prebundle = ws.root / "artifacts" / ".remotion_bundle"
    public_dir = prebundle / "public"
    public_dir.mkdir(parents=True)
    (prebundle / "index.html").write_text("<html>bundle</html>", encoding="utf-8")
    (public_dir / audio_path.name).write_bytes(b"RIFF_AUDIO_V1")
    (prebundle / ".audio_sha256").write_text(sha256_file(audio_path), encoding="utf-8")
    (ws.root / "dist" / "video.mp4").unlink()

    r_hit = _FakeVideoRenderer()
    run_s7_render_bundle(
        manifest, fs, timeline, verified_dsl, ledger, verified_sha, ws, r_hit, showroom_dist_dir=showroom_src
    )
    assert r_hit.calls[0][3] == prebundle

    # 3. Audio changed -> stale prebundle rejected, falls back to None
    audio_path.write_bytes(b"RIFF_AUDIO_V2_CHANGED")
    r_stale = _FakeVideoRenderer()
    run_s7_render_bundle(
        manifest, fs, timeline, verified_dsl, ledger, verified_sha, ws, r_stale, showroom_dist_dir=showroom_src
    )
    assert r_stale.calls[0][3] is None

    # 4. A matching marker does not make an incomplete bundle reusable.
    (prebundle / ".audio_sha256").write_text(sha256_file(audio_path), encoding="utf-8")
    (public_dir / audio_path.name).unlink()
    (ws.root / "dist" / "video.mp4").unlink()
    r_missing_audio = _FakeVideoRenderer()
    run_s7_render_bundle(
        manifest, fs, timeline, verified_dsl, ledger, verified_sha, ws, r_missing_audio,
        showroom_dist_dir=showroom_src,
    )
    assert r_missing_audio.calls[0][3] is None
