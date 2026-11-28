"""有界并发执行器：跨线程传播 ContextVar 取消令牌并保持输入顺序。"""

from __future__ import annotations

import contextvars
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import TypeVar

from .cancellation import current_token, is_cancelled

T = TypeVar("T")
R = TypeVar("R")


class OperationCancelledError(RuntimeError):
    """取消令牌触发时抛出的运行时异常。"""


def _raise_if_cancelled() -> None:
    if is_cancelled():
        token = current_token()
        reason = token.reason if token is not None else "cancelled"
        raise OperationCancelledError(f"Operation cancelled: {reason}")


def run_bounded_parallel(
    items: Sequence[T],
    fn: Callable[[T], R],
    *,
    max_workers: int = 4,
    check_cancelled: bool = True,
) -> list[R]:
    """按有界线程池并发执行 `fn(item)`，传播父线程 ContextVar 并按输入顺序返回结果。"""
    if not items:
        return []
    if check_cancelled:
        _raise_if_cancelled()

    workers = max(1, min(max_workers, len(items)))
    if workers == 1:
        results: list[R] = []
        for item in items:
            if check_cancelled:
                _raise_if_cancelled()
            results.append(fn(item))
        return results

    def _run_with_check(item: T) -> R:
        if check_cancelled:
            _raise_if_cancelled()
        return fn(item)

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = []
        for item in items:
            if check_cancelled:
                _raise_if_cancelled()
            ctx = contextvars.copy_context()
            futures.append(executor.submit(ctx.run, _run_with_check, item))
        return [fut.result() for fut in futures]
