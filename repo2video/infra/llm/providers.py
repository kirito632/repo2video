"""OpenAI / Gemini / Claude 多模态与结构化输出客户端实现。"""

from __future__ import annotations

import base64
import json
import mimetypes
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, TypeVar, cast

from .base import (
    BaseSDKClient,
    LLMError,
    LLMResponse,
    LLMUsage,
    TModel,
    ToolCall,
    ToolDefinition,
    UsageCallback,
    classify_retryable_exception,
    estimate_llm_cost_usd,
    parse_structured_json,
    parse_tool_arguments,
)

_TCallResult = TypeVar("_TCallResult")


def _encode_image_data_url(path: Path) -> tuple[str, str]:
    mime, _ = mimetypes.guess_type(path.name)
    media_type = mime or "image/png"
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return media_type, b64


def _is_temperature_unsupported_error(exc: Exception) -> bool:
    """Detect reasoning-model HTTP 400 errors rejecting non-default temperature."""
    msg = str(exc).lower()
    if "temperature" not in msg:
        return False
    return any(
        token in msg
        for token in (
            "unsupported",
            "not support",
            "does not support",
            "only the default",
            "cannot be",
            "invalid_value",
            "not allowed",
        )
    )


def _call_with_temperature_fallback(
    call_fn: Callable[[dict[str, Any]], _TCallResult],
    base_kwargs: dict[str, Any],
    temperature: float,
) -> _TCallResult:
    try:
        return call_fn({**base_kwargs, "temperature": temperature})
    except Exception as exc:
        if _is_temperature_unsupported_error(exc):
            return call_fn(dict(base_kwargs))
        raise


def _int_attr(obj: Any, name: str) -> int:
    val = getattr(obj, name, 0)
    if isinstance(val, bool):
        return 0
    return int(val) if isinstance(val, int | float) and val > 0 else 0


