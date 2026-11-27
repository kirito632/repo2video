"""单元测试：验证 S2_EXPLORE_FACTS 有界只读探索、越界行号打回自愈以及 README 文档降级为 author_claimed。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from repo2video.infra.llm import LLMResponse, ScriptedLLMClient, ToolCall
from repo2video.infra.tracing import TraceWriter, load_session_entries
from repo2video.orchestrator import RunWorkspace
from repo2video.stages.s1_ingest import run_s1_ingest
from repo2video.stages.s2_explore_facts import run_s2_explore_facts


def _make_sample_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "sample_proj"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "core.py").write_bytes(
        b"def dispatch(x: int) -> int:\n"
        b"    if x < 0:\n"
        b"        raise ValueError('neg')\n"
        b"    return x * 2\n"
    )
    (repo / "README.md").write_bytes(b"# Sample\nHandles 10M req/sec.\n")
    return repo


def test_s2_rejects_hallucinated_line_numbers_then_recovers(tmp_path: Path) -> None:
    repo = _make_sample_repo(tmp_path)
    ws = RunWorkspace(tmp_path / "runs" / "s2_rec", run_id="s2_rec", target_input=str(repo))
    manifest, manifest_sha = run_s1_ingest(str(repo), ws)

    bad_drafts: list[dict[str, Any]] = [
        {
            "fact_id": "fact_01",
            "category": "architecture",
            "interpretation": "Dispatch doubles non-negative integers.",
            "file_path": "src/core.py",
            "start_line": 1,
            "end_line": 99,  # 越界行号！
        },
        {
            "fact_id": "fact_02",
            "category": "reliability_safety",
            "interpretation": "Negative inputs raise ValueError.",
            "file_path": "src/core.py",
            "start_line": 2,
            "end_line": 3,
        },
        {
            "fact_id": "fact_03",
            "category": "performance_eval",
            "interpretation": "README claims 10M req/sec.",
            "proposed_evidence_type": "source_code",
            "file_path": "README.md",
            "start_line": 1,
            "end_line": 2,
        },
        {
            "fact_id": "fact_04",
            "category": "core_mechanism",
            "interpretation": "Returns doubled integer value.",
            "file_path": "src/core.py",
            "start_line": 4,
            "end_line": 4,
        },
    ]

    bad_batch: dict[str, Any] = {
        "repo_one_liner": "Fast sample project with safe dispatch.",
        "drafts": bad_drafts,
    }

    good_batch: dict[str, Any] = {
        "repo_one_liner": "Fast sample project with safe dispatch.",
        "drafts": [
            {**bad_drafts[0], "end_line": 4},
            *bad_drafts[1:],
        ],
    }

    client = ScriptedLLMClient(
        tool_turns=[
            LLMResponse(
                tool_calls=[
                    ToolCall(
                        id="t1",
                        name="read_repo_file",
                        arguments={"relative_path": "src/core.py", "line_start": 1, "line_end": 10},
                    )
                ]
            ),
            LLMResponse(tool_calls=[ToolCall(id="t2", name="submit_fact_drafts", arguments=bad_batch)]),
            LLMResponse(tool_calls=[ToolCall(id="t3", name="submit_fact_drafts", arguments=good_batch)]),
        ]
    )

    fact_store, sha = run_s2_explore_facts(manifest, manifest_sha, ws, client)
    assert len(sha) == 64
    by_id = fact_store.fact_map()
    assert by_id["fact_01"].claim_status == "verified"
    assert by_id["fact_01"].evidence.evidence_type == "source_code"
    assert by_id["fact_03"].evidence.evidence_type == "documentation"
    assert by_id["fact_03"].claim_status == "author_claimed"


def test_s2_fails_when_correction_budget_exhausted(tmp_path: Path) -> None:
    repo = _make_sample_repo(tmp_path)
    ws = RunWorkspace(tmp_path / "runs" / "s2_fail", run_id="s2_fail", target_input=str(repo))
    manifest, manifest_sha = run_s1_ingest(str(repo), ws)

    bad_batch = {
        "repo_one_liner": "Fast sample project with safe dispatch.",
        "drafts": [
            {
                "fact_id": f"fact_0{i}",
                "category": "architecture",
                "interpretation": "Cites missing file.",
                "file_path": "src/missing.py",
                "start_line": 1,
                "end_line": 2,
            }
            for i in range(1, 5)
        ],
    }

    client = ScriptedLLMClient(
        tool_turns=[
            LLMResponse(tool_calls=[ToolCall(id="t1", name="submit_fact_drafts", arguments=bad_batch)]),
            LLMResponse(tool_calls=[ToolCall(id="t2", name="submit_fact_drafts", arguments=bad_batch)]),
        ]
    )

    with pytest.raises(RuntimeError, match="failed host citation verification"):
        run_s2_explore_facts(manifest, manifest_sha, ws, client, max_correction_turns=1)


class _CapturingScriptedLLM(ScriptedLLMClient):
    """Records deep snapshots of message histories seen on each tool turn."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.message_snapshots: list[list[dict[str, Any]]] = []

    def respond_with_tools(self, messages: Any, tools: Any, *, temperature: float = 0.2) -> LLMResponse:
        self.message_snapshots.append([dict(m) for m in messages])
        return super().respond_with_tools(messages, tools, temperature=temperature)


