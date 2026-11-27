"""Runner for Track 1 offline deterministic fault-injection evaluation suite."""

from __future__ import annotations

import tempfile
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from repo2video.evals.fault_cases import OFFLINE_FAULT_CASES
from repo2video.infra.atomic_io import atomic_write_json


class EvalCaseResult(BaseModel):
    """Execution result for one offline fault-injection case."""

    case_id: str
    stage: str
    axis: str
    passed: bool
    intercepted: bool
    recovered: bool
    duration_ms: float
    summary: str
    error: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class EvalSuiteReport(BaseModel):
    """Aggregate report returned by `run_offline_fault_evals`."""

    suite: Literal["offline_fault_injection"] = "offline_fault_injection"
    offline: bool = True
    total_cases: int
    passed_cases: int
    failed_cases: int
    pass_rate: float
    all_passed: bool
    total_duration_ms: float
    cases: list[EvalCaseResult]


def run_offline_fault_evals(
    selected_cases: Sequence[str] | None = None,
    *,
    report_path: Path | None = None,
) -> EvalSuiteReport:
    """Execute the offline deterministic fault-injection suite in isolated temp directories."""
    registry = dict(OFFLINE_FAULT_CASES)
    if selected_cases:
        unknown = [cid for cid in selected_cases if cid not in registry]
        if unknown:
            raise ValueError(
                f"Unknown eval case_id(s): {', '.join(unknown)}. "
                f"Available: {', '.join(registry.keys())}"
            )
        targets = [(cid, registry[cid]) for cid in selected_cases]
    else:
        targets = list(OFFLINE_FAULT_CASES)

    suite_start = time.perf_counter()
    results: list[EvalCaseResult] = []

    for case_id, fn in targets:
        case_start = time.perf_counter()
        try:
            with tempfile.TemporaryDirectory(prefix=f"repo2video_eval_{case_id}_") as tmp_dir:
                outcome = fn(Path(tmp_dir))
            duration_ms = round((time.perf_counter() - case_start) * 1000.0, 2)
            passed = bool(outcome.intercepted and outcome.recovered)
            results.append(
                EvalCaseResult(
                    case_id=outcome.case_id,
                    stage=outcome.stage,
                    axis=outcome.axis,
                    passed=passed,
                    intercepted=outcome.intercepted,
                    recovered=outcome.recovered,
                    duration_ms=duration_ms,
                    summary=outcome.summary,
                    error=None if passed else "Fault case did not satisfy intercepted & recovered invariants.",
                    details=outcome.details,
                )
            )
        except Exception as exc:
            duration_ms = round((time.perf_counter() - case_start) * 1000.0, 2)
            results.append(
                EvalCaseResult(
                    case_id=case_id,
                    stage="unknown",
                    axis="unknown",
                    passed=False,
                    intercepted=False,
                    recovered=False,
                    duration_ms=duration_ms,
                    summary="Unhandled exception during fault-injection case.",
                    error=f"{type(exc).__name__}: {exc}",
                )
            )

    total_duration_ms = round((time.perf_counter() - suite_start) * 1000.0, 2)
    passed_cases = sum(1 for r in results if r.passed)
    total_cases = len(results)
    failed_cases = total_cases - passed_cases
    pass_rate = round(passed_cases / total_cases, 4) if total_cases > 0 else 0.0

    report = EvalSuiteReport(
        total_cases=total_cases,
        passed_cases=passed_cases,
        failed_cases=failed_cases,
        pass_rate=pass_rate,
        all_passed=(failed_cases == 0 and total_cases > 0),
        total_duration_ms=total_duration_ms,
        cases=results,
    )

    if report_path is not None:
        atomic_write_json(report_path, report.model_dump(mode="json"))

    return report
