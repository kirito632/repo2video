"""Offline unit tests for repo2video MCP server (`repo2video mcp-serve`)."""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path
from typing import Any

import anyio.to_thread
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from repo2video.cli import build_parser
from repo2video.cli.mcp_server import create_mcp_server
from repo2video.infra.cancellation import GracefulInterruptHandler
from repo2video.infra.llm import LLMResponse, ScriptedLLMClient, ToolCall


def _run_coro(coro: Any) -> Any:
    """Drive an async coroutine synchronously in sandboxed Windows tests."""
    try:
        coro.send(None)
    except StopIteration as exc:
        return exc.value
    raise RuntimeError("Unexpected suspension in synchronous coroutine test driver")


def _make_sample_repo(root: Path, name: str = "sample_repo") -> Path:
    repo = root / name
    (repo / "src").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "core.py").write_bytes(
        b"def dispatch(x: int) -> int:\n"
        b"    if x < 0:\n"
        b"        raise ValueError('neg')\n"
        b"    return x * 2\n"
    )
    (repo / "README.md").write_bytes(b"# Sample\nHandles 10M req/sec.\n")
    return repo


def _make_scripted_fact_llm() -> ScriptedLLMClient:
    batch: dict[str, Any] = {
        "repo_one_liner": "Sample dispatch module with strict input validation.",
        "drafts": [
            {
                "fact_id": "fact_01",
                "category": "architecture",
                "interpretation": "Dispatch doubles non-negative integers.",
                "file_path": "src/core.py",
                "start_line": 1,
                "end_line": 4,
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
        ],
    }
    return ScriptedLLMClient(
        tool_turns=[
            LLMResponse(
                tool_calls=[
                    ToolCall(
                        id="call_submit",
                        name="submit_fact_drafts",
                        arguments=batch,
                    )
                ]
            )
        ]
    )


@pytest.fixture
def inline_anyio_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run anyio.to_thread.run_sync on a real worker thread without requiring socketpair."""

    async def _sync_thread(func: Any, *args: Any) -> Any:
        box: dict[str, Any] = {}

        def _runner() -> None:
            try:
                box["value"] = func(*args)
            except Exception as exc:
                box["error"] = exc

        thread = threading.Thread(target=_runner)
        thread.start()
        thread.join()
        if "error" in box:
            raise box["error"]
        return box.get("value")

    monkeypatch.setattr(anyio.to_thread, "run_sync", _sync_thread)


def test_mcp_cli_parser_accepts_mcp_serve_flags() -> None:
    parser = build_parser()
    args = parser.parse_args(
        ["mcp-serve", "--runs-dir", "custom_runs", "--allowed-root", "D:/repos"]
    )
    assert args.command == "mcp-serve"
    assert args.runs_dir == "custom_runs"
    assert args.allowed_root == ["D:/repos"]


def test_mcp_server_lists_four_standard_tools(tmp_path: Path) -> None:
    server = create_mcp_server(runs_dir=tmp_path / "runs", allowed_roots=[tmp_path])
    tools = _run_coro(server.list_tools())
    names = {tool.name for tool in tools}
    assert names == {
        "inspect_repo",
        "inspect_run",
        "verify_repo_facts",
        "build_repo_video",
    }


def test_mcp_server_enforces_allowed_roots_and_blocks_traversal(
    tmp_path: Path,
    inline_anyio_thread: None,
) -> None:
    allowed_dir = tmp_path / "allowed"
    forbidden_dir = tmp_path / "forbidden"
    repo_ok = _make_sample_repo(allowed_dir, "ok_repo")
    repo_bad = _make_sample_repo(forbidden_dir, "bad_repo")

    server = create_mcp_server(runs_dir=tmp_path / "runs", allowed_roots=[allowed_dir])

    ok_res = _run_coro(server.call_tool("inspect_repo", {"repo_path": str(repo_ok)}))
    assert not ok_res.is_error
    ok_data = json.loads(ok_res.content[0].text)
    assert ok_data["scanned_file_count"] == 2

    with pytest.raises(ToolError, match="outside allowed roots"):
        _run_coro(server.call_tool("inspect_repo", {"repo_path": str(repo_bad)}))

    with pytest.raises(ToolError, match="Path traversal"):
        _run_coro(
            server.call_tool("inspect_repo", {"repo_path": f"{allowed_dir}/../forbidden/bad_repo"})
        )

    with pytest.raises(ToolError, match="path traversal"):
        _run_coro(server.call_tool("inspect_run", {"run_id": "../secret"}))

    with pytest.raises(ToolError, match="path traversal"):
        _run_coro(
            server.call_tool(
                "verify_repo_facts",
                {"target": str(repo_ok), "run_id": "nested/escape"},
            )
        )


def test_mcp_verify_repo_facts_keeps_stdout_clean_and_skips_signal_handlers(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    inline_anyio_thread: None,
) -> None:
    repo = _make_sample_repo(tmp_path)
    runs_dir = tmp_path / "runs"

    signal_installs: list[bool] = []
    monkeypatch.setattr(
        GracefulInterruptHandler,
        "install",
        lambda self: signal_installs.append(True),
    )

    def _noisy_llm_factory(_provider: str, _model: str) -> ScriptedLLMClient:
        print("NOISY_STDOUT_FROM_WORKER")
        return _make_scripted_fact_llm()

    server = create_mcp_server(
        runs_dir=runs_dir,
        allowed_roots=[tmp_path],
        llm_factory=_noisy_llm_factory,
    )

    result = _run_coro(
        server.call_tool(
            "verify_repo_facts",
            {"target": str(repo), "run_id": "mcp_verify_01"},
        )
    )
    assert not result.is_error
    assert signal_installs == []

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "NOISY_STDOUT_FROM_WORKER" in captured.err

    payload = json.loads(result.content[0].text)
    assert payload["run_id"] == "mcp_verify_01"
    assert payload["status"] == "completed"
    assert payload["completed_until"] == "s2_explore_facts"
    assert payload["fact_count"] == 4
    by_id = {item["fact_id"]: item for item in payload["facts"]}
    assert by_id["fact_01"]["claim_status"] == "verified"
    assert len(by_id["fact_01"]["raw_bytes_sha256"]) == 64
    assert by_id["fact_03"]["evidence_type"] == "documentation"
    assert by_id["fact_03"]["claim_status"] == "author_claimed"

    inspect_res = _run_coro(server.call_tool("inspect_run", {"run_id": "mcp_verify_01"}))
    assert not inspect_res.is_error
    inspect_data = json.loads(inspect_res.content[0].text)
    assert inspect_data["completed_stages"] == ["s1_ingest", "s2_explore_facts"]
    assert sys.stdout is not None
