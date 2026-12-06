from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class ChatCreate(BaseModel):
    title: str | None = None


class ChatRead(BaseModel):
    id: UUID
    title: str | None
    created_at: datetime
    updated_at: datetime | None = None

    model_config = {"from_attributes": True}


class ChatList(BaseModel):
    items: list[ChatRead]
    next_cursor: str | None = None