def test_s2_context_compaction_dedup_masking_anchors_and_no_deadlock(tmp_path: Path) -> None:
    repo = tmp_path / "compaction_proj"
    (repo / "src").mkdir(parents=True)
    # Build a realistic multi-symbol file large enough to trigger soft compaction
    engine_lines = [
        "class PipelineEngine:",
        "    def __init__(self, workers: int) -> None:",
        "        self.workers = workers",
        *[f"        # padding comment line {i:02d} " + ("x" * 60) for i in range(1, 20)],
        "    def run_stage(self, name: str) -> bool:",
        "        return bool(name)",
        "def helper_verify(payload: bytes) -> str:",
        "    return payload.decode('utf-8')",
    ]
    (repo / "src" / "engine.py").write_bytes(("\n".join(engine_lines) + "\n").encode("utf-8"))
    (repo / "src" / "other.py").write_bytes(
        ("\n".join([f"def util_{i}() -> int:\n    return {i}  # " + ("y" * 50) for i in range(1, 15)]) + "\n").encode("utf-8")
    )
    (repo / "README.md").write_bytes(b"# Compaction Proj\nFast pipeline.\n")

    ws = RunWorkspace(tmp_path / "runs" / "s2_compact", run_id="s2_compact", target_input=str(repo))
    manifest, manifest_sha = run_s1_ingest(str(repo), ws)

    valid_drafts: list[dict[str, Any]] = [
        {
            "fact_id": "fact_01",
            "category": "architecture",
            "interpretation": "PipelineEngine stores worker count on init.",
            "file_path": "src/engine.py",
            "start_line": 1,
            "end_line": 3,
        },
        {
            "fact_id": "fact_02",
            "category": "core_mechanism",
            "interpretation": "run_stage returns truthiness of stage name.",
            "file_path": "src/engine.py",
            "start_line": 23,
            "end_line": 24,
        },
        {
            "fact_id": "fact_03",
            "category": "reliability_safety",
            "interpretation": "helper_verify decodes UTF-8 payloads.",
            "file_path": "src/engine.py",
            "start_line": 25,
            "end_line": 26,
        },
        {
            "fact_id": "fact_04",
            "category": "performance_eval",
            "interpretation": "README describes fast pipeline.",
            "file_path": "README.md",
            "start_line": 1,
            "end_line": 2,
        },
    ]
    valid_batch: dict[str, Any] = {
        "repo_one_liner": "Pipeline engine with deterministic stage runner.",
        "drafts": valid_drafts,
    }

    bad_batch: dict[str, Any] = {
        "repo_one_liner": valid_batch["repo_one_liner"],
        "drafts": [
            {**valid_drafts[0], "end_line": 60},  # valid span <= 80, exceeds 26-line file -> host compile_errors
            *valid_drafts[1:],
        ],
    }

    client = _CapturingScriptedLLM(
        tool_turns=[
            # Step 1: read src/engine.py lines 1..26
            LLMResponse(
                tool_calls=[
                    ToolCall(
                        id="c1",
                        name="read_repo_file",
                        arguments={"relative_path": "src/engine.py", "line_start": 1, "line_end": 26},
                    )
                ]
            ),
            # Step 2: duplicate read of src/engine.py:1..10 while still unmasked -> must be intercepted!
            LLMResponse(
                tool_calls=[
                    ToolCall(
                        id="c2",
                        name="read_repo_file",
                        arguments={"relative_path": "src/engine.py", "line_start": 1, "line_end": 10},
                    )
                ]
            ),
            # Step 3: read src/other.py to push total chars past soft threshold and trigger masking of step 1
            LLMResponse(
                tool_calls=[
                    ToolCall(
                        id="c3",
                        name="read_repo_file",
                        arguments={"relative_path": "src/other.py", "line_start": 1, "line_end": 30},
                    )
                ]
            ),
            # Step 4: re-read src/engine.py AFTER step 1 was masked -> MUST NOT deadlock (allowed through!)
            LLMResponse(
                tool_calls=[
                    ToolCall(
                        id="c4",
                        name="read_repo_file",
                        arguments={"relative_path": "src/engine.py", "line_start": 1, "line_end": 26},
                    )
                ]
            ),
            # Step 5: submit invalid citation -> host rejects & enables correction bypass
            LLMResponse(tool_calls=[ToolCall(id="c5", name="submit_fact_drafts", arguments=bad_batch)]),
            # Step 6: immediately re-read src/engine.py even though step 4 is unmasked -> allowed by correction bypass!
            LLMResponse(
                tool_calls=[
                    ToolCall(
                        id="c6",
                        name="read_repo_file",
                        arguments={"relative_path": "src/engine.py", "line_start": 1, "line_end": 26},
                    )
                ]
            ),
            # Step 7: submit valid batch
            LLMResponse(tool_calls=[ToolCall(id="c7", name="submit_fact_drafts", arguments=valid_batch)]),
        ]
    )

    with TraceWriter(ws.trace_path, run_id=ws.run_id) as trace:
        trace.start_run(str(repo))
        fact_store, sha = run_s2_explore_facts(
            manifest,
            manifest_sha,
            ws,
            client,
            trace=trace,
            enable_compaction=True,
            compaction_keep_recent_turns=1,
            compaction_soft_char_threshold=1500,
            compaction_hard_char_threshold=40_000,
        )

    assert len(sha) == 64
    assert len(fact_store.facts) == 4
    assert fact_store.fact_map()["fact_01"].claim_status == "verified"

    # 1) Step 2 duplicate read was intercepted before Step 3
    step3_tool_msgs = [m for m in client.message_snapshots[2] if m.get("role") == "tool"]
    assert "Already present in full at step 1" in step3_tool_msgs[1]["content"]

    # 2) Step 1 observation was compacted with <untrusted_repo_data> fence and symbol@L anchors
    step4_tool_msgs = [m for m in client.message_snapshots[3] if m.get("role") == "tool"]
    compacted_msg = step4_tool_msgs[0]["content"]
    assert '<untrusted_repo_data source_tool="read_repo_file">' in compacted_msg
    assert "[COMPACTED step=1 tool=read_repo_file" in compacted_msg
    assert "PipelineEngine@L1" in compacted_msg
    assert "run_stage@L23" in compacted_msg
    assert "helper_verify@L25" in compacted_msg

    # 3) Step 4 re-read after masking returned full source lines (not blocked!)
    step5_tool_msgs = [m for m in client.message_snapshots[4] if m.get("role") == "tool"]
    assert "     1 | class PipelineEngine:" in step5_tool_msgs[-1]["content"]

    # 4) Step 6 re-read after host citation rejection returned full source lines (not blocked!)
    step7_tool_msgs = [m for m in client.message_snapshots[6] if m.get("role") == "tool"]
    assert "     1 | class PipelineEngine:" in step7_tool_msgs[-1]["content"]

    # 5) trace.jsonl recorded context_compaction event with positive reduction
    entries = load_session_entries(ws.trace_path)
    compaction_events = [e for e in entries if e["event"] == "context_compaction"]
    assert len(compaction_events) >= 1
    assert compaction_events[0]["payload"]["masked_count"] >= 1
    assert compaction_events[0]["payload"]["chars_after"] < compaction_events[0]["payload"]["chars_before"]
    assert compaction_events[0]["payload"]["dedup_hits"] >= 1

    # 6) Fingerprint separates enable_compaction=True vs False (cache miss on toggle)
    client_no_compact = ScriptedLLMClient(
        tool_turns=[LLMResponse(tool_calls=[ToolCall(id="n1", name="submit_fact_drafts", arguments=valid_batch)])]
    )
    fact_store_nc, _ = run_s2_explore_facts(
        manifest,
        manifest_sha,
        ws,
        client_no_compact,
        enable_compaction=False,
    )
    assert len(client_no_compact.recorded_calls) == 1
    assert len(fact_store_nc.facts) == 4
