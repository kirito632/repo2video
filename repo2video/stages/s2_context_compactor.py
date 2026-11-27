"""Stage 2 (S2_EXPLORE_FACTS) 无死锁分层上下文压缩器。

三大机制：
1. 活跃窗口重复读取去重：仅拦截当前仍完整保留在上下文中（unmasked）且未处于宿主纠错期的重复 `read_repo_file` 区间；
   一旦观测已被折叠或触发宿主引用驳回，后续重读一律放行并刷新窗口，彻底杜绝死锁。
2. 带符号行号锚点的 Observation Masking：保留最近 `K` 轮完整工具观测；超出软阈值时将早期观测确定性折叠为
   结构化摘要（保留 `<untrusted_repo_data>` 围栏、精确起止行号、区间内 `symbol@L<line>` 锚点、首尾行预览与观测 SHA-256）。
3. 硬阈值收敛保护：接近步数或上下文硬上限时注入收敛提示，引导模型及时调用 `submit_fact_drafts`。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from repo2video.infra.atomic_io import sha256_text
from repo2video.infra.repo_tools import MAX_READ_LINES, wrap_untrusted_repo_observation

DEFAULT_KEEP_RECENT_TURNS = 3
DEFAULT_SOFT_CHAR_THRESHOLD = 80_000
DEFAULT_HARD_CHAR_THRESHOLD = 140_000
DEFAULT_COMPACTION_COOLDOWN_STEPS = 2
_SMALL_LIST_KEEP_CHARS = 4_000

_READ_HEADER_RE = re.compile(
    r"^(?P<path>.+?)\s+\[kind=(?P<kind>[a-z_]+)\]\s+\(showing lines (?P<start>\d+)\.\.(?P<end>\d+) of (?P<total>\d+)\)$"
)
_NUMBERED_CODE_LINE_RE = re.compile(r"^\s*(\d+)\s*\|\s?(.*)$")

_SYMBOL_LINE_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Python / JS / TS / Go / Rust / Java / C++ class, struct, interface, type, enum, trait
    re.compile(
        r"^\s*(?:export\s+)?(?:default\s+)?(?:abstract\s+|pub(?:\([^)]*\))?\s+|static\s+|typedef\s+)?"
        r"(?:class|interface|type|struct|enum|trait)\s+([A-Za-z_][A-Za-z0-9_]*)"
    ),
    # Python / JS / TS / Go / Rust function or method
    re.compile(
        r"^\s*(?:export\s+)?(?:default\s+)?(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?"
        r"(?:function|fn|func|def)\s+(?:\([^)]+\)\s*)?([A-Za-z_][A-Za-z0-9_]*)"
    ),
    # C / C++ top-level function definitions (e.g. `static esp_err_t edge_storage_recover(...) {`)
    re.compile(
        r"^(?:static\s+|inline\s+|extern\s+)*(?:const\s+)?[A-Za-z_][A-Za-z0-9_\s\*]*?\s+"
        r"([A-Za-z_][A-Za-z0-9_]*)\s*\([^;]*\)\s*(?:\{|$)"
    ),
)

_C_CONTROL_KEYWORDS = frozenset({"if", "for", "while", "switch", "catch", "return", "sizeof", "else"})


def normalize_rel_path(path: str) -> str:
    cleaned = path.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned


def estimate_messages_chars(messages: list[dict[str, Any]]) -> int:
    total = 0
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, str):
            total += len(content)
        elif content is not None:
            total += len(json.dumps(content, ensure_ascii=False, default=str))
        if msg.get("tool_calls"):
            total += len(json.dumps(msg["tool_calls"], ensure_ascii=False, default=str))
    return total


def extract_symbol_anchors_from_numbered_output(raw_read_output: str, *, max_anchors: int = 24) -> list[str]:
    """从 `read_repo_file` 带行号输出中确定性提取 `symbol@L<line>` 锚点列表。"""
    anchors: list[str] = []
    seen: set[tuple[str, int]] = set()
    for line in raw_read_output.splitlines()[1:]:
        match = _NUMBERED_CODE_LINE_RE.match(line)
        if not match:
            continue
        lineno = int(match.group(1))
        code = match.group(2)
        stripped = code.strip()
        if not stripped or stripped.startswith(("#", "//", "/*", "*")):
            continue
        for pat in _SYMBOL_LINE_PATTERNS:
            sym_match = pat.match(code)
            if sym_match:
                name = sym_match.group(1)
                if name in _C_CONTROL_KEYWORDS:
                    continue
                key = (name, lineno)
                if key not in seen:
                    seen.add(key)
                    anchors.append(f"{name}@L{lineno}")
                break
        if len(anchors) >= max_anchors:
            break
    return anchors


@dataclass
class _TrackedObservation:
    step_number: int
    msg_index: int
    tool_name: str
    arguments: dict[str, Any]
    raw_observation: str
    masked: bool = False
    # For read_repo_file active-window deduplication
    posix_path: str = ""
    start_line: int = 0
    end_line: int = 0
    total_lines: int = 0
    evidence_kind: str = ""


@dataclass(frozen=True)
class CompactionReport:
    """单步上下文压缩的量化审计摘要。"""

    chars_before: int
    chars_after: int
    est_tokens_before: int
    est_tokens_after: int
    masked_count: int
    dedup_hits: int
    hard_convergence_injected: bool


class S2ContextCompactor:
    """S2 探索循环的确定性分层上下文压缩器（保证重读不死锁且保留符号行号锚点）。"""

    def __init__(
        self,
        *,
        keep_recent_turns: int = DEFAULT_KEEP_RECENT_TURNS,
        soft_char_threshold: int = DEFAULT_SOFT_CHAR_THRESHOLD,
        hard_char_threshold: int = DEFAULT_HARD_CHAR_THRESHOLD,
        cooldown_steps: int = DEFAULT_COMPACTION_COOLDOWN_STEPS,
    ) -> None:
        self.keep_recent_turns = max(1, keep_recent_turns)
        self.soft_char_threshold = max(1000, soft_char_threshold)
        self.hard_char_threshold = max(self.soft_char_threshold, hard_char_threshold)
        self.cooldown_steps = max(1, cooldown_steps)
        self._observations: list[_TrackedObservation] = []
        self._correction_bypass_active = False
        self._hard_convergence_injected = False
        self._last_compaction_step = -999
        self.dedup_hits = 0
        self.total_masked = 0

    def notify_host_citation_rejected(self) -> None:
        """宿主驳回引用后激活重读放行标记，防止去重器阻止模型重新核对源码。"""
        self._correction_bypass_active = True

    def check_duplicate_read(
        self,
        relative_path: str,
        line_start: int,
        line_end: int | None,
    ) -> str | None:
        """仅当目标区间仍完整存在于未折叠（unmasked）活跃窗口且未处于纠错期时拦截重复读取。"""
        if self._correction_bypass_active:
            return None
        norm_path = normalize_rel_path(relative_path)
        req_start = max(1, int(line_start))
        req_end = (
            max(req_start, int(line_end))
            if line_end is not None
            else req_start + MAX_READ_LINES - 1
        )
        for obs in reversed(self._observations):
            if obs.masked or obs.tool_name != "read_repo_file":
                continue
            if obs.posix_path != norm_path or obs.start_line <= 0:
                continue
            # If the previous read already reached EOF, any open-ended or clamped request inside it is covered
            effective_req_end = min(req_end, obs.total_lines) if obs.total_lines > 0 else req_end
            if obs.start_line <= req_start and obs.end_line >= effective_req_end:
                self.dedup_hits += 1
                return (
                    f"Already present in full at step {obs.step_number} "
                    f"({obs.posix_path}:{obs.start_line}-{obs.end_line}); "
                    "reuse it or read another range."
                )
        return None

    def register_observation(
        self,
        *,
        step_number: int,
        msg_index: int,
        tool_name: str,
        arguments: dict[str, Any],
        raw_observation: str,
        failed: bool = False,
    ) -> None:
        """登记新工具观测；若为成功 `read_repo_file`，解析精确行号区间并结束纠错旁路。"""
        if failed:
            return
        obs = _TrackedObservation(
            step_number=step_number,
            msg_index=msg_index,
            tool_name=tool_name,
            arguments=dict(arguments),
            raw_observation=raw_observation,
        )
        if tool_name == "read_repo_file":
            first_line = raw_observation.splitlines()[0] if raw_observation else ""
            header_match = _READ_HEADER_RE.match(first_line.strip())
            if header_match:
                obs.posix_path = normalize_rel_path(header_match.group("path"))
                obs.evidence_kind = header_match.group("kind")
                obs.start_line = int(header_match.group("start"))
                obs.end_line = int(header_match.group("end"))
                obs.total_lines = int(header_match.group("total"))
            else:
                obs.posix_path = normalize_rel_path(str(arguments.get("relative_path", "")))
            # A fresh read refreshes the active window and clears the one-shot bypass flag
            self._correction_bypass_active = False
        self._observations.append(obs)

    def compact_if_needed(
        self,
        messages: list[dict[str, Any]],
        *,
        current_step: int,
        max_steps: int,
    ) -> CompactionReport | None:
        """超软阈值时折叠活跃窗口之外的早期观测；接近硬上限时注入收敛提示。"""
        chars_before = estimate_messages_chars(messages)
        masked_now = 0

        # High-Watermark Batch Compaction (KV Prefix Cache friendly):
        # Do NOT mutate earlier messages on short runs below soft_char_threshold;
        # only batch-fold older observations once total context crosses the high watermark
        # and cooldown has elapsed, preserving current_step and recent K turns intact.
        cooldown_ready = (current_step - self._last_compaction_step) >= self.cooldown_steps
        if chars_before >= self.soft_char_threshold and cooldown_ready:
            unmasked_steps = sorted({o.step_number for o in self._observations if not o.masked})
            protected_steps = set(unmasked_steps[-self.keep_recent_turns :]) if unmasked_steps else set()
            protected_steps.add(current_step)
            for obs in self._observations:
                if obs.masked or obs.step_number in protected_steps:
                    continue
                if obs.tool_name == "list_repo_files" and len(obs.raw_observation) < _SMALL_LIST_KEEP_CHARS:
                    continue
                if 0 <= obs.msg_index < len(messages):
                    summary_raw = self._build_masked_summary(obs)
                    messages[obs.msg_index]["content"] = wrap_untrusted_repo_observation(
                        obs.tool_name, summary_raw
                    )
                    obs.masked = True
                    masked_now += 1
                    self.total_masked += 1
            if masked_now > 0:
                self._last_compaction_step = current_step

        chars_after = estimate_messages_chars(messages)
        injected_convergence = False
        near_step_limit = current_step >= max(1, max_steps - 2)
        over_hard_budget = current_step >= 5 and chars_after >= self.hard_char_threshold
        if (near_step_limit or over_hard_budget) and not self._hard_convergence_injected:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "Context/step budget is nearly exhausted. Stop broad exploration and call "
                        "`submit_fact_drafts` NOW with 4–20 verified FactDraft citations grounded in "
                        "exact observed file paths and line ranges (<= 80 lines each)."
                    ),
                }
            )
            self._hard_convergence_injected = True
            injected_convergence = True
            chars_after = estimate_messages_chars(messages)

        if masked_now == 0 and not injected_convergence:
            return None

        return CompactionReport(
            chars_before=chars_before,
            chars_after=chars_after,
            est_tokens_before=max(1, chars_before // 4),
            est_tokens_after=max(1, chars_after // 4),
            masked_count=masked_now,
            dedup_hits=self.dedup_hits,
            hard_convergence_injected=injected_convergence,
        )

    @staticmethod
    def _build_masked_summary(obs: _TrackedObservation) -> str:
        obs_sha = sha256_text(obs.raw_observation)[:16]
        lines = obs.raw_observation.splitlines()
        if obs.tool_name == "read_repo_file" and obs.posix_path:
            anchors = extract_symbol_anchors_from_numbered_output(obs.raw_observation)
            code_lines = [ln for ln in lines[1:] if _NUMBERED_CODE_LINE_RE.match(ln)]
            first_preview = code_lines[0].strip()[:120] if code_lines else ""
            last_preview = code_lines[-1].strip()[:120] if len(code_lines) > 1 else ""
            anchor_text = ", ".join(anchors) if anchors else "(none)"
            parts = [
                f"[COMPACTED step={obs.step_number} tool=read_repo_file obs_sha256={obs_sha}]",
                f"file={obs.posix_path} [kind={obs.evidence_kind or 'unknown'}] lines={obs.start_line}..{obs.end_line} (of {obs.total_lines})",
                f"symbol_anchors: {anchor_text}",
            ]
            if first_preview:
                parts.append(f"first_line: {first_preview}")
            if last_preview:
                parts.append(f"last_line: {last_preview}")
            parts.append("Note: full source lines were compacted; re-read exact sub-range with read_repo_file if needed.")
            return "\n".join(parts)

        # Compact summary for search_repo_files / list_repo_files / outline_repo_symbols
        preview_lines = [ln[:120] for ln in lines[:4]]
        tail_line = lines[-1][:120] if len(lines) > 4 else ""
        args_brief = json.dumps(obs.arguments, ensure_ascii=False, sort_keys=True)
        parts = [
            f"[COMPACTED step={obs.step_number} tool={obs.tool_name} obs_sha256={obs_sha}]",
            f"args={args_brief} total_lines={len(lines)}",
            "head_preview:",
            *preview_lines,
        ]
        if tail_line:
            parts.append(f"tail_preview: {tail_line}")
        return "\n".join(parts)
