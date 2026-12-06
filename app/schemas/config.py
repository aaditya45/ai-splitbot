from pydantic import BaseModel


class PublicConfig(BaseModel):
    chatbot_enabled: bool
    min_app_version: str
    max_message_chars: int
    rate_limit_per_hour: int
    rate_limit_per_day: int
