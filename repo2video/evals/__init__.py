"""Deterministic fault-injection evals and real-repo E2E benchmarks."""

from __future__ import annotations

from repo2video.evals.benchmark_report import (
    BenchmarkRunMetrics,
    BenchmarkScoreboard,
    StageTimingMetric,
    build_benchmark_scoreboard,
    discover_run_dirs,
    extract_run_metrics,
    render_benchmark_markdown,
    write_benchmark_report,
)
from repo2video.evals.fault_cases import OFFLINE_FAULT_CASES, FaultCaseOutcome
from repo2video.evals.runner import EvalCaseResult, EvalSuiteReport, run_offline_fault_evals

__all__ = [
    "OFFLINE_FAULT_CASES",
    "BenchmarkRunMetrics",
    "BenchmarkScoreboard",
    "EvalCaseResult",
    "EvalSuiteReport",
    "FaultCaseOutcome",
    "StageTimingMetric",
    "build_benchmark_scoreboard",
    "discover_run_dirs",
    "extract_run_metrics",
    "render_benchmark_markdown",
    "run_offline_fault_evals",
    "write_benchmark_report",
]
