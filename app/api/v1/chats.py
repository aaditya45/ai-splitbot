from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.core.errors import NotFoundError
from app.db.models import Chat
from app.schemas.chats import ChatCreate, ChatList, ChatRead
from app.services.chat_service import decode_cursor, encode_cursor

router = APIRouter(prefix="/chats", tags=["chats"])


@router.post("", response_model=ChatRead, status_code=status.HTTP_201_CREATED)
async def create_chat(
    body: ChatCreate,
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    chat = Chat(user_id=user_id, title=body.title)
    session.add(chat)
    await session.commit()
    await session.refresh(chat)
    return chat


@router.get("", response_model=ChatList)
async def list_chats(
    limit: int = Query(default=20, ge=1, le=50),
    cursor: str | None = None,
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    statement = select(Chat).where(Chat.user_id == user_id)
    if cursor:
        cursor_time, cursor_id = decode_cursor(cursor)
        statement = statement.where(
            or_(
                Chat.updated_at < cursor_time,
                (Chat.updated_at == cursor_time) & (Chat.id < cursor_id),
            )
        )
    statement = statement.order_by(Chat.updated_at.desc(), Chat.id.desc()).limit(limit + 1)
    chats = (await session.scalars(statement)).all()
    next_cursor = None
    if len(chats) > limit:
        last = chats[limit - 1]
        next_cursor = encode_cursor(last.updated_at, last.id)
        chats = chats[:limit]
    return ChatList(items=chats, next_cursor=next_cursor)


@router.delete("/{chat_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_chat(
    chat_id: UUID,
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    chat = await session.scalar(select(Chat).where(Chat.id == chat_id, Chat.user_id == user_id))
    if chat is None:
        raise NotFoundError("Chat not found")
    await session.delete(chat)
    await session.commit()
    return None
