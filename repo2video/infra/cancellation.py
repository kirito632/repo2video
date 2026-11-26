"""协作式运行级取消令牌与双段式 SIGINT 处理器（移植自 DM-Code-Agent）。"""

from __future__ import annotations

import contextlib
import contextvars
import signal
import sys
import threading
from types import FrameType
from typing import Any


class CancellationToken:
    """线程安全的单向取消标志（一旦取消不可撤销）。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cancelled = False
        self._reason = ""

    def cancel(self, reason: str = "cancelled") -> None:
        with self._lock:
            if not self._cancelled:
                self._cancelled = True
                self._reason = str(reason or "cancelled")

    @property
    def is_cancelled(self) -> bool:
        return self._cancelled

    @property
    def reason(self) -> str:
        return self._reason or "cancelled"


_current: contextvars.ContextVar[CancellationToken | None] = contextvars.ContextVar(
    "repo2video_cancel_token", default=None
)


def current_token() -> CancellationToken | None:
    return _current.get()


def set_current_token(token: CancellationToken) -> contextvars.Token[CancellationToken | None]:
    return _current.set(token)


def reset_current_token(handle: contextvars.Token[CancellationToken | None]) -> None:
    _current.reset(handle)


def is_cancelled() -> bool:
    token = current_token()
    return bool(token is not None and token.is_cancelled)


def cancel_current(reason: str = "cancelled") -> bool:
    token = current_token()
    if token is None:
        return False
    token.cancel(reason)
    return True


class GracefulInterruptHandler:
    """第一次 Ctrl-C 设置取消令牌优雅收尾，第二次恢复默认行为立即中断。"""

    def __init__(self) -> None:
        self._installed = False
        self._pressed = False
        self._previous: Any = None

    def install(self) -> bool:
        if self._installed:
            return True
        try:
            self._previous = signal.getsignal(signal.SIGINT)
            signal.signal(signal.SIGINT, self._handle)
        except (ValueError, OSError):
            return False
        self._installed = True
        return True

    def restore(self) -> None:
        if not self._installed:
            return
        previous = self._previous if self._previous is not None else signal.default_int_handler
        with contextlib.suppress(ValueError, OSError):
            signal.signal(signal.SIGINT, previous)
        self._installed = False

    def _handle(self, signum: int, frame: FrameType | None) -> None:
        del signum, frame
        token = current_token()
        if self._pressed or token is None:
            self.restore()
            raise KeyboardInterrupt
        self._pressed = True
        token.cancel("keyboard interrupt")
        print(
            "\n[取消] 收到 Ctrl-C：当前阶段原子收尾后停止；再按一次立即退出。",
            file=sys.stderr,
        )
