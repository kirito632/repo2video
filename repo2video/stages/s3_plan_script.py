"""Stage 3 (S3_PLAN_SCRIPT): 生成读写分离且附带语义对齐意图锚点的 NarrativeBeatScript。"""

from __future__ import annotations

import json
from contextlib import nullcontext
from typing import Any, Literal

from repo2video.contracts import (
    FactStore,
    NarrativeBeatScript,
    StageFingerprint,
    StageWorkspaceProtocol,
)
from repo2video.infra.atomic_io import canonical_json_sha256
from repo2video.infra.llm import LLMClientProtocol, LLMError
from repo2video.infra.tracing import TraceWriter
from repo2video.tts.normalizer import NORMALIZER_VERSION, normalize_spoken_text

S3_STAGE_VERSION = "1.0"
ScriptLanguage = Literal["zh", "en"]


def build_s3_system_prompt(language: ScriptLanguage = "zh") -> str:
    """Build language-aware S3 system prompt with strict readable-subtitle rules."""
    if language == "en":
        lang_rule = (
            "5. OUTPUT LANGUAGE = ENGLISH: Write `video_title`, every scene `title`, every beat's "
            "`display_text` (on-screen subtitle), and every beat's `spoken_text` (TTS narration) in "
            "natural, fluent English, preserving exact code identifiers verbatim."
        )
        beat_length_rule = "Keep each beat concise: `<= 24` words in `spoken_text`."
        subtitle_example = (
            'Example: display_text="At startup, `edge_storage_recover()` scans flash sequence IDs to rebuild read and write offsets." '
            '(complete readable sentence matching spoken_text).'
        )
    else:
        lang_rule = (
            "5. OUTPUT LANGUAGE = SIMPLIFIED CHINESE (简体中文): Write `video_title`, every scene `title`, "
            "every beat's `display_text` (on-screen subtitle), and every beat's `spoken_text` (TTS narration) "
            "in natural, fluent Simplified Chinese. Keep exact code identifiers, function names, file paths, "
            "and protocol acronyms (e.g., `xQueueOverwrite`, `MQTT`, `QoS1`, `CRC`) verbatim."
        )
        beat_length_rule = "Keep each beat concise: `<= 48` Chinese characters in `spoken_text`."
        subtitle_example = (
            'Example: display_text="启动时，`edge_storage_recover()` 会扫描 Flash 中的序列号并重建读写位置。" '
            "(complete readable Chinese sentence matching spoken_text)."
        )

    return f"""You are a technical video director designing a crisp 50–75 second (5–6 scenes) engineering breakdown script.

STRICT RULES:
1. Structure MUST cover all 4 sections: `hook`, `architecture`, `mechanism_deep_dive`, `summary`.
2. Allowed `planned_archetype` values and EXACT rendering capabilities (NEVER plan visuals outside these templates):
   - `hero_hook`: STATIC title + tagline + badges + 3 pain-point cards (no per-beat animation). MUST have **1 beat**.
   - `topology_flow`: layered node cards + directed arrows with active-node highlight & edge pulse. Use **<= 2 beats**.
   - `code_spotlight`: verbatim source code window (`<= 14` lines) with line-range highlight + side callout. Use **<= 2 beats**.
   - `split_mechanism`: left verbatim code window (`<= 10` lines) + right two-layer `DiagramSlot` (`flow`/`tree`/`grid` container + ONLY 5 schematic primitives: `service_node`, `queue_track`, `stack_frames`, `data_packet`, `highlight_region`, `<= 5` primitives). Use **<= 2 beats**.
   - `outro_summary`: STATIC heading + verified-fact badge + 2–4 takeaway summary cards (no per-beat animation). MUST have **1 beat**.
3. DURATION & VISUAL ALIGNMENT BUDGET:
   - Total video duration target: **50–75 seconds** (~1500–2250 frames). {beat_length_rule}
   - Every `visual_intent` MUST describe ONLY what the scene's chosen archetype can actually render (node highlights, edge pulses, code line focus, schematic diagram cards). NEVER request custom illustrations, toggle switches, cross-out animations, rulers, pixel grids, or cross-beat visual changes inside `hero_hook`/`outro_summary`.
   - Every beat in `topology_flow`, `code_spotlight`, and `split_mechanism` MUST:
     - Bind at least 1 valid `fact_id` from the provided FactStore;
     - Declare `narration_intent`, `visual_intent`, and >= 1 `expected_visual_entities`.
     - Never cite `documentation` facts inside `code_spotlight` or `split_mechanism`.
4. SUBTITLE (`display_text`) vs NARRATION (`spoken_text`) RULE:
   - `display_text` is the on-screen subtitle shown to viewers at the bottom of the video. It MUST be a complete, natural, human-readable sentence that directly matches `spoken_text` in language and meaning, while keeping exact code identifiers verbatim.
   - NEVER write `display_text` as cryptic semicolon-separated shorthand, bullet fragments, or raw code notes (e.g. NEVER write `"edge_storage_recover(); sequence IDs; dirty next slot"`).
   - `spoken_text` is the corresponding natural TTS narration sentence (same language, phrasing symbols/underscores smoothly for speech).
   - {subtitle_example}
{lang_rule}
6. Respect `claim_status`: if a fact is `author_claimed`, frame it honestly as an author claim rather than a verified benchmark."""


