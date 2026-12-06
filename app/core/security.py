import asyncio
from abc import ABC, abstractmethod
from typing import Any
from uuid import UUID

import jwt

from app.core.config import Settings
from app.core.errors import UnauthorizedError


class TokenVerifier(ABC):
    @abstractmethod
    async def verify(self, token: str) -> dict[str, Any]:
        raise NotImplementedError


class PyJWTVerifier(TokenVerifier):
    def __init__(self, settings: Settings):
        self.settings = settings
        self._jwks_client = (
            jwt.PyJWKClient(settings.jwks_url)
            if settings.jwt_algorithm == "RS256" and settings.jwks_url
            else None
        )

    async def verify(self, token: str) -> dict[str, Any]:
        if self.settings.jwt_algorithm in {"HS256", "HS512"}:
            key = self.settings.jwt_secret
        elif self._jwks_client:
            key = await asyncio.to_thread(self._get_jwks_key, token)
        else:
            key = self.settings.jwt_public_key
        if not key:
            raise UnauthorizedError()
        options = {"require": [self.settings.jwt_user_id_claim, "exp"]}
        try:
            payload = jwt.decode(
                token,
                key,
                algorithms=[self.settings.jwt_algorithm],
                issuer=self.settings.jwt_issuer,
                audience=self.settings.jwt_audience,
                options=options,
            )
        except jwt.PyJWTError as exc:
            raise UnauthorizedError() from exc
        return payload

    def _get_jwks_key(self, token: str) -> Any:
        if self._jwks_client is None:
            raise UnauthorizedError()
        try:
            return self._jwks_client.get_signing_key_from_jwt(token).key
        except jwt.PyJWTError as exc:
            raise UnauthorizedError() from exc


def normalize_user_id(value: Any, user_id_type: str) -> str:
    text = str(value)
    if user_id_type == "uuid":
        import uuid

        try:
            return str(uuid.UUID(text))
        except ValueError as exc:
            raise UnauthorizedError("The token user id is invalid") from exc
    if user_id_type == "integer":
        try:
            int(text)
        except ValueError as exc:
            raise UnauthorizedError("The token user id is invalid") from exc
    return text


def database_user_id(value: str, user_id_type: str) -> str | int | UUID:
    if user_id_type == "uuid":
        return UUID(value)
    if user_id_type == "integer":
        return int(value)
    return value


def app_version_tuple(value: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in value.strip().split("."))
    except (TypeError, ValueError):
        return (0,)
