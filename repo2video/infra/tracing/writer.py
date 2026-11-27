"""Append-only JSONL v2.1 审计日志写入器（移植自 DM-Code-Agent 并扩展阶段状态机与 Gate 审计事件）。"""

from __future__ import annotations

import json
import os
import platform
import re
import sys
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

from repo2video.infra.llm.base import LLMUsage, bind_llm_usage_callback

from .session import new_entry_id

TRACE_SCHEMA_VERSION = "2.1"
SENSITIVE_ENV_MARKERS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL")

_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]{8,}", re.IGNORECASE)
_SK_RE = re.compile(r"\b(sk-[A-Za-z0-9_\-]{12,}|AIza[0-9A-Za-z_\-]{20,})\b")


class TraceWriter:
    """带树状 `id/parent_id` 与自动敏感词脱敏的追加式 JSONL 审计日志器。"""

    def __init__(
        self,
        path: str | Path,
        *,
        run_id: str | None = None,
        capture_llm_io: bool = False,
        fork_parent_id: str = "",
        redact: bool = True,
    ) -> None:
        self.path = Path(path)
        self.capture_llm_io = capture_llm_io
        self.redact = redact
        self.run_id = run_id or uuid.uuid4().hex
        self._handle: TextIO | None = None
        self._lock = threading.RLock()
        self._started = False
        self._ended = False
        self._seq = 0
        self._last_entry_id = fork_parent_id
        self._secret_values = self._collect_env_secrets() if redact else ()

    def __enter__(self) -> TraceWriter:
        self.open()
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        del traceback
        if exc is not None and self._started and not self._ended:
            self.record(
                "run_error",
                {
                    "error_type": getattr(exc_type, "__name__", str(exc_type)),
                    "message": str(exc),
                },
            )
        self.close()

    def open(self) -> None:
        with self._lock:
            if self._handle is None:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self._handle = self.path.open("a", encoding="utf-8")

    def close(self) -> None:
        with self._lock:
            if self._handle is not None:
                self._handle.flush()
                self._handle.close()
                self._handle = None

    @property
    def last_entry_id(self) -> str:
        with self._lock:
            return self._last_entry_id

    @contextmanager
    def llm_stage_scope(
        self,
        stage: str,
        *,
        parent_id: str | None = None,
        update_head: bool = True,
    ) -> Iterator[None]:
        """在当前上下文自动捕获全部 LLM/VLM 调用并写入 `llm_call` 事件。"""

        def _on_usage(usage: LLMUsage) -> None:
            self.record_llm_call(
                stage=stage,
                call_kind=usage.call_kind or "llm",
                model=usage.model,
                prompt_tokens=usage.prompt_tokens,
                completion_tokens=usage.completion_tokens,
                cached_tokens=usage.cached_tokens,
                total_tokens=usage.total_tokens,
                latency_ms=usage.latency_ms,
                estimated_cost_usd=usage.estimated_cost_usd,
                parent_id=parent_id,
                update_head=update_head,
            )

        with bind_llm_usage_callback(_on_usage):
            yield

    def start_run(self, target_input: str, *, metadata: dict[str, Any] | None = None) -> str:
        self._started = True
        self._ended = False
        return self.record(
            "run_start",
            {
                "schema_version": TRACE_SCHEMA_VERSION,
                "target_input": target_input,
                "cwd": str(Path.cwd()),
                "python": sys.version.split()[0],
                "platform": platform.platform(),
                "capture_llm_io": self.capture_llm_io,
                "metadata": metadata or {},
            },
        )

    def finish_run(self, *, status: str, duration_seconds: float, summary: dict[str, Any]) -> str:
        self._ended = True
        return self.record(
            "run_end",
            {
                "status": status,
                "duration_seconds": round(duration_seconds, 3),
                "summary": summary,
            },
        )

    def record_stage_transition(
        self,
        *,
        stage: str,
        phase: str,
        artifact_path: str = "",
        artifact_sha256: str = "",
        reused_cache: bool = False,
        detail: dict[str, Any] | None = None,
    ) -> str:
        return self.record(
            "stage_transition",
            {
                "stage": stage,
                "phase": phase,
                "artifact_path": artifact_path,
                "artifact_sha256": artifact_sha256,
                "reused_cache": reused_cache,
                "detail": detail or {},
            },
        )

    def record_tool_call(
        self,
        *,
        stage: str,
        step_number: int,
        tool_name: str,
        arguments: dict[str, Any],
        observation_chars: int,
        failed: bool = False,
        parent_id: str | None = None,
        update_head: bool = True,
    ) -> str:
        return self.record(
            "tool_call",
            {
                "stage": stage,
                "step_number": step_number,
                "tool_name": tool_name,
                "arguments": arguments,
                "observation_chars": observation_chars,
                "failed": failed,
            },
            parent_id=parent_id,
            update_head=update_head,
        )

    def record_llm_call(
        self,
        *,
        stage: str,
        call_kind: str,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        cached_tokens: int = 0,
        total_tokens: int = 0,
        latency_ms: float = 0.0,
        estimated_cost_usd: float | None = None,
        parent_id: str | None = None,
        update_head: bool = True,
    ) -> str:
        resolved_total = total_tokens if total_tokens > 0 else (prompt_tokens + completion_tokens)
        return self.record(
            "llm_call",
            {
                "stage": stage,
                "call_kind": call_kind,
                "model": model,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "cached_tokens": cached_tokens,
                "total_tokens": resolved_total,
                "latency_ms": round(latency_ms, 2),
                "estimated_cost_usd": estimated_cost_usd,
            },
            parent_id=parent_id,
            update_head=update_head,
        )

    def record_fact_verified(
        self,
        *,
        fact_id: str,
        posix_path: str,
        start_line: int,
        end_line: int,
        snippet_sha256: str,
    ) -> str:
        return self.record(
            "fact_verified",
            {
                "fact_id": fact_id,
                "posix_path": posix_path,
                "start_line": start_line,
                "end_line": end_line,
                "snippet_sha256": snippet_sha256,
            },
        )

    def record_gate_check(
        self,
        *,
        scene_id: str,
        gate: str,
        attempt: int,
        passed: bool,
        issue_count: int,
        issues: list[dict[str, Any]],
    ) -> str:
        return self.record(
            "gate_check",
            {
                "scene_id": scene_id,
                "gate": gate,
                "attempt": attempt,
                "passed": passed,
                "issue_count": issue_count,
                "issues": issues,
            },
        )

    def record_scene_degraded(
        self,
        *,
        scene_id: str,
        from_archetype: str,
        to_archetype: str,
        reason: str,
    ) -> str:
        return self.record(
            "scene_degraded",
            {
                "scene_id": scene_id,
                "from_archetype": from_archetype,
                "to_archetype": to_archetype,
                "reason": reason,
            },
        )

    def record(
        self,
        event: str,
        payload: dict[str, Any],
        *,
        parent_id: str | None = None,
        update_head: bool = True,
    ) -> str:
        with self._lock:
            self.open()
            assert self._handle is not None
            self._seq += 1
            entry_id = new_entry_id(self.run_id, self._seq)
            resolved_parent = self._last_entry_id if parent_id is None else parent_id
            sanitized_payload = self._sanitize(payload) if self.redact else payload
            envelope = {
                "id": entry_id,
                "parent_id": resolved_parent,
                "run_id": self.run_id,
                "seq": self._seq,
                "timestamp": datetime.now(UTC).isoformat(),
                "event": event,
                "payload": sanitized_payload,
            }
            self._handle.write(json.dumps(envelope, ensure_ascii=False) + "\n")
            self._handle.flush()
            if update_head:
                self._last_entry_id = entry_id
            return entry_id

    @staticmethod
    def _collect_env_secrets() -> tuple[str, ...]:
        secrets: list[str] = []
        for name, value in os.environ.items():
            upper = name.upper()
            if any(marker in upper for marker in SENSITIVE_ENV_MARKERS) and len(value) >= 8:
                secrets.append(value)
        secrets.sort(key=len, reverse=True)
        return tuple(secrets)

    def _sanitize(self, value: Any) -> Any:
        if isinstance(value, str):
            redacted = _BEARER_RE.sub(r"\1<REDACTED>", value)
            redacted = _SK_RE.sub("<REDACTED>", redacted)
            for secret in self._secret_values:
                if secret in redacted:
                    redacted = redacted.replace(secret, "<REDACTED>")
            return redacted
        if isinstance(value, dict):
            return {str(k): self._sanitize(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self._sanitize(item) for item in value]
        return value
