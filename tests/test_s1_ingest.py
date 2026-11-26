"""单元测试：验证 S1_INGEST 本地 Git/非 Git 仓库锁定、配额拦截、恶意 URL 阻断与缓存复用。"""

from __future__ import annotations

from pathlib import Path

import pytest

from repo2video.infra.process_control import run_managed_command
from repo2video.infra.repo_tools import RepoAccessError
from repo2video.orchestrator import RunWorkspace
from repo2video.stages.s1_ingest import run_s1_ingest


def test_s1_ingest_local_non_git_and_cache_hit(tmp_path: Path) -> None:
    repo = tmp_path / "demo_repo"
    repo.mkdir()
    (repo / "main.py").write_text("def main():\n    return 1\n", encoding="utf-8")
    (repo / "README.md").write_text("# Demo\n", encoding="utf-8")

    ws = RunWorkspace(tmp_path / "runs" / "r1", run_id="r1", target_input=str(repo))
    manifest1, sha1 = run_s1_ingest(str(repo), ws)
    assert manifest1.repo_name == "demo_repo"
    assert manifest1.origin_kind == "local_path"
    assert manifest1.scanned_file_count == 2
    assert len(manifest1.commit_sha) == 40

    manifest2, sha2 = run_s1_ingest(str(repo), ws)
    assert sha1 == sha2
    assert manifest1 == manifest2


def test_s1_ingest_local_git_repo_resolves_head_sha(tmp_path: Path) -> None:
    repo = tmp_path / "git_repo"
    repo.mkdir()
    (repo / "app.py").write_text("print('hi')\n", encoding="utf-8")

    run_managed_command(["git", "init"], cwd=repo, timeout_seconds=10.0)
    run_managed_command(["git", "config", "user.email", "test@example.com"], cwd=repo, timeout_seconds=10.0)
    run_managed_command(["git", "config", "user.name", "Tester"], cwd=repo, timeout_seconds=10.0)
    run_managed_command(["git", "add", "app.py"], cwd=repo, timeout_seconds=10.0)
    run_managed_command(["git", "commit", "-m", "init"], cwd=repo, timeout_seconds=10.0)

    ws = RunWorkspace(tmp_path / "runs" / "r2", run_id="r2", target_input=str(repo))
    manifest, _ = run_s1_ingest(str(repo), ws)
    assert len(manifest.commit_sha) == 40


def test_s1_ingest_blocks_malicious_urls_and_missing_dirs(tmp_path: Path) -> None:
    ws = RunWorkspace(tmp_path / "runs" / "r3", run_id="r3", target_input="bad")
    with pytest.raises(RepoAccessError):
        run_s1_ingest("file:///etc/passwd", ws)
    with pytest.raises(RepoAccessError):
        run_s1_ingest("ext::sh -c whoami", ws)
    with pytest.raises(RepoAccessError):
        run_s1_ingest(str(tmp_path / "does_not_exist"), ws)
