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


def test_s2_mapreduce_sharding_multi_top_dirs_and_src_drilldown(tmp_path: Path) -> None:
    from repo2video.stages.s2_mapreduce import plan_repo_shards

    multi_repo = tmp_path / "multi_top"
    for idx in range(4):
        for folder in ("api", "core", "tests", "docs"):
            p = multi_repo / folder / f"mod_{idx}.py"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(f"# {folder} {idx}\n", encoding="utf-8")

    multi_shards = plan_repo_shards(str(multi_repo))
    assert 2 <= len(multi_shards) <= 4
    multi_scopes = {scope for shard in multi_shards for scope in shard.scope_paths}
    assert {"api", "core", "tests", "docs"}.issubset(multi_scopes)

    src_repo = tmp_path / "src_heavy"
    for sub in ("auth", "router", "storage", "utils"):
        for idx in range(5):
            p = src_repo / "src" / sub / f"f_{idx}.py"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(f"def fn_{idx}():\n    return {idx}\n", encoding="utf-8")
    (src_repo / "README.md").write_text("# Src Heavy\n", encoding="utf-8")

    src_shards = plan_repo_shards(str(src_repo))
    assert 2 <= len(src_shards) <= 4
    src_scopes = {scope for shard in src_shards for scope in shard.scope_paths}
    assert {"src/auth", "src/router", "src/storage", "src/utils"}.issubset(src_scopes)


def test_s2_mapreduce_deterministic_merge_dedup_and_cap_25(tmp_path: Path) -> None:
    from repo2video.contracts import FactDraft, compile_verified_fact
    from repo2video.stages.s2_mapreduce import merge_verified_shard_facts

    repo = tmp_path / "cap_repo"
    (repo / "src").mkdir(parents=True)
    (repo / "docs").mkdir(parents=True)
    lines = "\n".join(f"def fn_{i}() -> int:\n    return {i}" for i in range(1, 35)) + "\n"
    (repo / "src" / "main.py").write_text(lines, encoding="utf-8")
    doc_lines = "\n".join(f"Claim line {i}" for i in range(1, 15)) + "\n"
    (repo / "docs" / "guide.md").write_text(doc_lines, encoding="utf-8")

    candidates = []
    # 10 documentation facts + 22 source_code facts + 1 duplicate source span
    for i in range(1, 11):
        candidates.append(
            compile_verified_fact(
                str(repo),
                FactDraft(
                    fact_id=f"fact_doc_{i:02d}",
                    category="architecture",
                    interpretation=f"Doc note {i}",
                    file_path="docs/guide.md",
                    start_line=i,
                    end_line=i,
                ),
                commit_sha="deadbeef",
            )
        )
    for i in range(1, 23):
        start = (i - 1) * 2 + 1
        candidates.append(
            compile_verified_fact(
                str(repo),
                FactDraft(
                    fact_id=f"fact_src_{i:02d}",
                    category="core_mechanism",
                    interpretation=f"Function fn_{i}",
                    file_path="src/main.py",
                    start_line=start,
                    end_line=start + 1,
                ),
                commit_sha="deadbeef",
            )
        )
    # Duplicate span for fn_1
    candidates.append(
        compile_verified_fact(
            str(repo),
            FactDraft(
                fact_id="fact_dup_01",
                category="core_mechanism",
                interpretation="Duplicate span",
                file_path="src/main.py",
                start_line=1,
                end_line=2,
            ),
            commit_sha="deadbeef",
        )
    )

    merged = merge_verified_shard_facts(candidates)
    assert len(merged) == 25
    assert [f.fact_id for f in merged] == [f"fact_{i:02d}" for i in range(1, 26)]
    # All 22 source_code facts precede documentation facts
    source_count = sum(1 for f in merged if f.evidence.evidence_type == "source_code")
    assert source_count == 22
    assert merged[0].evidence.evidence_type == "source_code"
    assert merged[-1].evidence.evidence_type == "documentation"


