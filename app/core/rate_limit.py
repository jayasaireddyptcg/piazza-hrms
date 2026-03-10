"""
Rate Limiting Middleware — sliding window per IP.
Uses in-memory store for single-instance, Redis for multi-instance.
"""
import time
import logging
from collections import defaultdict

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

# In-memory sliding window store: { ip: [timestamp1, timestamp2, ...] }
_request_log: dict[str, list[float]] = defaultdict(list)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Per-IP rate limiter with sliding window."""

    def __init__(self, app, requests_per_minute: int | None = None):
        super().__init__(app)
        self.rpm = requests_per_minute or settings.RATE_LIMIT_PER_MINUTE

    async def dispatch(self, request: Request, call_next):
        # Skip health check and docs
        if request.url.path in ("/health", "/", "/api/docs", "/api/redoc", "/api/openapi.json"):
            return await call_next(request)

        client_ip = request.client.host if request.client else "unknown"
        now = time.time()
        window_start = now - 60.0

        # Prune old entries
        _request_log[client_ip] = [
            ts for ts in _request_log[client_ip] if ts > window_start
        ]

        if len(_request_log[client_ip]) >= self.rpm:
            retry_after = int(60 - (now - _request_log[client_ip][0])) + 1
            logger.warning(f"Rate limit exceeded for {client_ip}: {len(_request_log[client_ip])}/{self.rpm} rpm")
            return JSONResponse(
                status_code=429,
                content={
                    "error": "RATE_LIMIT_EXCEEDED",
                    "message": f"Too many requests. Limit: {self.rpm}/min",
                    "retry_after_seconds": retry_after,
                },
                headers={"Retry-After": str(retry_after)},
            )

        _request_log[client_ip].append(now)

        # Periodic cleanup — remove IPs with no recent activity
        if len(_request_log) > 10000:
            stale = [ip for ip, times in _request_log.items() if not times or times[-1] < window_start]
            for ip in stale:
                del _request_log[ip]

        return await call_next(request)
