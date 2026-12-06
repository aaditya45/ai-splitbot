from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.schemas.config import PublicConfig

router = APIRouter(tags=["config"])


@router.get("/config", response_model=PublicConfig)
async def public_config(settings: Settings = Depends(get_settings)):
    return PublicConfig(
        chatbot_enabled=settings.chatbot_enabled,
        min_app_version=settings.min_app_version,
        max_message_chars=settings.max_message_chars,
        rate_limit_per_hour=settings.rate_limit_per_hour,
        rate_limit_per_day=settings.rate_limit_per_day,
    )
