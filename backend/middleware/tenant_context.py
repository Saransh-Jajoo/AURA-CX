"""Apply app.current_tenant GUC on every API request with a valid access token."""

from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from services.auth_cookies import ACCESS_COOKIE


class TenantContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        token = request.cookies.get(ACCESS_COOKIE)
        if not token:
            auth = request.headers.get("authorization") or ""
            if auth.lower().startswith("bearer "):
                token = auth.split(" ", 1)[1].strip()
        if token:
            try:
                from security import decode_token

                payload = decode_token(token)
                tenant = payload.get("tenant")
                if isinstance(tenant, str) and tenant:
                    request.state.tenant_id = tenant
            except Exception:  # noqa: BLE001
                pass
        return await call_next(request)