"""防灾难性回溯的超时正则引擎封装（移植自 DM-Code-Agent）。"""

from __future__ import annotations

from typing import Any

import regex

TIMEOUT_SECONDS = 2.0
TOTAL_BUDGET_SECONDS = 10.0

MULTILINE: int = int(regex.MULTILINE)
IGNORECASE: int = int(regex.IGNORECASE)
RegexError = regex.error


def compile_pattern(expression: str, flags: int = 0) -> Any:
    return regex.compile(expression, flags)


def escape(text: str) -> str:
    return str(regex.escape(text))


def finditer(pattern: Any, text: str, *, timeout: float = TIMEOUT_SECONDS) -> Any:
    return pattern.finditer(text, timeout=timeout)


def search(pattern: Any, text: str, *, timeout: float = TIMEOUT_SECONDS) -> Any:
    return pattern.search(text, timeout=timeout)
