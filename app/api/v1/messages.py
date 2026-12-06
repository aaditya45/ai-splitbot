from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.core.config import Settings, get_settings
from app.core.errors import AppUpdateRequiredError, NotFoundError
from app.core.security import app_version_tuple
from app.db.models import Chat, Message
from app.schemas.messages import MessageList, SendMessageRequest, SendMessageResponse
from app.services.chat_service import ChatService, decode_cursor, encode_cursor
from app.services.rate_limit import RateLimiter
from app.services.runtime import get_chat_service

router = APIRouter(prefix="/chats", tags=["messages"])


@router.get("/{chat_id}/messages", response_model=MessageList)
async def list_messages(
    chat_id: UUID,
    limit: int = Query(default=20, ge=1, le=50),
    cursor: str | None = None,
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    chat = await session.scalar(select(Chat).where(Chat.id == chat_id, Chat.user_id == user_id))
    if chat is None:
        raise NotFoundError("Chat not found")
    statement = select(Message).where(Message.chat_id == chat.id)
    if cursor:
        cursor_time, cursor_id = decode_cursor(cursor)
        statement = statement.where(
            or_(
                Message.created_at > cursor_time,
                (Message.created_at == cursor_time) & (Message.id > cursor_id),
            )
        )
    statement = statement.order_by(Message.created_at.asc(), Message.id.asc()).limit(limit + 1)
    messages = (await session.scalars(statement)).all()
    next_cursor = None
    if len(messages) > limit:
        last = messages[limit - 1]
        next_cursor = encode_cursor(last.created_at, last.id)
        messages = messages[:limit]
    return MessageList(items=messages, next_cursor=next_cursor)


@router.post("/{chat_id}/messages", response_model=SendMessageResponse)
async def send_message(
    chat_id: UUID,
    body: SendMessageRequest,
    x_app_version: str | None = Header(default=None),
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    chat_service: ChatService = Depends(get_chat_service),
):
    if x_app_version and app_version_tuple(x_app_version) < app_version_tuple(
        settings.min_app_version
    ):
        raise AppUpdateRequiredError()

    limiter = RateLimiter(settings.rate_limit_per_hour, settings.rate_limit_per_day)

    async def retry_after(db: AsyncSession, current_user_id: str) -> int | None:
        return await limiter.get_retry_after(db, current_user_id, datetime.now(UTC))

    user_message, assistant_message = await chat_service.send_message(
        session,
        chat_id,
        user_id,
        body.content,
        body.client_message_id,
        retry_after,
    )
    return SendMessageResponse(user_message=user_message, assistant_message=assistant_message)
