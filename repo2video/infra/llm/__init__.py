"""Modernized LLM & VLM client abstractions supporting native tool calling and Pydantic structured outputs."""

from __future__ import annotations

from .base import (
    BaseSDKClient,
    LLMClientProtocol,
    LLMError,
    LLMResponse,
    ToolCall,
    ToolCallingNotSupportedError,
    ToolDefinition,
)
from .providers import ClaudeProvider, GeminiProvider, OpenAIProvider, create_llm_client
from .scripted import ScriptedLLMClient

__all__ = [
    "BaseSDKClient",
    "ClaudeProvider",
    "GeminiProvider",
    "LLMClientProtocol",
    "LLMError",
    "LLMResponse",
    "OpenAIProvider",
    "ScriptedLLMClient",
    "ToolCall",
    "ToolCallingNotSupportedError",
    "ToolDefinition",
    "create_llm_client",
]
