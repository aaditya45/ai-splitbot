from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class AppError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        headers: dict | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.headers = headers


class NotFoundError(AppError):
    def __init__(self, message: str = "Resource not found"):
        super().__init__("not_found", message, 404)


class UnauthorizedError(AppError):
    def __init__(self, message: str = "Invalid or missing authentication"):
        super().__init__("unauthorized", message, 401)


class AppUpdateRequiredError(AppError):
    def __init__(self):
        super().__init__("app_update_required", "The app must be updated", 426)


class ChatbotDisabledError(AppError):
    def __init__(self):
        super().__init__("chatbot_disabled", "The chatbot is currently disabled", 503)


class ServiceBusyError(AppError):
    def __init__(self):
        super().__init__("service_busy", "The chatbot is busy. Please try again shortly", 503)


class LLMTimeoutError(AppError):
    def __init__(self):
        super().__init__("llm_timeout", "The chatbot took too long to respond", 504)


class LLMUnavailableError(AppError):
    def __init__(self):
        super().__init__("llm_unavailable", "The chatbot service is unavailable", 502)


class RequestInProgressError(AppError):
    def __init__(self):
        super().__init__("request_in_progress", "A response is already being generated", 429)


class RateLimitedError(AppError):
    def __init__(self, retry_after: int):
        super().__init__(
            "rate_limited",
            "The message rate limit was exceeded",
            429,
            {"Retry-After": str(max(1, retry_after))},
        )


def error_payload(request: Request, code: str, message: str) -> dict:
    request_id = getattr(request.state, "request_id", "unknown")
    return {"error": {"code": code, "message": message, "request_id": request_id}}


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError):
        return JSONResponse(
            error_payload(request, exc.code, exc.message),
            status_code=exc.status_code,
            headers=exc.headers,
        )

    @app.exception_handler(HTTPException)
    async def http_error_handler(request: Request, exc: HTTPException):
        code = "http_error"
        return JSONResponse(
            error_payload(request, code, str(exc.detail)),
            status_code=exc.status_code,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(
            error_payload(
                request,
                "validation_error",
                "The request body or parameters are invalid",
            ),
            status_code=422,
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception):
        import structlog

        structlog.get_logger("api").exception(
            "unhandled_exception",
            request_id=getattr(request.state, "request_id", "unknown"),
        )
        return JSONResponse(
            error_payload(request, "internal_error", "An unexpected error occurred"),
            status_code=500,
        )
