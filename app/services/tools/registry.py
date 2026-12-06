from __future__ import annotations

import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError
import structlog


logger = structlog.get_logger("tools")


class ToolExecutionError(Exception):
    """A safe, user-independent failure while executing a registered tool."""


@dataclass(frozen=True)
class ToolContext:
    user_id: str


ToolHandler = Callable[[BaseModel, ToolContext], Awaitable[Any]]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    arguments: type[BaseModel]
    handler: ToolHandler


class ToolRegistry:
    def __init__(self, tools: list[ToolSpec] | None = None):
        self._tools: dict[str, ToolSpec] = {}
        for tool in tools or []:
            self.register(tool)

    def register(self, tool: ToolSpec) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Tool already registered: {tool.name}")
        self._tools[tool.name] = tool

    def definitions(self) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.arguments.model_json_schema(),
                },
            }
            for tool in self._tools.values()
        ]

    async def execute(self, name: str, raw_arguments: str, user_id: str) -> str:
        started = time.perf_counter()
        outcome = "error"
        row_count = 0

        tool = self._tools.get(name)
        if tool is None:
            result: Any = {"error": "Unknown tool"}
        else:
            try:
                arguments = tool.arguments.model_validate_json(raw_arguments or "{}")
            except (ValidationError, ValueError, TypeError):
                result = {"error": "Invalid tool arguments"}
            else:
                try:
                    result = await tool.handler(arguments, ToolContext(user_id=user_id))
                    row_count = len(result) if isinstance(result, list) else 0
                    outcome = "success"
                except ToolExecutionError:
                    result = {"error": "The data lookup is temporarily unavailable"}

        logger.info(
            "tool_execution",
            tool_name=name,
            latency_ms=round((time.perf_counter() - started) * 1000),
            row_count=row_count,
            outcome=outcome,
        )
        return json.dumps(result, separators=(",", ":"), default=_json_default)


def _json_default(value: Any) -> str:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)
