from __future__ import annotations

import time
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine
import structlog

from app.core.security import database_user_id
from app.services.tools.registry import ToolExecutionError


logger = structlog.get_logger("tools")


class ReadOnlyToolQueryExecutor:
    def __init__(self, engine: AsyncEngine, user_id_type: str, timeout_ms: int, max_rows: int):
        self.engine = engine
        self.user_id_type = user_id_type
        self.timeout_ms = timeout_ms
        self.max_rows = max_rows

    async def fetch(
        self,
        *,
        tool_name: str,
        sql: str,
        parameters: dict[str, Any],
    ) -> list[dict[str, Any]]:
        started = time.perf_counter()
        try:
            async with self.engine.connect() as connection:
                async with connection.begin():
                    await connection.execute(text("SET TRANSACTION READ ONLY"))
                    await connection.execute(
                        text("SELECT set_config('statement_timeout', :timeout, true)"),
                        {"timeout": f"{self.timeout_ms}ms"},
                    )
                    result = await connection.execute(
                        text(sql),
                        {**parameters, "row_limit": self.max_rows},
                    )
                    rows = [dict(row) for row in result.mappings().all()]
            logger.info(
                "tool_query_completed",
                tool_name=tool_name,
                latency_ms=round((time.perf_counter() - started) * 1000),
                row_count=len(rows),
                outcome="success",
            )
            return rows
        except SQLAlchemyError as exc:
            logger.error(
                "tool_query_failed",
                tool_name=tool_name,
                latency_ms=round((time.perf_counter() - started) * 1000),
                row_count=0,
                outcome="error",
                error_type=type(exc).__name__,
            )
            raise ToolExecutionError from exc

    def authenticated_user_id(self, user_id: str) -> str | int | UUID:
        return database_user_id(user_id, self.user_id_type)