class OpenAIProvider(BaseSDKClient):
    """OpenAI (及兼容 Chat Completions JSON Schema / Vision 的端点) 客户端。"""

    def __init__(
        self,
        api_key: str,
        *,
        model: str = "gpt-4.1",
        base_url: str = "",
        timeout: int = 90,
        respond_retries: int = 4,
        usage_callback: UsageCallback | None = None,
    ) -> None:
        from openai import OpenAI

        super().__init__(
            api_key,
            model=model,
            base_url=base_url,
            timeout=timeout,
            respond_retries=respond_retries,
            usage_callback=usage_callback,
        )
        kwargs: dict[str, Any] = {"api_key": self.api_key, "timeout": self.timeout, "max_retries": 0}
        if self.base_url:
            kwargs["base_url"] = self.base_url
        self._client = OpenAI(**kwargs)

    @staticmethod
    def _convert_messages(
        messages: Sequence[dict[str, Any]],
        *,
        image_paths: Sequence[Path] = (),
    ) -> list[dict[str, Any]]:
        converted: list[dict[str, Any]] = []
        for msg in messages:
            role = str(msg.get("role", "user"))
            if role == "assistant" and isinstance(msg.get("tool_calls"), list) and msg["tool_calls"]:
                converted_calls: list[dict[str, Any]] = []
                for idx, tc in enumerate(msg["tool_calls"]):
                    if not isinstance(tc, dict):
                        continue
                    tc_id = str(tc.get("id", "") or f"call_{idx + 1}")
                    fn_obj = tc.get("function")
                    if tc.get("type") == "function" and isinstance(fn_obj, dict):
                        raw_args = fn_obj.get("arguments", "{}")
                        args_str = (
                            raw_args
                            if isinstance(raw_args, str)
                            else json.dumps(raw_args or {}, ensure_ascii=False)
                        )
                        converted_calls.append(
                            {
                                "id": tc_id,
                                "type": "function",
                                "function": {
                                    "name": str(fn_obj.get("name", "")),
                                    "arguments": args_str,
                                },
                            }
                        )
                    else:
                        raw_args = tc.get("arguments", {})
                        args_str = (
                            raw_args
                            if isinstance(raw_args, str)
                            else json.dumps(raw_args or {}, ensure_ascii=False)
                        )
                        converted_calls.append(
                            {
                                "id": tc_id,
                                "type": "function",
                                "function": {
                                    "name": str(tc.get("name", "")),
                                    "arguments": args_str,
                                },
                            }
                        )
                raw_content = msg.get("content")
                text_content = str(raw_content) if raw_content not in (None, "") else None
                converted.append(
                    {
                        "role": "assistant",
                        "content": text_content,
                        "tool_calls": converted_calls,
                    }
                )
            elif role == "tool":
                converted.append(
                    {
                        "role": "tool",
                        "tool_call_id": str(msg.get("tool_call_id", "")),
                        "content": str(msg.get("content", "")),
                    }
                )
            else:
                converted.append({"role": role, "content": msg.get("content", "")})

        if image_paths:
            content_parts: list[dict[str, Any]] = []
            if converted and converted[-1].get("role") == "user":
                last = converted.pop()
                content_parts.append({"type": "text", "text": str(last.get("content", ""))})
            for img in image_paths:
                media_type, b64 = _encode_image_data_url(img)
                content_parts.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{media_type};base64,{b64}"},
                    }
                )
            converted.append({"role": "user", "content": content_parts})
        return converted

    def _emit_openai_usage(
        self,
        response: Any,
        *,
        call_kind: str,
        started: float,
    ) -> LLMUsage | None:
        raw_usage = getattr(response, "usage", None)
        if raw_usage is None:
            return None
        prompt_tokens = _int_attr(raw_usage, "prompt_tokens")
        completion_tokens = _int_attr(raw_usage, "completion_tokens")
        details = getattr(raw_usage, "prompt_tokens_details", None)
        cached_tokens = _int_attr(details, "cached_tokens") if details is not None else 0
        if cached_tokens == 0:
            # DeepSeek OpenAI-compatible API exposes prompt_cache_hit_tokens at top-level.
            cached_tokens = _int_attr(raw_usage, "prompt_cache_hit_tokens")
        total_tokens = _int_attr(raw_usage, "total_tokens") or (prompt_tokens + completion_tokens)
        usage = LLMUsage(
            model=self.model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cached_tokens=cached_tokens,
            total_tokens=total_tokens,
            estimated_cost_usd=estimate_llm_cost_usd(
                self.model,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cached_tokens=cached_tokens,
            ),
            latency_ms=round((time.monotonic() - started) * 1000.0, 2),
            call_kind=call_kind,
        )
        return self._emit_usage(usage)

    def _call_with_tools(
        self,
        messages: Sequence[dict[str, Any]],
        tools: Sequence[ToolDefinition],
        *,
        temperature: float,
    ) -> LLMResponse:
        started = time.monotonic()
        try:
            formatted = self._convert_messages(messages)
            openai_tools = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.parameters,
                    },
                }
                for tool in tools
            ]
            response = _call_with_temperature_fallback(
                lambda kw: self._client.chat.completions.create(**kw),
                {
                    "model": self.model,
                    "messages": cast(Any, formatted),
                    "tools": cast(Any, openai_tools),
                },
                temperature,
            )
            usage = self._emit_openai_usage(response, call_kind="tool", started=started)
            choice = response.choices[0].message
            text = (choice.content or "").strip()
            calls: list[ToolCall] = []
            for idx, tc in enumerate(choice.tool_calls or []):
                fn = getattr(tc, "function", None)
                if fn is None:
                    continue
                args, raw_args, err = parse_tool_arguments(getattr(fn, "arguments", None))
                calls.append(
                    ToolCall(
                        id=str(getattr(tc, "id", "") or f"call_{idx + 1}"),
                        name=str(getattr(fn, "name", "")),
                        arguments=args,
                        raw_arguments=raw_args,
                        parse_error=err,
                    )
                )
            return LLMResponse(text=text, tool_calls=calls, raw=response, usage=usage)
        except Exception as exc:
            raise LLMError(
                f"OpenAI tool call failed: {exc}", retryable=classify_retryable_exception(exc)
            ) from exc

    def _call_structured(
        self,
        messages: Sequence[dict[str, Any]],
        schema: type[TModel],
        *,
        image_paths: Sequence[Path],
        temperature: float,
    ) -> TModel:
        formatted = self._convert_messages(messages, image_paths=image_paths)
        call_kind = "vision" if image_paths else "structured"
        started = time.monotonic()

        try:
            parsed_resp = _call_with_temperature_fallback(
                lambda kw: self._client.beta.chat.completions.parse(**kw),
                {
                    "model": self.model,
                    "messages": cast(Any, formatted),
                    "response_format": schema,
                },
                temperature,
            )
            self._emit_openai_usage(parsed_resp, call_kind=call_kind, started=started)
            parsed_obj = parsed_resp.choices[0].message.parsed
            if parsed_obj is not None:
                return cast(TModel, parsed_obj)
            raw_content = parsed_resp.choices[0].message.content or ""
            return parse_structured_json(raw_content, schema)
        except LLMError:
            raise
        except Exception as exc:
            msg = str(exc)
            if (
                "Invalid schema for response_format" in msg
                or "response_format" in msg
                or "oneOf" in msg
                or "json_invalid" in msg
                or "Invalid JSON" in msg
            ):
                return self._call_structured_json_fallback(
                    formatted,
                    schema,
                    temperature=temperature,
                    call_kind=f"{call_kind}_fallback",
                )
            raise LLMError(
                f"OpenAI structured call failed: {exc}",
                retryable=classify_retryable_exception(exc),
            ) from exc

    def _call_structured_json_fallback(
        self,
        formatted: list[dict[str, Any]],
        schema: type[TModel],
        *,
        temperature: float,
        call_kind: str = "structured_fallback",
    ) -> TModel:
        """Fallback for OpenAI endpoints rejecting discriminated-union `oneOf` in strict json_schema."""
        schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False)
        fallback_messages = [
            *formatted,
            {
                "role": "user",
                "content": (
                    "Return ONLY a single valid JSON object instance strictly conforming to this JSON Schema "
                    "(no markdown fences, no extra keys, and do NOT wrap in {\"type\": \"json_object\"} or schema metadata):\n"
                    f"{schema_json}"
                ),
            },
        ]
        started = time.monotonic()
        try:
            resp = _call_with_temperature_fallback(
                lambda kw: self._client.chat.completions.create(**kw),
                {
                    "model": self.model,
                    "messages": cast(Any, fallback_messages),
                    "response_format": {"type": "json_object"},
                },
                temperature,
            )
            self._emit_openai_usage(resp, call_kind=call_kind, started=started)
            raw_content = resp.choices[0].message.content or ""
            return parse_structured_json(raw_content, schema)
        except LLMError:
            raise
        except Exception as exc:
            raise LLMError(
                f"OpenAI structured json_object fallback failed: {exc}",
                retryable=classify_retryable_exception(exc),
            ) from exc