def test_s2_mapreduce_partial_failure_tolerance_auto_threshold_and_trace_tree(
    tmp_path: Path,
) -> None:
    import json

    from repo2video.cli import build_parser
    from repo2video.infra.llm import emit_llm_usage
    from repo2video.infra.llm.base import LLMUsage

    parser = build_parser()
    parsed = parser.parse_args(["build", ".", "--s2-mode", "mapreduce"])
    assert parsed.s2_mode == "mapreduce"

    repo = tmp_path / "large_repo"
    # Create >= 60 files across 4 subdirectories under src/ so s2_mode="auto" triggers mapreduce
    for sub in ("alpha", "beta", "gamma", "delta"):
        sub_dir = repo / "src" / sub
        sub_dir.mkdir(parents=True)
        for idx in range(15):
            (sub_dir / f"mod_{idx:02d}.py").write_text(
                f"def {sub}_{idx}(v: int) -> int:\n    return v + {idx}\n",
                encoding="utf-8",
            )

    ws = RunWorkspace(tmp_path / "runs" / "s2_mr", run_id="s2_mr", target_input=str(repo))
    manifest, manifest_sha = run_s1_ingest(str(repo), ws)
    assert manifest.scanned_file_count >= 60

    class _ShardRoutingLLM(ScriptedLLMClient):
        def __init__(self) -> None:
            super().__init__(model="offline-mr-model")

        def respond_with_tools(
            self,
            messages: Any,
            tools: Any,
            *,
            temperature: float = 0.2,
        ) -> LLMResponse:
            _ = (tools, temperature)
            user_text = str(messages[1]["content"])
            marker = "Shard assignment:\n"
            assignment = json.loads(user_text.split(marker, 1)[1])
            shard_id = str(assignment["shard_id"])
            if shard_id == "shard_1":
                raise RuntimeError("Simulated shard_1 transient LLM failure")
            sample_files: list[str] = list(assignment["sample_files"])
            drafts = [
                {
                    "fact_id": f"fact_{shard_id}_{i}",
                    "category": "core_mechanism",
                    "interpretation": f"Verified function in {sample_files[i]}.",
                    "file_path": sample_files[i],
                    "start_line": 1,
                    "end_line": 2,
                }
                for i in range(min(2, len(sample_files)))
            ]
            emit_llm_usage(
                LLMUsage(
                    call_kind="llm",
                    model=self.model,
                    prompt_tokens=100,
                    completion_tokens=40,
                    total_tokens=140,
                )
            )
            return LLMResponse(
                tool_calls=[
                    ToolCall(
                        id=f"tc_{shard_id}",
                        name="submit_subagent_facts",
                        arguments={
                            "module_summary": f"{shard_id} implements core handlers",
                            "drafts": drafts,
                        },
                    )
                ]
            )

    llm = _ShardRoutingLLM()
    with TraceWriter(ws.trace_path, run_id=ws.run_id) as trace:
        trace.start_run(str(repo))
        fact_store, sha = run_s2_explore_facts(
            manifest,
            manifest_sha,
            ws,
            llm,
            trace=trace,
            s2_mode="auto",
        )
        trace.finish_run(status="completed", duration_seconds=0.1, summary={})

    assert len(sha) == 64
    assert len(fact_store.facts) >= 4

    entries = load_session_entries(ws.trace_path)
    mr_started = [e for e in entries if e["event"] == "s2_mapreduce_started"]
    assert len(mr_started) == 1
    mr_id = mr_started[0]["id"]

    shard_started = [e for e in entries if e["event"] == "s2_shard_started"]
    assert 2 <= len(shard_started) <= 4
    assert all(e["parent_id"] == mr_id for e in shard_started)

    shard_failed = [e for e in entries if e["event"] == "s2_shard_failed"]
    assert len(shard_failed) == 1
    assert shard_failed[0]["parent_id"] == mr_id

    shard_ids = {e["id"] for e in shard_started}
    shard_llm_calls = [
        e for e in entries if e["event"] == "llm_call" and e.get("parent_id") in shard_ids
    ]
    assert len(shard_llm_calls) == len(shard_started) - 1

