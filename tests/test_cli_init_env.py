"""离线单元测试：验证 init-env 交互式环境初始化、.env 增量更新、deepseek provider 与 --skip-gate-b。"""

from __future__ import annotations

from pathlib import Path

import pytest

from repo2video.cli import _build_llm_from_args, build_parser, run_init_env, upsert_env_file
from repo2video.infra.llm import OpenAIProvider


def test_upsert_env_file_preserves_comments_and_other_keys(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("# comment\nGEMINI_API_KEY=old_val\nOTHER=keep\n", encoding="utf-8")

    upsert_env_file(
        env_file,
        {"GEMINI_API_KEY": "new_val", "DEEPSEEK_API_KEY": "ds_val"},
    )
    lines = env_file.read_text(encoding="utf-8").splitlines()
    assert "# comment" in lines
    assert "GEMINI_API_KEY=new_val" in lines
    assert "OTHER=keep" in lines
    assert "DEEPSEEK_API_KEY=ds_val" in lines


def test_run_init_env_writes_deepseek_and_gemini_without_echoing(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    inputs = iter(["deepseek", ""])
    rc = run_init_env(
        env_file,
        input_fn=lambda _p: next(inputs),
        secret_fn=lambda _p: "sk-fake-deepseek",
    )
    assert rc == 0
    content = env_file.read_text(encoding="utf-8")
    assert "DEEPSEEK_API_KEY=sk-fake-deepseek" in content
    assert "DEEPSEEK_BASE_URL=https://api.deepseek.com" in content

    rc2 = run_init_env(
        env_file,
        provider="gemini",
        input_fn=lambda _p: "",
        secret_fn=lambda _p: "AIzaFakeGeminiKey",
    )
    assert rc2 == 0
    content2 = env_file.read_text(encoding="utf-8")
    assert "DEEPSEEK_API_KEY=sk-fake-deepseek" in content2
    assert "GEMINI_API_KEY=AIzaFakeGeminiKey" in content2


def test_build_llm_deepseek_and_skip_gate_b_cli_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test-ds")
    monkeypatch.delenv("DEEPSEEK_BASE_URL", raising=False)
    client = _build_llm_from_args("deepseek", "")
    assert isinstance(client, OpenAIProvider)
    assert client.model == "deepseek-chat"
    assert client.base_url == "https://api.deepseek.com"

    parser = build_parser()
    args = parser.parse_args(["build", ".", "--llm", "deepseek", "--skip-gate-b", "--tts", "mock"])
    assert args.llm == "deepseek"
    assert args.skip_gate_b is True
    assert args.no_s2_compaction is False
    assert args.until_stage == "s7_render_bundle"

    build_no_compact = parser.parse_args(["build", ".", "--no-s2-compaction"])
    assert build_no_compact.no_s2_compaction is True

    resume_no_compact = parser.parse_args(["resume", "run_123", "--no-s2-compaction"])
    assert resume_no_compact.no_s2_compaction is True