class GeminiProvider(BaseSDKClient):
    """Google Gemini (google-genai SDK) 原生工具、Structured Outputs 与多模态客户端。"""

    def __init__(
        self,
        api_key: str,
        *,
        model: str = "gemini-2.5-pro",
        base_url: str = "",
        timeout: int = 90,
        respond_retries: int = 4,
        usage_callback: UsageCallback | None = None,
    ) -> None:
        from google import genai

        super().__init__(
            api_key,
            model=model,
            base_url=base_url,
            timeout=timeout,
            respond_retries=respond_retries,
            usage_callback=usage_callback,
        )
        self._client = genai.Client(api_key=self.api_key)

    def _emit_gemini_usage(
        self,
        response: Any,
        *,
        call_kind: str,
        started: float,
    ) -> LLMUsage | None:
        meta = getattr(response, "usage_metadata", None)
        if meta is None:
            return None
        prompt_tokens = _int_attr(meta, "prompt_token_count")
        candidates_tokens = _int_attr(meta, "candidates_token_count")
        thoughts_tokens = _int_attr(meta, "thoughts_token_count")
        completion_tokens = candidates_tokens + thoughts_tokens
        cached_tokens = _int_attr(meta, "cached_content_token_count")
        total_tokens = _int_attr(meta, "total_token_count") or (prompt_tokens + completion_tokens)
        usage = LLMUsage(
            model=self.model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cached_tokens=cached_tokens,
            total_tokens=total_tokens,
            estimated_cost_usd=estimate_llm_cost_usd(
                self.model,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cached_tokens=cached_tokens,
            ),
            latency_ms=round((time.monotonic() - started) * 1000.0, 2),
            call_kind=call_kind,
        )
        return self._emit_usage(usage)

    def _call_with_tools(
        self,
        messages: Sequence[dict[str, Any]],
        tools: Sequence[ToolDefinition],
        *,
        temperature: float,
    ) -> LLMResponse:
        started = time.monotonic()
        try:
            system_instruction, contents = self._convert_messages(messages, image_paths=())
            declarations = [
                {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters_json_schema": tool.parameters,
                }
                for tool in tools
            ]
            config: dict[str, Any] = {
                "tools": [{"function_declarations": declarations}],
                "temperature": temperature,
            }
            if system_instruction:
                config["system_instruction"] = system_instruction

            response = self._client.models.generate_content(
                model=self.model,
                contents=cast(Any, contents),
                config=cast(Any, config),
            )
            usage = self._emit_gemini_usage(response, call_kind="tool", started=started)
            text_parts: list[str] = []
            calls: list[ToolCall] = []
            candidates = getattr(response, "candidates", None) or []
            if candidates:
                parts = getattr(getattr(candidates[0], "content", None), "parts", None) or []
                for idx, part in enumerate(parts):
                    fn_call = getattr(part, "function_call", None)
                    if fn_call is not None:
                        raw_args = getattr(fn_call, "args", None)
                        args, raw_str, err = parse_tool_arguments(
                            dict(raw_args) if isinstance(raw_args, dict) else raw_args
                        )
                        calls.append(
                            ToolCall(
                                id=str(getattr(fn_call, "id", "") or f"gemini_call_{idx + 1}"),
                                name=str(getattr(fn_call, "name", "")),
                                arguments=args,
                                raw_arguments=raw_str,
                                parse_error=err,
                            )
                        )
                    elif isinstance(getattr(part, "text", None), str):
                        text_parts.append(part.text)
            return LLMResponse(
                text="\n".join(text_parts).strip(),
                tool_calls=calls,
                raw=response,
                usage=usage,
            )
        except Exception as exc:
            raise LLMError(
                f"Gemini tool call failed: {exc}", retryable=classify_retryable_exception(exc)
            ) from exc

    def _call_structured(
        self,
        messages: Sequence[dict[str, Any]],
        schema: type[TModel],
        *,
        image_paths: Sequence[Path],
        temperature: float,
    ) -> TModel:
        call_kind = "vision" if image_paths else "structured"
        started = time.monotonic()
        try:
            system_instruction, contents = self._convert_messages(messages, image_paths=image_paths)
            config: dict[str, Any] = {
                "response_mime_type": "application/json",
                "response_json_schema": schema.model_json_schema(),
                "temperature": temperature,
            }
            if system_instruction:
                config["system_instruction"] = system_instruction

            response = self._client.models.generate_content(
                model=self.model,
                contents=cast(Any, contents),
                config=cast(Any, config),
            )
            self._emit_gemini_usage(response, call_kind=call_kind, started=started)
            raw_text = getattr(response, "text", "") or ""
            return parse_structured_json(raw_text, schema)
        except LLMError:
            raise
        except Exception as exc:
            raise LLMError(
                f"Gemini structured call failed: {exc}",
                retryable=classify_retryable_exception(exc),
            ) from exc

    @staticmethod
    def _convert_messages(
        messages: Sequence[dict[str, Any]],
        *,
        image_paths: Sequence[Path],
    ) -> tuple[str | None, list[dict[str, Any]]]:
        system_instruction: str | None = None
        contents: list[dict[str, Any]] = []
        for msg in messages:
            role = str(msg.get("role", "user"))
            content = str(msg.get("content", ""))
            if role == "system":
                system_instruction = content
            elif role == "tool":
                part = {
                    "function_response": {
                        "name": str(msg.get("name", "")),
                        "response": {"result": content},
                    }
                }
                if contents and contents[-1].get("role") == "user":
                    contents[-1]["parts"].append(part)
                else:
                    contents.append({"role": "user", "parts": [part]})
            elif role == "assistant":
                parts: list[dict[str, Any]] = []
                if content:
                    parts.append({"text": content})
                for tc in msg.get("tool_calls") or []:
                    if isinstance(tc, dict):
                        parts.append(
                            {
                                "function_call": {
                                    "name": str(tc.get("name", "")),
                                    "args": dict(tc.get("arguments") or {}),
                                }
                            }
                        )
                if parts:
                    contents.append({"role": "model", "parts": parts})
            else:
                contents.append({"role": "user", "parts": [{"text": content}]})

        if image_paths:
            img_parts: list[dict[str, Any]] = []
            for img in image_paths:
                media_type, b64 = _encode_image_data_url(img)
                img_parts.append({"inline_data": {"mime_type": media_type, "data": b64}})
            if contents and contents[-1].get("role") == "user":
                contents[-1]["parts"].extend(img_parts)
            else:
                contents.append({"role": "user", "parts": img_parts})
        return system_instruction, contents


