"""FastAPI application entry point."""

import logging
import re
import time
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings
from app.routers.chat import router as chat_router
from app.routers.dashboard import router as dashboard_router
from app.routers.health import router as health_router
from app.services.rate_limit import SlidingWindowRateLimiter
from app.structured_logging import configure_logging

configure_logging(settings.log_level)
rate_limiter = SlidingWindowRateLimiter(settings.request_rate_limit_per_minute)
app = FastAPI(
    title=settings.app_name,
    description="A read-only AI retail analytics workspace.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(health_router)
app.include_router(dashboard_router)
app.include_router(chat_router)

logger = logging.getLogger("app.request")


@app.middleware("http")
async def log_request(request: Request, call_next):
    """Log request metadata without logging query contents or credentials."""
    supplied_id = request.headers.get("X-Request-ID", "")
    request_id = supplied_id if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", supplied_id) else str(uuid4())
    request.state.request_id = request_id
    started = time.perf_counter()
    try:
        if request.method == "POST" and request.url.path in {
            "/api/chat",
            "/api/chat/stream",
        }:
            client_key = request.client.host if request.client else "unknown"
            allowed, retry_after = rate_limiter.check(client_key)
            if allowed:
                response = await call_next(request)
            else:
                response = JSONResponse(
                    status_code=429,
                    content={"detail": "Too many analysis requests. Try again shortly."},
                    headers={"Retry-After": str(retry_after)},
                )
        else:
            response = await call_next(request)
    except Exception as error:
        logger.error(
            "Request failed; error_type=%s",
            type(error).__name__,
            extra={"request_id": request_id, "method": request.method, "path": request.url.path},
        )
        raise
    duration_ms = round((time.perf_counter() - started) * 1000, 2)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    logger.info(
        "Request completed",
        extra={
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status_code": response.status_code,
            "duration_ms": duration_ms,
        },
    )
    return response


@app.get("/")
def home() -> dict[str, str]:
    """Expose a short service identity for local development."""
    return {"message": "Enterprise AI Analyst API is running."}
