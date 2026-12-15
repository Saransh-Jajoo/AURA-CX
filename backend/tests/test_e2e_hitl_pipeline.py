"""End-to-end acceptance: web_form → worker → HITL edit/approve → SMTP sink → audit → isolation."""

from __future__ import annotations

import hashlib
import hmac
import json

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from config import settings
from database import OwnerSessionLocal, SessionLocal, init_db, set_tenant_context
from models import AuditEvent, IntegrationSource, Tenant, Ticket, User
from security import hash_password
from services.auth_cookies import CSRF_COOKIE
from services.encryption import encrypt_value
from services.ingestion_worker import process_ingestion_event_async
from services.smtp_test_sink import reset_sink, sink_messages


WEBHOOK_SECRET = "test-source-webhook-secret-32chars!!"
DEMO_PASSWORD = "DemoPassword12!@#Aa"


def _sign(body: bytes) -> str:
    return hmac.new(WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()


@pytest.fixture
async def api_client(reset_test_schema, monkeypatch):
    settings.ENVIRONMENT = "development"
    settings.BOOTSTRAP_DEMO_PASSWORD = DEMO_PASSWORD
    settings.BOOTSTRAP_ADMIN_EMAIL = ""
    settings.BOOTSTRAP_ADMIN_PASSWORD = ""
    settings.SMTP_TEST_SINK = True
    reset_sink()

    await init_db()

    from celery_app import process_ingestion_event

    queued: list[str] = []

    def eager_delay(event_id: str):
        queued.append(event_id)

    monkeypatch.setattr(process_ingestion_event, "delay", eager_delay)

    from main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        client._ingestion_queue = queued  # type: ignore[attr-defined]
        yield client


async def _seed_source() -> str:
    async with SessionLocal() as session:
        await set_tenant_context(session, settings.BOOTSTRAP_TENANT_ID)
        source = IntegrationSource(
            tenant_id=settings.BOOTSTRAP_TENANT_ID,
            platform="web_form",
            identifier="contact-form",
            active=True,
            filters={},
            webhook_signing_secret_enc=encrypt_value(WEBHOOK_SECRET),
        )
        session.add(source)
        await session.flush()
        source_id = source.id
        await session.commit()
        return source_id


async def _login_agent(client: AsyncClient) -> str:
    res = await client.post(
        "/api/v1/auth/login",
        data={"username": "agent@aurabank.test", "password": DEMO_PASSWORD},
    )
    assert res.status_code == 200
    return res.cookies[CSRF_COOKIE]


@pytest.mark.asyncio
async def test_webform_to_hitl_approve_audit_and_tenant_isolation(api_client: AsyncClient):
    source_id = await _seed_source()
    payload = {
        "channel": "web_form",
        "raw_content": "My UPI payment failed payer@oksbi and money was debited",
        "sender_id": "cust@example.com",
        "sender_name": "Priya Sharma",
        "metadata": {"form_id": "contact-form", "correlation_id": "e2e-corr-001"},
    }
    body = json.dumps(payload).encode()
    accepted = await api_client.post(
        f"/api/v1/webhooks/sources/{source_id}",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Aura-Webhook-Signature": _sign(body),
        },
    )
    assert accepted.status_code == 202
    event_id = accepted.json()["event_id"]
    assert api_client._ingestion_queue == [event_id]  # type: ignore[attr-defined]
    processed = await process_ingestion_event_async(event_id)
    assert processed.get("status") == "completed", processed

    ticket_id = processed["ticket_id"]
    async with OwnerSessionLocal() as session:
        ticket = await session.get(Ticket, ticket_id)
        assert ticket is not None
        assert ticket.rag_sources is not None
        assert "payer@oksbi" not in (ticket.message or "")

    csrf = await _login_agent(api_client)
    hitl = await api_client.get("/api/v1/tickets/hitl")
    assert hitl.status_code == 200
    assert any(item["id"] == ticket_id for item in hitl.json()["queue"])

    edited = "We are reviewing your UPI payment issue and will follow up shortly."
    edit_res = await api_client.post(
        f"/api/v1/tickets/{ticket_id}/edit",
        headers={"X-CSRF-Token": csrf},
        json={"edited_draft": edited, "original_draft": "", "signal_type": "corrective"},
    )
    assert edit_res.status_code == 200

    approve = await api_client.post(
        f"/api/v1/tickets/{ticket_id}/approve",
        headers={"X-CSRF-Token": csrf},
        json={},
    )
    assert approve.status_code == 200
    assert approve.json()["status"] == "sent"
    corr = approve.json()["correlation_id"]
    assert corr == "e2e-corr-001"
    assert len(sink_messages()) == 1
    assert sink_messages()[0]["to"] == "cust@example.com"

    async with SessionLocal() as session:
        await set_tenant_context(session, settings.BOOTSTRAP_TENANT_ID)
        rows = (
            await session.scalars(
                select(AuditEvent).where(
                    AuditEvent.tenant_id == settings.BOOTSTRAP_TENANT_ID,
                    AuditEvent.resource_id == ticket_id,
                )
            )
        ).all()
    actions = {row.action for row in rows}
    assert {"ticket.edited", "ticket.approved", "ticket.send"} <= actions
    corrs = {(row.details or {}).get("correlation_id") for row in rows if row.details}
    assert corrs == {corr}

    async with OwnerSessionLocal() as session:
        session.add(Tenant(id="tenant-other", name="Other Bank", plan="starter"))
        await session.flush()
        await set_tenant_context(session, "tenant-other")
        session.add(
            User(
                email="other@bank.test",
                name="Other Agent",
                role="support_agent",
                tenant_id="tenant-other",
                hashed_password=hash_password(DEMO_PASSWORD),
                active=True,
                avatar="OB",
            )
        )
        await session.commit()

    other_login = await api_client.post(
        "/api/v1/auth/login",
        data={"username": "other@bank.test", "password": DEMO_PASSWORD},
    )
    assert other_login.status_code == 200
    isolated = await api_client.get("/api/v1/tickets/hitl")
    assert isolated.status_code == 200
    assert all(item["id"] != ticket_id for item in isolated.json()["queue"])
    blocked = await api_client.get(f"/api/v1/tickets/{ticket_id}/original-message")
    assert blocked.status_code in {403, 404}