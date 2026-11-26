"""会话审计日志读侧原语：条目 ID、归一化与前缀查询（精简移植自 DM-Code-Agent）。"""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

LEGACY_ID_PREFIX = "legacy-"


def new_entry_id(run_id: str, seq: int) -> str:
    """构造可读条目 ID：`<run_id前8位>-<四位序号>`。"""
    return f"{(run_id or 'run')[:8]}-{seq:04d}"


def normalize_entries(raw_entries: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """补齐缺失的 `id` / `parent_id`，保证任意 JSONL 日志可组成单向树。"""
    entries: list[dict[str, Any]] = []
    previous_id = ""
    for index, raw in enumerate(raw_entries):
        entry = dict(raw)
        entry_id = str(entry.get("id") or "")
        if not entry_id:
            entry_id = f"{LEGACY_ID_PREFIX}{index:04d}"
            entry["id"] = entry_id
        if entry.get("parent_id") is None:
            entry["parent_id"] = previous_id
        previous_id = entry_id
        entries.append(entry)
    return entries


def load_session_entries(path: str | Path) -> list[dict[str, Any]]:
    """读取并归一化 JSONL 审计日志。"""
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    return normalize_entries(json.loads(line) for line in lines if line.strip())


def find_entry_index(entries: list[dict[str, Any]], reference: str) -> int:
    """按精确 ID 或唯一前缀定位条目下标。"""
    ref = str(reference or "").strip()
    if not ref:
        raise ValueError("Entry id is required.")
    exact = [idx for idx, entry in enumerate(entries) if entry.get("id") == ref]
    if exact:
        return exact[0]
    prefixed = [
        idx for idx, entry in enumerate(entries) if str(entry.get("id", "")).startswith(ref)
    ]
    if not prefixed:
        raise ValueError(f"No session entry matches id {ref!r}.")
    if len(prefixed) > 1:
        matched = ", ".join(str(entries[idx].get("id")) for idx in prefixed[:5])
        raise ValueError(f"Entry id {ref!r} is ambiguous; matches: {matched} ...")
    return prefixed[0]


def find_entry(entries: list[dict[str, Any]], reference: str) -> dict[str, Any]:
    """按精确 ID 或唯一前缀读取条目。"""
    return entries[find_entry_index(entries, reference)]
