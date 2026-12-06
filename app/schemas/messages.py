from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class SendMessageRequest(BaseModel):
    content: str = Field(min_length=1)
    client_message_id: UUID


class MessageRead(BaseModel):
    id: UUID
    chat_id: UUID
    role: str
    content: str
    client_message_id: UUID | None
    model: str | None
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: int | None
    tools_used: list[str] | None
    created_at: datetime

    model_config = {"from_attributes": True}


class SendMessageResponse(BaseModel):
    user_message: MessageRead
    assistant_message: MessageRead


class MessageList(BaseModel):
    items: list[MessageRead]
    next_cursor: str | None = None
