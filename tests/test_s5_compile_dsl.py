"""单元测试：验证 S5_COMPILE_DSL 自动拦截缺失 expected_visual_entities 并重试修复。"""

from __future__ import annotations

from pathlib import Path

from repo2video.contracts import (
    DEFAULT_AUDIO_SAMPLE_RATE,
    AudioSegmentMeta,
    BeatScriptItem,
    CodeFocusStep,
    CodeSpotlightSceneSpec,
    DiagramBeatAction,
    DiagramEdge,
    DiagramPrimitive,
    DiagramSlot,
    FactDraft,
    FactStore,
    FlowLayoutSpec,
    HeroBadge,
    HeroHookSceneSpec,
    NarrativeBeatScript,
    OutroSummarySceneSpec,
    SceneScriptItem,
    SplitMechanismSceneSpec,
    StoryboardDSL,
    SummaryTakeaway,
    TopologyBeatHighlight,
    TopologyEdge,
    TopologyFlowSceneSpec,
    TopologyNode,
    build_timeline_contract,
    compile_verified_fact,
)
from repo2video.infra.atomic_io import sha256_text
from repo2video.infra.llm import ScriptedLLMClient
from repo2video.orchestrator import RunWorkspace
from repo2video.stages.s5_compile_dsl import S5_SYSTEM_PROMPT, run_s5_compile_dsl


def _make_inputs(tmp_path: Path) -> tuple[FactStore, NarrativeBeatScript]:
    repo = tmp_path / "repo"
    repo.mkdir()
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


def _make_dsl(*, include_step1_entity: bool) -> StoryboardDSL:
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


def test_s5_prompt_limits_diagram_complexity_to_renderable_layouts() -> None:
    assert "Keep it to 3–5 nodes, 2–6 edges" in S5_SYSTEM_PROMPT
    assert "Do not represent numeric queue capacity, overflow warnings" in S5_SYSTEM_PROMPT
    assert "Keep `DiagramSlot` compact (`<= 5` primitives" in S5_SYSTEM_PROMPT
    assert "row_span >= 2" in S5_SYSTEM_PROMPT
    assert "EVERY `focus_step`" in S5_SYSTEM_PROMPT


def test_s5_retries_missing_expected_visual_entity_and_succeeds(tmp_path: Path) -> None:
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
    ws = RunWorkspace(tmp_path / "runs" / "s5", run_id="s5", target_input="local")

    client = ScriptedLLMClient(
        structured_turns=[
            _make_dsl(include_step1_entity=False),
            _make_dsl(include_step1_entity=True),
        ]
    )

    dsl, sha = run_s5_compile_dsl(
        fs, "a" * 64, script, "b" * 64, timeline, "c" * 64, ws, client
    )
    assert len(sha) == 64
    assert len(dsl.scenes) == 5
    assert len(client.recorded_calls) == 2
    _, manifest = ws.initialize()
    assert manifest.entries["s5_compile_dsl"].fingerprint.stage_version == "1.1"
