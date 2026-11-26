"""Append-only JSONL v2.1 审计日志写入器（移植自 DM-Code-Agent 并扩展阶段状态机与 Gate 审计事件）。"""

from __future__ import annotations

import json
import os
import platform
import re
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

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
        if self._handle is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._handle = self.path.open("a", encoding="utf-8")

    def close(self) -> None:
        if self._handle is not None:
            self._handle.flush()
            self._handle.close()
            self._handle = None

    @property
    def last_entry_id(self) -> str:
        return self._last_entry_id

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

    def record(self, event: str, payload: dict[str, Any]) -> str:
        self.open()
        assert self._handle is not None
        self._seq += 1
        entry_id = new_entry_id(self.run_id, self._seq)
        sanitized_payload = self._sanitize(payload) if self.redact else payload
        envelope = {
            "id": entry_id,
            "parent_id": self._last_entry_id,
            "run_id": self.run_id,
            "seq": self._seq,
            "timestamp": datetime.now(UTC).isoformat(),
            "event": event,
            "payload": sanitized_payload,
        }
        self._handle.write(json.dumps(envelope, ensure_ascii=False) + "\n")
        self._handle.flush()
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
