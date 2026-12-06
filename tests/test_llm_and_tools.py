import json
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from openai import APITimeoutError, RateLimitError
from pydantic import BaseModel, ConfigDict

from app.core.errors import LLMTimeoutError, ServiceBusyError
from app.services.llm.openai_compatible import SAFE_TOOL_FALLBACK, OpenAICompatibleProvider
from app.services.tools.definitions import build_tool_registry
from app.services.tools.executor import ReadOnlyToolQueryExecutor
from app.services.tools.registry import ToolContext, ToolRegistry, ToolSpec
from tests.conftest import build_test_settings


class EmptyArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FakeCompletions:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class FakeClient:
    def __init__(self, responses):
        self.chat = SimpleNamespace(completions=FakeCompletions(responses))


class FakeResult:
    def __init__(self, rows=None):
        self.rows = rows or []

    def mappings(self):
        return self

    def all(self):
        return self.rows


class FakeTransaction:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return None


class FakeConnection:
    def __init__(self):
        self.statements = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return None

    def begin(self):
        return FakeTransaction()

    async def execute(self, statement, parameters=None):
        self.statements.append((str(statement), parameters))
        if "PLACEHOLDER" in str(statement):
            return FakeResult([{"value": "test row"}])
        return FakeResult()


class FakeEngine:
    def __init__(self):
        self.connection = FakeConnection()

    def connect(self):
        return self.connection


def tool_response(
    name="placeholder_public_content_search",
    arguments='{"query":"FAQ"}',
    call_id="call-1",
):
    function = SimpleNamespace(name=name, arguments=arguments)
    call = SimpleNamespace(id=call_id, function=function)
    message = SimpleNamespace(content=None, tool_calls=[call])
    return SimpleNamespace(
        model="unit-test-tool-model",
        choices=[SimpleNamespace(message=message)],
        usage=SimpleNamespace(prompt_tokens=5, completion_tokens=2),
    )


def answer_response(content="Answer"):
    message = SimpleNamespace(content=content, tool_calls=None)
    return SimpleNamespace(
        model="unit-test-tool-model",
        choices=[SimpleNamespace(message=message)],
        usage=SimpleNamespace(prompt_tokens=7, completion_tokens=3),
    )


@pytest.mark.asyncio
async def test_model_cannot_supply_user_id_and_server_user_is_injected(monkeypatch):
    calls = []

    async def capture_fetch(self, *, tool_name, sql, parameters):
        calls.append((tool_name, sql, parameters))
        return [{"expense_id": 7, "description": "Rent"}]

    monkeypatch.setattr(
        "app.services.tools.definitions.ReadOnlyToolQueryExecutor.fetch",
        capture_fetch,
    )
    settings = build_test_settings()
    registry = build_tool_registry(settings, engine=object())

    invalid = json.loads(
        await registry.execute(
            "list_recent_expenses",
            '{"user_id":7}',
            user_id="owner@example.com",
        )
    )
    assert invalid["error"] == "Invalid tool arguments"
    assert calls == []

    result = json.loads(
        await registry.execute(
            "list_recent_expenses",
            "{}",
            user_id="owner@example.com",
        )
    )
    assert result == [{"expense_id": 7, "description": "Rent"}]
    assert calls[0][0] == "list_recent_expenses"
    assert "public.expense_participants" in calls[0][1]
    assert "public.users" in calls[0][1]
    assert "u.email = :authenticated_email" in calls[0][1]
    assert '"password"' not in calls[0][1].lower()
    assert calls[0][2] == {"authenticated_email": "owner@example.com"}


@pytest.mark.asyncio
async def test_unknown_tool_returns_model_safe_error():
    registry = ToolRegistry()

    result = json.loads(await registry.execute("not_registered", "{}", user_id="user-A"))

    assert result == {"error": "Unknown tool"}


@pytest.mark.asyncio
async def test_read_only_executor_sets_transaction_timeout_and_server_limit():
    engine = FakeEngine()
    executor = ReadOnlyToolQueryExecutor(
        engine=engine,
        user_id_type="string",
        timeout_ms=1234,
        max_rows=7,
    )

    rows = await executor.fetch(
        tool_name="list_recent_expenses",
        sql='SELECT "PLACEHOLDER_VALUE" FROM "PLACEHOLDER_TABLE" LIMIT :row_limit',
        parameters={"user_id": "authenticated-user"},
    )

    assert rows == [{"value": "test row"}]
    assert engine.connection.statements[0][0] == "SET TRANSACTION READ ONLY"
    assert engine.connection.statements[1][1] == {"timeout": "1234ms"}
    assert engine.connection.statements[2][1] == {
        "user_id": "authenticated-user",
        "row_limit": 7,
    }


@pytest.mark.asyncio
async def test_tool_loop_returns_answer_and_sums_usage():
    async def handler(arguments, context: ToolContext):
        return [{"answer": "found"}]

    registry = ToolRegistry(
        [ToolSpec("lookup", "test lookup", EmptyArgs, handler)]
    )
    client = FakeClient([tool_response(name="lookup", arguments="{}"), answer_response()])
    provider = OpenAICompatibleProvider(
        build_test_settings(),
        registry,
        client=client,
        sleep=_no_sleep,
    )

    result = await provider.generate([], chat_id=uuid4(), user_id="user-A")

    assert result.content == "Answer"
    assert result.input_tokens == 12
    assert result.output_tokens == 5
    assert result.tools_used == ["lookup"]
    assert client.chat.completions.calls[1]["messages"][-1]["role"] == "tool"


@pytest.mark.asyncio
async def test_tool_loop_stops_after_maximum_iterations():
    settings = build_test_settings(max_tool_iterations=2)
    client = FakeClient(
        [
            tool_response(),
            tool_response(call_id="call-2"),
            tool_response(call_id="call-3"),
        ]
    )
    provider = OpenAICompatibleProvider(settings, ToolRegistry(), client=client, sleep=_no_sleep)

    result = await provider.generate([], chat_id=uuid4(), user_id="user-A")

    assert result.content == SAFE_TOOL_FALLBACK
    assert len(client.chat.completions.calls) == 3


@pytest.mark.asyncio
async def test_provider_retries_timeout_once_then_returns_timeout_error():
    timeout = APITimeoutError(request=httpx.Request("POST", "https://api.groq.com/openai/v1"))
    client = FakeClient([timeout, timeout])
    provider = OpenAICompatibleProvider(
        build_test_settings(),
        ToolRegistry(),
        client=client,
        sleep=_no_sleep,
    )

    with pytest.raises(LLMTimeoutError):
        await provider._create_completion([])
    assert len(client.chat.completions.calls) == 2


@pytest.mark.asyncio
async def test_provider_429_retries_once_then_returns_busy_error():
    request = httpx.Request("POST", "https://api.groq.com/openai/v1")
    response = httpx.Response(429, request=request)
    limited = RateLimitError("rate limited", response=response, body={"error": "rate limited"})
    client = FakeClient([limited, limited])
    provider = OpenAICompatibleProvider(
        build_test_settings(),
        ToolRegistry(),
        client=client,
        sleep=_no_sleep,
    )

    with pytest.raises(ServiceBusyError):
        await provider._create_completion([])
    assert len(client.chat.completions.calls) == 2


async def _no_sleep(delay: float):
    return None
