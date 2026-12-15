"""Audit event emitted per sensitive action."""

from __future__ import annotations

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from config import settings
from database import SessionLocal, init_db, set_tenant_context
from models import AuditEvent, User
from security import hash_password


@pytest_asyncio.fixture
async def client(reset_test_schema, monkeypatch):
    settings.ENVIRONMENT = "development"
    settings.BOOTSTRAP_DEMO_PASSWORD = "DemoPassword12!@#Aa"
    await init_db()
    from main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def _login(c: AsyncClient, email: str, password: str) -> str:
    res = await c.post("/api/v1/auth/login", data={"username": email, "password": password})
    assert res.status_code == 200
    from services.auth_cookies import CSRF_COOKIE

    return c.cookies[CSRF_COOKIE]


@pytest.mark.asyncio
async def test_audit_login_logout_and_login_failure(client: AsyncClient):
    csrf = await _login(client, "admin@aurabank.test", settings.BOOTSTRAP_DEMO_PASSWORD)
    bad = await client.post("/api/v1/auth/login", data={"username": "admin@aurabank.test", "password": "wrong-password"})
    assert bad.status_code == 401
    await client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    async with SessionLocal() as session:
        await set_tenant_context(session, settings.BOOTSTRAP_TENANT_ID)
        actions = set(
            await session.scalars(
                select(AuditEvent.action).where(AuditEvent.tenant_id == settings.BOOTSTRAP_TENANT_ID)
            )
        )
    assert "auth.login" in actions
    assert "auth.login_failure" in actions
    assert "auth.logout" in actions


@pytest.mark.asyncio
async def test_audit_team_role_change_and_suspend(client: AsyncClient):
    csrf = await _login(client, "admin@aurabank.test", settings.BOOTSTRAP_DEMO_PASSWORD)
    async with SessionLocal() as session:
        await set_tenant_context(session, settings.BOOTSTRAP_TENANT_ID)
        agent = await session.scalar(select(User).where(User.email == "agent@aurabank.test"))
        assert agent
        uid = agent.id
    patch = await client.patch(
        f"/api/v1/team/members/{uid}",
        headers={"X-CSRF-Token": csrf},
        json={"role": "read_only_analyst"},
    )
    assert patch.status_code == 200
    suspend = await client.delete(f"/api/v1/team/members/{uid}", headers={"X-CSRF-Token": csrf})
    assert suspend.status_code == 200
    async with SessionLocal() as session:
        await set_tenant_context(session, settings.BOOTSTRAP_TENANT_ID)
        actions = set(
            await session.scalars(select(AuditEvent.action).where(AuditEvent.resource_id == uid))
        )
    assert "team.update" in actions
    assert "team.suspend" in actions