"""单元测试：验证 S2_EXPLORE_FACTS 有界只读探索、越界行号打回自愈以及 README 文档降级为 author_claimed。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from repo2video.infra.llm import LLMResponse, ScriptedLLMClient, ToolCall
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
