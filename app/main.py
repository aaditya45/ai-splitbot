from contextlib import asynccontextmanager
import time
import uuid

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
import structlog

from app.api.deps import get_current_user
from app.api.v1 import chats, config, feedback, health, messages
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.db.session import close_engines
from app.services.runtime import close_runtime


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        yield
    finally:
        try:
            await close_runtime()
        finally:
            await close_engines()


settings = get_settings()
configure_logging(settings.log_level)

app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_context(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    request.state.request_id = request_id
    request.state.user_id = None
    request.state.app_version = request.headers.get("X-App-Version")
    started = time.perf_counter()
    response = await call_next(request)
    latency_ms = round((time.perf_counter() - started) * 1000)
    response.headers["X-Request-ID"] = request_id
    structlog.get_logger("http").info(
        "request_completed",
        request_id=request_id,
        user_id=request.state.user_id,
        method=request.method,
        path=request.url.path,
        status=response.status_code,
        latency_ms=latency_ms,
        app_version=request.state.app_version,
    )
    return response


register_exception_handlers(app)

v1_router = APIRouter(prefix="/v1", dependencies=[Depends(get_current_user)])
v1_router.include_router(chats.router)
v1_router.include_router(messages.router)
v1_router.include_router(feedback.router)
v1_router.include_router(config.router)
app.include_router(v1_router)
app.include_router(health.router)
