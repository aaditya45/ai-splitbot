import asyncio
import time
from uuid import uuid4

import jwt
import pytest
from sqlalchemy import func, select

from app.core.errors import LLMTimeoutError, ServiceBusyError
from app.db.models import Message, MessageFeedback


def auth_headers(settings, user_id="user-A", version="1.0.0"):
    token = jwt.encode(
        {
            settings.jwt_user_id_claim: user_id,
            "exp": int(time.time()) + 3600,
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    return {"Authorization": f"Bearer {token}", "X-App-Version": version}


@pytest.mark.asyncio
async def test_health_endpoints_are_public_and_config_requires_auth(api):
    assert (await api.client.get("/health")).status_code == 200
    assert (await api.client.get("/health/ready")).status_code == 200
    assert (await api.client.get("/v1/config")).status_code == 401
    config = await api.client.get(
        "/v1/config",
        headers=auth_headers(api.settings),
    )
    assert config.status_code == 200
    assert config.json()["chatbot_enabled"] is True


@pytest.mark.asyncio
async def test_jwt_validation_and_chat_ownership(api):
    assert (await api.client.get("/v1/chats")).status_code == 401
    bad_token_headers = {"Authorization": "Bearer invalid"}
    assert (await api.client.get("/v1/chats", headers=bad_token_headers)).status_code == 401

    owner_headers = auth_headers(api.settings, "user-A")
    other_headers = auth_headers(api.settings, "user-B")
    created = await api.client.post("/v1/chats", headers=owner_headers, json={})
    assert created.status_code == 201
    chat_id = created.json()["id"]

    assert (await api.client.get("/v1/chats", headers=owner_headers)).json()["items"]
    assert (await api.client.get("/v1/chats", headers=other_headers)).json()["items"] == []
    assert (
        await api.client.get(f"/v1/chats/{chat_id}/messages", headers=other_headers)
    ).status_code == 404
    assert (
        await api.client.delete(f"/v1/chats/{chat_id}", headers=other_headers)
    ).status_code == 404


@pytest.mark.asyncio
async def test_expired_jwt_is_rejected(api):
    token = jwt.encode(
        {api.settings.jwt_user_id_claim: "user-A", "exp": 1},
        api.settings.jwt_secret,
        algorithm=api.settings.jwt_algorithm,
    )

    response = await api.client.get(
        "/v1/chats",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_message_idempotency_length_and_feedback_upsert(api):
    headers = auth_headers(api.settings)
    chat = await api.client.post("/v1/chats", headers=headers, json={})
    chat_id = chat.json()["id"]
    client_message_id = str(uuid4())
    message_body = {"content": "  Test expenses  ", "client_message_id": client_message_id}

    first = await api.client.post(
        f"/v1/chats/{chat_id}/messages",
        headers=headers,
        json=message_body,
    )
    second = await api.client.post(
        f"/v1/chats/{chat_id}/messages",
        headers=headers,
        json=message_body,
    )
    assert first.status_code == second.status_code == 200
    assert api.provider.calls == 1
    assert first.json()["assistant_message"]["id"] == second.json()["assistant_message"]["id"]

    oversized = await api.client.post(
        f"/v1/chats/{chat_id}/messages",
        headers=headers,
        json={
            "content": "x" * (api.settings.max_message_chars + 1),
            "client_message_id": str(uuid4()),
        },
    )
    assert oversized.status_code == 422

    assistant_id = first.json()["assistant_message"]["id"]
    for rating in (1, -1):
        feedback = await api.client.post(
            f"/v1/messages/{assistant_id}/feedback",
            headers=headers,
            json={"rating": rating, "comment": "Helpful"},
        )
        assert feedback.status_code == 204
    async with api.sessions() as session:
        feedback = await session.get(MessageFeedback, assistant_id)
        assert feedback.rating == -1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field,limit",
    [("rate_limit_per_hour", 1), ("rate_limit_per_day", 1)],
)
async def test_hourly_and_daily_limits(api, field, limit):
    setattr(api.settings, field, limit)
    headers = auth_headers(api.settings)
    chat = await api.client.post("/v1/chats", headers=headers, json={})
    chat_id = chat.json()["id"]

    first = await api.client.post(
        f"/v1/chats/{chat_id}/messages",
        headers=headers,
        json={"content": "First", "client_message_id": str(uuid4())},
    )
    limited = await api.client.post(
        f"/v1/chats/{chat_id}/messages",
        headers=headers,
        json={"content": "Second", "client_message_id": str(uuid4())},
    )
    assert first.status_code == 200
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "rate_limited"
    assert "Retry-After" in limited.headers


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "provider_error,status,code",
    [
        (LLMTimeoutError(), 504, "llm_timeout"),
        (ServiceBusyError(), 503, "service_busy"),
    ],
)
async def test_llm_failure_keeps_user_message(api, provider_error, status, code):
    api.provider.error = provider_error
    headers = auth_headers(api.settings)
    chat = await api.client.post("/v1/chats", headers=headers, json={})
    chat_id = chat.json()["id"]

    response = await api.client.post(
        f"/v1/chats/{chat_id}/messages",
        headers=headers,
        json={"content": "Please check my expenses", "client_message_id": str(uuid4())},
    )
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    async with api.sessions() as session:
        count = await session.scalar(
            select(func.count(Message.id)).where(Message.chat_id == chat_id, Message.role == "user")
        )
    assert count == 1


@pytest.mark.asyncio
async def test_single_in_flight_request_per_user(api):
    api.provider.started = asyncio.Event()
    api.provider.release = asyncio.Event()
    headers = auth_headers(api.settings)
    chat = await api.client.post("/v1/chats", headers=headers, json={})
    chat_id = chat.json()["id"]

    first_task = asyncio.create_task(
        api.client.post(
            f"/v1/chats/{chat_id}/messages",
            headers=headers,
            json={"content": "First", "client_message_id": str(uuid4())},
        )
    )
    await asyncio.wait_for(api.provider.started.wait(), timeout=2)
    second = await api.client.post(
        f"/v1/chats/{chat_id}/messages",
        headers=headers,
        json={"content": "Second", "client_message_id": str(uuid4())},
    )
    api.provider.release.set()
    first = await first_task

    assert first.status_code == 200
    assert second.status_code == 429
    assert second.json()["error"]["code"] == "request_in_progress"
