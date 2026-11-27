"""LLM / VLM 客户端核心契约（升级自 DM-Code-Agent base_client.py）。

关键升级：
1. 引入结构化 `LLMClientProtocol`（消除 DM-Code-Agent 中 ScriptedClient 无法继承 BaseLLMClient 的 mypy 技术债）。
2. 原生一等公民支持 `respond_structured(..., schema=PydanticModel)` 与多模态 `respond_vision_structured(..., image_paths=[...])`。
"""

from __future__ import annotations

import json
import threading
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel, ValidationError

TModel = TypeVar("TModel", bound=BaseModel)

RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({408, 409, 429, 500, 502, 503, 504})

_RETRYABLE_TOKENS = (
    "timed out",
    "timeout",
    "connection",
    "rate limit",
    "ratelimit",
    "overloaded",
    "temporarily unavailable",
    "internalserver",
    "serviceunavailable",
    "429",
    "502",
    "503",
    "504",
)


class LLMError(RuntimeError):
    """LLM / VLM 请求异常。`retryable=True` 表示网络瞬断或 429/5xx 可退避重试。"""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class ToolCallingNotSupportedError(LLMError):
    """目标模型不支持原生工具调用时抛出。"""

    def __init__(self, message: str) -> None:
        super().__init__(message, retryable=False)


@dataclass(frozen=True)
class ToolDefinition:
    """原生 Function / Tool Calling 工具描述。"""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    """模型返回的一次结构化工具调用。"""

    id: str
    name: str
    arguments: dict[str, Any]
    raw_arguments: str = ""
    parse_error: str = ""


@dataclass(frozen=True)
class LLMUsage:
    """单次底层 LLM/VLM API 调用的不可变 Token 与成本统计快照。"""

    model: str
    prompt_tokens: int
    completion_tokens: int
    cached_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float | None = None
    latency_ms: float = 0.0
    call_kind: str = ""


UsageCallback = Callable[[LLMUsage], None]

# (model_prefix_lowercase, (input_per_1m_usd, output_per_1m_usd, cached_input_per_1m_usd))
# 按前缀由具体到宽泛匹配，确保复用 OpenAIProvider 的 deepseek-* 等模型准确计价。
MODEL_PRICING_PER_1M_USD: tuple[tuple[str, tuple[float, float, float]], ...] = (
    ("gpt-4.1-mini", (0.40, 1.60, 0.10)),
    ("gpt-4.1-nano", (0.10, 0.40, 0.025)),
    ("gpt-4.1", (2.00, 8.00, 0.50)),
    ("gpt-5-mini", (0.25, 2.00, 0.025)),
    ("gpt-5-nano", (0.05, 0.40, 0.005)),
    ("gpt-5", (1.25, 10.00, 0.125)),
    ("deepseek-reasoner", (0.55, 2.19, 0.14)),
    ("deepseek-", (0.27, 1.10, 0.07)),
    ("gemini-2.5-flash", (0.30, 2.50, 0.075)),
    ("gemini-2.5-pro", (1.25, 10.00, 0.3125)),
    ("gemini-", (1.25, 10.00, 0.3125)),
    ("claude-haiku-", (0.80, 4.00, 0.08)),
    ("claude-opus-", (15.00, 75.00, 1.50)),
    ("claude-", (3.00, 15.00, 0.30)),
)

_CURRENT_USAGE_CALLBACK: ContextVar[UsageCallback | None] = ContextVar(
    "repo2video_current_llm_usage_callback",
    default=None,
)


def estimate_llm_cost_usd(
    model: str,
    *,
    prompt_tokens: int,
    completion_tokens: int,
    cached_tokens: int = 0,
) -> float | None:
    """按模型名前缀估算单次调用美元成本；未知模型返回 None 而不抛错。"""
    normalized = model.strip().lower()
    if not normalized:
        return None
    for prefix, (in_rate, out_rate, cached_rate) in MODEL_PRICING_PER_1M_USD:
        if normalized.startswith(prefix):
            safe_prompt = max(0, int(prompt_tokens))
            safe_cached = min(safe_prompt, max(0, int(cached_tokens)))
            safe_completion = max(0, int(completion_tokens))
            uncached_prompt = safe_prompt - safe_cached
            usd = (
                uncached_prompt * in_rate
                + safe_cached * cached_rate
                + safe_completion * out_rate
            ) / 1_000_000.0
            return round(usd, 6)
    return None


@contextmanager
def bind_llm_usage_callback(callback: UsageCallback | None) -> Iterator[None]:
    """在当前执行上下文绑定线程安全的 LLMUsage 回调（支持并发分支通过 copy_context 继承）。"""
    token = _CURRENT_USAGE_CALLBACK.set(callback)
    try:
        yield
    finally:
        _CURRENT_USAGE_CALLBACK.reset(token)


def emit_llm_usage(
    usage: LLMUsage,
    instance_callback: UsageCallback | None = None,
) -> None:
    """分发不可变 LLMUsage 到实例回调与当前上下文回调（避免共享实例跨线程覆盖）。"""
    ctx_callback = _CURRENT_USAGE_CALLBACK.get()
    if instance_callback is not None:
        instance_callback(usage)
    if ctx_callback is not None and ctx_callback is not instance_callback:
        ctx_callback(usage)


@dataclass(frozen=True)
class LLMResponse:
    """一次模型响应：包含可选文本与结构化工具调用列表。"""

    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw: Any = None
    usage: LLMUsage | None = None


