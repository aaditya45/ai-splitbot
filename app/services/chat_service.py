from __future__ import annotations

import asyncio
import base64
import json
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import (
    AppError,
    ChatbotDisabledError,
    NotFoundError,
    RateLimitedError,
    RequestInProgressError,
    ServiceBusyError,
)
from app.db.models import Chat, Message
from app.services.llm.base import LLMProvider


class ChatService:
    def __init__(
        self,
        llm_provider: LLMProvider,
        settings: Settings,
        llm_semaphore: asyncio.Semaphore | None = None,
    ):
        self.llm_provider = llm_provider
        self.settings = settings
        self._in_flight: set[str] = set()
        self.llm_semaphore = llm_semaphore or asyncio.Semaphore(
            settings.llm_max_concurrent_requests
        )

    async def close(self) -> None:
        await self.llm_provider.close()

    async def require_chat(self, session: AsyncSession, chat_id: UUID, user_id: str) -> Chat:
        chat = await session.scalar(select(Chat).where(Chat.id == chat_id, Chat.user_id == user_id))
        if chat is None:
            raise NotFoundError("Chat not found")
        return chat

    async def send_message(
        self,
        session: AsyncSession,
        chat_id: UUID,
        user_id: str,
        content: str,
        client_message_id: UUID,
        rate_limit_retry_after: Callable[
            [AsyncSession, str],
            Awaitable[int | None],
        ],
    ) -> tuple[Message, Message]:
        chat = await self.require_chat(session, chat_id, user_id)
        if not self.settings.chatbot_enabled:
            raise ChatbotDisabledError()
        cleaned = content.strip()
        if not cleaned:
            raise AppError("validation_error", "Message content must not be empty", 422)
        if len(cleaned) > self.settings.max_message_chars:
            raise AppError("validation_error", "Message content is too long", 422)

        existing_user = await session.scalar(
            select(Message).where(
                Message.chat_id == chat.id,
                Message.client_message_id == client_message_id,
                Message.role == "user",
            )
        )
        if existing_user:
            existing_assistant = await session.scalar(
                select(Message)
                .where(
                    Message.chat_id == chat.id,
                    Message.role == "assistant",
                    Message.created_at >= existing_user.created_at,
                )
                .order_by(Message.created_at.asc())
            )
            if existing_assistant and existing_assistant.created_at >= existing_user.created_at:
                return existing_user, existing_assistant

        if existing_user is None:
            retry_after = await rate_limit_retry_after(session, user_id)
            if retry_after is not None:
                raise RateLimitedError(retry_after)
        if user_id in self._in_flight:
            raise RequestInProgressError()

        self._in_flight.add(user_id)
        try:
            if existing_user is None:
                existing_user = Message(
                    chat_id=chat.id,
                    role="user",
                    content=cleaned,
                    client_message_id=client_message_id,
                )
                session.add(existing_user)
                try:
                    await session.commit()
                    await session.refresh(existing_user)
                except IntegrityError:
                    await session.rollback()
                    existing_user = await session.scalar(
                        select(Message).where(
                            Message.chat_id == chat.id,
                            Message.client_message_id == client_message_id,
                            Message.role == "user",
                        )
                    )
                    if existing_user is None:
                        raise

            history = (
                await session.scalars(
                    select(Message)
                    .where(Message.chat_id == chat.id)
                    .order_by(Message.created_at.desc())
                    .limit(self.settings.max_history_messages)
                )
            ).all()
            context = [
                {"role": message.role, "content": message.content}
                for message in reversed(history)
            ]
            await session.commit()

            try:
                await asyncio.wait_for(self.llm_semaphore.acquire(), timeout=5)
            except TimeoutError as exc:
                raise ServiceBusyError() from exc
            started = time.perf_counter()
            try:
                result = await self.llm_provider.generate(context, chat.id, user_id)
            finally:
                self.llm_semaphore.release()
            latency_ms = round((time.perf_counter() - started) * 1000)

            assistant = Message(
                chat_id=chat.id,
                role="assistant",
                content=result.content,
                model=result.model,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                latency_ms=latency_ms,
                tools_used=result.tools_used,
            )
            session.add(assistant)
            if chat.title is None:
                chat.title = " ".join(cleaned.split())[:50]
            chat.updated_at = datetime.now(UTC)
            await session.commit()
            await session.refresh(assistant)
            await session.refresh(chat)
            return existing_user, assistant
        finally:
            self._in_flight.discard(user_id)


def encode_cursor(timestamp: datetime, object_id: UUID) -> str:
    payload = json.dumps({"t": timestamp.isoformat(), "id": str(object_id)}, separators=(",", ":"))
    return base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        padding = "=" * (-len(cursor) % 4)
        payload = json.loads(base64.urlsafe_b64decode(cursor + padding).decode())
        return datetime.fromisoformat(payload["t"]), UUID(payload["id"])
    except (ValueError, KeyError, json.JSONDecodeError) as exc:
        from app.core.errors import AppError

        raise AppError("invalid_cursor", "Cursor is invalid", 422) from exc
