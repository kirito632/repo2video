"""校验 ai-workflow 元文件与 AGENTS.md / 代码事实源不漂移（离线、确定性）。"""

from __future__ import annotations

import re
from pathlib import Path

from repo2video.contracts import STAGE_ORDER

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / "ai-workflow"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _agents_verification_commands() -> list[str]:
    text = _read(ROOT / "AGENTS.md")
    section = text.split("## Verification Commands", 1)[1]
    match = re.search(r"```powershell\r?\n(.*?)```", section, re.DOTALL)
    assert match is not None, "AGENTS.md 缺少 Verification Commands 的 powershell 代码块"
    return [ln.strip() for ln in match.group(1).splitlines() if ln.strip()]


def test_memory_contains_all_agents_verification_commands() -> None:
    memory = _read(WORKFLOW / "MEMORY.md")
    commands = _agents_verification_commands()
    assert commands
    missing = [c for c in commands if c not in memory]
    assert not missing, f"MEMORY.md 缺少 AGENTS.md 中的验证命令: {missing}"


def test_memory_stays_within_line_budget() -> None:
    assert len(_read(WORKFLOW / "MEMORY.md").splitlines()) <= 100


def test_memory_declares_agents_layering() -> None:
    memory = _read(WORKFLOW / "MEMORY.md")
    assert "infra → contracts → tts → stages → orchestrator → evals → cli" in memory


def test_states_registers_every_stage_id() -> None:
    states = _read(WORKFLOW / "STATES.md")
    missing = [stage for stage in STAGE_ORDER if f"`{stage}`" not in states]
    assert not missing, f"STATES.md 未登记阶段: {missing}"


def test_workflow_markdown_has_no_control_chars_and_versions_match() -> None:
    md_files = [ROOT / "AGENTS.md", *sorted(WORKFLOW.rglob("*.md"))]
    for path in md_files:
        text = _read(path)
        bad = [
            f"U+{ord(ch):04X}"
            for ch in text
            if ord(ch) < 32 and ch not in ("\n", "\r", "\t")
        ]
        assert not bad, f"{path.relative_to(ROOT)} 含有控制字符: {bad}"

    versions: dict[str, str] = {}
    for name in ("CORE.md", "STATES.md", "README.md"):
        first_line = _read(WORKFLOW / name).splitlines()[0]
        match = re.search(r"v\d+\.\d+", first_line)
        assert match is not None, f"{name} 首行缺少版本号"
        versions[name] = match.group(0)
    assert len(set(versions.values())) == 1, f"版本号不一致: {versions}"


def test_states_guard_tests_exist() -> None:
    states = _read(WORKFLOW / "STATES.md")
    index_section = states.split("## 登记块", 1)[0]
    refs = re.findall(r"`(tests/[a-zA-Z0-9_]+\.py)(?:::[a-zA-Z0-9_*]+)?`", index_section)
    assert refs, "STATES.md 索引缺少守护测试引用"
    missing = [rel for rel in refs if not (ROOT / rel).exists()]
    assert not missing, f"STATES.md 引用的守护测试不存在: {missing}"


def test_specs_and_skills_markdown_clean_and_active_spec_exists() -> None:
    specs_readme = ROOT / "specs" / "README.md"
    assert specs_readme.exists(), "缺少 specs/README.md 活跃版本索引"
    readme_text = _read(specs_readme)
    match = re.search(r"\*\*Active Spec\*\*:\s*\[[^\]]+\]\(([^)]+)\)", readme_text)
    assert match is not None, "specs/README.md 缺少 **Active Spec** 链接声明"

    active_spec_path = (specs_readme.parent / match.group(1)).resolve()
    assert active_spec_path.exists(), f"Active Spec 文件不存在: {active_spec_path}"
    assert "**Status**: `Active`" in _read(active_spec_path), (
        f"Active Spec 顶部未标注 **Status**: `Active`: {active_spec_path}"
    )

    plan_skill = ROOT / ".agents" / "skills" / "plan-tasks" / "SKILL.md"
    assert plan_skill.exists(), "缺少 .agents/skills/plan-tasks/SKILL.md"

    extra_md_files = [
        *sorted((ROOT / "specs").rglob("*.md")),
        *sorted((ROOT / ".agents").rglob("*.md")),
    ]
    for path in extra_md_files:
        text = _read(path)
        bad = [
            f"U+{ord(ch):04X}"
            for ch in text
            if ord(ch) < 32 and ch not in ("\n", "\r", "\t")
        ]
        assert not bad, f"{path.relative_to(ROOT)} 含有控制字符: {bad}"
