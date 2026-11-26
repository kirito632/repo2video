"""Stage 1 (S1_INGEST): 安全克隆或锁定本地仓库、配额检查与全局结构扫描。"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import Any

from repo2video.contracts import RepoManifest, StageFingerprint, StageWorkspaceProtocol
from repo2video.infra.atomic_io import canonical_json_sha256, sha256_text
from repo2video.infra.process_control import run_managed_command
from repo2video.infra.repo_tools import (
    MAX_REPO_FILE_COUNT,
    MAX_REPO_TOTAL_BYTES,
    RepoAccessError,
    build_hardened_git_clone_args,
    build_repo_overview,
    enforce_repo_safety_quotas,
    validate_github_https_url,
)
from repo2video.infra.tracing import TraceWriter

S1_STAGE_VERSION = "1.0"


def _looks_like_remote_url(target_input: str) -> bool:
    stripped = target_input.strip()
    return (
        "://" in stripped
        or stripped.startswith(("git@", "-"))
        or stripped.lower().startswith("ext::")
    )


def _resolve_git_head_sha(repo_dir: Path) -> str | None:
    if not (repo_dir / ".git").exists():
        return None
    res = run_managed_command(
        ["git", "rev-parse", "HEAD"],
        cwd=repo_dir,
        timeout_seconds=15.0,
        scrub_secrets=True,
    )
    if res.returncode == 0:
        sha = res.stdout.strip()
        if 7 <= len(sha) <= 64 and all(c in "0123456789abcdefABCDEF" for c in sha):
            return sha.lower()
    return None


def _compute_local_tree_digest(repo_dir: Path) -> str:
    """为非 Git 本地目录生成确定性内容指纹（40 位十六进制）。"""
    hasher = hashlib.sha256()
    overview = build_repo_overview(repo_dir, max_files=2000)
    hasher.update(canonical_json_sha256(overview).encode("ascii"))
    return hasher.hexdigest()[:40]


def run_s1_ingest(
    target_input: str,
    workspace: StageWorkspaceProtocol,
    *,
    trace: TraceWriter | None = None,
    max_files: int = 2000,
) -> tuple[RepoManifest, str]:
    """执行 S1_INGEST：锁定目标仓库并生成不可变 RepoManifest（支持 StageFingerprint 缓存命中）。"""
    cleaned_input = target_input.strip()
    if not cleaned_input:
        raise RepoAccessError("target_input must not be empty.")

    fingerprint = StageFingerprint(
        stage_name="s1_ingest",
        stage_version=S1_STAGE_VERSION,
        input_hashes={"target_input": sha256_text(cleaned_input)},
        config_hash=canonical_json_sha256(
            {
                "max_files": max_files,
                "max_repo_files": MAX_REPO_FILE_COUNT,
                "max_repo_bytes": MAX_REPO_TOTAL_BYTES,
            }
        ),
    )

    cached = workspace.try_load_cached_stage(
        "s1_ingest", RepoManifest, expected_fingerprint=fingerprint
    )
    if cached is not None:
        manifest, entry = cached
        if trace is not None:
            trace.record_stage_transition(
                stage="s1_ingest",
                phase="cache_hit",
                artifact_path=entry.rel_path,
                artifact_sha256=entry.sha256,
                reused_cache=True,
            )
        return manifest, entry.sha256

    if trace is not None:
        trace.record_stage_transition(stage="s1_ingest", phase="started")

    github_slug: str | None = None
    if _looks_like_remote_url(cleaned_input):
        validated = validate_github_https_url(cleaned_input)
        clone_dir = workspace.root / "repo_snapshot"
        if clone_dir.exists():
            shutil.rmtree(clone_dir)
        clone_args = build_hardened_git_clone_args(validated, clone_dir)
        clone_res = run_managed_command(
            clone_args,
            cwd=workspace.root,
            timeout_seconds=180.0,
            scrub_secrets=True,
        )
        if clone_res.returncode != 0:
            raise RuntimeError(
                f"Hardened git clone failed (exit={clone_res.returncode}): {clone_res.stderr.strip()}"
            )
        commit_sha = _resolve_git_head_sha(clone_dir)
        if not commit_sha:
            raise RuntimeError("Failed to resolve HEAD commit SHA after cloning repository.")
        locked_dir = clone_dir.resolve()
        origin_kind: Any = "github_url"
        repo_name = validated.repo_name
        github_slug = validated.repo_slug
    else:
        local_dir = Path(cleaned_input).resolve()
        if not local_dir.exists() or not local_dir.is_dir():
            raise RepoAccessError(f"Local repository directory does not exist: {cleaned_input!r}")
        locked_dir = local_dir
        origin_kind = "local_path"
        repo_name = local_dir.name
        commit_sha = _resolve_git_head_sha(locked_dir) or _compute_local_tree_digest(locked_dir)

    enforce_repo_safety_quotas(locked_dir)
    overview = build_repo_overview(locked_dir, max_files=max_files)

    manifest = RepoManifest(
        repo_name=repo_name,
        origin_kind=origin_kind,
        source_url_or_path=cleaned_input,
        locked_workspace_path=locked_dir.as_posix(),
        commit_sha=commit_sha,
        github_repo_slug=github_slug,
        scanned_file_count=max(1, int(overview["scanned_file_count"])),
        languages_by_file_count=dict(overview["languages_by_file_count"]),
        top_directories=dict(overview["top_directories"]),
        entry_candidates=list(overview["entry_candidates"]),
    )

    entry = workspace.save_stage_artifact("s1_ingest", manifest, fingerprint=fingerprint)
    if trace is not None:
        trace.record_stage_transition(
            stage="s1_ingest",
            phase="completed",
            artifact_path=entry.rel_path,
            artifact_sha256=entry.sha256,
            reused_cache=False,
            detail={"commit_sha": commit_sha, "scanned_file_count": manifest.scanned_file_count},
        )
    return manifest, entry.sha256
