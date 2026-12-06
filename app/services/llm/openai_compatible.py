from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    RateLimitError,
)
import structlog

from app.core.config import Settings
from app.core.errors import LLMTimeoutError, LLMUnavailableError, ServiceBusyError
from app.prompts.system_prompt import build_system_prompt
from app.services.llm.base import LLMResult
from app.services.tools.registry import ToolRegistry


logger = structlog.get_logger("llm")
SAFE_TOOL_FALLBACK = "I couldn't complete that lookup. Please try again."


class OpenAICompatibleProvider:
    def __init__(
        self,
        settings: Settings,
        tool_registry: ToolRegistry,
        *,
        client: Any | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self.settings = settings
        self.tool_registry = tool_registry
        self._owns_client = client is None
        self.client = client or AsyncOpenAI(
            api_key=settings.llm_api_key,
            base_url=str(settings.llm_base_url),
            timeout=settings.llm_timeout_seconds,
            max_retries=0,
        )
        self._sleep = sleep
        self._tool_definitions = tool_registry.definitions()

    async def close(self) -> None:
        if self._owns_client:
            await self.client.close()

    async def generate(self, context: list[dict], chat_id: UUID, user_id: str) -> LLMResult:
        del chat_id
        messages = [
            {"role": "system", "content": build_system_prompt(self.settings)},
            *context,
        ]
        used_tools: list[str] = []
        input_tokens = 0
        output_tokens = 0

        for tool_round in range(self.settings.max_tool_iterations + 1):
            response = await self._create_completion(messages)
            usage = getattr(response, "usage", None)
            input_tokens += int(getattr(usage, "prompt_tokens", 0) or 0)
            output_tokens += int(getattr(usage, "completion_tokens", 0) or 0)
            model = getattr(response, "model", None) or self.settings.llm_model
            choices = getattr(response, "choices", None)
            if not choices:
                logger.error("llm_invalid_response", model=model, outcome="invalid_response")
                raise LLMUnavailableError()

            assistant_message = getattr(choices[0], "message", None)
            if assistant_message is None:
                logger.error("llm_invalid_response", model=model, outcome="invalid_response")
                raise LLMUnavailableError()

            tool_calls = getattr(assistant_message, "tool_calls", None) or []
            if not tool_calls:
                content = getattr(assistant_message, "content", None)
                safe_content = (
                    content.strip()
                    if isinstance(content, str) and content.strip()
                    else SAFE_TOOL_FALLBACK
                )
                return LLMResult(
                    content=safe_content,
                    model=model,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    tools_used=used_tools,
                )

            if tool_round >= self.settings.max_tool_iterations:
                logger.warning(
                    "llm_tool_iteration_limit",
                    model=model,
                    tool_iterations=tool_round,
                    outcome="safe_fallback",
                )
                return LLMResult(
                    content=SAFE_TOOL_FALLBACK,
                    model=model,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    tools_used=used_tools,
                )

            normalized_calls = []
            for tool_call in tool_calls:
                function = getattr(tool_call, "function", None)
                call_id = getattr(tool_call, "id", None)
                name = getattr(function, "name", None)
                arguments = getattr(function, "arguments", None)
                if not call_id or not isinstance(name, str) or not name:
                    logger.warning(
                        "llm_malformed_tool_call",
                        model=model,
                        outcome="safe_fallback",
                    )
                    return LLMResult(
                        content=SAFE_TOOL_FALLBACK,
                        model=model,
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                        tools_used=used_tools,
                    )
                normalized_calls.append(
                    {
                        "id": call_id,
                        "type": "function",
                        "function": {
                            "name": name,
                            "arguments": arguments if isinstance(arguments, str) else "",
                        },
                    }
                )
                if name not in used_tools:
                    used_tools.append(name)

            messages.append(
                {
                    "role": "assistant",
                    "content": getattr(assistant_message, "content", None),
                    "tool_calls": normalized_calls,
                }
            )
            for call in normalized_calls:
                tool_result = await self.tool_registry.execute(
                    call["function"]["name"],
                    call["function"]["arguments"],
                    user_id,
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": tool_result,
                    }
                )

        return LLMResult(
            content=SAFE_TOOL_FALLBACK,
            model=self.settings.llm_model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            tools_used=used_tools,
        )

    async def _create_completion(self, messages: list[dict]):
        request = {
            "model": self.settings.llm_model,
            "messages": messages,
            "tools": self._tool_definitions,
            "tool_choice": "auto",
            "max_tokens": self.settings.llm_max_output_tokens,
        }

        for attempt in range(2):
            started = time.perf_counter()
            try:
                response = await self.client.chat.completions.create(**request)
            except APITimeoutError as exc:
                self._log_failure(started, attempt, "timeout", exc)
                if attempt == 0:
                    await self._backoff(attempt)
                    continue
                raise LLMTimeoutError() from exc
            except RateLimitError as exc:
                self._log_failure(started, attempt, "rate_limited", exc)
                if attempt == 0:
                    await self._backoff(attempt)
                    continue
                raise ServiceBusyError() from exc
            except APIStatusError as exc:
                if exc.status_code >= 500 and attempt == 0:
                    self._log_failure(started, attempt, "server_error", exc)
                    await self._backoff(attempt)
                    continue
                self._log_failure(started, attempt, "provider_error", exc)
                raise LLMUnavailableError() from exc
            except APIConnectionError as exc:
                self._log_failure(started, attempt, "connection_error", exc)
                if attempt == 0:
                    await self._backoff(attempt)
                    continue
                raise LLMUnavailableError() from exc

            usage = getattr(response, "usage", None)
            logger.info(
                "llm_call_completed",
                model=getattr(response, "model", None) or self.settings.llm_model,
                input_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
                output_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
                latency_ms=round((time.perf_counter() - started) * 1000),
                outcome="success",
            )
            return response

        raise LLMUnavailableError()

    async def _backoff(self, attempt: int) -> None:
        await self._sleep(0.25 * (2**attempt))

    def _log_failure(self, started: float, attempt: int, outcome: str, exc: Exception) -> None:
        detail = str(exc)
        if self.settings.llm_api_key:
            detail = detail.replace(self.settings.llm_api_key, "[REDACTED]")
        logger.error(
            "llm_call_failed",
            model=self.settings.llm_model,
            latency_ms=round((time.perf_counter() - started) * 1000),
            outcome=outcome,
            attempt=attempt + 1,
            error_type=type(exc).__name__,
            status_code=getattr(exc, "status_code", None),
            error_detail=detail,
        )
