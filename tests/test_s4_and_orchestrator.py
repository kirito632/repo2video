"""端到端离线集成测试：验证 S1 -> S4 状态机、24kHz 主音轨混音、缓存复用与 `--from-stage` 局部失效。"""

from __future__ import annotations

from pathlib import Path

from repo2video.contracts import (
    MAX_THEORETICAL_SYNC_ERROR_MS,
    BeatScriptItem,
    NarrativeBeatScript,
    SceneScriptItem,
)
from repo2video.infra.llm import LLMResponse, ScriptedLLMClient, ToolCall
from repo2video.orchestrator import OrchestratorStateMachine, RunWorkspace
from repo2video.tts import MockSineTTSProvider, probe_wav_pcm_info


def _build_demo_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "demo_kernel"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "engine.py").write_bytes(
        b"class Engine:\n"
        b"    def start(self) -> None:\n"
        b"        pass\n"
        b"    def stop(self) -> None:\n"
        b"        pass\n"
    )
    return repo


def _scripted_client() -> ScriptedLLMClient:
    fact_batch = {
        "repo_one_liner": "Deterministic modular kernel engine.",
        "drafts": [
            {
                "fact_id": "fact_01",
                "category": "architecture",
                "interpretation": "Engine class encapsulates lifecycle methods.",
                "file_path": "src/engine.py",
                "start_line": 1,
                "end_line": 2,
            },
            {
                "fact_id": "fact_02",
                "category": "core_mechanism",
                "interpretation": "Start initializes runtime state.",
                "file_path": "src/engine.py",
                "start_line": 2,
                "end_line": 3,
            },
            {
                "fact_id": "fact_03",
                "category": "reliability_safety",
                "interpretation": "Stop guarantees clean shutdown.",
                "file_path": "src/engine.py",
                "start_line": 4,
                "end_line": 5,
            },
            {
                "fact_id": "fact_04",
                "category": "core_mechanism",
                "interpretation": "Full Engine definition spans lines 1-5.",
                "file_path": "src/engine.py",
                "start_line": 1,
                "end_line": 5,
            },
        ],
    }

    script = NarrativeBeatScript(
        video_title="Demo Kernel Breakdown",
        scenes=[
            SceneScriptItem(
                scene_id="s01",
                section="hook",
                planned_archetype="hero_hook",
                title="Hook",
                beats=[
                    BeatScriptItem(
                        beat_id="s01_b01",
                        display_text="拆解 Demo Kernel 引擎",
                        spoken_text="拆解 Demo Kernel 引擎",
                        narration_intent="Hook",
                        visual_intent="Title card",
                    )
                ],
            ),
            SceneScriptItem(
                scene_id="s02",
                section="architecture",
                planned_archetype="topology_flow",
                title="Architecture",
                beats=[
                    BeatScriptItem(
                        beat_id="s02_b01",
                        display_text="核心类 Engine 管理全生命周期",
                        spoken_text="核心类 Engine 管理全生命周期",
                        narration_intent="Overview",
                        visual_intent="Show Engine node",
                        expected_visual_entities=["engine_node"],
                        fact_ids=["fact_01"],
                    )
                ],
            ),
            SceneScriptItem(
                scene_id="s03",
                section="mechanism_deep_dive",
                planned_archetype="code_spotlight",
                title="Start Mechanism",
                beats=[
                    BeatScriptItem(
                        beat_id="s03_b01",
                        display_text="start 方法初始化状态",
                        spoken_text="start 方法初始化状态",
                        narration_intent="Explain start",
                        visual_intent="Highlight line 2-3",
                        expected_visual_entities=["start_method"],
                        fact_ids=["fact_02"],
                    )
                ],
            ),
            SceneScriptItem(
                scene_id="s04",
                section="mechanism_deep_dive",
                planned_archetype="split_mechanism",
                title="Shutdown Safety",
                beats=[
                    BeatScriptItem(
                        beat_id="s04_b01",
                        display_text="stop 方法保证安全回收",
                        spoken_text="stop 方法保证安全回收",
                        narration_intent="Explain stop",
                        visual_intent="Show shutdown flow",
                        expected_visual_entities=["stop_method"],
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
                        display_text="四项事实均已通过原始字节校验",
                        spoken_text="四项事实均已通过原始字节校验",
                        narration_intent="Summarize",
                        visual_intent="Show takeaway",
                        fact_ids=["fact_04"],
                    )
                ],
            ),
        ],
    )

    return ScriptedLLMClient(
        tool_turns=[
            LLMResponse(tool_calls=[ToolCall(id="c1", name="submit_fact_drafts", arguments=fact_batch)])
        ],
        structured_turns=[script],
    )


def test_orchestrator_s1_to_s4_resume_and_from_stage_invalidation(tmp_path: Path) -> None:
    repo = _build_demo_repo(tmp_path)
    ws = RunWorkspace(tmp_path / "runs" / "e2e_m1", run_id="e2e_m1", target_input=str(repo))
    tts = MockSineTTSProvider(speed=1.0)
    machine = OrchestratorStateMachine(ws, llm=_scripted_client(), tts_provider=tts)

    res1 = machine.run(str(repo), until_stage="s4_synth_timeline")
    assert res1.status == "completed"
    assert res1.timeline is not None
    assert res1.timeline.max_abs_sync_error_ms <= MAX_THEORETICAL_SYNC_ERROR_MS + 0.01
    assert tts.synth_call_count == 5

    master_wav = ws.root / res1.timeline.master_audio_rel_path
    assert master_wav.exists()
    sr, nframes = probe_wav_pcm_info(master_wav)
    assert sr == 24_000
    assert nframes == res1.timeline.total_audio_samples

    # 1. 原配置直接 resume：S1..S4 必须 100% 命中缓存（既不调 LLM 也不调 TTS）
    empty_llm = ScriptedLLMClient()
    tts_cached = MockSineTTSProvider(speed=1.0)
    machine_resume = OrchestratorStateMachine(ws, llm=empty_llm, tts_provider=tts_cached)
    res2 = machine_resume.run(str(repo), until_stage="s4_synth_timeline")
    assert res2.status == "completed"
    assert len(empty_llm.recorded_calls) == 0
    assert tts_cached.synth_call_count == 0

    # 2. `--from-stage s4_synth_timeline` + 更改语速：S1..S3 复用，仅 S4 重跑并生成更短主音轨
    tts_fast = MockSineTTSProvider(speed=1.5)
    machine_fast = OrchestratorStateMachine(ws, llm=empty_llm, tts_provider=tts_fast)
    res3 = machine_fast.run(
        str(repo),
        until_stage="s4_synth_timeline",
        from_stage="s4_synth_timeline",
    )
    assert len(empty_llm.recorded_calls) == 0
    assert tts_fast.synth_call_count == 5
    assert res3.timeline is not None
    assert res3.timeline.total_audio_samples < res1.timeline.total_audio_samples
