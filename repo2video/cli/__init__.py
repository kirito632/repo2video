"""Command-line interface entry point for repo2video."""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from repo2video import __version__
from repo2video.contracts import STAGE_ORDER, StageId
from repo2video.infra.llm import LLMClientProtocol, create_llm_client
from repo2video.infra.repo_tools import build_repo_overview
from repo2video.orchestrator import OrchestratorStateMachine, RunWorkspace
from repo2video.tts import EdgeTTSProvider, MockSineTTSProvider, OpenAITTSProvider, TTSProvider


def _make_run_id(target_input: str) -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    slug = Path(target_input.rstrip("/\\")).name.removesuffix(".git") or "repo"
    safe_slug = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in slug)[:24]
    return f"{stamp}_{safe_slug}_{uuid.uuid4().hex[:6]}"


def _build_llm_from_args(provider: str, model: str) -> LLMClientProtocol:
    load_dotenv()
    norm = provider.strip().lower()
    if norm == "openai":
        key = os.environ.get("OPENAI_API_KEY", "")
        return create_llm_client("openai", key, model=model, base_url=os.environ.get("OPENAI_BASE_URL", ""))
    if norm == "gemini":
        key = os.environ.get("GEMINI_API_KEY", "") or os.environ.get("GOOGLE_API_KEY", "")
        return create_llm_client("gemini", key, model=model)
    if norm in {"claude", "anthropic"}:
        key = os.environ.get("ANTHROPIC_API_KEY", "")
        return create_llm_client("claude", key, model=model)
    raise ValueError(f"Unsupported --llm provider: {provider!r}")


def _build_tts_from_args(provider: str, voice: str, speed: float) -> TTSProvider:
    load_dotenv()
    norm = provider.strip().lower()
    if norm == "mock":
        return MockSineTTSProvider(voice=voice or "mock-zh-neural", speed=speed)
    if norm == "edge":
        return EdgeTTSProvider(voice=voice or "zh-CN-YunxiNeural", speed=speed)
    if norm == "openai":
        key = os.environ.get("OPENAI_API_KEY", "")
        return OpenAITTSProvider(key, voice=voice or "onyx", speed=speed)
    raise ValueError(f"Unsupported --tts provider: {provider!r}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="repo2video",
        description="Auditable repository-to-video compiler powered by Remotion and Dual-Gate verification.",
    )
    parser.add_argument("--version", action="version", version=f"repo2video {__version__}")
    subparsers = parser.add_subparsers(dest="command")

    inspect_parser = subparsers.add_parser(
        "inspect-repo",
        help="Run deterministic read-only structural scan on a local repository.",
    )
    inspect_parser.add_argument("repo_path", help="Local path to target repository.")

    build_parser_cmd = subparsers.add_parser(
        "build",
        help="Run the resumable compiler pipeline on a GitHub URL or local repository path.",
    )
    build_parser_cmd.add_argument("target", help="GitHub HTTPS URL or local repository path.")
    build_parser_cmd.add_argument("--runs-dir", default="runs", help="Root directory for run workspaces.")
    build_parser_cmd.add_argument("--run-id", default="", help="Optional explicit run_id.")
    build_parser_cmd.add_argument(
        "--until-stage",
        choices=STAGE_ORDER,
        default="s4_synth_timeline",
        help="Stop after completing this stage.",
    )
    build_parser_cmd.add_argument("--llm", default="openai", help="LLM provider: openai | gemini | claude.")
    build_parser_cmd.add_argument("--model", default="", help="Override LLM model name.")
    build_parser_cmd.add_argument("--tts", default="edge", help="TTS provider: mock | edge | openai.")
    build_parser_cmd.add_argument("--voice", default="", help="Override TTS voice.")
    build_parser_cmd.add_argument("--speed", type=float, default=1.0, help="TTS speed multiplier.")

    resume_parser = subparsers.add_parser(
        "resume",
        help="Resume an existing run workspace, optionally invalidating from a specific stage.",
    )
    resume_parser.add_argument("run_id", help="Existing run_id under --runs-dir.")
    resume_parser.add_argument("--runs-dir", default="runs", help="Root directory for run workspaces.")
    resume_parser.add_argument("--from-stage", choices=STAGE_ORDER, default=None)
    resume_parser.add_argument("--until-stage", choices=STAGE_ORDER, default="s4_synth_timeline")
    resume_parser.add_argument("--llm", default="openai")
    resume_parser.add_argument("--model", default="")
    resume_parser.add_argument("--tts", default="edge")
    resume_parser.add_argument("--voice", default="")
    resume_parser.add_argument("--speed", type=float, default=1.0)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.command == "inspect-repo":
        target = Path(args.repo_path).resolve()
        if not target.exists() or not target.is_dir():
            print(f"Error: repository directory not found: {target}", file=sys.stderr)
            return 1
        overview = build_repo_overview(target)
        print(json.dumps(overview, indent=2, ensure_ascii=False))
        return 0

    if args.command in {"build", "resume"}:
        runs_dir = Path(args.runs_dir).resolve()
        if args.command == "build":
            run_id = args.run_id or _make_run_id(args.target)
            target_input = args.target
            from_stage: StageId | None = None
        else:
            run_id = args.run_id
            from_stage = args.from_stage
            ws_probe = RunWorkspace(runs_dir / run_id, run_id=run_id)
            state, _ = ws_probe.initialize()
            target_input = state.target_input
            if not target_input:
                print(f"Error: run_id {run_id!r} has no target_input in run_state.json.", file=sys.stderr)
                return 1

        workspace = RunWorkspace(runs_dir / run_id, run_id=run_id, target_input=target_input)
        llm = _build_llm_from_args(args.llm, args.model)
        tts = _build_tts_from_args(args.tts, args.voice, args.speed)
        machine = OrchestratorStateMachine(workspace, llm=llm, tts_provider=tts)
        res = machine.run(
            target_input,
            until_stage=args.until_stage,
            from_stage=from_stage,
        )
        print(
            json.dumps(
                {
                    "run_id": res.run_id,
                    "status": res.status,
                    "completed_until": res.completed_until,
                    "total_frames": res.timeline.total_duration_in_frames if res.timeline else None,
                    "max_abs_sync_error_ms": (
                        res.timeline.max_abs_sync_error_ms if res.timeline else None
                    ),
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0

    parser.print_help()
    return 0
