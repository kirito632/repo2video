"""scripts/ai_verify.py 差分分类、junit 解析与报告渲染的离线确定性单元测试。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from scripts.ai_verify import (
    build_command_specs,
    classify_cases,
    classify_commands,
    parse_junit_xml,
    render_case_diff_markdown,
)


def test_classify_cases_covers_evidence_table() -> None:
    baseline = {
        "mod::pass_pass": "pass",
        "mod::pass_fail": "pass",
        "mod::pass_skip_related": "pass",
        "mod::pass_skip_unrelated": "pass",
        "mod::fail_fail": "fail",
        "mod::fail_skip": "fail",
        "mod::fail_pass": "fail",
        "mod::skip_fail": "skip",
        "mod::skip_pass": "skip",
        "mod::skip_skip_related": "skip",
        "mod::skip_skip_unrelated": "skip",
        "mod::vanished": "pass",
    }
    delivery = {
        "mod::pass_pass": "pass",
        "mod::pass_fail": "fail",
        "mod::pass_skip_related": "skip",
        "mod::pass_skip_unrelated": "skip",
        "mod::fail_fail": "fail",
        "mod::fail_skip": "skip",
        "mod::fail_pass": "pass",
        "mod::skip_fail": "fail",
        "mod::skip_pass": "pass",
        "mod::skip_skip_related": "skip",
        "mod::skip_skip_unrelated": "skip",
        "mod::added_pass": "pass",
        "mod::added_fail": "fail",
        "mod::added_skip": "skip",
    }
    verdicts, ignored = classify_cases(baseline, delivery, related_patterns=["_related"])
    by_id = {v.case_id: v.tag for v in verdicts}

    assert by_id == {
        "mod::pass_pass": "PASS",
        "mod::pass_fail": "REGRESSION",
        "mod::pass_skip_related": "NOT_RUN",
        "mod::pass_skip_unrelated": "REGRESSION",
        "mod::fail_fail": "PRE_EXISTING",
        "mod::fail_skip": "UNKNOWN",
        "mod::fail_pass": "PASS",
        "mod::skip_fail": "REGRESSION",
        "mod::skip_pass": "PASS",
        "mod::skip_skip_related": "NOT_RUN",
        "mod::vanished": "UNKNOWN",
        "mod::added_pass": "PASS",
        "mod::added_fail": "REGRESSION",
        "mod::added_skip": "NOT_RUN",
    }
    assert ignored == 1


def test_classify_commands_detects_missing_baseline_and_shrunk_scope() -> None:
    baseline: dict[str, Any] = {
        "commands": [
            {"key": "ruff", "command": "ruff check .", "returncode": 0, "timed_out": False},
            {"key": "mypy", "command": "mypy .", "returncode": 0, "timed_out": False},
            {
                "key": "pytest",
                "command": "pytest",
                "returncode": 0,
                "timed_out": False,
                "junit_cases": {"t::a": "pass"},
            },
        ]
    }
    delivery: dict[str, Any] = {
        "commands": [
            {"key": "ruff", "command": "ruff check .", "returncode": 1, "timed_out": False},
            {"key": "tsc:pkg", "command": "tsc -p pkg", "returncode": 0, "timed_out": False},
            {
                "key": "pytest",
                "command": "pytest",
                "returncode": 0,
                "timed_out": False,
                "junit_cases": {"t::a": "pass"},
            },
        ]
    }
    cmd_verdicts, _, _ = classify_commands(baseline, delivery)
    by_key = {v.key: v.tag for v in cmd_verdicts}
    assert by_key == {
        "ruff": "REGRESSION",
        "mypy": "UNKNOWN",
        "pytest": "PASS",
        "tsc:pkg": "UNKNOWN",
    }


def test_classify_commands_marks_zero_tests_and_all_skip_as_not_run() -> None:
    baseline: dict[str, Any] = {
        "commands": [
            {
                "key": "pytest",
                "command": "pytest",
                "returncode": 0,
                "timed_out": False,
                "junit_cases": {"t::a": "pass"},
            }
        ]
    }
    delivery_zero: dict[str, Any] = {
        "commands": [
            {"key": "pytest", "command": "pytest", "returncode": 5, "timed_out": False, "junit_cases": {}}
        ]
    }
    cmd_v, _, _ = classify_commands(baseline, delivery_zero)
    assert cmd_v[0].tag == "NOT_RUN"

    delivery_all_skip: dict[str, Any] = {
        "commands": [
            {
                "key": "pytest",
                "command": "pytest",
                "returncode": 0,
                "timed_out": False,
                "junit_cases": {"t::a": "skip"},
            }
        ]
    }
    cmd_v2, _, _ = classify_commands(baseline, delivery_all_skip)
    assert cmd_v2[0].tag == "NOT_RUN"


def test_parse_junit_xml_and_render_report(tmp_path: Path) -> None:
    junit = tmp_path / "junit.xml"
    junit.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        "<testsuite>"
        '<testcase classname="tests.test_x" name="test_ok"/>'
        '<testcase classname="tests.test_x" name="test_bad"><failure message="boom"/></testcase>'
        '<testcase classname="tests.test_x" name="test_err"><error message="err"/></testcase>'
        '<testcase classname="tests.test_x" name="test_sk"><skipped message="no"/></testcase>'
        "</testsuite>",
        encoding="utf-8",
    )
    parsed = parse_junit_xml(junit)
    assert parsed == {
        "tests.test_x::test_ok": "pass",
        "tests.test_x::test_bad": "fail",
        "tests.test_x::test_err": "fail",
        "tests.test_x::test_sk": "skip",
    }

    md = render_case_diff_markdown(
        task_id="20261126-demo",
        scope="smoke",
        baseline_data=None,
        delivery_data={"head": "abc1234", "started_at": "2026-11-26T00:00:00+00:00"},
        cmd_verdicts=[],
        case_verdicts=[],
        ignored_old_skips=0,
    )
    assert "无基线，不能证明无回归" in md


def test_build_command_specs_full_and_smoke() -> None:
    full_specs = build_command_specs(
        scope="full", pytest_targets=[], paths=[], include_contracts=False
    )
    full_keys = [s.key for s in full_specs]
    assert "export_schemas" in full_keys
    assert "pytest" in full_keys
    assert "ruff" in full_keys
    assert "mypy" in full_keys
    assert any(k.startswith("tsc:") for k in full_keys)
    assert "tsx:packages/remotion-studio" in full_keys
    assert "tsx:packages/showroom-web" in full_keys

    smoke_specs = build_command_specs(
        scope="smoke",
        pytest_targets=["tests/test_ai_verify.py"],
        paths=["scripts/ai_verify.py"],
        include_contracts=False,
    )
    assert [s.key for s in smoke_specs] == ["pytest", "ruff", "mypy"]

    contracts_smoke_specs = build_command_specs(
        scope="smoke",
        pytest_targets=["tests/test_ai_verify.py"],
        paths=["scripts/ai_verify.py"],
        include_contracts=True,
    )
    contracts_keys = [s.key for s in contracts_smoke_specs]
    assert "tsx:packages/remotion-studio" in contracts_keys
    assert "tsx:packages/showroom-web" in contracts_keys
