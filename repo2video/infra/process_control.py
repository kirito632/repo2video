"""跨平台子进程树控制、密钥环境变量剥离与受管命令执行。"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .cancellation import CancellationToken, current_token

REAP_TIMEOUT_SECONDS = 5.0
POLL_INTERVAL_SECONDS = 0.05

TERMINATED = "terminated"
DEGRADED = "degraded"
FAILED = "failed"
NOT_RUNNING = "not_running"

SENSITIVE_ENV_SUBSTRINGS: tuple[str, ...] = (
    "API_KEY",
    "SECRET",
    "TOKEN",
    "PASSWORD",
    "CREDENTIAL",
    "PRIVATE_KEY",
)


@dataclass(frozen=True)
class Termination:
    """一次进程树终止尝试的结果记录。"""

    method: str
    outcome: str
    detail: str = ""


@dataclass(frozen=True)
class ManagedProcessResult:
    """受管外部命令（git / ffprobe / pnpm remotion / playwright）执行结果。"""

    args: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str
    duration_seconds: float
    timed_out: bool = False
    cancelled: bool = False
    termination: Termination | None = None


def build_sanitized_subprocess_env(
    *,
    extra_env: Mapping[str, str] | None = None,
    allow_keys: Iterable[str] = (),
    scrub_secrets: bool = True,
) -> dict[str, str]:
    """构造子进程环境变量字典。默认剥离 API Key / Token 等敏感凭证，防止泄露给 git 或渲染器子进程。"""
    allowed_upper = {k.upper() for k in allow_keys}
    result: dict[str, str] = {}
    for key, value in os.environ.items():
        upper = key.upper()
        if (
            scrub_secrets
            and upper not in allowed_upper
            and any(marker in upper for marker in SENSITIVE_ENV_SUBSTRINGS)
        ):
            continue
        result[key] = value

    if extra_env is not None:
        result.update(extra_env)
    return result


def terminate_process_tree(
    process: subprocess.Popen[Any], *, job: int | None = None
) -> Termination:
    """同步、有界、不抛异常地终止整棵子进程树。"""
    if process.poll() is not None:
        return Termination("", NOT_RUNNING)
    if sys.platform == "win32":
        if job is not None and _terminate_job(job):
            return Termination("job", TERMINATED)
        return _terminate_windows(process)
    return _terminate_posix(process)


def create_kill_job(process: subprocess.Popen[Any]) -> int | None:
    """Windows 下将子进程加入 KILL_ON_JOB_CLOSE 作业对象；其他平台返回 None。"""
    if sys.platform != "win32":
        return None
    handle = getattr(process, "_handle", None)
    if not isinstance(handle, int):
        return None
    from . import _win_job

    return _win_job.attach(handle)


def close_kill_job(job: int | None) -> None:
    """关闭作业句柄，确保任何残留孙进程（如 Chromium / Node worker）一并被内核回收。"""
    if job is None or sys.platform != "win32":
        return
    from . import _win_job

    _win_job.close(job)


def run_managed_command(
    args: Sequence[str],
    *,
    cwd: str | Path | None = None,
    env: Mapping[str, str] | None = None,
    allow_env_keys: Iterable[str] = (),
    scrub_secrets: bool = True,
    timeout_seconds: float = 300.0,
    cancel_token: CancellationToken | None = None,
) -> ManagedProcessResult:
    """在独立进程组 / Windows 作业对象与净化的环境变量下运行子进程。"""
    if not args:
        raise ValueError("args must not be empty.")
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be > 0.")

    token = cancel_token if cancel_token is not None else current_token()
    merged_env = build_sanitized_subprocess_env(
        extra_env=env,
        allow_keys=allow_env_keys,
        scrub_secrets=scrub_secrets,
    )

    popen_kwargs: dict[str, Any] = {
        "cwd": str(cwd) if cwd is not None else None,
        "env": merged_env,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if sys.platform == "win32":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        popen_kwargs["start_new_session"] = True

    started = time.monotonic()
    process = subprocess.Popen(list(args), **popen_kwargs)
    job = create_kill_job(process)

    stdout_chunks: list[str] = []
    stderr_chunks: list[str] = []

    def _drain(stream: Any, sink: list[str]) -> None:
        if stream is None:
            return
        try:
            sink.append(stream.read())
        finally:
            stream.close()

    out_thread = threading.Thread(target=_drain, args=(process.stdout, stdout_chunks), daemon=True)
    err_thread = threading.Thread(target=_drain, args=(process.stderr, stderr_chunks), daemon=True)
    out_thread.start()
    err_thread.start()

    timed_out = False
    cancelled = False
    termination: Termination | None = None

    try:
        while process.poll() is None:
            if token is not None and token.is_cancelled:
                cancelled = True
                termination = terminate_process_tree(process, job=job)
                break
            if (time.monotonic() - started) >= timeout_seconds:
                timed_out = True
                termination = terminate_process_tree(process, job=job)
                break
            time.sleep(POLL_INTERVAL_SECONDS)

        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(timeout=REAP_TIMEOUT_SECONDS)
    finally:
        close_kill_job(job)
        out_thread.join(timeout=REAP_TIMEOUT_SECONDS)
        err_thread.join(timeout=REAP_TIMEOUT_SECONDS)

    duration = time.monotonic() - started
    returncode = process.returncode if process.returncode is not None else -1
    return ManagedProcessResult(
        args=tuple(args),
        returncode=returncode,
        stdout="".join(stdout_chunks),
        stderr="".join(stderr_chunks),
        duration_seconds=duration,
        timed_out=timed_out,
        cancelled=cancelled,
        termination=termination,
    )


def _terminate_job(job: int) -> bool:
    from . import _win_job

    return _win_job.terminate(job)


def _terminate_windows(process: subprocess.Popen[Any]) -> Termination:
    completed = subprocess.run(
        ["taskkill", "/F", "/T", "/PID", str(process.pid)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if completed.returncode == 0:
        return Termination("taskkill", TERMINATED)

    detail = (completed.stderr or completed.stdout or "").strip()
    try:
        process.kill()
    except OSError as exc:
        return Termination("taskkill", FAILED, detail or str(exc))
    return Termination("kill", DEGRADED, detail)


def _terminate_posix(process: subprocess.Popen[Any]) -> Termination:
    getpgid = getattr(os, "getpgid", None)
    killpg = getattr(os, "killpg", None)
    sigkill = getattr(signal, "SIGKILL", None)
    if getpgid is None or killpg is None or sigkill is None:  # pragma: no cover
        return _kill_direct(process, "当前平台缺少进程组原语")

    try:
        process_group = getpgid(process.pid)
        agent_group = getpgid(0)
    except OSError as exc:
        return _kill_direct(process, str(exc))

    if process_group == agent_group:
        return _kill_direct(process, "子进程未启用独立进程组")

    try:
        killpg(process_group, sigkill)
    except OSError as exc:
        return _kill_direct(process, str(exc))
    return Termination("killpg", TERMINATED)


def _kill_direct(process: subprocess.Popen[Any], detail: str) -> Termination:
    try:
        process.kill()
    except OSError as exc:
        return Termination("kill", FAILED, str(exc))
    return Termination("kill", DEGRADED, detail)
