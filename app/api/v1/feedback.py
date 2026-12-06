from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.core.errors import NotFoundError
from app.db.models import Chat, Message, MessageFeedback
from app.schemas.feedback import FeedbackRequest

router = APIRouter(prefix="/messages", tags=["feedback"])


@router.post("/{message_id}/feedback", status_code=status.HTTP_204_NO_CONTENT)
async def upsert_feedback(
    message_id: UUID,
    body: FeedbackRequest,
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    if body.rating not in (-1, 1):
        from app.core.errors import AppError

        raise AppError("validation_error", "Rating must be 1 or -1", 422)
    if body.comment is not None and len(body.comment) > 500:
        from app.core.errors import AppError

        raise AppError("validation_error", "Comment is too long", 422)

    message = await session.scalar(
        select(Message)
        .join(Chat)
        .where(Message.id == message_id, Message.role == "assistant", Chat.user_id == user_id)
    )
    if message is None:
        raise NotFoundError("Assistant message not found")

    feedback = await session.get(MessageFeedback, message_id)
    if feedback is None:
        feedback = MessageFeedback(message_id=message_id, user_id=user_id)
        session.add(feedback)
    feedback.rating = body.rating
    feedback.comment = body.comment
    await session.commit()
    return None
