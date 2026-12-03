"""Stage 5 (S5_COMPILE_DSL): 注入 Timeline 契约编译强约束分镜 DSL，并执行前置语义实体与非文档聚光灯门禁。"""

from __future__ import annotations

import json
from contextlib import nullcontext
from typing import Any, Literal

from repo2video.contracts import (
    FactStore,
    NarrativeBeatScript,
    StageFingerprint,
    StageWorkspaceProtocol,
    StoryboardDSL,
    TimelineContract,
)
from repo2video.infra.atomic_io import canonical_json_sha256
from repo2video.infra.llm import LLMClientProtocol, LLMError
from repo2video.infra.tracing import TraceWriter

S5_STAGE_VERSION = "1.1"
S5_PROMPT_VERSION = "1.1"

S5_SYSTEM_PROMPT = """You are a technical motion-graphics compiler generating a strictly constrained StoryboardDSL (version "1.1").

STRICT INVARIANTS:
1. Scenes MUST match the exact `scene_id` order and `beat_id` list from TimelineContract. Never invent frame numbers.
2. Allowed `archetype` values: `hero_hook`, `topology_flow`, `code_spotlight`, `split_mechanism`, `outro_summary`.
3. `code_spotlight` and `split_mechanism` MUST cite a `primary_fact_id` whose `evidence_type` is `source_code`, `test_case`, `benchmark`, or `config` (NEVER `documentation`), and EVERY `focus_step`'s `focus_start_line..focus_end_line` MUST stay strictly within that single `primary_fact_id`'s `start_line..end_line` (even if a beat references additional secondary facts in `fact_ids`).
4. `topology_flow` is limited to layered node cards, directed edges, active-node highlights, and edge pulses. Keep it to 3–5 nodes, 2–6 edges, at most 2 nodes per layer, short node labels, and a single concise subtitle. Do not represent numeric queue capacity, overflow warnings, configuration sliders, or other widgets that this renderer does not provide. Use multiple beats to highlight different nodes or edges when the narration describes progression.
5. `split_mechanism` uses two-layer `DiagramSlot`:
   - `container`: `flow` (`LR`/`TB`), `tree` (`root_id`), or `grid` (`12x8` with non-overlapping `grid_box`, each box `row_span >= 2` to prevent text clipping). In `tree` layout, every non-root primitive (`id != root_id`) MUST specify `parent_id` referencing an existing primitive `id` in the same `primitives` list.
   - `primitives`: `service_node`, `queue_track`, `stack_frames`, `data_packet`, `highlight_region`. Keep `DiagramSlot` compact (`<= 5` primitives, concise labels) so every box fits cleanly without DOM overflow.
6. Every technical scene (`topology_flow`, `code_spotlight`, `split_mechanism`) MUST cover ALL `expected_visual_entities` from its script beats inside `represented_entities` or primitive/node IDs. `topology_flow.fact_ids` accepts at most 6 items.
7. Any technical scene > 180 frames with >= 2 beats MUST step across >= 2 distinct `beat_id`s."""