class ClaudeProvider(BaseSDKClient):
    """Anthropic Claude 原生工具、强制 Tool-Schema 结构化输出与多模态客户端。"""

    def __init__(
        self,
        api_key: str,
        *,
        model: str = "claude-sonnet-4-5",
        base_url: str = "",
        timeout: int = 90,
        respond_retries: int = 4,
        usage_callback: UsageCallback | None = None,
    ) -> None:
        import anthropic

        super().__init__(
            api_key,
            model=model,
            base_url=base_url,
            timeout=timeout,
            respond_retries=respond_retries,
            usage_callback=usage_callback,
        )
        kwargs: dict[str, Any] = {"api_key": self.api_key, "timeout": self.timeout, "max_retries": 0}
        if self.base_url:
            kwargs["base_url"] = self.base_url
        self._client = anthropic.Anthropic(**kwargs)

    def _emit_claude_usage(
        self,
        response: Any,
        *,
        call_kind: str,
        started: float,
    ) -> LLMUsage | None:
        raw_usage = getattr(response, "usage", None)
        if raw_usage is None:
            return None
        input_tokens = _int_attr(raw_usage, "input_tokens")
        cache_read = _int_attr(raw_usage, "cache_read_input_tokens")
        cache_creation = _int_attr(raw_usage, "cache_creation_input_tokens")
        prompt_tokens = input_tokens + cache_read + cache_creation
        completion_tokens = _int_attr(raw_usage, "output_tokens")
        total_tokens = prompt_tokens + completion_tokens
        usage = LLMUsage(
            model=self.model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cached_tokens=cache_read,
            total_tokens=total_tokens,
            estimated_cost_usd=estimate_llm_cost_usd(
                self.model,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cached_tokens=cache_read,
            ),
            latency_ms=round((time.monotonic() - started) * 1000.0, 2),
            call_kind=call_kind,
        )
        return self._emit_usage(usage)

    def _call_with_tools(
        self,
        messages: Sequence[dict[str, Any]],
        tools: Sequence[ToolDefinition],
        *,
        temperature: float,
    ) -> LLMResponse:
        started = time.monotonic()
        try:
            system_msg, claude_msgs = self._convert_messages(messages, image_paths=())
            claude_tools = [
                {
                    "name": tool.name,
                    "description": tool.description,
                    "input_schema": tool.parameters,
                }
                for tool in tools
            ]
            kwargs: dict[str, Any] = {
                "model": self.model,
                "messages": claude_msgs,
                "tools": claude_tools,
                "max_tokens": 8192,
                "temperature": temperature,
            }
            if system_msg:
                kwargs["system"] = system_msg
            response = self._client.messages.create(**kwargs)
            usage = self._emit_claude_usage(response, call_kind="tool", started=started)
            text_parts: list[str] = []
            calls: list[ToolCall] = []
            for idx, block in enumerate(response.content):
                btype = getattr(block, "type", "")
                if btype == "tool_use":
                    args, raw_str, err = parse_tool_arguments(getattr(block, "input", None))
                    calls.append(
                        ToolCall(
                            id=str(getattr(block, "id", "") or f"toolu_{idx + 1}"),
                            name=str(getattr(block, "name", "")),
                            arguments=args,
                            raw_arguments=raw_str,
                            parse_error=err,
                        )
                    )
                elif isinstance(getattr(block, "text", None), str):
                    text_parts.append(block.text)
            return LLMResponse(
                text="\n".join(text_parts).strip(),
                tool_calls=calls,
                raw=response,
                usage=usage,
            )
        except Exception as exc:
            raise LLMError(
                f"Claude tool call failed: {exc}", retryable=classify_retryable_exception(exc)
            ) from exc

    def _call_structured(
        self,
        messages: Sequence[dict[str, Any]],
        schema: type[TModel],
        *,
        image_paths: Sequence[Path],
        temperature: float,
    ) -> TModel:
        call_kind = "vision" if image_paths else "structured"
        started = time.monotonic()
        try:
            system_msg, claude_msgs = self._convert_messages(messages, image_paths=image_paths)
            tool_name = "emit_structured_output"
            kwargs: dict[str, Any] = {
                "model": self.model,
                "messages": claude_msgs,
                "tools": [
                    {
                        "name": tool_name,
                        "description": f"Emit strictly validated {schema.__name__} JSON payload.",
                        "input_schema": schema.model_json_schema(),
                    }
                ],
                "tool_choice": {"type": "tool", "name": tool_name},
                "max_tokens": 8192,
                "temperature": temperature,
            }
            if system_msg:
                kwargs["system"] = system_msg
            response = self._client.messages.create(**kwargs)
            self._emit_claude_usage(response, call_kind=call_kind, started=started)
            for block in response.content:
                if getattr(block, "type", "") == "tool_use":
                    payload = getattr(block, "input", {})
                    return parse_structured_json(json.dumps(payload, ensure_ascii=False), schema)
            raise LLMError(f"Claude did not return tool_use payload for {schema.__name__}.")
        except LLMError:
            raise
        except Exception as exc:
            raise LLMError(
                f"Claude structured call failed: {exc}",
                retryable=classify_retryable_exception(exc),
            ) from exc

    @staticmethod
    def _convert_messages(
        messages: Sequence[dict[str, Any]],
        *,
        image_paths: Sequence[Path],
    ) -> tuple[str | None, list[dict[str, Any]]]:
        system_msg: str | None = None
        converted: list[dict[str, Any]] = []
        for msg in messages:
            role = str(msg.get("role", "user"))
            content = str(msg.get("content", ""))
            if role == "system":
                system_msg = content
            elif role == "tool":
                block = {
                    "type": "tool_result",
                    "tool_use_id": str(msg.get("tool_call_id", "")),
                    "content": content,
                }
                if converted and converted[-1].get("role") == "user" and isinstance(
                    converted[-1].get("content"), list
                ):
                    converted[-1]["content"].append(block)
                else:
                    converted.append({"role": "user", "content": [block]})
            elif role == "assistant" and isinstance(msg.get("tool_calls"), list):
                blocks: list[dict[str, Any]] = []
                if content:
                    blocks.append({"type": "text", "text": content})
                for tc in msg["tool_calls"]:
                    if isinstance(tc, dict):
                        blocks.append(
                            {
                                "type": "tool_use",
                                "id": str(tc.get("id", "")),
                                "name": str(tc.get("name", "")),
                                "input": dict(tc.get("arguments") or {}),
                            }
                        )
                converted.append({"role": "assistant", "content": blocks})
            else:
                converted.append({"role": role, "content": content})

        if image_paths:
            img_blocks: list[dict[str, Any]] = []
            for img in image_paths:
                media_type, b64 = _encode_image_data_url(img)
                img_blocks.append(
                    {
                        "type": "image",
                        "source": {"type": "base64", "media_type": media_type, "data": b64},
                    }
                )
            if converted and converted[-1].get("role") == "user":
                prev = converted[-1]["content"]
                if isinstance(prev, str):
                    converted[-1]["content"] = [{"type": "text", "text": prev}, *img_blocks]
                elif isinstance(prev, list):
                    prev.extend(img_blocks)
            else:
                converted.append({"role": "user", "content": img_blocks})
        return system_msg, converted


def create_llm_client(
    provider: str,
    api_key: str,
    *,
    model: str = "",
    base_url: str = "",
    usage_callback: UsageCallback | None = None,
) -> BaseSDKClient:
    """按 provider 标识构造客户端实例。"""
    normalized = provider.strip().lower()
    if normalized == "openai":
        return OpenAIProvider(
            api_key,
            model=model or "gpt-4.1",
            base_url=base_url,
            usage_callback=usage_callback,
        )
    if normalized == "gemini":
        return GeminiProvider(
            api_key,
            model=model or "gemini-2.5-pro",
            base_url=base_url,
            usage_callback=usage_callback,
        )
    if normalized in {"claude", "anthropic"}:
        return ClaudeProvider(
            api_key,
            model=model or "claude-sonnet-4-5",
            base_url=base_url,
            usage_callback=usage_callback,
        )
    raise ValueError(f"Unsupported LLM provider: {provider!r}")
