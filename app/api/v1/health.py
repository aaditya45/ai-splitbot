from fastapi import APIRouter, Response
from sqlalchemy import text

from app.db.session import app_data_engine, chatbot_engine

router = APIRouter(tags=["health"])


@router.get("/health")
async def health():
    return {"status": "ok"}


@router.get("/health/ready")
async def readiness(response: Response):
    results = {}
    status_code = 200
    databases = (
        ("chatbot_database", chatbot_engine),
        ("app_data_database", app_data_engine),
    )
    for name, engine in databases:
        try:
            async with engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
            results[name] = "ok"
        except Exception:
            results[name] = "unavailable"
            status_code = 503
    if status_code != 200:
        response.status_code = 503
    return {"status": "ok" if status_code == 200 else "degraded", "checks": results}
