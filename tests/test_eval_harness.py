"""Task 6.1 tests: Track 1 offline deterministic fault-injection eval harness & CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from repo2video.cli import main
from repo2video.evals import OFFLINE_FAULT_CASES, run_offline_fault_evals

EXPECTED_CASE_IDS = {
    "hallucinated_line_range",
    "readme_qps_disguised_as_code",
    "unbacked_technical_scene",
    "missing_expected_visual_entity",
    "dom_card_collision_self_heal",
    "exhausted_retries_safe_fallback",
}


def test_offline_fault_eval_suite_all_pass_zero_api_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(var, raising=False)

    assert {cid for cid, _ in OFFLINE_FAULT_CASES} == EXPECTED_CASE_IDS

    report = run_offline_fault_evals()
    assert report.offline is True
    assert report.total_cases == 6
    assert report.passed_cases == 6
    assert report.failed_cases == 0
    assert report.pass_rate == 1.0
    assert report.all_passed is True
    assert report.total_duration_ms < 30_000.0
    assert {c.case_id for c in report.cases} == EXPECTED_CASE_IDS
    for case in report.cases:
        assert case.passed is True
        assert case.intercepted is True
        assert case.recovered is True
        assert case.error is None


def test_cli_eval_offline_exits_zero_and_writes_report(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for var in ("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(var, raising=False)

    out_path = tmp_path / "eval_report.json"
    exit_code = main(["eval", "--offline", "--out", str(out_path)])
    assert exit_code == 0

    captured = capsys.readouterr()
    stdout_payload = json.loads(captured.out)
    assert stdout_payload["all_passed"] is True
    assert stdout_payload["passed_cases"] == 6
    assert stdout_payload["total_duration_ms"] < 30_000.0

    assert out_path.exists()
    disk_payload = json.loads(out_path.read_text(encoding="utf-8"))
    assert disk_payload == stdout_payload


def test_cli_eval_requires_offline_flag_and_rejects_unknown_case(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["eval"]) == 2
    assert "--offline" in capsys.readouterr().err

    assert main(["eval", "--offline", "--case", "nonexistent_case"]) == 2
    assert "Unknown eval case_id" in capsys.readouterr().err
