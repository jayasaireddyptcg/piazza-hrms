"""
AssetCore HRMS — FastAPI Application
Enterprise-grade HRMS API with event-driven architecture.
"""
import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.core import AssetCoreError
from app.core.rate_limit import RateLimitMiddleware
from app.routes import all_routers

settings = get_settings()

# ── Logging ──────────────────────────────────────────────

logging.basicConfig(
    level=logging.DEBUG if settings.DEBUG else logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger("assetcore")


# ── Lifespan — startup / shutdown ────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Register all event bus listeners at startup."""
    logger.info("AssetCore HRMS starting up...")

    # Register event bus listeners
    from app.services.audit_service import register_audit_listener
    from app.services.webhook_service import register_webhook_dispatcher
    from app.services.notification_service import register_notification_listener
    from app.services.m365_service import register_m365_listeners

    register_audit_listener()
    register_webhook_dispatcher()
    register_notification_listener()
    register_m365_listeners()

    from app.core.events import event_bus
    logger.info(f"Event bus: {event_bus.handler_count} handlers registered across {len(event_bus.list_patterns())} patterns")

    yield

    logger.info("AssetCore HRMS shutting down...")


# ── App Factory ──────────────────────────────────────────

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="Enterprise Human Resource Management System — API",
    docs_url="/api/docs" if settings.DEBUG else None,
    redoc_url="/api/redoc" if settings.DEBUG else None,
    openapi_url="/api/openapi.json" if settings.DEBUG else None,
    lifespan=lifespan,
)


# ── CORS ─────────────────────────────────────────────────

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Rate limiting
app.add_middleware(RateLimitMiddleware)


# ── Request Logging Middleware ───────────────────────────

@app.middleware("http")
async def request_logging_middleware(request: Request, call_next):
    request_id = str(uuid.uuid4())[:8]
    start = time.perf_counter()
    response = await call_next(request)
    elapsed = (time.perf_counter() - start) * 1000
    response.headers["X-Request-ID"] = request_id
    logger.debug(
        f"[{request_id}] {request.method} {request.url.path} → {response.status_code} ({elapsed:.1f}ms)"
    )
    return response


# ── Exception Handlers ───────────────────────────────────

@app.exception_handler(AssetCoreError)
async def assetcore_error_handler(request: Request, exc: AssetCoreError):
    """Map custom exceptions to structured JSON responses."""
    return JSONResponse(
        status_code=exc.status_code,
        content=exc.to_dict(),
    )


@app.exception_handler(422)
async def validation_error_handler(request: Request, exc):
    """Override FastAPI's default 422 to match our error format."""
    return JSONResponse(
        status_code=422,
        content={
            "error": "VALIDATION_ERROR",
            "message": "Request validation failed",
            "details": str(exc),
        },
    )


@app.exception_handler(500)
async def internal_error_handler(request: Request, exc):
    logger.error(f"Unhandled error: {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={
            "error": "INTERNAL_ERROR",
            "message": "An unexpected error occurred",
        },
    )


# ── Register Routes ──────────────────────────────────────

for router in all_routers:
    app.include_router(router, prefix=settings.API_PREFIX)


# ── Health Check ─────────────────────────────────────────

@app.get("/health")
async def health_check():
    db_ok = False
    try:
        from app.database import engine
        from sqlalchemy import text
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        pass

    status = "healthy" if db_ok else "degraded"
    return JSONResponse(
        status_code=200 if db_ok else 503,
        content={
            "status": status,
            "service": settings.APP_NAME,
            "version": settings.APP_VERSION,
            "environment": settings.ENVIRONMENT,
            "database": "connected" if db_ok else "unreachable",
        },
    )


@app.get("/")
async def root():
    return {
        "service": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "docs": "/api/docs" if settings.DEBUG else "Docs disabled in production",
    }
