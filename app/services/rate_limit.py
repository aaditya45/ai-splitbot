from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Chat, Message


class RateLimiter:
    def __init__(self, hourly_limit: int, daily_limit: int):
        self.hourly_limit = hourly_limit
        self.daily_limit = daily_limit

    async def get_retry_after(
        self,
        session: AsyncSession,
        user_id: str,
        now: datetime,
    ) -> int | None:
        hour_start = now - timedelta(hours=1)
        day_start = now - timedelta(days=1)
        hourly = await session.scalar(
            select(func.count(Message.id))
            .join(Chat)
            .where(
                Chat.user_id == user_id,
                Message.role == "user",
                Message.created_at >= hour_start,
            )
        )
        daily = await session.scalar(
            select(func.count(Message.id))
            .join(Chat)
            .where(
                Chat.user_id == user_id,
                Message.role == "user",
                Message.created_at >= day_start,
            )
        )
        if hourly is not None and hourly >= self.hourly_limit:
            oldest = await session.scalar(
                select(func.min(Message.created_at))
                .join(Chat)
                .where(
                    Chat.user_id == user_id,
                    Message.role == "user",
                    Message.created_at >= hour_start,
                )
            )
            if oldest:
                return self._retry_after(oldest, timedelta(hours=1), now)
            return 3600
        if daily is not None and daily >= self.daily_limit:
            oldest = await session.scalar(
                select(func.min(Message.created_at))
                .join(Chat)
                .where(
                    Chat.user_id == user_id,
                    Message.role == "user",
                    Message.created_at >= day_start,
                )
            )
            if oldest:
                return self._retry_after(oldest, timedelta(days=1), now)
            return 86400
        return None

    @staticmethod
    def _retry_after(oldest: datetime, window: timedelta, now: datetime) -> int:
        if oldest.tzinfo is None:
            oldest = oldest.replace(tzinfo=UTC)
        else:
            oldest = oldest.astimezone(UTC)
        return max(1, int((oldest + window - now).total_seconds()))
