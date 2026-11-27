"""Modernized LLM & VLM client abstractions supporting native tool calling and Pydantic structured outputs."""

from __future__ import annotations

from .base import (
    MODEL_PRICING_PER_1M_USD,
    BaseSDKClient,
    LLMClientProtocol,
    LLMError,
    LLMResponse,
    LLMUsage,
    ToolCall,
    ToolCallingNotSupportedError,
    ToolDefinition,
    UsageCallback,
    bind_llm_usage_callback,
    emit_llm_usage,
    estimate_llm_cost_usd,
)
from .providers import ClaudeProvider, GeminiProvider, OpenAIProvider, create_llm_client
from .scripted import ScriptedLLMClient

__all__ = [
    "MODEL_PRICING_PER_1M_USD",
    "BaseSDKClient",
    "ClaudeProvider",
    "GeminiProvider",
    "LLMClientProtocol",
    "LLMError",
    "LLMResponse",
    "LLMUsage",
    "OpenAIProvider",
    "ScriptedLLMClient",
    "ToolCall",
    "ToolCallingNotSupportedError",
    "ToolDefinition",
    "UsageCallback",
    "bind_llm_usage_callback",
    "create_llm_client",
    "emit_llm_usage",
    "estimate_llm_cost_usd",
]
