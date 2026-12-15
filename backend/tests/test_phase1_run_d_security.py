"""Run D: legacy webhooks, no auto-approve, promote removed, DB role, websocket."""

from __future__ import annotations

import hashlib
import hmac
import json

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from starlette.testclient import TestClient

from config import settings
from database import OwnerSessionLocal, SessionLocal, init_db, set_tenant_context
from models import IntegrationSource, Ticket
from services.encryption import encrypt_value
from tests.helpers.tenant_fixtures import seed_two_tenant_workspace


@pytest_asyncio.fixture
async def api(reset_test_schema, monkeypatch):
    settings.ENVIRONMENT = "development"
    settings.BOOTSTRAP_DEMO_PASSWORD = ""
    settings.WEBHOOK_SIGNING_SECRET = "global-secret-should-never-work!!!!"
    await init_db()
    monkeypatch.setattr("celery_app.process_ingestion_event.delay", lambda _eid: None)
    from main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


def _sign(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


@pytest.mark.asyncio
async def test_legacy_webhook_returns_410(api: AsyncClient):
    body = b"{}"
    res = await api.post(
        f"/api/v1/webhooks/{settings.BOOTSTRAP_TENANT_ID}/web_form",
        content=body,
        headers={"X-Aura-Webhook-Signature": _sign(settings.WEBHOOK_SIGNING_SECRET, body)},
    )
    assert res.status_code == 410


@pytest.mark.asyncio
async def test_global_webhook_secret_does_not_authenticate_legacy_path(api: AsyncClient):
    body = json.dumps({"raw_content": "x"}).encode()
    res = await api.post(
        "/api/v1/webhooks/any-tenant/web_form",
        content=body,
        headers={"X-Aura-Webhook-Signature": _sign(settings.WEBHOOK_SIGNING_SECRET, body)},
    )
    assert res.status_code == 410


@pytest.mark.asyncio
async def test_tenant_a_secret_cannot_post_to_tenant_b_source(api: AsyncClient):
    await seed_two_tenant_workspace()
    sec_a = "tenant-a-webhook-secret-32chars!!"
    sec_b = "tenant-b-webhook-secret-32chars!!"
    async with OwnerSessionLocal() as owner:
        sa = IntegrationSource(
            tenant_id="tenant-alpha",
            platform="web_form",
            identifier="a-form",
            active=True,
            filters={},
            webhook_signing_secret_enc=encrypt_value(sec_a),
        )
        sb = IntegrationSource(
            tenant_id="tenant-beta",
            platform="web_form",
            identifier="b-form",
            active=True,
            filters={},
            webhook_signing_secret_enc=encrypt_value(sec_b),
        )
        owner.add(sa)
        owner.add(sb)
        await owner.commit()
        await owner.refresh(sa)
        await owner.refresh(sb)
        ids = sa.id, sb.id

    payload = {"raw_content": "leak", "sender_id": "x@y.com", "external_id": "x-1", "metadata": {}}
    body = json.dumps(payload).encode()
    res = await api.post(
        f"/api/v1/webhooks/sources/{ids[1]}",
        content=body,
        headers={"Content-Type": "application/json", "X-Aura-Webhook-Signature": _sign(sec_a, body)},
    )
    assert res.status_code == 401


def test_campaign_celery_task_removed():
    from celery_app import celery_app

    assert "tasks.campaign.evaluate_triggers" not in celery_app.tasks


@pytest.mark.asyncio
async def test_promote_to_ticket_endpoint_removed(api: AsyncClient):
    res = await api.post("/api/v1/social-monitor/mentions/fake-id/promote", json={})
    assert res.status_code in {403, 404, 405}


@pytest.mark.asyncio
async def test_ingestion_ticket_has_pipeline_metadata(api: AsyncClient, monkeypatch):
    from services.ingestion_worker import process_ingestion_event_async
    from sqlalchemy import select

    secret = "pipe-secret-32-characters-long!!!!!"
    async with OwnerSessionLocal() as owner:
        src = IntegrationSource(
            tenant_id=settings.BOOTSTRAP_TENANT_ID,
            platform="web_form",
            identifier="pipe-form",
            active=True,
            filters={},
            webhook_signing_secret_enc=encrypt_value(secret),
        )
        owner.add(src)
        await owner.commit()
        await owner.refresh(src)
        sid = src.id
    payload = {
        "raw_content": "UPI issue payer@oksbi PAN ABCDE1234F",
        "sender_id": "c@example.com",
        "external_id": "pipe-meta-1",
        "metadata": {"form_id": "pipe-form"},
    }
    body = json.dumps(payload).encode()
    res = await api.post(
        f"/api/v1/webhooks/sources/{sid}",
        content=body,
        headers={"Content-Type": "application/json", "X-Aura-Webhook-Signature": _sign(secret, body)},
    )
    assert res.status_code == 202
    await process_ingestion_event_async(res.json()["event_id"])
    async with OwnerSessionLocal() as session:
        ticket = await session.scalar(select(Ticket).where(Ticket.tenant_id == settings.BOOTSTRAP_TENANT_ID))
        assert ticket is not None
        assert ticket.embedding is not None
        assert ticket.ai_draft
        assert ticket.event_metadata.get("correlation_id")
        assert ticket.sla_deadline is not None


@pytest.mark.asyncio
async def test_db_role_is_aura_app(reset_test_schema):
    await init_db()
    from database import assert_limited_db_role

    info = await assert_limited_db_role()
    assert info["current_user"] == "aura_app"
    assert info["rolbypassrls"] is False


@pytest_asyncio.fixture
async def ws_app(reset_test_schema):
    await seed_two_tenant_workspace()
    from main import app

    return app


@pytest.mark.asyncio
async def test_websocket_tenant_isolation_and_auth(ws_app):
    from security import create_access_token
    from services.auth_cookies import ACCESS_COOKIE

    alpha_user = await _user_by_email("alpha@test.local")
    alpha_token = create_access_token(alpha_user)

    client = TestClient(ws_app)
    with pytest.raises(Exception):
        with client.websocket_connect("/ws/live-feed"):
            pass

    client.cookies.set(ACCESS_COOKIE, alpha_token)
    with client.websocket_connect("/ws/live-feed") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "ticket_batch"
        assert "tkt-beta-only" not in {t["id"] for t in msg["tickets"]}
        assert "tkt-alpha-only" in {t["id"] for t in msg["tickets"]}


async def _user_by_email(email: str):
    from models import User
    from sqlalchemy import select

    async with OwnerSessionLocal() as session:
        return await session.scalar(select(User).where(User.email == email))