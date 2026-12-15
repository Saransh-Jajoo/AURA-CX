"""CSRF protection for cookie-authenticated state-changing API requests."""

from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from services.auth_cookies import CSRF_COOKIE

_SAFE = {"GET", "HEAD", "OPTIONS"}
_PREFIX_EXEMPT = (
    "/api/v1/auth/login",
    "/api/v1/auth/refresh",
    "/api/v1/auth/password-reset/",
    "/api/v1/webhooks/",
    "/health",
    "/docs",
    "/openapi.json",
    "/redoc",
    "/ws/",
)


class CSRFMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.method in _SAFE:
            return await call_next(request)
        path = request.url.path
        if any(path.startswith(p) for p in _PREFIX_EXEMPT):
            return await call_next(request)
        if not path.startswith("/api/"):
            return await call_next(request)
        if request.headers.get("authorization"):
            return await call_next(request)
        cookie_csrf = request.cookies.get(CSRF_COOKIE)
        header_csrf = request.headers.get("x-csrf-token")
        if not cookie_csrf or not header_csrf or cookie_csrf != header_csrf:
            return JSONResponse(status_code=403, content={"detail": "CSRF validation failed"})
        return await call_next(request)