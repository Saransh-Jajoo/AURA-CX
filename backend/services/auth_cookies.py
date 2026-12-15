"""HttpOnly session cookies and CSRF helpers for browser clients."""

from __future__ import annotations

import secrets

from fastapi import Response

from config import settings

ACCESS_COOKIE = "aura_access"
REFRESH_COOKIE = "aura_refresh"
CSRF_COOKIE = "aura_csrf"
# Next.js middleware (edge) still validates JWT from a readable cookie name
MIDDLEWARE_COOKIE = "aura_token"


def _cookie_secure() -> bool:
    return settings.ENVIRONMENT.lower() == "production"


def issue_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def set_auth_cookies(
    response: Response,
    *,
    access_token: str,
    refresh_token: str,
    csrf_token: str | None = None,
) -> str:
    csrf = csrf_token or issue_csrf_token()
    common = {
        "path": "/",
        "samesite": "lax",
        "secure": _cookie_secure(),
    }
    response.set_cookie(
        ACCESS_COOKIE,
        access_token,
        httponly=True,
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        **common,
    )
    response.set_cookie(
        REFRESH_COOKIE,
        refresh_token,
        httponly=True,
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
        **common,
    )
    response.set_cookie(CSRF_COOKIE, csrf, httponly=False, max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400, **common)
    # Non-HttpOnly mirror for Next.js edge middleware JWT decode only
    response.set_cookie(
        MIDDLEWARE_COOKIE,
        access_token,
        httponly=False,
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        **common,
    )
    return csrf


def clear_auth_cookies(response: Response) -> None:
    for name in (ACCESS_COOKIE, REFRESH_COOKIE, CSRF_COOKIE, MIDDLEWARE_COOKIE):
        response.delete_cookie(name, path="/")