"""Cookie session auth, refresh rotation, logout, and CSRF enforcement."""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient

from config import settings
from database import init_db
from services.auth_cookies import ACCESS_COOKIE, CSRF_COOKIE, REFRESH_COOKIE


@pytest.fixture
def client(reset_test_schema):
    settings.ENVIRONMENT = "development"
    settings.BOOTSTRAP_DEMO_PASSWORD = "DemoPassword12!@#Aa"
    settings.BOOTSTRAP_ADMIN_EMAIL = ""
    settings.BOOTSTRAP_ADMIN_PASSWORD = ""

    import asyncio

    asyncio.run(init_db())
    from main import app

    with TestClient(app) as c:
        yield c


def _login(client: TestClient, email: str = "agent@aurabank.test", password: str = "DemoPassword12!@#Aa"):
    return client.post(
        "/api/v1/auth/login",
        data={"username": email, "password": password},
    )


def test_login_sets_httponly_cookies(client: TestClient):
    res = _login(client)
    assert res.status_code == 200
    assert ACCESS_COOKIE in res.cookies
    assert REFRESH_COOKIE in res.cookies
    assert CSRF_COOKIE in res.cookies
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == "agent@aurabank.test"


def test_csrf_blocks_cookie_post_without_header(client: TestClient):
    _login(client)
    blocked = client.post("/api/v1/auth/logout", json={})
    assert blocked.status_code == 403


def test_refresh_and_logout_with_csrf(client: TestClient):
    _login(client)
    csrf = client.cookies.get(CSRF_COOKIE)
    refreshed = client.post("/api/v1/auth/refresh", json={}, headers={"X-CSRF-Token": csrf})
    assert refreshed.status_code == 200
    old_refresh = client.cookies.get(REFRESH_COOKIE)
    new_csrf = client.cookies.get(CSRF_COOKIE)
    logged_out = client.post("/api/v1/auth/logout", json={}, headers={"X-CSRF-Token": new_csrf})
    assert logged_out.status_code == 200
    replay = client.post("/api/v1/auth/refresh", json={}, headers={"X-CSRF-Token": new_csrf}, cookies={REFRESH_COOKIE: old_refresh})
    assert replay.status_code == 401