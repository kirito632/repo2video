"""Track 2 real-repository E2E benchmark scoreboard generator."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from repo2video.contracts import STAGE_ORDER, ThreeAxisQualitySummary
from repo2video.infra.atomic_io import atomic_write_json, atomic_write_text


class StageTimingMetric(BaseModel):
    """Per-stage wall-clock latency, cache-hit savings, and provenance."""

    stage: str
    last_completed_latency_seconds: float | None = None
    cache_hits: int = 0
    estimated_cache_saved_seconds: float = 0.0
    provider: str | None = None
    model_version: str | None = None
    artifact_sha256: str | None = None


class BenchmarkRunMetrics(BaseModel):
    """Extracted three-axis quality, latency, cache, and cost metrics for one run workspace."""

    run_id: str
    repo_name: str
    primary_language: str
    commit_sha: str
    status: str
    completed_stage_count: int
    video_duration_seconds: float | None = None
    total_frames: int | None = None
    tts_beat_count: int = 0
    tts_provider: str | None = None
    llm_provider: str | None = None
    llm_model: str | None = None
    quality_summary: ThreeAxisQualitySummary | None = None
    total_gate_a_runs: int = 0
    total_gate_b_runs: int = 0
    degraded_scene_ids: list[str] = Field(default_factory=list)
    stage_timings: list[StageTimingMetric] = Field(default_factory=list)
    end_to_end_wall_seconds: float | None = None
    total_cache_hits: int = 0
    estimated_cache_saved_seconds: float = 0.0
    tool_call_count: int = 0
    llm_prompt_tokens: int | None = None
    llm_completion_tokens: int | None = None
    llm_cached_tokens: int | None = None
    llm_total_tokens: int | None = None
    estimated_llm_cost_usd: float | None = None
    estimated_tts_cost_usd: float = 0.0
    estimated_total_cost_usd: float | None = None
    cumulative_tool_call_count: int = 0
    cumulative_llm_total_tokens: int | None = None
    cumulative_estimated_llm_cost_usd: float | None = None
    has_video_mp4: bool = False
    has_showroom_index: bool = False
    artifact_manifest_hashes: dict[str, str] = Field(default_factory=dict)


class BenchmarkScoreboard(BaseModel):
    """Cross-repository Track 2 benchmark comparison scoreboard."""

    schema_version: str = "1.2"
    generated_at: str
    run_count: int
    runs: list[BenchmarkRunMetrics]
    aggregate: dict[str, Any] = Field(default_factory=dict)


def _read_json_if_exists(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    raw = json.loads(path.read_text(encoding="utf-8"))
    return raw if isinstance(raw, dict) else None


def _unwrap_payload(data: dict[str, Any] | None) -> dict[str, Any]:
    if data is None:
        return {}
    payload = data.get("payload")
    if isinstance(payload, dict):
        return payload
    return data


def _parse_iso_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _detect_primary_language(languages: Any) -> str:
    if not isinstance(languages, dict) or not languages:
        return "Unknown"
    non_doc = {
        str(k): int(v)
        for k, v in languages.items()
        if str(k) not in {"Markdown", "JSON", "YAML", "TOML", "Text"} and isinstance(v, int | float)
    }
    source = non_doc if non_doc else {
        str(k): int(v) for k, v in languages.items() if isinstance(v, int | float)
    }
    if not source:
        return "Unknown"
    return max(source.items(), key=lambda item: item[1])[0]


@dataclass
class _StageAttemptAccum:
    started_at: datetime | None = None
    tool_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    total_tokens: int = 0
    saw_prompt_tokens: bool = False
    saw_completion_tokens: bool = False
    saw_cached_tokens: bool = False
    saw_total_tokens: bool = False
    llm_cost_usd: float = 0.0
    saw_llm_cost: bool = False


@dataclass(frozen=True)
class _TraceMetricsSummary:
    latencies: dict[str, float]
    cache_hits: dict[str, int]
    end_to_end_wall_seconds: float | None
    effective_tool_calls: int
    effective_prompt_tokens: int | None
    effective_completion_tokens: int | None
    effective_cached_tokens: int | None
    effective_total_tokens: int | None
    effective_llm_cost_usd: float | None
    cumulative_tool_calls: int
    cumulative_total_tokens: int | None
    cumulative_llm_cost_usd: float | None


def _non_neg_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value >= 0:
        return value
    return None


def _non_neg_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float) and value >= 0:
        return float(value)
    return None


def _parse_trace_metrics(trace_path: Path) -> _TraceMetricsSummary:
    """Parse trace.jsonl using per-stage last completed (started -> completed) windows.

    Avoids double-counting discarded/failed/resumed attempts in effective single-run cost,
    while preserving workspace cumulative totals for audit.
    """
    latencies: dict[str, float] = {}
    cache_hits: dict[str, int] = {}
    active_attempts: dict[str, _StageAttemptAccum] = {}
    last_completed: dict[str, _StageAttemptAccum] = {}
    cumulative_tool_calls = 0
    cumulative_total_tokens = 0
    saw_cumulative_tokens = False
    cumulative_llm_cost_usd = 0.0
    saw_cumulative_cost = False
    active_stage_order: list[str] = []
    end_to_end_wall_seconds: float | None = None

    if not trace_path.exists():
        return _TraceMetricsSummary(
            latencies=latencies,
            cache_hits=cache_hits,
            end_to_end_wall_seconds=None,
            effective_tool_calls=0,
            effective_prompt_tokens=None,
            effective_completion_tokens=None,
            effective_cached_tokens=None,
            effective_total_tokens=None,
            effective_llm_cost_usd=None,
            cumulative_tool_calls=0,
            cumulative_total_tokens=None,
            cumulative_llm_cost_usd=None,
        )

    def _resolve_active_stage(payload_stage: Any) -> str | None:
        if isinstance(payload_stage, str) and payload_stage in active_attempts:
            return payload_stage
        if active_stage_order:
            for candidate in reversed(active_stage_order):
                if candidate in active_attempts:
                    return candidate
        return None

    for line in trace_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(rec, dict):
            continue
        event = rec.get("event")
        payload = rec.get("payload")
        if not isinstance(payload, dict):
            continue

        if event == "run_end":
            if payload.get("status") == "completed":
                end_to_end_wall_seconds = _non_neg_float(payload.get("duration_seconds"))
            continue

        if event == "stage_transition":
            stage = payload.get("stage")
            phase = payload.get("phase")
            ts = _parse_iso_timestamp(rec.get("timestamp"))
            if not isinstance(stage, str):
                continue
            if phase == "started":
                active_attempts[stage] = _StageAttemptAccum(started_at=ts)
                if stage in active_stage_order:
                    active_stage_order.remove(stage)
                active_stage_order.append(stage)
            elif phase == "completed":
                accum = active_attempts.pop(stage, None)
                if stage in active_stage_order:
                    active_stage_order.remove(stage)
                if accum is not None:
                    if ts is not None and accum.started_at is not None:
                        delta = max(0.0, (ts - accum.started_at).total_seconds())
                        latencies[stage] = round(delta, 3)
                    last_completed[stage] = accum
            elif phase == "cache_hit":
                cache_hits[stage] = cache_hits.get(stage, 0) + 1
        elif event == "tool_call":
            cumulative_tool_calls += 1
            stage_key = _resolve_active_stage(payload.get("stage"))
            if stage_key is not None:
                active_attempts[stage_key].tool_calls += 1
        elif event == "llm_call":
            prompt_tok = _non_neg_int(payload.get("prompt_tokens"))
            comp_tok = _non_neg_int(payload.get("completion_tokens"))
            cached_tok = _non_neg_int(payload.get("cached_tokens"))
            total_tok = _non_neg_int(payload.get("total_tokens"))
            if total_tok is None and prompt_tok is not None and comp_tok is not None:
                total_tok = prompt_tok + comp_tok
            cost_usd = _non_neg_float(payload.get("estimated_cost_usd"))

            if total_tok is not None:
                cumulative_total_tokens += total_tok
                saw_cumulative_tokens = True
            if cost_usd is not None:
                cumulative_llm_cost_usd += cost_usd
                saw_cumulative_cost = True

            stage_key = _resolve_active_stage(payload.get("stage"))
            if stage_key is not None:
                accum = active_attempts[stage_key]
                if prompt_tok is not None:
                    accum.prompt_tokens += prompt_tok
                    accum.saw_prompt_tokens = True
                if comp_tok is not None:
                    accum.completion_tokens += comp_tok
                    accum.saw_completion_tokens = True
                if cached_tok is not None:
                    accum.cached_tokens += cached_tok
                    accum.saw_cached_tokens = True
                if total_tok is not None:
                    accum.total_tokens += total_tok
                    accum.saw_total_tokens = True
                if cost_usd is not None:
                    accum.llm_cost_usd += cost_usd
                    accum.saw_llm_cost = True

    if last_completed:
        effective_tool_calls = sum(a.tool_calls for a in last_completed.values())
        eff_prompt = (
            sum(a.prompt_tokens for a in last_completed.values())
            if any(a.saw_prompt_tokens for a in last_completed.values())
            else None
        )
        eff_comp = (
            sum(a.completion_tokens for a in last_completed.values())
            if any(a.saw_completion_tokens for a in last_completed.values())
            else None
        )
        eff_cached = (
            sum(a.cached_tokens for a in last_completed.values())
            if any(a.saw_cached_tokens for a in last_completed.values())
            else None
        )
        eff_total = (
            sum(a.total_tokens for a in last_completed.values())
            if any(a.saw_total_tokens for a in last_completed.values())
            else None
        )
        eff_cost = (
            round(sum(a.llm_cost_usd for a in last_completed.values()), 5)
            if any(a.saw_llm_cost for a in last_completed.values())
            else None
        )
    else:
        effective_tool_calls = cumulative_tool_calls
        eff_prompt = None
        eff_comp = None
        eff_cached = None
        eff_total = cumulative_total_tokens if saw_cumulative_tokens else None
        eff_cost = round(cumulative_llm_cost_usd, 5) if saw_cumulative_cost else None

    return _TraceMetricsSummary(
        latencies=latencies,
        cache_hits=cache_hits,
        end_to_end_wall_seconds=end_to_end_wall_seconds,
        effective_tool_calls=effective_tool_calls,
        effective_prompt_tokens=eff_prompt,
        effective_completion_tokens=eff_comp,
        effective_cached_tokens=eff_cached,
        effective_total_tokens=eff_total,
        effective_llm_cost_usd=eff_cost,
        cumulative_tool_calls=cumulative_tool_calls,
        cumulative_total_tokens=cumulative_total_tokens if saw_cumulative_tokens else None,
        cumulative_llm_cost_usd=round(cumulative_llm_cost_usd, 5) if saw_cumulative_cost else None,
    )


def _estimate_tts_cost_usd(
    tts_provider: str | None,
    script_payload: dict[str, Any],
) -> float:
    if tts_provider != "openai":
        return 0.0
    total_chars = 0
    scenes = script_payload.get("scenes")
    if isinstance(scenes, list):
        for scene in scenes:
            if not isinstance(scene, dict):
                continue
            beats = scene.get("beats")
            if not isinstance(beats, list):
                continue
            for beat in beats:
                if isinstance(beat, dict) and isinstance(beat.get("spoken_text"), str):
                    total_chars += len(beat["spoken_text"])
    # OpenAI TTS standard tier: $15 per 1M characters ($0.015 / 1k chars)
    return round((total_chars / 1_000_000.0) * 15.0, 5)


def extract_run_metrics(run_dir: Path) -> BenchmarkRunMetrics:
    """Extract Track 2 benchmark metrics from a single run workspace directory."""
    run_state = _read_json_if_exists(run_dir / "run_state.json")
    if run_state is None:
        raise FileNotFoundError(f"Missing run_state.json in run workspace: {run_dir}")

    run_id = str(run_state.get("run_id") or run_dir.name)
    status = str(run_state.get("status") or "unknown")
    completed_stages_raw = run_state.get("completed_stages")
    completed_stage_count = len(completed_stages_raw) if isinstance(completed_stages_raw, list) else 0

    manifest_raw = _read_json_if_exists(run_dir / "artifact_manifest.json") or {}
    manifest_entries = manifest_raw.get("entries")
    entries_map: dict[str, dict[str, Any]] = (
        {str(k): v for k, v in manifest_entries.items() if isinstance(v, dict)}
        if isinstance(manifest_entries, dict)
        else {}
    )

    repo_payload = _unwrap_payload(_read_json_if_exists(run_dir / "artifacts" / "01_repo_manifest.json"))
    script_payload = _unwrap_payload(_read_json_if_exists(run_dir / "artifacts" / "03_beat_script.json"))
    timeline_payload = _unwrap_payload(_read_json_if_exists(run_dir / "artifacts" / "04_timeline.json"))
    ledger_raw = _read_json_if_exists(run_dir / "artifacts" / "06_gate_ledger.json") or {}

    repo_name = str(repo_payload.get("repo_name") or run_id)
    primary_language = _detect_primary_language(repo_payload.get("languages_by_file_count"))
    commit_sha = str(repo_payload.get("commit_sha") or "")

    video_duration_seconds: float | None = None
    if isinstance(timeline_payload.get("total_duration_seconds"), int | float):
        video_duration_seconds = round(float(timeline_payload["total_duration_seconds"]), 2)
    total_frames = (
        int(timeline_payload["total_duration_in_frames"])
        if isinstance(timeline_payload.get("total_duration_in_frames"), int)
        else None
    )
    segments_meta = timeline_payload.get("segments_meta")
    tts_beat_count = len(segments_meta) if isinstance(segments_meta, list) else 0

    quality_summary: ThreeAxisQualitySummary | None = None
    if isinstance(ledger_raw.get("quality_summary"), dict):
        quality_summary = ThreeAxisQualitySummary.model_validate(ledger_raw["quality_summary"])

    total_gate_a_runs = int(ledger_raw.get("total_gate_a_runs") or 0)
    total_gate_b_runs = int(ledger_raw.get("total_gate_b_runs") or 0)
    degraded_raw = ledger_raw.get("degraded_scene_ids")
    degraded_scene_ids = (
        [str(s) for s in degraded_raw] if isinstance(degraded_raw, list) else []
    )

    trace_metrics = _parse_trace_metrics(run_dir / "trace.jsonl")
    latencies = trace_metrics.latencies
    cache_hits = trace_metrics.cache_hits

    stage_timings: list[StageTimingMetric] = []
    artifact_manifest_hashes: dict[str, str] = {}
    llm_provider: str | None = None
    llm_model: str | None = None
    tts_provider: str | None = None

    for stage in STAGE_ORDER:
        entry = entries_map.get(stage)
        fp = entry.get("fingerprint") if isinstance(entry, dict) else None
        provider = fp.get("provider") if isinstance(fp, dict) and isinstance(fp.get("provider"), str) else None
        model_ver = (
            fp.get("model_version")
            if isinstance(fp, dict) and isinstance(fp.get("model_version"), str)
            else None
        )
        sha = entry.get("sha256") if isinstance(entry, dict) and isinstance(entry.get("sha256"), str) else None
        if sha:
            artifact_manifest_hashes[stage] = sha
        if stage in {"s2_explore_facts", "s3_plan_script", "s5_compile_dsl"} and provider and llm_provider is None:
            llm_provider = provider
            llm_model = model_ver
        if stage == "s4_synth_timeline" and provider:
            tts_provider = provider

        latency = latencies.get(stage)
        hits = cache_hits.get(stage, 0)
        saved = round(hits * latency, 3) if latency is not None else 0.0
        stage_timings.append(
            StageTimingMetric(
                stage=stage,
                last_completed_latency_seconds=latency,
                cache_hits=hits,
                estimated_cache_saved_seconds=saved,
                provider=provider,
                model_version=model_ver,
                artifact_sha256=sha,
            )
        )

    total_cache_hits = sum(t.cache_hits for t in stage_timings)
    estimated_cache_saved_seconds = round(
        sum(t.estimated_cache_saved_seconds for t in stage_timings), 3
    )

    tts_cost = _estimate_tts_cost_usd(tts_provider, script_payload)
    total_cost = (
        round(trace_metrics.effective_llm_cost_usd + tts_cost, 5)
        if trace_metrics.effective_llm_cost_usd is not None
        else None
    )

    return BenchmarkRunMetrics(
        run_id=run_id,
        repo_name=repo_name,
        primary_language=primary_language,
        commit_sha=commit_sha,
        status=status,
        completed_stage_count=completed_stage_count,
        video_duration_seconds=video_duration_seconds,
        total_frames=total_frames,
        tts_beat_count=tts_beat_count,
        tts_provider=tts_provider,
        llm_provider=llm_provider,
        llm_model=llm_model,
        quality_summary=quality_summary,
        total_gate_a_runs=total_gate_a_runs,
        total_gate_b_runs=total_gate_b_runs,
        degraded_scene_ids=degraded_scene_ids,
        stage_timings=stage_timings,
        end_to_end_wall_seconds=trace_metrics.end_to_end_wall_seconds,
        total_cache_hits=total_cache_hits,
        estimated_cache_saved_seconds=estimated_cache_saved_seconds,
        tool_call_count=trace_metrics.effective_tool_calls,
        llm_prompt_tokens=trace_metrics.effective_prompt_tokens,
        llm_completion_tokens=trace_metrics.effective_completion_tokens,
        llm_cached_tokens=trace_metrics.effective_cached_tokens,
        llm_total_tokens=trace_metrics.effective_total_tokens,
        estimated_llm_cost_usd=trace_metrics.effective_llm_cost_usd,
        estimated_tts_cost_usd=tts_cost,
        estimated_total_cost_usd=total_cost,
        cumulative_tool_call_count=trace_metrics.cumulative_tool_calls,
        cumulative_llm_total_tokens=trace_metrics.cumulative_total_tokens,
        cumulative_estimated_llm_cost_usd=trace_metrics.cumulative_llm_cost_usd,
        has_video_mp4=(run_dir / "dist" / "video.mp4").exists(),
        has_showroom_index=(run_dir / "dist" / "showroom" / "index.html").exists(),
        artifact_manifest_hashes=artifact_manifest_hashes,
    )


def discover_run_dirs(
    runs_dir: Path,
    run_ids: Sequence[str] | None = None,
) -> list[Path]:
    """Resolve explicit run IDs or auto-discover run directories under `runs_dir`."""
    if run_ids:
        dirs: list[Path] = []
        for rid in run_ids:
            candidate = runs_dir / rid
            if not (candidate / "run_state.json").exists():
                raise FileNotFoundError(f"Run workspace not found or missing run_state.json: {candidate}")
            dirs.append(candidate)
        return dirs

    if not runs_dir.exists() or not runs_dir.is_dir():
        raise FileNotFoundError(f"Runs directory not found: {runs_dir}")

    discovered = sorted(
        p for p in runs_dir.iterdir() if p.is_dir() and (p / "run_state.json").exists()
    )
    if not discovered:
        raise FileNotFoundError(f"No run workspaces containing run_state.json found in: {runs_dir}")
    return discovered


def build_benchmark_scoreboard(run_dirs: Sequence[Path]) -> BenchmarkScoreboard:
    """Build a multi-repository Track 2 benchmark scoreboard from run workspaces."""
    if not run_dirs:
        raise ValueError("At least one run workspace directory is required.")

    runs = [extract_run_metrics(Path(d)) for d in run_dirs]
    summaries = [r.quality_summary for r in runs if r.quality_summary is not None]

    aggregate: dict[str, Any] = {
        "completed_runs": sum(1 for r in runs if r.status == "completed"),
        "languages": sorted({r.primary_language for r in runs}),
        "total_cache_hits": sum(r.total_cache_hits for r in runs),
        "total_estimated_cache_saved_seconds": round(
            sum(r.estimated_cache_saved_seconds for r in runs), 3
        ),
        "mean_citation_coverage": (
            round(sum(s.fact_citation_coverage_ratio for s in summaries) / len(summaries), 4)
            if summaries
            else None
        ),
        "mean_entity_coverage": (
            round(sum(s.deterministic_entity_coverage_ratio for s in summaries) / len(summaries), 4)
            if summaries
            else None
        ),
        "mean_gate_a_first_pass_rate": (
            round(sum(s.gate_a_first_pass_rate for s in summaries) / len(summaries), 4)
            if summaries
            else None
        ),
        "max_audio_sync_error_ms": (
            round(max(s.max_audio_sync_error_ms for s in summaries), 3) if summaries else None
        ),
    }

    return BenchmarkScoreboard(
        generated_at=datetime.now(UTC).isoformat(),
        run_count=len(runs),
        runs=runs,
        aggregate=aggregate,
    )


def _fmt_opt(value: float | int | None, suffix: str = "") -> str:
    if value is None:
        return "n/a"
    return f"{value}{suffix}"


def _fmt_usd_opt(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"${value:.4f}"


def _fmt_tokens_breakdown(run: BenchmarkRunMetrics) -> str:
    if run.llm_total_tokens is None:
        return "n/a"
    if (
        run.llm_prompt_tokens is not None
        and run.llm_completion_tokens is not None
    ):
        cached = run.llm_cached_tokens or 0
        return f"{run.llm_prompt_tokens}/{run.llm_completion_tokens}/{cached} ({run.llm_total_tokens})"
    return str(run.llm_total_tokens)


def render_benchmark_markdown(scoreboard: BenchmarkScoreboard) -> str:
    """Render a Track 2 benchmark scoreboard into GitHub-flavored Markdown tables."""
    lines: list[str] = [
        "# repo2video Track 2 Real-Repository Benchmark Report",
        "",
        f"- Generated at: `{scoreboard.generated_at}`",
        f"- Runs evaluated: `{scoreboard.run_count}` ({', '.join(scoreboard.aggregate.get('languages', []))})",
        "",
        "## 1. Three-Axis Quality Scoreboard",
        "",
        "| Run ID | Repo | Lang | Status | Video (s) | Verified / Claimed | Citation Cov | Entity Cov | Sync Err (ms) | Gate A 1st Pass | Visual (VLM) | Align (VLM) | Gate A/B Runs | Degraded |",
        "|---|---|---|---|---:|---|---:|---:|---:|---:|---:|---:|---|---:|",
    ]

    for r in scoreboard.runs:
        q = r.quality_summary
        ver_claimed = f"{q.verified_fact_count}/{q.author_claimed_fact_count}" if q else "n/a"
        cit = f"{q.fact_citation_coverage_ratio:.2%}" if q else "n/a"
        ent = f"{q.deterministic_entity_coverage_ratio:.2%}" if q else "n/a"
        sync = f"{q.max_audio_sync_error_ms:.3f}" if q else "n/a"
        g1 = f"{q.gate_a_first_pass_rate:.1%}" if q else "n/a"
        vis = (
            f"{q.mean_visual_quality_score:.2f}"
            if (q and q.mean_visual_quality_score is not None)
            else ("skipped" if q else "n/a")
        )
        aln = (
            f"{q.mean_narrative_alignment_score:.2f}"
            if (q and q.mean_narrative_alignment_score is not None)
            else ("skipped" if q else "n/a")
        )
        deg = str(q.degraded_scene_count) if q else str(len(r.degraded_scene_ids))
        lines.append(
            f"| `{r.run_id}` | {r.repo_name} | {r.primary_language} | `{r.status}` | "
            f"{_fmt_opt(r.video_duration_seconds)} | {ver_claimed} | {cit} | {ent} | "
            f"{sync} | {g1} | {vis} | {aln} | {r.total_gate_a_runs}/{r.total_gate_b_runs} | {deg} |"
        )

    lines.extend(
        [
            "",
            "## 2. Stage Timing, End-to-End Wall Time, Cache Savings & Cost",
            "",
            "| Run ID | LLM Model | TTS | S1 (s) | S2 (s) | S3 (s) | S4 (s) | S5 (s) | S6 (s) | S7 (s) | E2E Wall (s) | Cache Hits | Est. Saved (s) | Tool Calls | Prompt / Completion / Cached Tokens | Est. LLM ($) | Est. TTS ($) | Total Cost ($) |",
            "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|",
        ]
    )

    for r in scoreboard.runs:
        tmap = {t.stage: t.last_completed_latency_seconds for t in r.stage_timings}
        stage_cols = " | ".join(_fmt_opt(tmap.get(s)) for s in STAGE_ORDER)
        lines.append(
            f"| `{r.run_id}` | `{r.llm_model or 'n/a'}` | `{r.tts_provider or 'n/a'}` | "
            f"{stage_cols} | {_fmt_opt(r.end_to_end_wall_seconds) if r.end_to_end_wall_seconds is not None else 'UNKNOWN'} | {r.total_cache_hits} | "
            f"{r.estimated_cache_saved_seconds:.2f} | {r.tool_call_count} | "
            f"{_fmt_tokens_breakdown(r)} | {_fmt_usd_opt(r.estimated_llm_cost_usd)} | "
            f"${r.estimated_tts_cost_usd:.4f} | {_fmt_usd_opt(r.estimated_total_cost_usd)} |"
        )

    lines.extend(
        [
            "",
            "## 3. Reproducible Run Manifests",
            "",
            "| Run ID | Commit SHA | MP4 | Showroom | S7 Render Bundle SHA-256 |",
            "|---|---|---|---|---|",
        ]
    )
    for r in scoreboard.runs:
        commit_short = r.commit_sha[:12] if r.commit_sha else "n/a"
        s7_sha = r.artifact_manifest_hashes.get("s7_render_bundle", "")
        s7_short = s7_sha[:16] if s7_sha else "n/a"
        lines.append(
            f"| `{r.run_id}` | `{commit_short}` | {'yes' if r.has_video_mp4 else 'no'} | "
            f"{'yes' if r.has_showroom_index else 'no'} | `{s7_short}` |"
        )

    lines.append("")
    return "\n".join(lines)


def write_benchmark_report(
    scoreboard: BenchmarkScoreboard,
    *,
    md_path: Path | None = None,
    json_path: Path | None = None,
) -> str:
    """Render Markdown and optionally write Markdown and/or JSON reports atomically."""
    markdown = render_benchmark_markdown(scoreboard)
    if md_path is not None:
        atomic_write_text(md_path, markdown)
    if json_path is not None:
        atomic_write_json(json_path, scoreboard.model_dump(mode="json"))
    return markdown
