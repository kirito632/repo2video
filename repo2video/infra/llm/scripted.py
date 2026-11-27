"""零 API Key 离线确定性脚本化客户端（供单测、CI 与故障注入回归集使用）。"""

from __future__ import annotations

import json
from collections import deque
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from .base import (
    LLMError,
    LLMResponse,
    LLMUsage,
    TModel,
    ToolDefinition,
    UsageCallback,
    emit_llm_usage,
    estimate_llm_cost_usd,
    parse_structured_json,
)


class ScriptedLLMClient:
    """按预设队列顺序返回工具调用或结构化 Pydantic 对象的离线测试替身。"""

    def __init__(
        self,
        *,
        tool_turns: Sequence[LLMResponse] = (),
        structured_turns: Sequence[BaseModel | dict[str, Any] | str] = (),
        vision_turns: Sequence[BaseModel | dict[str, Any] | str] = (),
        usage_turns: Sequence[LLMUsage] = (),
        model: str = "scripted-offline-v1",
        usage_callback: UsageCallback | None = None,
    ) -> None:
        self.model = model
        self.usage_callback = usage_callback
        self._tool_queue: deque[LLMResponse] = deque(tool_turns)
        self._structured_queue: deque[BaseModel | dict[str, Any] | str] = deque(structured_turns)
        self._vision_queue: deque[BaseModel | dict[str, Any] | str] = deque(vision_turns)
        self._usage_queue: deque[LLMUsage] = deque(usage_turns)
        self.recorded_calls: list[dict[str, Any]] = []

    def _emit_turn_usage(
        self,
        *,
        call_kind: str,
        messages: Sequence[dict[str, Any]],
        output_chars: int,
        explicit_usage: LLMUsage | None = None,
    ) -> LLMUsage:
        if explicit_usage is not None:
            usage = (
                replace(explicit_usage, call_kind=call_kind)
                if not explicit_usage.call_kind
                else explicit_usage
            )
        elif self._usage_queue:
            queued = self._usage_queue.popleft()
            usage = replace(queued, call_kind=call_kind) if not queued.call_kind else queued
        else:
            prompt_chars = sum(len(json.dumps(m, ensure_ascii=False, default=str)) for m in messages)
            prompt_tokens = max(1, prompt_chars // 4)
            completion_tokens = max(1, output_chars // 4)
            usage = LLMUsage(
                model=self.model,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cached_tokens=0,
                total_tokens=prompt_tokens + completion_tokens,
                estimated_cost_usd=estimate_llm_cost_usd(
                    self.model,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    cached_tokens=0,
                ),
                latency_ms=0.5,
                call_kind=call_kind,
            )
        emit_llm_usage(usage, self.usage_callback)
        return usage

    def respond_with_tools(
        self,
        messages: Sequence[dict[str, Any]],
        tools: Sequence[ToolDefinition],
        *,
        temperature: float = 0.2,
    ) -> LLMResponse:
        self.recorded_calls.append(
            {
                "kind": "tool",
                "message_count": len(messages),
                "tool_names": [t.name for t in tools],
                "temperature": temperature,
            }
        )
        if not self._tool_queue:
            raise LLMError("ScriptedLLMClient ran out of tool_turns.")
        resp = self._tool_queue.popleft()
        out_chars = len(resp.text) + sum(
            len(tc.name) + len(json.dumps(tc.arguments, ensure_ascii=False))
            for tc in resp.tool_calls
        )
        usage = self._emit_turn_usage(
            call_kind="tool",
            messages=messages,
            output_chars=out_chars,
            explicit_usage=resp.usage,
        )
        return replace(resp, usage=usage) if resp.usage is None else resp

    def respond_structured(
        self,
        messages: Sequence[dict[str, Any]],
        schema: type[TModel],
        *,
        temperature: float = 0.2,
    ) -> TModel:
        self.recorded_calls.append(
            {
                "kind": "structured",
                "schema": schema.__name__,
                "message_count": len(messages),
                "temperature": temperature,
            }
        )
        if not self._structured_queue:
            raise LLMError(f"ScriptedLLMClient ran out of structured_turns for {schema.__name__}.")
        parsed = self._coerce_turn(self._structured_queue.popleft(), schema)
        self._emit_turn_usage(
            call_kind="structured",
            messages=messages,
            output_chars=len(parsed.model_dump_json()),
        )
        return parsed

    def respond_vision_structured(
        self,
        messages: Sequence[dict[str, Any]],
        image_paths: Sequence[Path],
        schema: type[TModel],
        *,
        temperature: float = 0.1,
    ) -> TModel:
        self.recorded_calls.append(
            {
                "kind": "vision",
                "schema": schema.__name__,
                "image_paths": [p.as_posix() for p in image_paths],
                "message_count": len(messages),
                "temperature": temperature,
            }
        )
        if not self._vision_queue:
            raise LLMError(f"ScriptedLLMClient ran out of vision_turns for {schema.__name__}.")
        parsed = self._coerce_turn(self._vision_queue.popleft(), schema)
        self._emit_turn_usage(
            call_kind="vision",
            messages=messages,
            output_chars=len(parsed.model_dump_json()),
        )
        return parsed

    @staticmethod
    def _coerce_turn(item: BaseModel | dict[str, Any] | str, schema: type[TModel]) -> TModel:
        if isinstance(item, schema):
            return item
        if isinstance(item, BaseModel):
            return schema.model_validate(item.model_dump())
        if isinstance(item, dict):
            return schema.model_validate(item)
        return parse_structured_json(item, schema)
