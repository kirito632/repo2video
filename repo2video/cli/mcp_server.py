"""Standard MCP (Model Context Protocol) server for repo2video over stdio."""

from __future__ import annotations

import json
import sys
import uuid
from collections.abc import Callable, Sequence
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

import anyio
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from repo2video.contracts import STAGE_ORDER, StageId
from repo2video.infra.llm import LLMClientProtocol
from repo2video.infra.repo_tools import (
    ALLOWED_GIT_HOSTS,
    RepoAccessError,
    build_repo_overview,
    enforce_repo_safety_quotas,
)
from repo2video.orchestrator import OrchestratorStateMachine, RunWorkspace
from repo2video.stages.s6_verify_repair import GateARunnerProtocol
from repo2video.stages.s7_render_bundle import VideoRendererProtocol
from repo2video.tts import MockSineTTSProvider, TTSProvider

LLMFactory = Callable[[str, str], LLMClientProtocol]
TTSFactory = Callable[[str, str, float, str], TTSProvider]


def _is_allowed_github_url(target: str) -> bool:
    parsed = urlparse(target.strip())
    return (
        parsed.scheme == "https"
        and (parsed.hostname or "").lower() in ALLOWED_GIT_HOSTS
        and bool(parsed.path.strip("/"))
    )


def validate_allowed_local_repo(
    repo_path: str,
    allowed_roots: tuple[Path, ...],
) -> Path:
    """Validate that a local repository path stays inside allowed_roots and passes quotas."""
    raw = repo_path.strip()
    if not raw or "\x00" in raw:
        raise ToolError("Repository path must be a non-empty valid path.")
    candidate = Path(raw)
    if ".." in candidate.parts:
        raise ToolError("Path traversal ('..') is not allowed in repository path.")
    resolved = candidate.resolve()
    if not any(resolved == root or resolved.is_relative_to(root) for root in allowed_roots):
        raise ToolError(
            f"Repository path {resolved} is outside allowed roots: "
            f"{', '.join(str(r) for r in allowed_roots)}"
        )
    if not resolved.exists() or not resolved.is_dir():
        raise ToolError(f"Repository directory not found: {resolved}")
    try:
        enforce_repo_safety_quotas(resolved)
    except RepoAccessError as exc:
        raise ToolError(f"Repository safety check failed: {exc}") from exc
    return resolved


def validate_run_id_path(run_id: str, runs_dir: Path) -> Path:
    """Validate that run_id is a single safe directory name under runs_dir."""
    cleaned = run_id.strip()
    if not cleaned or "\x00" in cleaned:
        raise ToolError("run_id must be a non-empty string.")
    if any(sep in cleaned for sep in ("/", "\\", ":")) or cleaned in {".", ".."} or ".." in cleaned:
        raise ToolError(f"Invalid run_id (path traversal is not allowed): {run_id!r}")
    base = runs_dir.resolve()
    target = (base / cleaned).resolve()
    if target.parent != base:
        raise ToolError(f"Invalid run_id outside runs_dir: {run_id!r}")
    return target


def _make_mcp_run_id(target_input: str) -> str:
    slug = Path(target_input.rstrip("/\\")).name.removesuffix(".git") or "repo"
    safe_slug = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in slug)[:24]
    return f"mcp_{safe_slug}_{uuid.uuid4().hex[:8]}"


def _read_quality_summary(run_root: Path) -> dict[str, Any] | None:
    ledger_path = run_root / "artifacts" / "06_gate_ledger.json"
    if not ledger_path.exists():
        return None
    raw_ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    if isinstance(raw_ledger, dict) and isinstance(raw_ledger.get("quality_summary"), dict):
        return dict(raw_ledger["quality_summary"])
    return None


