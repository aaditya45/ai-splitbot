import json
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import AnyHttpUrl, Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    app_name: str = "PLACEHOLDER_APP"
    bot_role: str = "PLACEHOLDER support assistant"
    log_level: str = "INFO"
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost"]
    )

    database_url: str = Field(min_length=1)
    app_data_database_url: str = Field(min_length=1)

    llm_base_url: AnyHttpUrl
    llm_api_key: str = Field(min_length=1)
    llm_model: str = Field(min_length=1)
    llm_timeout_seconds: float = Field(default=30, gt=0)
    llm_max_output_tokens: int = Field(default=700, gt=0)
    llm_max_concurrent_requests: int = Field(default=4, gt=0)
    max_tool_iterations: int = Field(default=4, ge=1)
    tool_query_timeout_ms: int = Field(default=3000, gt=0)
    tool_max_rows: int = Field(default=20, gt=0)
    max_message_chars: int = Field(default=2000, gt=0)
    max_history_messages: int = Field(default=12, gt=0)

    rate_limit_per_hour: int = Field(default=20, gt=0)
    rate_limit_per_day: int = Field(default=100, gt=0)
    jwt_algorithm: Literal["HS256", "HS512", "RS256"] = "HS256"
    jwt_secret: str | None = None
    jwt_public_key: str | None = None
    jwks_url: str | None = None
    jwt_issuer: str | None = None
    jwt_audience: str | None = None
    jwt_user_id_claim: str = "sub"
    user_id_type: Literal["uuid", "integer", "string"] = "string"
    min_app_version: str = "1.0.0"
    chatbot_enabled: bool = True

    @field_validator(
        "jwt_secret",
        "jwt_public_key",
        "jwks_url",
        "jwt_issuer",
        "jwt_audience",
        mode="before",
    )
    @classmethod
    def empty_optional_strings_are_none(cls, value):
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_origins(cls, value):
        if isinstance(value, str):
            value = value.strip()
            if not value:
                return []
            if value.startswith("["):
                parsed = json.loads(value)
                if not isinstance(parsed, list) or not all(
                    isinstance(item, str) for item in parsed
                ):
                    raise ValueError("CORS_ORIGINS must be a JSON list of strings")
                return parsed
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    def validate_auth_config(self) -> None:
        if self.jwt_algorithm in {"HS256", "HS512"} and not self.jwt_secret:
            raise RuntimeError(f"JWT_SECRET is required for {self.jwt_algorithm}")
        if self.jwt_algorithm == "RS256":
            if not self.jwt_public_key and not self.jwks_url:
                raise RuntimeError("JWT_PUBLIC_KEY or JWKS_URL is required for RS256")


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.validate_auth_config()
    return settings
