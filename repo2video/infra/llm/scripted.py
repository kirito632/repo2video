"""零 API Key 离线确定性脚本化客户端（供单测、CI 与故障注入回归集使用）。"""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from .base import LLMError, LLMResponse, TModel, ToolDefinition, parse_structured_json


class ScriptedLLMClient:
    """按预设队列顺序返回工具调用或结构化 Pydantic 对象的离线测试替身。"""

    def __init__(
        self,
        *,
        tool_turns: Sequence[LLMResponse] = (),
        structured_turns: Sequence[BaseModel | dict[str, Any] | str] = (),
        vision_turns: Sequence[BaseModel | dict[str, Any] | str] = (),
        model: str = "scripted-offline-v1",
    ) -> None:
        self.model = model
        self._tool_queue: deque[LLMResponse] = deque(tool_turns)
        self._structured_queue: deque[BaseModel | dict[str, Any] | str] = deque(structured_turns)
        self._vision_queue: deque[BaseModel | dict[str, Any] | str] = deque(vision_turns)
        self.recorded_calls: list[dict[str, Any]] = []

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
        return self._tool_queue.popleft()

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
        return self._coerce_turn(self._structured_queue.popleft(), schema)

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
        return self._coerce_turn(self._vision_queue.popleft(), schema)

    @staticmethod
    def _coerce_turn(item: BaseModel | dict[str, Any] | str, schema: type[TModel]) -> TModel:
        if isinstance(item, schema):
            return item
        if isinstance(item, BaseModel):
            return schema.model_validate(item.model_dump())
        if isinstance(item, dict):
            return schema.model_validate(item)
        return parse_structured_json(item, schema)