S3_SYSTEM_PROMPT = build_s3_system_prompt("zh")


def _normalize_script_beats(script: NarrativeBeatScript) -> NarrativeBeatScript:
    updated_scenes = []
    for scene in script.scenes:
        updated_beats = []
        for beat in scene.beats:
            normalized_spoken = normalize_spoken_text(beat.spoken_text)
            if len(normalized_spoken) < 4:
                normalized_spoken = normalize_spoken_text(beat.display_text)
            updated_beats.append(beat.model_copy(update={"spoken_text": normalized_spoken}))
        updated_scenes.append(scene.model_copy(update={"beats": updated_beats}))
    return script.model_copy(update={"scenes": updated_scenes})


def run_s3_plan_script(
    fact_store: FactStore,
    fact_store_sha256: str,
    workspace: StageWorkspaceProtocol,
    llm: LLMClientProtocol,
    *,
    trace: TraceWriter | None = None,
    max_correction_turns: int = 1,
    language: ScriptLanguage = "zh",
) -> tuple[NarrativeBeatScript, str]:
    """生成并校验证据绑定与口播转写后的 NarrativeBeatScript。"""
    fingerprint = StageFingerprint(
        stage_name="s3_plan_script",
        stage_version=S3_STAGE_VERSION,
        input_hashes={"02_fact_store.json": fact_store_sha256},
        config_hash=canonical_json_sha256(
            {
                "normalizer_version": NORMALIZER_VERSION,
                "max_correction_turns": max_correction_turns,
                "language": language,
                "prompt_version": "1.2",
            }
        ),
        provider=type(llm).__name__,
        model_version=llm.model,
    )

    cached = workspace.try_load_cached_stage(
        "s3_plan_script", NarrativeBeatScript, expected_fingerprint=fingerprint
    )
    if cached is not None:
        script, entry = cached
        if trace is not None:
            trace.record_stage_transition(
                stage="s3_plan_script",
                phase="cache_hit",
                artifact_path=entry.rel_path,
                artifact_sha256=entry.sha256,
                reused_cache=True,
            )
        return script, entry.sha256

    if trace is not None:
        trace.record_stage_transition(stage="s3_plan_script", phase="started")

    facts_summary = [
        {
            "fact_id": f.fact_id,
            "category": f.category,
            "evidence_type": f.evidence.evidence_type,
            "claim_status": f.claim_status,
            "posix_path": f.evidence.posix_path,
            "lines": f"{f.evidence.start_line}-{f.evidence.end_line}",
            "interpretation": f.interpretation,
        }
        for f in fact_store.facts
    ]

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": build_s3_system_prompt(language)},
        {
            "role": "user",
            "content": (
                f"Target output language: {'Simplified Chinese (简体中文)' if language == 'zh' else 'English'}.\n"
                f"Repository: {fact_store.repo_name} — {fact_store.repo_one_liner}\n"
                f"Verified FactStore:\n{json.dumps(facts_summary, indent=2, ensure_ascii=False)}"
            ),
        },
    ]

    last_error: Exception | None = None
    for attempt in range(max_correction_turns + 1):
        candidate_script: NarrativeBeatScript | None = None
        try:
            with trace.llm_stage_scope("s3_plan_script") if trace is not None else nullcontext():
                candidate_script = llm.respond_structured(
                    messages, NarrativeBeatScript, temperature=0.3
                )
            candidate_script = _normalize_script_beats(candidate_script)
            candidate_script.validate_against_fact_store(fact_store)
            entry = workspace.save_stage_artifact(
                "s3_plan_script", candidate_script, fingerprint=fingerprint
            )
            if trace is not None:
                trace.record_stage_transition(
                    stage="s3_plan_script",
                    phase="completed",
                    artifact_path=entry.rel_path,
                    artifact_sha256=entry.sha256,
                    reused_cache=False,
                    detail={"scene_count": len(candidate_script.scenes), "attempt": attempt},
                )
            return candidate_script, entry.sha256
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
                        f"Schema validation error: {exc}. "
                        "Return ONLY a valid NarrativeBeatScript JSON object with no extra wrapper fields."
                    ),
                }
            )
        except ValueError as exc:
            last_error = exc
            if attempt >= max_correction_turns:
                break
            if candidate_script is not None:
                messages.append({"role": "assistant", "content": candidate_script.model_dump_json()})
            messages.append(
                {
                    "role": "user",
                    "content": f"Validation error: {exc}. Fix the invalid fact_id references and regenerate.",
                }
            )

    raise RuntimeError(f"S3_PLAN_SCRIPT failed validation: {last_error}")