def create_mcp_server(
    *,
    runs_dir: Path | str = "runs",
    allowed_roots: Sequence[Path | str] | None = None,
    llm_factory: LLMFactory | None = None,
    tts_factory: TTSFactory | None = None,
    gate_a_runner: GateARunnerProtocol | None = None,
    video_renderer: VideoRendererProtocol | None = None,
) -> MCPServer:
    """Build a configured MCPServer exposing repo2video tools with strict path sandboxing."""
    resolved_runs_dir = Path(runs_dir).resolve()
    roots = tuple(
        Path(root).resolve() for root in (allowed_roots if allowed_roots else [Path.cwd()])
    )
    server = MCPServer(
        name="repo2video",
        instructions=(
            "Auditable repository-to-video compiler. Use inspect_repo for read-only structure "
            "analysis, verify_repo_facts for host-verified FactStore extraction, inspect_run "
            "to read workspace artifacts, and build_repo_video to compile MP4 + Showroom."
        ),
    )

    def _resolve_target(target: str) -> str:
        stripped = target.strip()
        if _is_allowed_github_url(stripped):
            return stripped
        return str(validate_allowed_local_repo(stripped, roots))

    def _run_pipeline_sync(
        *,
        target_input: str,
        run_id: str,
        llm_provider: str,
        model: str,
        tts_provider_name: str,
        voice: str,
        speed: float,
        language: Literal["zh", "en"],
        until_stage: StageId,
        max_explore_steps: int,
        skip_gate_b: bool,
        s2_compaction: bool,
    ) -> dict[str, Any]:
        if llm_factory is None:
            raise ToolError("No LLM factory configured for MCP server.")
        run_root = validate_run_id_path(run_id, resolved_runs_dir)
        effective_skip_gate_b = bool(skip_gate_b or llm_provider.strip().lower() == "deepseek")
        with redirect_stdout(sys.stderr):
            resolved_tts = (
                tts_factory(tts_provider_name, voice, speed, language)
                if tts_factory is not None
                else MockSineTTSProvider(
                    voice=voice or ("mock-en-neural" if language == "en" else "mock-zh-neural"),
                    speed=speed,
                )
            )
            llm_client = llm_factory(llm_provider, model)
            workspace = RunWorkspace(run_root, run_id=run_id, target_input=target_input)
            machine = OrchestratorStateMachine(
                workspace,
                llm=llm_client,
                tts_provider=resolved_tts,
                gate_a_runner=gate_a_runner,
                video_renderer=video_renderer,
            )
            res = machine.run(
                target_input,
                until_stage=until_stage,
                max_explore_steps=max_explore_steps,
                skip_gate_b=effective_skip_gate_b,
                language=language,
                s2_compaction=s2_compaction,
                install_signal_handlers=False,
            )

        payload: dict[str, Any] = {
            "run_id": res.run_id,
            "status": res.status,
            "completed_until": res.completed_until,
            "duration_seconds": round(res.duration_seconds, 3),
            "fact_count": len(res.fact_store.facts) if res.fact_store else 0,
            "total_frames": res.timeline.total_duration_in_frames if res.timeline else None,
            "max_abs_sync_error_ms": (
                res.timeline.max_abs_sync_error_ms if res.timeline else None
            ),
            "video_path": str(res.video_path) if res.video_path else None,
            "showroom_index": (
                str(res.showroom_dir / "index.html") if res.showroom_dir else None
            ),
            "quality_summary": _read_quality_summary(run_root),
        }
        if until_stage == "s2_explore_facts" and res.fact_store is not None:
            payload["facts"] = [
                {
                    "fact_id": fact.fact_id,
                    "file_path": fact.evidence.posix_path,
                    "start_line": fact.evidence.start_line,
                    "end_line": fact.evidence.end_line,
                    "evidence_type": fact.evidence.evidence_type,
                    "claim_status": fact.claim_status,
                    "raw_bytes_sha256": fact.evidence.raw_bytes_sha256,
                    "interpretation": fact.interpretation,
                }
                for fact in res.fact_store.facts
            ]
        return payload

    @server.tool(
        name="inspect_repo",
        description="Run deterministic read-only structural scan on an allowed local repository.",
    )
    async def inspect_repo(repo_path: str) -> dict[str, Any]:
        target = validate_allowed_local_repo(repo_path, roots)

        def _scan() -> dict[str, Any]:
            with redirect_stdout(sys.stderr):
                file_count, total_bytes = enforce_repo_safety_quotas(target)
                overview = build_repo_overview(target)
            return {
                "repo_path": str(target),
                "file_count": file_count,
                "total_bytes": total_bytes,
                **overview,
            }

        return await anyio.to_thread.run_sync(_scan)

    @server.tool(
        name="inspect_run",
        description="Inspect an existing run workspace, completed stages, quality summary, and dist paths.",
    )
    async def inspect_run(run_id: str) -> dict[str, Any]:
        run_root = validate_run_id_path(run_id, resolved_runs_dir)

        def _inspect() -> dict[str, Any]:
            if not run_root.exists() or not run_root.is_dir():
                raise ToolError(f"Run workspace not found: {run_root}")
            with redirect_stdout(sys.stderr):
                ws = RunWorkspace(run_root, run_id=run_id)
                state, manifest = ws.initialize()
                quality_summary = _read_quality_summary(run_root)
            video_mp4 = run_root / "dist" / "video.mp4"
            showroom_index = run_root / "dist" / "showroom" / "index.html"
            return {
                "run_id": state.run_id,
                "status": state.status,
                "target_input": state.target_input,
                "completed_stages": [
                    stage for stage in STAGE_ORDER if stage in manifest.entries
                ],
                "quality_summary": quality_summary,
                "dist": {
                    "video_mp4": str(video_mp4) if video_mp4.exists() else None,
                    "showroom_index": str(showroom_index) if showroom_index.exists() else None,
                },
            }

        return await anyio.to_thread.run_sync(_inspect)

    @server.tool(
        name="verify_repo_facts",
        description=(
            "Run S1_INGEST + S2_EXPLORE_FACTS to extract SHA-256 host-verified facts from an "
            "allowed local repository or HTTPS GitHub URL."
        ),
    )
    async def verify_repo_facts(
        target: str,
        llm: str = "openai",
        model: str = "",
        run_id: str = "",
        max_explore_steps: int = 25,
        s2_compaction: bool = True,
    ) -> dict[str, Any]:
        resolved_target = _resolve_target(target)
        effective_run_id = run_id.strip() or _make_mcp_run_id(resolved_target)
        validate_run_id_path(effective_run_id, resolved_runs_dir)
        return await anyio.to_thread.run_sync(
            lambda: _run_pipeline_sync(
                target_input=resolved_target,
                run_id=effective_run_id,
                llm_provider=llm,
                model=model,
                tts_provider_name="mock",
                voice="",
                speed=1.0,
                language="zh",
                until_stage="s2_explore_facts",
                max_explore_steps=max_explore_steps,
                skip_gate_b=True,
                s2_compaction=s2_compaction,
            )
        )

    @server.tool(
        name="build_repo_video",
        description=(
            "Compile an allowed local repository or HTTPS GitHub URL into a 1080p@30fps MP4 "
            "video and static Audit Showroom."
        ),
    )
    async def build_repo_video(
        target: str,
        llm: str = "openai",
        model: str = "",
        tts: str = "edge",
        lang: Literal["zh", "en"] = "zh",
        voice: str = "",
        speed: float = 1.0,
        until_stage: StageId = "s7_render_bundle",
        skip_gate_b: bool = False,
        s2_compaction: bool = True,
        run_id: str = "",
    ) -> dict[str, Any]:
        resolved_target = _resolve_target(target)
        effective_run_id = run_id.strip() or _make_mcp_run_id(resolved_target)
        validate_run_id_path(effective_run_id, resolved_runs_dir)
        return await anyio.to_thread.run_sync(
            lambda: _run_pipeline_sync(
                target_input=resolved_target,
                run_id=effective_run_id,
                llm_provider=llm,
                model=model,
                tts_provider_name=tts,
                voice=voice,
                speed=speed,
                language=lang,
                until_stage=until_stage,
                max_explore_steps=25,
                skip_gate_b=skip_gate_b,
                s2_compaction=s2_compaction,
            )
        )

    return server


def serve_mcp_stdio(
    *,
    runs_dir: Path | str = "runs",
    allowed_roots: Sequence[Path | str] | None = None,
    llm_factory: LLMFactory | None = None,
    tts_factory: TTSFactory | None = None,
) -> int:
    """Start the repo2video MCP server over stdio."""
    server = create_mcp_server(
        runs_dir=runs_dir,
        allowed_roots=allowed_roots,
        llm_factory=llm_factory,
        tts_factory=tts_factory,
    )
    server.run(transport="stdio")
    return 0
