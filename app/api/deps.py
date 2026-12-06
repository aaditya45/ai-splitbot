from collections.abc import AsyncIterator

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import UnauthorizedError
from app.core.security import PyJWTVerifier, normalize_user_id
from app.db.session import AsyncSessionFactory

_TOKEN_VERIFIERS: dict[tuple[str | None, ...], PyJWTVerifier] = {}
bearer_scheme = HTTPBearer(
    auto_error=False,
    scheme_name="BearerAuth",
    bearerFormat="JWT",
)


async def get_db() -> AsyncIterator[AsyncSession]:
    async with AsyncSessionFactory() as session:
        yield session


def get_token_verifier(settings: Settings = Depends(get_settings)) -> PyJWTVerifier:
    key = (
        settings.jwt_algorithm,
        settings.jwt_secret,
        settings.jwt_public_key,
        settings.jwks_url,
        settings.jwt_issuer,
        settings.jwt_audience,
        settings.jwt_user_id_claim,
    )
    if key not in _TOKEN_VERIFIERS:
        _TOKEN_VERIFIERS[key] = PyJWTVerifier(settings)
    return _TOKEN_VERIFIERS[key]


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    settings: Settings = Depends(get_settings),
    verifier: PyJWTVerifier = Depends(get_token_verifier),
) -> str:
    if credentials is None:
        raise UnauthorizedError()
    payload = await verifier.verify(credentials.credentials)
    raw_user_id = payload.get(settings.jwt_user_id_claim)
    if raw_user_id is None:
        raise UnauthorizedError()
    user_id = normalize_user_id(raw_user_id, settings.user_id_type)
    request.state.user_id = user_id
    return user_id