@runtime_checkable
class LLMClientProtocol(Protocol):
    """所有真实云端客户端与离线测试 ScriptedLLMClient 共享的结构化协议。"""

    model: str

    def respond_with_tools(
        self,
        messages: Sequence[dict[str, Any]],
        tools: Sequence[ToolDefinition],
        *,
        temperature: float = 0.2,
    ) -> LLMResponse: ...

    def respond_structured(
        self,
        messages: Sequence[dict[str, Any]],
        schema: type[TModel],
        *,
        temperature: float = 0.2,
    ) -> TModel: ...

    def respond_vision_structured(
        self,
        messages: Sequence[dict[str, Any]],
        image_paths: Sequence[Path],
        schema: type[TModel],
        *,
        temperature: float = 0.1,
    ) -> TModel: ...


def classify_retryable_exception(exc: Exception) -> bool:
    status = getattr(exc, "status_code", None)
    if not isinstance(status, int):
        status = getattr(exc, "code", None)
    if isinstance(status, int) and status in RETRYABLE_STATUS_CODES:
        return True
    combined = f"{type(exc).__name__} {exc}".lower()
    return any(token in combined for token in _RETRYABLE_TOKENS)


def parse_tool_arguments(raw_arguments: Any) -> tuple[dict[str, Any], str, str]:
    if raw_arguments is None:
        return {}, "", ""
    if isinstance(raw_arguments, dict):
        return dict(raw_arguments), json.dumps(raw_arguments, ensure_ascii=False), ""
    if isinstance(raw_arguments, str):
        stripped = raw_arguments.strip()
        if not stripped:
            return {}, raw_arguments, ""
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError as exc:
            return {}, raw_arguments, f"Invalid tool arguments JSON: {exc}"
        if not isinstance(parsed, dict):
            return {}, raw_arguments, "Tool arguments must be a JSON object."
        return parsed, raw_arguments, ""
    return {}, str(raw_arguments), f"Unsupported tool arguments type: {type(raw_arguments).__name__}"


def parse_structured_json(raw_text: str, schema: type[TModel]) -> TModel:
    """将 JSON 字符串（容忍首尾 Markdown 围栏）严格校验解析为目标 Pydantic 模型。"""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 3 and lines[-1].strip() == "```":
            cleaned = "\n".join(lines[1:-1]).strip()
    try:
        return schema.model_validate_json(cleaned)
    except ValidationError as exc:
        raise LLMError(
            f"Structured output validation failed for {schema.__name__}: {exc}",
            retryable=False,
        ) from exc


class BaseSDKClient(ABC):
    """云端 SDK 客户端公共基类：统一指数退避重试与 Pydantic Schema 校验。"""

    def __init__(
        self,
        api_key: str,
        *,
        model: str,
        base_url: str = "",
        timeout: int = 300,
        respond_retries: int = 2,
        respond_retry_backoff: float = 1.0,
        usage_callback: UsageCallback | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("API key must not be empty.")
        if respond_retries < 0 or respond_retry_backoff < 0:
            raise ValueError("Retry parameters must be >= 0.")
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.respond_retries = respond_retries
        self.respond_retry_backoff = respond_retry_backoff
        self.usage_callback = usage_callback
        self._retry_lock = threading.Lock()
        self.total_respond_retries = 0

    def _emit_usage(self, usage: LLMUsage) -> LLMUsage:
        emit_llm_usage(usage, self.usage_callback)
        return usage

    def _execute_with_retry(self, fn: Callable[[], TResult]) -> TResult:
        attempts = self.respond_retries + 1
        for attempt in range(attempts):
            try:
                return fn()
            except LLMError as exc:
                is_last = attempt == attempts - 1
                if not exc.retryable or is_last:
                    raise
                with self._retry_lock:
                    self.total_respond_retries += 1
                if self.respond_retry_backoff > 0:
                    time.sleep(self.respond_retry_backoff * (2**attempt))
        raise LLMError("Exhausted retry budget.")

    def respond_with_tools(
        self,
        messages: Sequence[dict[str, Any]],
        tools: Sequence[ToolDefinition],
        *,
        temperature: float = 0.2,
    ) -> LLMResponse:
        return self._execute_with_retry(
            lambda: self._call_with_tools(messages, tools, temperature=temperature)
        )

    def respond_structured(
        self,
        messages: Sequence[dict[str, Any]],
        schema: type[TModel],
        *,
        temperature: float = 0.2,
    ) -> TModel:
        return self._execute_with_retry(
            lambda: self._call_structured(messages, schema, image_paths=(), temperature=temperature)
        )

    def respond_vision_structured(
        self,
        messages: Sequence[dict[str, Any]],
        image_paths: Sequence[Path],
        schema: type[TModel],
        *,
        temperature: float = 0.1,
    ) -> TModel:
        for img in image_paths:
            if not img.exists() or not img.is_file():
                raise FileNotFoundError(f"Vision input image not found: {img}")
        return self._execute_with_retry(
            lambda: self._call_structured(
                messages, schema, image_paths=image_paths, temperature=temperature
            )
        )

    @abstractmethod
    def _call_with_tools(
        self,
        messages: Sequence[dict[str, Any]],
        tools: Sequence[ToolDefinition],
        *,
        temperature: float,
    ) -> LLMResponse: ...

    @abstractmethod
    def _call_structured(
        self,
        messages: Sequence[dict[str, Any]],
        schema: type[TModel],
        *,
        image_paths: Sequence[Path],
        temperature: float,
    ) -> TModel: ...


TResult = TypeVar("TResult")
