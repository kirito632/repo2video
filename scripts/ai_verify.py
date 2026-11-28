"""AI-Workflow 基线与交付验证脚本：执行 AGENTS.md 命令、采集 junit 用例结果并生成 case_diff.md。"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
AGENTS_MD = REPO_ROOT / "AGENTS.md"
AI_TASKS_DIR = REPO_ROOT / ".ai-tasks"
BASELINES_CACHE_DIR = AI_TASKS_DIR / "_baselines"

SENSITIVE_ENV_SUBSTRINGS: tuple[str, ...] = (
    "API_KEY",
    "SECRET",
    "TOKEN",
    "PASSWORD",
    "CREDENTIAL",
    "PRIVATE_KEY",
)

BLOCKING_TAGS: frozenset[str] = frozenset({"REGRESSION", "UNKNOWN", "NOT_RUN"})
TAG_SEVERITY: dict[str, int] = {
    "PASS": 0,
    "PRE_EXISTING": 1,
    "NOT_RUN": 2,
    "UNKNOWN": 3,
    "REGRESSION": 4,
}


@dataclass(frozen=True)
class CommandSpec:
    """一条待执行的验证命令。"""

    key: str
    command: str
    is_pytest: bool = False


@dataclass(frozen=True)
class CaseVerdict:
    """单条 pytest 用例的差分判定。"""

    case_id: str
    baseline: str | None
    delivery: str | None
    tag: str
    note: str


@dataclass(frozen=True)
class CommandVerdict:
    """单条验证命令的差分判定。"""

    key: str
    command: str
    baseline_rc: int | None
    delivery_rc: int | None
    tag: str
    note: str


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _sanitized_env() -> dict[str, str]:
    env: dict[str, str] = {}
    for key, value in os.environ.items():
        upper = key.upper()
        if any(marker in upper for marker in SENSITIVE_ENV_SUBSTRINGS):
            continue
        env[key] = value
    return env


def parse_agents_verification_commands(agents_md_path: Path = AGENTS_MD) -> list[str]:
    """从 AGENTS.md 的 Verification Commands 代码块提取权威命令列表。"""
    text = agents_md_path.read_text(encoding="utf-8")
    if "## Verification Commands" not in text:
        raise ValueError("AGENTS.md 缺少 ## Verification Commands 节")
    section = text.split("## Verification Commands", 1)[1]
    match = re.search(r"```powershell\r?\n(.*?)```", section, re.DOTALL)
    if match is None:
        raise ValueError("AGENTS.md 缺少 Verification Commands 的 powershell 代码块")
    return [line.strip() for line in match.group(1).splitlines() if line.strip()]


def command_key(command: str) -> str:
    """为验证命令生成稳定键名，用于基线与交付对齐。"""
    normalized = command.replace("\\", "/")
    if "export_schemas.py" in normalized:
        return "export_schemas"
    if "pytest" in normalized:
        return "pytest"
    if "ruff" in normalized:
        return "ruff"
    if "mypy" in normalized:
        return "mypy"
    tsc_match = re.search(r"-p\s+(\S+)", normalized)
    if "tsc" in normalized and tsc_match is not None:
        return f"tsc:{tsc_match.group(1)}"
    if "tsx" in normalized and "--test" in normalized:
        pkg_match = re.search(r"(packages/[^/\s]+)", normalized)
        if pkg_match is not None:
            return f"tsx:{pkg_match.group(1)}"
    return normalized


def build_command_specs(
    *,
    scope: str,
    pytest_targets: list[str],
    paths: list[str],
    include_contracts: bool,
    agents_md_path: Path = AGENTS_MD,
) -> list[CommandSpec]:
    """根据 scope（full / smoke）构造命令清单。"""
    all_cmds = parse_agents_verification_commands(agents_md_path)
    if scope == "full":
        return [
            CommandSpec(
                key=command_key(cmd),
                command=cmd,
                is_pytest=(command_key(cmd) == "pytest"),
            )
            for cmd in all_cmds
        ]

    specs: list[CommandSpec] = []
    if include_contracts:
        for cmd in all_cmds:
            if command_key(cmd) == "export_schemas":
                specs.append(CommandSpec(key="export_schemas", command=cmd))

    pytest_base = next((c for c in all_cmds if command_key(c) == "pytest"), r".venv\Scripts\pytest.exe")
    pytest_cmd = f"{pytest_base} {' '.join(pytest_targets)}" if pytest_targets else pytest_base
    specs.append(CommandSpec(key="pytest", command=pytest_cmd, is_pytest=True))

    if paths:
        joined = " ".join(paths)
        specs.append(CommandSpec(key="ruff", command=rf".venv\Scripts\ruff.exe check {joined}"))
        specs.append(CommandSpec(key="mypy", command=rf".venv\Scripts\mypy.exe {joined}"))

    if include_contracts:
        for cmd in all_cmds:
            key = command_key(cmd)
            if key.startswith(("tsc:", "tsx:")):
                specs.append(CommandSpec(key=key, command=cmd))

    return specs


def parse_junit_xml(junit_path: Path) -> dict[str, str]:
    """解析 pytest --junitxml 产物，返回 {case_id: 'pass'|'fail'|'skip'}。"""
    if not junit_path.exists():
        return {}
    tree = ET.parse(junit_path)
    root = tree.getroot()
    results: dict[str, str] = {}
    for tc in root.iter("testcase"):
        classname = tc.attrib.get("classname", "")
        name = tc.attrib.get("name", "")
        case_id = f"{classname}::{name}" if classname else name
        if tc.find("failure") is not None or tc.find("error") is not None:
            results[case_id] = "fail"
        elif tc.find("skipped") is not None:
            results[case_id] = "skip"
        else:
            results[case_id] = "pass"
    return results


def _is_related(case_id: str, related_patterns: list[str]) -> bool:
    return any(pat and pat in case_id for pat in related_patterns)


def classify_cases(
    baseline_cases: dict[str, str] | None,
    delivery_cases: dict[str, str],
    related_patterns: list[str] | None = None,
) -> tuple[list[CaseVerdict], int]:
    """按 ai-workflow/reference/evidence.md 用例差分表分类，返回 (verdicts, ignored_old_skips)。"""
    related = related_patterns or []
    verdicts: list[CaseVerdict] = []
    ignored_old_skips = 0

    if baseline_cases is None:
        for cid in sorted(delivery_cases):
            verdicts.append(CaseVerdict(cid, None, delivery_cases[cid], "UNKNOWN", "无基线"))
        return verdicts, ignored_old_skips

    all_ids = sorted(set(baseline_cases) | set(delivery_cases))
    for cid in all_ids:
        base = baseline_cases.get(cid)
        deliv = delivery_cases.get(cid)

        if base is None:
            if deliv == "pass":
                verdicts.append(CaseVerdict(cid, None, deliv, "PASS", "新增"))
            elif deliv == "fail":
                verdicts.append(CaseVerdict(cid, None, deliv, "REGRESSION", "新增用例失败"))
            else:
                verdicts.append(CaseVerdict(cid, None, deliv, "NOT_RUN", "新增用例被 skip"))
            continue

        if deliv is None:
            verdicts.append(CaseVerdict(cid, base, None, "UNKNOWN", "用例缺失或 ID 变化"))
            continue

        if base == "pass":
            if deliv == "pass":
                verdicts.append(CaseVerdict(cid, base, deliv, "PASS", ""))
            elif deliv == "fail":
                verdicts.append(CaseVerdict(cid, base, deliv, "REGRESSION", "基线通过现失败"))
            elif _is_related(cid, related):
                verdicts.append(CaseVerdict(cid, base, deliv, "NOT_RUN", "本次相关用例被 skip"))
            else:
                verdicts.append(CaseVerdict(cid, base, deliv, "REGRESSION", "新增 skip 违反守则 7"))
        elif base == "fail":
            if deliv == "pass":
                verdicts.append(CaseVerdict(cid, base, deliv, "PASS", "附带修复"))
            elif deliv == "fail":
                verdicts.append(CaseVerdict(cid, base, deliv, "PRE_EXISTING", "需确认未触碰相关逻辑"))
            else:
                verdicts.append(CaseVerdict(cid, base, deliv, "UNKNOWN", "疑似用 skip 掩盖失败"))
        else:  # base == "skip"
            if deliv == "pass":
                verdicts.append(CaseVerdict(cid, base, deliv, "PASS", "由 skip 转通过"))
            elif deliv == "fail":
                verdicts.append(CaseVerdict(cid, base, deliv, "REGRESSION", "原 skip 现失败"))
            elif _is_related(cid, related):
                verdicts.append(CaseVerdict(cid, base, deliv, "NOT_RUN", "相关用例仍 skip"))
            else:
                ignored_old_skips += 1

    return verdicts, ignored_old_skips


def classify_commands(
    baseline_data: dict[str, Any] | None,
    delivery_data: dict[str, Any],
    related_patterns: list[str] | None = None,
) -> tuple[list[CommandVerdict], list[CaseVerdict], int]:
    """按命令级与用例级差分表生成完整判定结果。"""
    base_cmds: dict[str, dict[str, Any]] = {}
    if baseline_data is not None:
        base_cmds = {c["key"]: c for c in baseline_data.get("commands", [])}
    deliv_cmds: dict[str, dict[str, Any]] = {
        c["key"]: c for c in delivery_data.get("commands", [])
    }

    ordered_keys: list[str] = []
    for k in [*base_cmds.keys(), *deliv_cmds.keys()]:
        if k not in ordered_keys:
            ordered_keys.append(k)

    cmd_verdicts: list[CommandVerdict] = []
    case_verdicts: list[CaseVerdict] = []
    ignored_old_skips = 0

    for key in ordered_keys:
        b = base_cmds.get(key)
        d = deliv_cmds.get(key)

        if d is None:
            cmd_verdicts.append(
                CommandVerdict(
                    key=key,
                    command=b["command"] if b else "",
                    baseline_rc=b["returncode"] if b else None,
                    delivery_rc=None,
                    tag="UNKNOWN",
                    note="交付未运行（缩小验证范围）",
                )
            )
            continue

        if d.get("timed_out"):
            cmd_verdicts.append(
                CommandVerdict(
                    key=key,
                    command=d["command"],
                    baseline_rc=b["returncode"] if b else None,
                    delivery_rc=d["returncode"],
                    tag="NOT_RUN",
                    note="命令超时",
                )
            )
            continue

        if key == "pytest":
            deliv_cases: dict[str, str] = d.get("junit_cases", {})
            if d["returncode"] not in (0, 1) or not deliv_cases:
                cmd_verdicts.append(
                    CommandVerdict(
                        key=key,
                        command=d["command"],
                        baseline_rc=b["returncode"] if b else None,
                        delivery_rc=d["returncode"],
                        tag="NOT_RUN",
                        note="pytest 退出码异常或 0 tests collected",
                    )
                )
                continue

            if all(v == "skip" for v in deliv_cases.values()):
                cmd_verdicts.append(
                    CommandVerdict(
                        key=key,
                        command=d["command"],
                        baseline_rc=b["returncode"] if b else None,
                        delivery_rc=d["returncode"],
                        tag="NOT_RUN",
                        note="全部用例 skip",
                    )
                )
                continue

            base_cases: dict[str, str] | None = b.get("junit_cases") if b is not None else None
            case_verdicts, ignored_old_skips = classify_cases(
                base_cases, deliv_cases, related_patterns=related_patterns
            )
            worst_tag = "PASS"
            for cv in case_verdicts:
                if TAG_SEVERITY[cv.tag] > TAG_SEVERITY[worst_tag]:
                    worst_tag = cv.tag
            note = f"{len(deliv_cases)} cases" if base_cases is not None else "无基线"
            cmd_verdicts.append(
                CommandVerdict(
                    key=key,
                    command=d["command"],
                    baseline_rc=b["returncode"] if b else None,
                    delivery_rc=d["returncode"],
                    tag=worst_tag,
                    note=note,
                )
            )
            continue

        if b is None:
            cmd_verdicts.append(
                CommandVerdict(
                    key=key,
                    command=d["command"],
                    baseline_rc=None,
                    delivery_rc=d["returncode"],
                    tag="UNKNOWN",
                    note="无同范围基线",
                )
            )
            continue

        b_rc = int(b["returncode"])
        d_rc = int(d["returncode"])
        if b_rc == 0 and d_rc == 0:
            tag, note = "PASS", ""
        elif b_rc == 0 and d_rc != 0:
            tag, note = "REGRESSION", "基线通过现失败"
        elif b_rc != 0 and d_rc == 0:
            tag, note = "PASS", "附带修复"
        else:
            tag, note = "PRE_EXISTING", "需确认错误条目未增加"

        cmd_verdicts.append(
            CommandVerdict(
                key=key,
                command=d["command"],
                baseline_rc=b_rc,
                delivery_rc=d_rc,
                tag=tag,
                note=note,
            )
        )

    return cmd_verdicts, case_verdicts, ignored_old_skips


def render_case_diff_markdown(
    *,
    task_id: str,
    scope: str,
    baseline_data: dict[str, Any] | None,
    delivery_data: dict[str, Any],
    cmd_verdicts: list[CommandVerdict],
    case_verdicts: list[CaseVerdict],
    ignored_old_skips: int,
) -> str:
    """渲染 .ai-tasks/<task>/case_diff.md。"""
    has_blocking = any(v.tag in BLOCKING_TAGS for v in cmd_verdicts) or any(
        v.tag in BLOCKING_TAGS for v in case_verdicts
    )
    overall = "BLOCKED" if has_blocking else "OK"

    lines: list[str] = [
        f"# 验证差分报告 — `{task_id}`",
        "",
        f"- 范围：`{scope}`　总判定：**{overall}**",
        f"- Delivery HEAD：`{delivery_data.get('head', 'unknown')}`　时间：`{delivery_data.get('started_at', '')}`",
    ]
    if baseline_data is None:
        lines.append("- 基线：**无基线，不能证明无回归**")
    else:
        reused = baseline_data.get("reused_from")
        suffix = f"（复用 `{reused}`）" if reused else ""
        lines.append(
            f"- 基线 HEAD：`{baseline_data.get('head', 'unknown')}`　范围：`{baseline_data.get('scope', '')}`{suffix}"
        )

    lines.extend(["", "## 命令级差分", "", "| 命令 | 基线 rc | 交付 rc | 判定 | 说明 |", "|---|---|---|---|---|"])
    for cv in cmd_verdicts:
        b_str = "—" if cv.baseline_rc is None else str(cv.baseline_rc)
        d_str = "—" if cv.delivery_rc is None else str(cv.delivery_rc)
        lines.append(f"| `{cv.key}` | {b_str} | {d_str} | `{cv.tag}` | {cv.note} |")

    if case_verdicts or ignored_old_skips:
        pass_count = sum(1 for c in case_verdicts if c.tag == "PASS")
        non_pass = [c for c in case_verdicts if c.tag != "PASS"]
        lines.extend(
            [
                "",
                "## pytest 用例级差分",
                "",
                f"- PASS：{pass_count}　非 PASS：{len(non_pass)}　忽略的无关旧 skip：{ignored_old_skips}",
            ]
        )
        if non_pass:
            lines.extend(["", "| 用例 ID | 基线 | 交付 | 判定 | 说明 |", "|---|---|---|---|---|"])
            for c in non_pass:
                lines.append(
                    f"| `{c.case_id}` | {c.baseline or '—'} | {c.delivery or '—'} | `{c.tag}` | {c.note} |"
                )

    return "\n".join(lines) + "\n"


def _git_info(cwd: Path = REPO_ROOT) -> tuple[str, bool]:
    head_proc = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    head = head_proc.stdout.strip() if head_proc.returncode == 0 else "unknown"
    status_proc = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    dirty = bool(status_proc.stdout.strip()) if status_proc.returncode == 0 else True
    return head, dirty


def _split_command(command: str) -> list[str]:
    return shlex.split(command, posix=False)


def _tail(text: str, max_lines: int = 20) -> str:
    lines = text.splitlines()
    return "\n".join(lines[-max_lines:])


def run_command_specs(
    specs: list[CommandSpec],
    *,
    artifact_dir: Path,
    mode: str,
    timeout_seconds: int,
    cwd: Path = REPO_ROOT,
) -> list[dict[str, Any]]:
    """顺序执行命令清单并采集结构化结果。"""
    artifact_dir.mkdir(parents=True, exist_ok=True)
    env = _sanitized_env()
    records: list[dict[str, Any]] = []

    for spec in specs:
        argv = _split_command(spec.command)
        junit_path: Path | None = None
        if spec.is_pytest:
            junit_path = artifact_dir / f"{mode}_junit.xml"
            if junit_path.exists():
                junit_path.unlink()
            argv.extend(["-p", "no:cacheprovider", f"--junitxml={junit_path}"])

        started = time.monotonic()
        timed_out = False
        try:
            completed = subprocess.run(
                argv,
                cwd=cwd,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_seconds,
                check=False,
            )
            rc = completed.returncode
            stdout = completed.stdout
            stderr = completed.stderr
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            rc = -1
            stdout = exc.stdout if isinstance(exc.stdout, str) else ""
            stderr = exc.stderr if isinstance(exc.stderr, str) else ""

        duration = round(time.monotonic() - started, 3)
        record: dict[str, Any] = {
            "key": spec.key,
            "command": spec.command,
            "returncode": rc,
            "timed_out": timed_out,
            "duration_seconds": duration,
            "stdout_tail": _tail(stdout),
            "stderr_tail": _tail(stderr),
        }
        if junit_path is not None:
            record["junit_cases"] = parse_junit_xml(junit_path)
        records.append(record)

    return records


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AI-Workflow baseline/delivery verification runner.")
    parser.add_argument("mode", choices=("baseline", "delivery"))
    parser.add_argument("--task", required=True, help="任务目录名，如 20261126-s7-render")
    parser.add_argument("--scope", choices=("full", "smoke"), default="full")
    parser.add_argument("--pytest", dest="pytest_targets", action="append", default=[])
    parser.add_argument("--path", dest="paths", action="append", default=[])
    parser.add_argument("--contracts", action="store_true", help="smoke 模式下附带 schema 与 tsc 检查")
    parser.add_argument("--related", dest="related", action="append", default=[], help="本次相关用例 ID 片段")
    parser.add_argument("--fresh", action="store_true", help="baseline 模式下忽略 HEAD 缓存强制重跑")
    parser.add_argument("--timeout", type=int, default=300, help="单条命令超时秒数")
    args = parser.parse_args(argv)

    task_dir = AI_TASKS_DIR / args.task
    head, dirty = _git_info()

    if args.mode == "baseline" and args.scope == "full" and not args.fresh and not dirty and head != "unknown":
        cached_path = BASELINES_CACHE_DIR / f"{head}.json"
        if cached_path.exists():
            cached_data = json.loads(cached_path.read_text(encoding="utf-8"))
            cached_data["task_id"] = args.task
            cached_data["reused_from"] = str(cached_path.relative_to(REPO_ROOT).as_posix())
            _write_json(task_dir / "baseline.json", cached_data)
            print(f"[ai_verify] reused clean full baseline for {head[:8]} -> {task_dir / 'baseline.json'}")
            return 0

    specs = build_command_specs(
        scope=args.scope,
        pytest_targets=args.pytest_targets,
        paths=args.paths,
        include_contracts=args.contracts,
    )
    started_at = _utc_now()
    records = run_command_specs(
        specs,
        artifact_dir=task_dir,
        mode=args.mode,
        timeout_seconds=args.timeout,
    )
    payload: dict[str, Any] = {
        "mode": args.mode,
        "scope": args.scope,
        "task_id": args.task,
        "head": head,
        "dirty": dirty,
        "started_at": started_at,
        "finished_at": _utc_now(),
        "commands": records,
    }

    out_path = task_dir / f"{args.mode}.json"
    _write_json(out_path, payload)

    if args.mode == "baseline":
        if args.scope == "full" and not dirty and head != "unknown":
            BASELINES_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            shutil.copy2(out_path, BASELINES_CACHE_DIR / f"{head}.json")
        failed = [r["key"] for r in records if r["returncode"] != 0 or r["timed_out"]]
        print(f"[ai_verify] baseline saved -> {out_path} (failed={failed})")
        return 0

    baseline_path = task_dir / "baseline.json"
    baseline_data = (
        json.loads(baseline_path.read_text(encoding="utf-8")) if baseline_path.exists() else None
    )
    cmd_verdicts, case_verdicts, ignored_old_skips = classify_commands(
        baseline_data, payload, related_patterns=args.related
    )
    diff_md = render_case_diff_markdown(
        task_id=args.task,
        scope=args.scope,
        baseline_data=baseline_data,
        delivery_data=payload,
        cmd_verdicts=cmd_verdicts,
        case_verdicts=case_verdicts,
        ignored_old_skips=ignored_old_skips,
    )
    diff_path = task_dir / "case_diff.md"
    diff_path.write_text(diff_md, encoding="utf-8")

    summary_path = task_dir / "verdicts.json"
    _write_json(
        summary_path,
        {
            "commands": [asdict(v) for v in cmd_verdicts],
            "cases_non_pass": [asdict(v) for v in case_verdicts if v.tag != "PASS"],
            "ignored_old_skips": ignored_old_skips,
        },
    )

    has_blocking = any(v.tag in BLOCKING_TAGS for v in cmd_verdicts) or any(
        v.tag in BLOCKING_TAGS for v in case_verdicts
    )
    print(f"[ai_verify] delivery diff -> {diff_path} ({'BLOCKED' if has_blocking else 'OK'})")
    return 1 if has_blocking else 0


if __name__ == "__main__":
    sys.exit(main())