def run_s5_compile_dsl(
    fact_store: FactStore,
    fact_store_sha256: str,
    script: NarrativeBeatScript,
    script_sha256: str,
    timeline: TimelineContract,
    timeline_sha256: str,
    workspace: StageWorkspaceProtocol,
    llm: LLMClientProtocol,
    *,
    trace: TraceWriter | None = None,
    max_correction_turns: int = 4,
    language: Literal["zh", "en"] = "zh",
) -> tuple[StoryboardDSL, str]:
    """编译并校验 `05_storyboard_init.json`，前置拦截缺失语义实体、静态 PPT 与文档冒充源码错误。"""
    fingerprint = StageFingerprint(
        stage_name="s5_compile_dsl",
        stage_version=S5_STAGE_VERSION,
        input_hashes={
            "02_fact_store.json": fact_store_sha256,
            "03_beat_script.json": script_sha256,
            "04_timeline.json": timeline_sha256,
        },
        config_hash=canonical_json_sha256(
            {
                "dsl_version": "1.1",
                "theme": "dark_engineering_v1",
                "max_correction_turns": max_correction_turns,
                "language": language,
                "prompt_version": S5_PROMPT_VERSION,
            }
        ),
        provider=type(llm).__name__,
        model_version=llm.model,
    )

    cached = workspace.try_load_cached_stage(
        "s5_compile_dsl", StoryboardDSL, expected_fingerprint=fingerprint
    )
    if cached is not None:
        dsl, entry = cached
        if trace is not None:
            trace.record_stage_transition(
                stage="s5_compile_dsl",
                phase="cache_hit",
                artifact_path=entry.rel_path,
                artifact_sha256=entry.sha256,
                reused_cache=True,
            )
        return dsl, entry.sha256

    if trace is not None:
        trace.record_stage_transition(stage="s5_compile_dsl", phase="started")

    timeline_summary = [
        {
            "scene_id": st.scene_id,
            "duration_in_frames": st.duration_in_frames,
            "beats": [
                {
                    "beat_id": bt.beat_id,
                    "local_start_frame": bt.local_start_frame,
                    "local_end_frame": bt.local_end_frame,
                    "fact_ids": bt.fact_ids,
                }
                for bt in st.beats
            ],
        }
        for st in timeline.scenes
    ]
    facts_summary = [
        {
            "fact_id": f.fact_id,
            "evidence_type": f.evidence.evidence_type,
            "claim_status": f.claim_status,
            "posix_path": f.evidence.posix_path,
            "start_line": f.evidence.start_line,
            "end_line": f.evidence.end_line,
            "interpretation": f.interpretation,
        }
        for f in fact_store.facts
    ]

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": S5_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"Compile StoryboardDSL for repo `{fact_store.repo_name}` (commit `{fact_store.commit_sha}`, "
                f"verified_fact_count={sum(1 for f in fact_store.facts if f.claim_status == 'verified')}).\n"
                f"Write scene headings, taglines, callouts, and takeaway text in "
                f"{'Simplified Chinese (简体中文)' if language == 'zh' else 'English'} "
                f"(keeping exact code identifiers verbatim).\n\n"
                f"Script:\n{script.model_dump_json(indent=2)}\n\n"
                f"TimelineContract:\n{json.dumps(timeline_summary, indent=2, ensure_ascii=False)}\n\n"
                f"FactStore:\n{json.dumps(facts_summary, indent=2, ensure_ascii=False)}"
            ),
        },
    ]

    last_error: Exception | None = None
    for attempt in range(max_correction_turns + 1):
        candidate_dsl: StoryboardDSL | None = None
        try:
            with trace.llm_stage_scope("s5_compile_dsl") if trace is not None else nullcontext():
                candidate_dsl = llm.respond_structured(messages, StoryboardDSL, temperature=0.2)
            candidate_dsl.validate_against_contracts(fact_store, timeline, script=script)
            entry = workspace.save_stage_artifact(
                "s5_compile_dsl", candidate_dsl, fingerprint=fingerprint
            )
            if trace is not None:
                trace.record_stage_transition(
                    stage="s5_compile_dsl",
                    phase="completed",
                    artifact_path=entry.rel_path,
                    artifact_sha256=entry.sha256,
                    reused_cache=False,
                    detail={"scene_count": len(candidate_dsl.scenes), "attempt": attempt},
                )
            return candidate_dsl, entry.sha256
        except LLMError as exc:
            if "validation failed" not in str(exc).lower():
                raise
            last_error = exc
            if attempt >= max_correction_turns:
                break
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"StoryboardDSL schema validation failed: {exc}\n"
                        "Fix every schema violation (e.g. list max length, tree parent_id references) "
                        "and emit a valid StoryboardDSL."
                    ),
                }
            )
        except ValueError as exc:
            last_error = exc
            if attempt >= max_correction_turns:
                break
            if candidate_dsl is not None:
                messages.append({"role": "assistant", "content": candidate_dsl.model_dump_json()})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"DSL contract validation failed: {exc}\n"
                        "Fix the exact violation (e.g., copy every missing expected_visual_entities string "
                        "verbatim into that scene's represented_entities list) and emit a valid StoryboardDSL."
                    ),
                }
            )

    raise RuntimeError(f"S5_COMPILE_DSL failed contract validation: {last_error}")
