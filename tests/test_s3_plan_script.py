"""单元测试：验证口播归一化器确定性与 S3_PLAN_SCRIPT 幻觉 fact_id 拦截重试。"""

from __future__ import annotations

from pathlib import Path

from repo2video.contracts import (
    BeatScriptItem,
    FactDraft,
    FactStore,
    NarrativeBeatScript,
    SceneScriptItem,
    compile_verified_fact,
)
from repo2video.infra.llm import ScriptedLLMClient
from repo2video.orchestrator import RunWorkspace
from repo2video.stages.s3_plan_script import build_s3_system_prompt, run_s3_plan_script
from repo2video.tts.normalizer import normalize_spoken_text


def test_spoken_text_normalizer_expands_identifiers_and_acronyms() -> None:
    raw = "通过 `_win_job.py` 计算 SHA-256，并以 30fps 输出 JSONL 审计树。"
    out = normalize_spoken_text(raw)
    assert "`" not in out
    assert "_" not in out
    assert "SHA 256" in out
    assert "30 帧每秒" in out
    assert "JSON L" in out
    assert "python 文件" in out


def _make_fact_store(tmp_path: Path) -> FactStore:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "app.py").write_bytes(b"def a():\n    return 1\ndef b():\n    return 2\n")
    drafts = [
        FactDraft(
            fact_id=f"fact_0{i}",
            category="core_mechanism",
            interpretation=f"Mechanism {i} explanation.",
            file_path="app.py",
            start_line=i,
            end_line=i,
        )
        for i in range(1, 5)
    ]
    return FactStore(
        repo_name="app",
        repo_one_liner="Clean modular Python service.",
        commit_sha="b" * 40,
        facts=[compile_verified_fact(repo, d, commit_sha="b" * 40) for d in drafts],
    )


def _make_script(fact_id_in_s02: str) -> NarrativeBeatScript:
    return NarrativeBeatScript(
        video_title="App Deep Dive",
        scenes=[
            SceneScriptItem(
                scene_id="s01",
                section="hook",
                planned_archetype="hero_hook",
                title="Intro",
                beats=[
                    BeatScriptItem(
                        beat_id="s01_b01",
                        display_text="欢迎来到 App 架构拆解",
                        spoken_text="欢迎来到 App 架构拆解",
                        narration_intent="Hook viewer",
                        visual_intent="Show hero card",
                    )
                ],
            ),
            SceneScriptItem(
                scene_id="s02",
                section="architecture",
                planned_archetype="topology_flow",
                title="Overview",
                beats=[
                    BeatScriptItem(
                        beat_id="s02_b01",
                        display_text="核心入口通过 `_win_job.py` 调度",
                        spoken_text="核心入口通过 `_win_job.py` 调度",
                        narration_intent="Explain topology",
                        visual_intent="Highlight ingest node",
                        expected_visual_entities=["ingest_node"],
                        fact_ids=[fact_id_in_s02],
                    )
                ],
            ),
            SceneScriptItem(
                scene_id="s03",
                section="mechanism_deep_dive",
                planned_archetype="code_spotlight",
                title="Part 1",
                beats=[
                    BeatScriptItem(
                        beat_id="s03_b01",
                        display_text="定位函数 a 实现",
                        spoken_text="定位函数 a 实现",
                        narration_intent="Explain function a",
                        visual_intent="Highlight line 1",
                        expected_visual_entities=["func_a"],
                        fact_ids=["fact_01"],
                    )
                ],
            ),
            SceneScriptItem(
                scene_id="s04",
                section="mechanism_deep_dive",
                planned_archetype="split_mechanism",
                title="Part 2",
                beats=[
                    BeatScriptItem(
                        beat_id="s04_b01",
                        display_text="定位函数 b 实现",
                        spoken_text="定位函数 b 实现",
                        narration_intent="Explain function b",
                        visual_intent="Show flow diagram",
                        expected_visual_entities=["func_b"],
                        fact_ids=["fact_02"],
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
                        display_text="全部结论均有源码证据支撑",
                        spoken_text="全部结论均有源码证据支撑",
                        narration_intent="Summarize",
                        visual_intent="Show takeaway",
                        fact_ids=["fact_03"],
                    )
                ],
            ),
        ],
    )


def test_s3_retries_unknown_fact_id_and_normalizes_spoken_text(tmp_path: Path) -> None:
    fs = _make_fact_store(tmp_path)
    ws = RunWorkspace(tmp_path / "runs" / "s3", run_id="s3", target_input="local")

    bad_script = _make_script("fact_hallucinated")
    good_script = _make_script("fact_01")

    client = ScriptedLLMClient(structured_turns=[bad_script, good_script])
    script, sha = run_s3_plan_script(fs, "a" * 64, ws, client)
    assert len(sha) == 64
    assert script.scenes[1].beats[0].display_text == "核心入口通过 `_win_job.py` 调度"
    assert "_" not in script.scenes[1].beats[0].spoken_text
    assert "python 文件" in script.scenes[1].beats[0].spoken_text


def test_s3_language_prompt_and_cache_fingerprint_separation(tmp_path: Path) -> None:
    zh_prompt = build_s3_system_prompt("zh")
    en_prompt = build_s3_system_prompt("en")
    assert "SIMPLIFIED CHINESE" in zh_prompt
    assert "OUTPUT LANGUAGE = ENGLISH" in en_prompt
    assert "complete, natural, human-readable sentence" in zh_prompt
    assert "complete, natural, human-readable sentence" in en_prompt
    assert "50–75 second" in zh_prompt
    assert "service_node" in zh_prompt
    assert "MUST have **1 beat**" in zh_prompt

    fs = _make_fact_store(tmp_path)
    ws = RunWorkspace(tmp_path / "runs" / "s3_lang", run_id="s3_lang", target_input="local")
    client = ScriptedLLMClient(
        structured_turns=[_make_script("fact_01"), _make_script("fact_01")]
    )
    run_s3_plan_script(fs, "a" * 64, ws, client, language="zh")
    run_s3_plan_script(fs, "a" * 64, ws, client, language="en")
    assert len(client.recorded_calls) == 2
