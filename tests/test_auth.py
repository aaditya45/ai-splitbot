import time

import jwt
import pytest

from app.core.errors import UnauthorizedError
from app.core.security import PyJWTVerifier, database_user_id, normalize_user_id
from app.main import app
from tests.conftest import TEST_JWT_SECRET, build_test_settings


def test_openapi_declares_bearer_auth_for_protected_routes():
    schema = app.openapi()

    assert schema["components"]["securitySchemes"]["BearerAuth"] == {
        "type": "http",
        "scheme": "bearer",
        "bearerFormat": "JWT",
    }
    api_operations = [
        operation
        for path, path_item in schema["paths"].items()
        if path.startswith("/v1/")
        for method, operation in path_item.items()
        if method in {"get", "post", "put", "patch", "delete"}
    ]
    assert api_operations
    assert all(
        {"BearerAuth": []} in operation.get("security", [])
        for operation in api_operations
    )
    assert "security" not in schema["paths"]["/health"]["get"]


@pytest.mark.parametrize(
    "origins,expected",
    [
        ("", []),
        ("[]", []),
        ('["http://localhost:3000"]', ["http://localhost:3000"]),
        (
            "http://localhost:3000,http://127.0.0.1:3000",
            ["http://localhost:3000", "http://127.0.0.1:3000"],
        ),
    ],
)
def test_cors_origins_accept_empty_json_and_comma_lists(origins, expected):
    settings = build_test_settings(cors_origins=origins)

    assert settings.cors_origins == expected


def test_empty_optional_jwt_claim_settings_are_disabled():
    settings = build_test_settings(jwt_issuer="", jwt_audience="")

    assert settings.jwt_issuer is None
    assert settings.jwt_audience is None


@pytest.mark.asyncio
@pytest.mark.parametrize("algorithm", ["HS256", "HS512"])
async def test_valid_hmac_token(algorithm):
    settings = build_test_settings(jwt_algorithm=algorithm)
    token = jwt.encode(
        {"sub": "user-1", "exp": int(time.time()) + 60},
        settings.jwt_secret,
        algorithm=algorithm,
    )

    assert (await PyJWTVerifier(settings).verify(token))["sub"] == "user-1"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "claims,secret",
    [
        ({"sub": "user-1", "exp": int(time.time()) + 60}, "wrong-secret-that-is-long-enough"),
        ({"sub": "user-1", "exp": int(time.time()) - 1}, TEST_JWT_SECRET),
        ({"exp": int(time.time()) + 60}, TEST_JWT_SECRET),
    ],
)
async def test_invalid_or_expired_token_is_rejected(claims, secret):
    settings = build_test_settings()
    token = jwt.encode(claims, secret, algorithm="HS256")

    with pytest.raises(UnauthorizedError):
        await PyJWTVerifier(settings).verify(token)


def test_user_id_normalization_and_database_casting():
    assert normalize_user_id("42", "integer") == "42"
    assert database_user_id("42", "integer") == 42
    assert str(database_user_id("b12a2f6d-5918-4d4d-b7e7-fb5c5a1a1c99", "uuid")) == (
        "b12a2f6d-5918-4d4d-b7e7-fb5c5a1a1c99"
    )
