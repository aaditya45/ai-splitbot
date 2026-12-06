from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.services.tools.executor import ReadOnlyToolQueryExecutor
from app.services.tools.registry import ToolContext, ToolRegistry, ToolSpec


class RecentExpensesArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PlaceholderPublicSearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=200, description="Words or a phrase to search.")


def build_tool_registry(settings: Settings, engine: AsyncEngine) -> ToolRegistry:
    executor = ReadOnlyToolQueryExecutor(
        engine=engine,
        user_id_type=settings.user_id_type,
        timeout_ms=settings.tool_query_timeout_ms,
        max_rows=settings.tool_max_rows,
    )

    async def list_recent_expenses(
        arguments: BaseModel,
        context: ToolContext,
    ) -> list[dict]:
        return await executor.fetch(
            tool_name="list_recent_expenses",
            sql="""
                  SELECT
                      e.expense_id,
                      e.expense_date,
                      LEFT(e.description, 500) AS description,
                      e.amount,
                      g.name AS group_name
                  FROM public.expenses AS e
                  JOIN public.groups AS g
                    ON g.group_id = e.group_id
                  WHERE EXISTS (
                      SELECT 1
                      FROM public.expense_participants AS ep
                      JOIN public.users AS u
                        ON u.user_id = ep.user_id
                      WHERE ep.expense_id = e.expense_id
                        AND u.email = :authenticated_email
                  )
                  ORDER BY e.expense_date DESC, e.created_at DESC, e.expense_id DESC
                LIMIT :row_limit
            """,
            parameters={"authenticated_email": context.user_id},
        )

    async def search_public_content(
        arguments: BaseModel,
        context: ToolContext,
    ) -> list[dict]:
        query = arguments.model_dump()["query"]
        return await executor.fetch(
            tool_name="placeholder_public_content_search",
            sql="""
                SELECT
                    "PLACEHOLDER_PUBLIC_CONTENT_ID" AS id,
                    LEFT("PLACEHOLDER_PUBLIC_CONTENT_TITLE", 200) AS title,
                    LEFT("PLACEHOLDER_PUBLIC_CONTENT_TEXT", 1000) AS snippet
                FROM "PLACEHOLDER_PUBLIC_CONTENT_TABLE"
                WHERE to_tsvector(
                    'english',
                    coalesce("PLACEHOLDER_PUBLIC_CONTENT_TITLE", '') || ' ' ||
                    coalesce("PLACEHOLDER_PUBLIC_CONTENT_TEXT", '')
                ) @@ websearch_to_tsquery('english', :query)
                ORDER BY ts_rank(
                    to_tsvector(
                        'english',
                        coalesce("PLACEHOLDER_PUBLIC_CONTENT_TITLE", '') || ' ' ||
                        coalesce("PLACEHOLDER_PUBLIC_CONTENT_TEXT", '')
                    ),
                    websearch_to_tsquery('english', :query)
                ) DESC
                LIMIT :row_limit
            """,
            parameters={"query": query},
        )

    return ToolRegistry(
        [
            ToolSpec(
                name="list_recent_expenses",
                description=(
                    "List the most recent expenses where the authenticated user is explicitly "
                    "listed as an expense participant. Returns each expense's date, description, "
                    "amount, and group name. No currency is stored in this schema, so do not "
                    "assume or invent one. Use this for recent-expense questions only; it does "
                    "not calculate totals or balances. The server supplies the user's identity; "
                    "never ask for or provide an email or user ID."
                ),
                arguments=RecentExpensesArgs,
                handler=list_recent_expenses,
            ),
            ToolSpec(
                name="placeholder_public_content_search",
                description=(
                    "PLACEHOLDER: Search approved public help or FAQ text. Use this for "
                    "app-content "
                    "questions, not private user records."
                ),
                arguments=PlaceholderPublicSearchArgs,
                handler=search_public_content,
            ),
        ]
    )
