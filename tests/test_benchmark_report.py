"""Task 6.2 offline unit tests: Track 2 benchmark scoreboard extractor, renderer & CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from repo2video.cli import main
from repo2video.contracts import STAGE_ORDER
from repo2video.evals import build_benchmark_scoreboard, render_benchmark_markdown


def _write_synthetic_run(
    runs_dir: Path,
    *,
    run_id: str,
    repo_name: str,
    language: str,
    commit_sha: str,
    gate_a_first_pass: float,
    degraded: int,
    sync_err_ms: float,
    cache_hits_s1: int = 2,
) -> Path:
    run_dir = runs_dir / run_id
    (run_dir / "artifacts").mkdir(parents=True, exist_ok=True)
    (run_dir / "dist" / "showroom").mkdir(parents=True, exist_ok=True)
    (run_dir / "dist" / "video.mp4").write_bytes(b"FAKE_MP4")
    (run_dir / "dist" / "showroom" / "index.html").write_text("<html></html>", encoding="utf-8")

    (run_dir / "run_state.json").write_text(
        json.dumps(
            {
                "schema_version": "1.1",
                "run_id": run_id,
                "target_input": f"/repos/{repo_name}",
                "status": "completed",
                "current_stage": "s7_render_bundle",
                "completed_stages": list(STAGE_ORDER),
                "failure_reason": "",
            }
        ),
        encoding="utf-8",
    )

    entries = {}
    for idx, stage in enumerate(STAGE_ORDER, start=1):
        provider = "edge" if stage == "s4_synth_timeline" else "OpenAIProvider"
        model_ver = "edge-tts-v1" if stage == "s4_synth_timeline" else "gpt-5.5"
        if stage == "s1_ingest":
            provider, model_ver = "", ""
        elif stage == "s7_render_bundle":
            provider, model_ver = "RemotionMP4Renderer", "remotion-h264"
        entries[stage] = {
            "stage": stage,
            "rel_path": f"artifacts/0{idx}_{stage}.json",
            "sha256": f"{idx:02d}" * 32,
            "size_bytes": 1024,
            "fingerprint": {
                "stage_name": stage,
                "stage_version": "1.0",
                "input_hashes": {},
                "config_hash": "a" * 64,
                "provider": provider or None,
                "model_version": model_ver or None,
                "dependency_versions": {},
            },
            "committed_at": "2026-11-26T15:00:00+00:00",
        }
    (run_dir / "artifact_manifest.json").write_text(
        json.dumps({"schema_version": "1.1", "run_id": run_id, "entries": entries}),
        encoding="utf-8",
    )

    (run_dir / "artifacts" / "01_repo_manifest.json").write_text(
        json.dumps(
            {
                "schema_version": "1.1",
                "stage": "s1_ingest",
                "payload": {
                    "repo_name": repo_name,
                    "commit_sha": commit_sha,
                    "scanned_file_count": 120,
                    "languages_by_file_count": {language: 100, "Markdown": 20},
                },
            }
        ),
        encoding="utf-8",
    )

    (run_dir / "artifacts" / "04_timeline.json").write_text(
        json.dumps(
            {
                "schema_version": "1.1",
                "stage": "s4_synth_timeline",
                "payload": {
                    "total_duration_seconds": 72.5,
                    "total_duration_in_frames": 2175,
                    "max_abs_sync_error_ms": sync_err_ms,
                    "segments_meta": [{"beat_id": "s01_b01"}, {"beat_id": "s02_b01"}],
                },
            }
        ),
        encoding="utf-8",
    )

    (run_dir / "artifacts" / "06_gate_ledger.json").write_text(
        json.dumps(
            {
                "all_passed_or_degraded": True,
                "total_gate_a_runs": 10,
                "total_gate_b_runs": 5,
                "degraded_scene_ids": [f"s0{i}" for i in range(1, degraded + 1)],
                "quality_summary": {
                    "verified_fact_count": 8,
                    "author_claimed_fact_count": 1,
                    "fact_citation_coverage_ratio": 1.0,
                    "max_audio_sync_error_ms": sync_err_ms,
                    "gate_a_first_pass_rate": gate_a_first_pass,
                    "mean_visual_quality_score": 8.8,
                    "degraded_scene_count": degraded,
                    "deterministic_entity_coverage_ratio": 1.0,
                    "mean_narrative_alignment_score": 9.1,
                },
                "scenes": [],
            }
        ),
        encoding="utf-8",
    )

    trace_events = [
        {
            "event": "stage_transition",
            "timestamp": "2026-11-26T12:00:00+00:00",
            "payload": {"stage": "s1_ingest", "phase": "started"},
        },
        {
            "event": "stage_transition",
            "timestamp": "2026-11-26T12:00:02+00:00",
            "payload": {"stage": "s1_ingest", "phase": "completed"},
        },
        *[
            {
                "event": "stage_transition",
                "timestamp": "2026-11-26T12:01:00+00:00",
                "payload": {"stage": "s1_ingest", "phase": "cache_hit"},
            }
            for _ in range(cache_hits_s1)
        ],
        {
            "event": "stage_transition",
            "timestamp": "2026-11-26T12:00:02+00:00",
            "payload": {"stage": "s2_explore_facts", "phase": "started"},
        },
        {
            "event": "tool_call",
            "timestamp": "2026-11-26T12:00:05+00:00",
            "payload": {"stage": "s2_explore_facts", "tool_name": "read_repo_file"},
        },
        {
            "event": "llm_call",
            "timestamp": "2026-11-26T12:00:08+00:00",
            "payload": {"total_tokens": 4200},
        },
        {
            "event": "stage_transition",
            "timestamp": "2026-11-26T12:00:12+00:00",
            "payload": {"stage": "s2_explore_facts", "phase": "completed"},
        },
        {
            "event": "run_end",
            "timestamp": "2026-11-26T12:00:13+00:00",
            "payload": {"status": "completed", "duration_seconds": 42.0},
        },
    ]
    (run_dir / "trace.jsonl").write_text(
        "\n".join(json.dumps(e) for e in trace_events) + "\n",
        encoding="utf-8",
    )
    return run_dir


def test_benchmark_scoreboard_extracts_three_languages_and_cache_savings(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    r1 = _write_synthetic_run(
        runs_dir,
        run_id="py_run",
        repo_name="DM-Code-Agent",
        language="Python",
        commit_sha="a" * 40,
        gate_a_first_pass=0.8,
        degraded=1,
        sync_err_ms=12.5,
        cache_hits_s1=3,
    )
    r2 = _write_synthetic_run(
        runs_dir,
        run_id="ts_run",
        repo_name="zod-lite",
        language="TypeScript",
        commit_sha="b" * 40,
        gate_a_first_pass=1.0,
        degraded=0,
        sync_err_ms=10.0,
        cache_hits_s1=1,
    )
    r3 = _write_synthetic_run(
        runs_dir,
        run_id="go_run",
        repo_name="fast-cli",
        language="Go",
        commit_sha="c" * 40,
        gate_a_first_pass=0.9,
        degraded=0,
        sync_err_ms=14.0,
        cache_hits_s1=2,
    )

    scoreboard = build_benchmark_scoreboard([r1, r2, r3])
    assert scoreboard.run_count == 3
    assert scoreboard.aggregate["languages"] == ["Go", "Python", "TypeScript"]
    assert scoreboard.aggregate["total_cache_hits"] == 6
    assert scoreboard.aggregate["total_estimated_cache_saved_seconds"] == 12.0
    assert scoreboard.aggregate["max_audio_sync_error_ms"] == 14.0
    assert scoreboard.runs[0].llm_total_tokens == 4200
    assert scoreboard.runs[0].tool_call_count == 1

    md = render_benchmark_markdown(scoreboard)
    assert "DM-Code-Agent" in md
    assert "zod-lite" in md
    assert "fast-cli" in md
    assert "Three-Axis Quality Scoreboard" in md
    assert "Stage Timing, End-to-End Wall Time, Cache Savings & Cost" in md
    assert scoreboard.runs[0].end_to_end_wall_seconds == 42.0
    assert "| E2E Wall (s) |" in md


def test_benchmark_uses_latest_completed_run_end_not_stage_sum(tmp_path: Path) -> None:
    run_dir = _write_synthetic_run(
        tmp_path / "runs",
        run_id="resumed_run",
        repo_name="DM-Code-Agent",
        language="Python",
        commit_sha="e" * 40,
        gate_a_first_pass=0.85,
        degraded=0,
        sync_err_ms=8.0,
    )
    trace_events = [
        {"event": "run_end", "payload": {"status": "completed", "duration_seconds": 38.25}},
        {"event": "run_end", "payload": {"status": "failed", "duration_seconds": 90.0}},
        {"event": "run_end", "payload": {"status": "completed", "duration_seconds": 44.75}},
        {"event": "run_end", "payload": {"status": "failed", "duration_seconds": 120.0}},
    ]
    (run_dir / "trace.jsonl").write_text(
        "\n".join(json.dumps(event) for event in trace_events) + "\n",
        encoding="utf-8",
    )

    metrics = build_benchmark_scoreboard([run_dir]).runs[0]
    assert metrics.end_to_end_wall_seconds == 44.75
    assert metrics.end_to_end_wall_seconds != sum(
        timing.last_completed_latency_seconds or 0.0 for timing in metrics.stage_timings
    )


def test_benchmark_marks_missing_completed_run_end_unknown(tmp_path: Path) -> None:
    run_dir = _write_synthetic_run(
        tmp_path / "runs",
        run_id="incomplete_run",
        repo_name="DM-Code-Agent",
        language="Python",
        commit_sha="e" * 40,
        gate_a_first_pass=0.85,
        degraded=0,
        sync_err_ms=8.0,
    )
    (run_dir / "trace.jsonl").write_text(
        json.dumps({"event": "run_end", "payload": {"status": "failed", "duration_seconds": 90.0}})
        + "\n",
        encoding="utf-8",
    )

    scoreboard = build_benchmark_scoreboard([run_dir])
    assert scoreboard.runs[0].end_to_end_wall_seconds is None
    assert "UNKNOWN" in render_benchmark_markdown(scoreboard)


def test_cli_benchmark_generates_md_and_json_and_handles_missing_run(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    runs_dir = tmp_path / "runs"
    _write_synthetic_run(
        runs_dir,
        run_id="py_run",
        repo_name="DM-Code-Agent",
        language="Python",
        commit_sha="d" * 40,
        gate_a_first_pass=0.75,
        degraded=1,
        sync_err_ms=13.333,
    )
    out_md = tmp_path / "bench.md"
    out_json = tmp_path / "bench.json"

    rc = main(
        [
            "benchmark",
            "--runs-dir",
            str(runs_dir),
            "--run-id",
            "py_run",
            "--out-md",
            str(out_md),
            "--out-json",
            str(out_json),
        ]
    )
    assert rc == 0
    assert "DM-Code-Agent" in capsys.readouterr().out
    assert out_md.exists()
    assert out_json.exists()
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["run_count"] == 1
    assert payload["runs"][0]["repo_name"] == "DM-Code-Agent"

    bad_rc = main(["benchmark", "--runs-dir", str(runs_dir), "--run-id", "does_not_exist"])
    assert bad_rc == 1
    assert "Run workspace not found" in capsys.readouterr().err


def test_benchmark_report_excludes_discarded_resume_attempts_and_renders_cost(
    tmp_path: Path,
) -> None:
    runs_dir = tmp_path / "runs"
    run_dir = _write_synthetic_run(
        runs_dir,
        run_id="resumed_run",
        repo_name="DM-Code-Agent",
        language="Python",
        commit_sha="e" * 40,
        gate_a_first_pass=0.85,
        degraded=0,
        sync_err_ms=8.0,
    )
    # Overwrite trace.jsonl with a failed/discarded S2 attempt + a resumed S2 attempt + S3 attempt
    trace_events = [
        # Discarded attempt 1 of s2_explore_facts (never completed)
        {
            "event": "stage_transition",
            "timestamp": "2026-11-26T12:00:00+00:00",
            "payload": {"stage": "s2_explore_facts", "phase": "started"},
        },
        {
            "event": "tool_call",
            "timestamp": "2026-11-26T12:00:01+00:00",
            "payload": {"stage": "s2_explore_facts", "tool_name": "read_repo_file"},
        },
        {
            "event": "llm_call",
            "timestamp": "2026-11-26T12:00:02+00:00",
            "payload": {
                "stage": "s2_explore_facts",
                "prompt_tokens": 9000,
                "completion_tokens": 1000,
                "cached_tokens": 0,
                "total_tokens": 10000,
                "estimated_cost_usd": 0.05,
            },
        },
        # Completed attempt 2 of s2_explore_facts (later superseded by resume attempt 3)
        {
            "event": "stage_transition",
            "timestamp": "2026-11-26T12:01:00+00:00",
            "payload": {"stage": "s2_explore_facts", "phase": "started"},
        },
        {
            "event": "llm_call",
            "timestamp": "2026-11-26T12:01:02+00:00",
            "payload": {
                "stage": "s2_explore_facts",
                "prompt_tokens": 5000,
                "completion_tokens": 500,
                "cached_tokens": 1000,
                "total_tokens": 5500,
                "estimated_cost_usd": 0.02,
            },
        },
        {
            "event": "stage_transition",
            "timestamp": "2026-11-26T12:01:05+00:00",
            "payload": {"stage": "s2_explore_facts", "phase": "completed"},
        },
        # Final resumed attempt 3 of s2_explore_facts (must be the ONLY S2 window counted)
        {
            "event": "stage_transition",
            "timestamp": "2026-11-26T12:05:00+00:00",
            "payload": {"stage": "s2_explore_facts", "phase": "started"},
        },
        {
            "event": "tool_call",
            "timestamp": "2026-11-26T12:05:01+00:00",
            "payload": {"stage": "s2_explore_facts", "tool_name": "read_repo_file"},
        },
        {
            "event": "tool_call",
            "timestamp": "2026-11-26T12:05:02+00:00",
            "payload": {"stage": "s2_explore_facts", "tool_name": "search_repo_files"},
        },
        {
            "event": "llm_call",
            "timestamp": "2026-11-26T12:05:03+00:00",
            "payload": {
                "stage": "s2_explore_facts",
                "prompt_tokens": 2000,
                "completion_tokens": 400,
                "cached_tokens": 500,
                "total_tokens": 2400,
                "estimated_cost_usd": 0.008,
            },
        },
        {
            "event": "stage_transition",
            "timestamp": "2026-11-26T12:05:06+00:00",
            "payload": {"stage": "s2_explore_facts", "phase": "completed"},
        },
        # s3_plan_script completed window
        {
            "event": "stage_transition",
            "timestamp": "2026-11-26T12:05:06+00:00",
            "payload": {"stage": "s3_plan_script", "phase": "started"},
        },
        {
            "event": "llm_call",
            "timestamp": "2026-11-26T12:05:08+00:00",
            "payload": {
                "stage": "s3_plan_script",
                "prompt_tokens": 1000,
                "completion_tokens": 300,
                "cached_tokens": 200,
                "total_tokens": 1300,
                "estimated_cost_usd": 0.004,
            },
        },
        {
            "event": "stage_transition",
            "timestamp": "2026-11-26T12:05:10+00:00",
            "payload": {"stage": "s3_plan_script", "phase": "completed"},
        },
    ]
    (run_dir / "trace.jsonl").write_text(
        "\n".join(json.dumps(e) for e in trace_events) + "\n",
        encoding="utf-8",
    )

    scoreboard = build_benchmark_scoreboard([run_dir])
    m = scoreboard.runs[0]
    # Effective single-run metrics exclude discarded/superseded attempts
    assert m.tool_call_count == 2
    assert m.llm_prompt_tokens == 3000
    assert m.llm_completion_tokens == 700
    assert m.llm_cached_tokens == 700
    assert m.llm_total_tokens == 3700
    assert m.estimated_llm_cost_usd == pytest.approx(0.012)
    assert m.estimated_total_cost_usd == pytest.approx(0.012)
    # Cumulative audit fields retain all historical calls
    assert m.cumulative_tool_call_count == 3
    assert m.cumulative_llm_total_tokens == 19200
    assert m.cumulative_estimated_llm_cost_usd == pytest.approx(0.082)

    md = render_benchmark_markdown(scoreboard)
    assert "Prompt / Completion / Cached Tokens" in md
    assert "Est. LLM ($)" in md
    assert "Total Cost ($)" in md
    assert "3000/700/700 (3700)" in md
    assert "$0.0120" in md


def test_benchmark_report_renders_vlm_columns_and_skipped(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    run_dir = _write_synthetic_run(
        runs_dir,
        run_id="r_skip",
        repo_name="demo",
        language="Python",
        commit_sha="a" * 40,
        gate_a_first_pass=1.0,
        degraded=0,
        sync_err_ms=2.0,
    )
    ledger_path = run_dir / "artifacts" / "06_gate_ledger.json"
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    ledger["total_gate_b_runs"] = 0
    ledger["quality_summary"]["mean_visual_quality_score"] = None
    ledger["quality_summary"]["mean_narrative_alignment_score"] = None
    ledger_path.write_text(json.dumps(ledger), encoding="utf-8")

    scoreboard = build_benchmark_scoreboard([run_dir])
    md = render_benchmark_markdown(scoreboard)
    assert "Visual (VLM)" in md
    assert "Align (VLM)" in md
    assert "| skipped | skipped |" in md
