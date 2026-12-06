import asyncio
from functools import lru_cache

from app.core.config import get_settings
from app.db.session import app_data_engine
from app.services.chat_service import ChatService
from app.services.llm.openai_compatible import OpenAICompatibleProvider
from app.services.tools.definitions import build_tool_registry


@lru_cache
def get_chat_service() -> ChatService:
    settings = get_settings()
    registry = build_tool_registry(settings, app_data_engine)
    provider = OpenAICompatibleProvider(settings, registry)
    return ChatService(
        provider,
        settings,
        llm_semaphore=asyncio.Semaphore(settings.llm_max_concurrent_requests),
    )


async def close_runtime() -> None:
    if get_chat_service.cache_info().currsize:
        await get_chat_service().close()
