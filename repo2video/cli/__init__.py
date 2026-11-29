"""Command-line interface entry point for repo2video."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import uuid
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from repo2video import __version__
from repo2video.cli.mcp_server import serve_mcp_stdio
from repo2video.contracts import STAGE_ORDER, StageId
from repo2video.evals import (
    build_benchmark_scoreboard,
    discover_run_dirs,
    run_offline_fault_evals,
    write_benchmark_report,
)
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
    if norm == "deepseek":
        key = os.environ.get("DEEPSEEK_API_KEY", "") or os.environ.get("OPENAI_API_KEY", "")
        base_url = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
        return create_llm_client("openai", key, model=model or "deepseek-chat", base_url=base_url)
    if norm == "gemini":
        key = os.environ.get("GEMINI_API_KEY", "") or os.environ.get("GOOGLE_API_KEY", "")
        return create_llm_client("gemini", key, model=model)
    if norm in {"claude", "anthropic"}:
        key = os.environ.get("ANTHROPIC_API_KEY", "")
        return create_llm_client("claude", key, model=model)
    raise ValueError(f"Unsupported --llm provider: {provider!r}")


_PROVIDER_ENV_SPECS: dict[str, tuple[str, str | None, str | None]] = {
    "gemini": ("GEMINI_API_KEY", None, None),
    "deepseek": ("DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
    "openai": ("OPENAI_API_KEY", "OPENAI_BASE_URL", ""),
    "claude": ("ANTHROPIC_API_KEY", None, None),
}


def upsert_env_file(env_path: Path, updates: dict[str, str]) -> None:
    """Update or append KEY=VALUE entries in a local .env file without clobbering unrelated lines."""
    existing_lines: list[str] = []
    if env_path.exists():
        existing_lines = env_path.read_text(encoding="utf-8").splitlines()

    remaining = dict(updates)
    new_lines: list[str] = []
    for line in existing_lines:
        stripped = line.strip()
        matched_key: str | None = None
        if stripped and not stripped.startswith("#") and "=" in stripped:
            candidate = stripped.split("=", 1)[0].strip()
            if candidate in remaining:
                matched_key = candidate
        if matched_key is not None:
            new_lines.append(f"{matched_key}={remaining.pop(matched_key)}")
        else:
            new_lines.append(line)

    for key, value in remaining.items():
        new_lines.append(f"{key}={value}")

    env_path.parent.mkdir(parents=True, exist_ok=True)
    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def run_init_env(
    env_path: Path,
    *,
    provider: str = "",
    input_fn: Callable[[str], str] = input,
    secret_fn: Callable[[str], str] = getpass.getpass,
) -> int:
    """Interactive wizard that creates or updates the local .env file with hidden API key input."""
    chosen = provider.strip().lower()
    if not chosen:
        print("Select LLM provider [gemini / deepseek / openai / claude] (default: gemini):")
        chosen = input_fn("> ").strip().lower() or "gemini"
    if chosen not in _PROVIDER_ENV_SPECS:
        print(
            f"Error: unsupported provider {chosen!r}. Choose from: gemini, deepseek, openai, claude.",
            file=sys.stderr,
        )
        return 1

    key_var, url_var, default_url = _PROVIDER_ENV_SPECS[chosen]
    api_key = secret_fn(f"Enter {key_var} (input hidden): ").strip()
    if not api_key:
        print(f"Error: {key_var} cannot be empty.", file=sys.stderr)
        return 1

    updates: dict[str, str] = {key_var: api_key}
    if url_var is not None:
        prompt_hint = f" (default: {default_url or 'provider default'})"
        entered_url = input_fn(f"Optional {url_var}{prompt_hint}: ").strip()
        final_url = entered_url or (default_url or "")
        if final_url:
            updates[url_var] = final_url

    upsert_env_file(env_path, updates)
    print(f"Saved {', '.join(updates.keys())} to {env_path}")
    return 0


def _build_tts_from_args(
    provider: str,
    voice: str,
    speed: float,
    *,
    language: str = "zh",
) -> TTSProvider:
    load_dotenv()
    norm = provider.strip().lower()
    is_en = language.strip().lower() == "en"
    if norm == "mock":
        default_mock = "mock-en-neural" if is_en else "mock-zh-neural"
        return MockSineTTSProvider(voice=voice or default_mock, speed=speed)
    if norm == "edge":
        default_edge = "en-US-AndrewNeural" if is_en else "zh-CN-YunxiNeural"
        return EdgeTTSProvider(voice=voice or default_edge, speed=speed)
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

    init_env_parser = subparsers.add_parser(
        "init-env",
        help="Interactively configure API keys in local .env file (hidden input).",
    )
    init_env_parser.add_argument(
        "--provider",
        choices=("gemini", "deepseek", "openai", "claude"),
        default="",
        help="Optional provider to skip the selection prompt.",
    )
    init_env_parser.add_argument(
        "--env-file",
        default=".env",
        help="Target .env path (default: .env in current working directory).",
    )

    inspect_parser = subparsers.add_parser(
        "inspect-repo",
        help="Run deterministic read-only structural scan on a local repository.",
    )
    inspect_parser.add_argument("repo_path", help="Local path to target repository.")

    inspect_run_parser = subparsers.add_parser(
        "inspect",
        help="Inspect an existing run workspace, cached stages, quality summary, and dist artifacts.",
    )
    inspect_run_parser.add_argument("run_id", help="Existing run_id under --runs-dir.")
    inspect_run_parser.add_argument(
        "--runs-dir", default="runs", help="Root directory for run workspaces."
    )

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
        default="s7_render_bundle",
        help="Stop after completing this stage.",
    )
    build_parser_cmd.add_argument(
        "--llm", default="openai", help="LLM provider: openai | deepseek | gemini | claude."
    )
    build_parser_cmd.add_argument("--model", default="", help="Override LLM model name.")
    build_parser_cmd.add_argument(
        "--skip-gate-b",
        action="store_true",
        help="Skip Gate B multimodal VLM review (auto-enabled for text-only --llm deepseek).",
    )
    build_parser_cmd.add_argument(
        "--no-s2-compaction",
        action="store_true",
        help="Disable S2 context compaction (for A/B ablation or debugging).",
    )
    build_parser_cmd.add_argument(
        "--s2-mode",
        choices=("auto", "single", "mapreduce"),
        default="auto",
        help="S2 exploration strategy: auto (>=60 files uses mapreduce) | single | mapreduce.",
    )
    build_parser_cmd.add_argument("--tts", default="edge", help="TTS provider: mock | edge | openai.")
    build_parser_cmd.add_argument(
        "--lang",
        choices=("zh", "en"),
        default="zh",
        help="Output language for narration, subtitles, and scene copy: zh | en (default: zh).",
    )
    build_parser_cmd.add_argument("--voice", default="", help="Override TTS voice.")
    build_parser_cmd.add_argument("--speed", type=float, default=1.0, help="TTS speed multiplier.")

    resume_parser = subparsers.add_parser(
        "resume",
        help="Resume an existing run workspace, optionally invalidating from a specific stage.",
    )
    resume_parser.add_argument("run_id", help="Existing run_id under --runs-dir.")
    resume_parser.add_argument("--runs-dir", default="runs", help="Root directory for run workspaces.")
    resume_parser.add_argument("--from-stage", choices=STAGE_ORDER, default=None)
    resume_parser.add_argument("--until-stage", choices=STAGE_ORDER, default="s7_render_bundle")
    resume_parser.add_argument("--llm", default="openai")
    resume_parser.add_argument("--model", default="")
    resume_parser.add_argument(
        "--skip-gate-b",
        action="store_true",
        help="Skip Gate B multimodal VLM review (auto-enabled for text-only --llm deepseek).",
    )
    resume_parser.add_argument(
        "--no-s2-compaction",
        action="store_true",
        help="Disable S2 context compaction (for A/B ablation or debugging).",
    )
    resume_parser.add_argument(
        "--s2-mode",
        choices=("auto", "single", "mapreduce"),
        default="auto",
        help="S2 exploration strategy: auto (>=60 files uses mapreduce) | single | mapreduce.",
    )
    resume_parser.add_argument("--tts", default="edge")
    resume_parser.add_argument(
        "--lang",
        choices=("zh", "en"),
        default="zh",
        help="Output language for narration, subtitles, and scene copy: zh | en (default: zh).",
    )
    resume_parser.add_argument("--voice", default="")
    resume_parser.add_argument("--speed", type=float, default=1.0)

    eval_parser = subparsers.add_parser(
        "eval",
        help="Run deterministic Track 1 fault-injection evaluation suite.",
    )
    eval_parser.add_argument(
        "--offline",
        action="store_true",
        help="Run zero-API-key, zero-network offline fault-injection suite.",
    )
    eval_parser.add_argument(
        "--case",
        action="append",
        default=[],
        help="Optional fault case_id filter (repeatable).",
    )
    eval_parser.add_argument(
        "--out",
        default="",
        help="Optional path to write JSON evaluation report.",
    )

    benchmark_parser = subparsers.add_parser(
        "benchmark",
        help="Generate Track 2 real-repository E2E benchmark scoreboard (Markdown & JSON).",
    )
    benchmark_parser.add_argument(
        "--runs-dir",
        default="runs",
        help="Root directory containing completed run workspaces.",
    )
    benchmark_parser.add_argument(
        "--run-id",
        action="append",
        default=[],
        help="Specific run_id to include (repeatable; defaults to all runs under --runs-dir).",
    )
    benchmark_parser.add_argument(
        "--out-md",
        default="",
        help="Optional path to write Markdown benchmark scoreboard.",
    )
    benchmark_parser.add_argument(
        "--out-json",
        default="",
        help="Optional path to write JSON benchmark scoreboard.",
    )

    mcp_parser = subparsers.add_parser(
        "mcp-serve",
        help="Start a standard stdio MCP server exposing repo2video tools.",
    )
    mcp_parser.add_argument(
        "--runs-dir",
        default="runs",
        help="Root directory for run workspaces.",
    )
    mcp_parser.add_argument(
        "--allowed-root",
        action="append",
        default=[],
        help="Allowed local root directory for repository paths (repeatable; defaults to cwd).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.command == "init-env":
        return run_init_env(Path(args.env_file).resolve(), provider=args.provider)

    if args.command == "eval":
        if not args.offline:
            print(
                "Error: specify --offline to run Track 1 deterministic fault-injection evals.",
                file=sys.stderr,
            )
            return 2
        report_path = Path(args.out).resolve() if args.out else None
        try:
            report = run_offline_fault_evals(
                selected_cases=args.case or None,
                report_path=report_path,
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(report.model_dump(mode="json"), indent=2, ensure_ascii=False))
        return 0 if report.all_passed else 1

    if args.command == "benchmark":
        runs_dir = Path(args.runs_dir).resolve()
        try:
            run_dirs = discover_run_dirs(runs_dir, args.run_id or None)
            scoreboard = build_benchmark_scoreboard(run_dirs)
        except (FileNotFoundError, ValueError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        md_path = Path(args.out_md).resolve() if args.out_md else None
        json_path = Path(args.out_json).resolve() if args.out_json else None
        markdown = write_benchmark_report(scoreboard, md_path=md_path, json_path=json_path)
        print(markdown)
        return 0

    if args.command == "inspect-repo":
        target = Path(args.repo_path).resolve()
        if not target.exists() or not target.is_dir():
            print(f"Error: repository directory not found: {target}", file=sys.stderr)
            return 1
        overview = build_repo_overview(target)
        print(json.dumps(overview, indent=2, ensure_ascii=False))
        return 0

    if args.command == "inspect":
        runs_dir = Path(args.runs_dir).resolve()
        run_root = runs_dir / args.run_id
        if not run_root.exists() or not run_root.is_dir():
            print(f"Error: run workspace not found: {run_root}", file=sys.stderr)
            return 1
        ws = RunWorkspace(run_root, run_id=args.run_id)
        state, manifest = ws.initialize()
        ledger_path = run_root / "artifacts" / "06_gate_ledger.json"
        quality_summary: dict[str, object] | None = None
        if ledger_path.exists():
            raw_ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            if isinstance(raw_ledger, dict) and isinstance(raw_ledger.get("quality_summary"), dict):
                quality_summary = raw_ledger["quality_summary"]
        video_mp4 = run_root / "dist" / "video.mp4"
        showroom_index = run_root / "dist" / "showroom" / "index.html"
        print(
            json.dumps(
                {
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
                },
                indent=2,
                ensure_ascii=False,
            )
        )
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
        tts = _build_tts_from_args(args.tts, args.voice, args.speed, language=args.lang)
        resolved_model = (args.model or "").strip().lower()
        is_text_only_deepseek = args.llm.strip().lower() == "deepseek" and resolved_model in {
            "",
            "deepseek-chat",
            "deepseek-reasoner",
        }
        skip_gate_b = bool(args.skip_gate_b or is_text_only_deepseek)
        if is_text_only_deepseek and not args.skip_gate_b:
            print(
                "Note: DeepSeek text-only model detected; auto-enabling --skip-gate-b "
                "(Gate A DOM checks remain active).",
                file=sys.stderr,
            )
        machine = OrchestratorStateMachine(workspace, llm=llm, tts_provider=tts)
        res = machine.run(
            target_input,
            until_stage=args.until_stage,
            from_stage=from_stage,
            skip_gate_b=skip_gate_b,
            language=args.lang,
            s2_compaction=not bool(args.no_s2_compaction),
            s2_mode=args.s2_mode,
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
                    "video_path": str(res.video_path) if res.video_path else None,
                    "showroom_index": (
                        str(res.showroom_dir / "index.html") if res.showroom_dir else None
                    ),
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0

    if args.command == "mcp-serve":
        return serve_mcp_stdio(
            runs_dir=Path(args.runs_dir).resolve(),
            allowed_roots=args.allowed_root or None,
            llm_factory=_build_llm_from_args,
            tts_factory=lambda provider, voice, speed, lang: _build_tts_from_args(
                provider, voice, speed, language=lang
            ),
        )

    parser.print_help()
    return 0
