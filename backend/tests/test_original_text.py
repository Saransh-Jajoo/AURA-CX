"""Encrypted original complaint storage, purge, audited access."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from config import settings
from database import OwnerSessionLocal, SessionLocal, init_db, set_tenant_context
from models import IngestionEvent, Ticket
from services.original_text import REDACTION_PLACEHOLDER, assert_not_plaintext_pii


@pytest.mark.asyncio
async def test_ingestion_event_stores_encrypted_body_not_plain_pii(reset_test_schema, monkeypatch):
    import hashlib
    import hmac
    import json

    from models import IntegrationSource
    from services.encryption import encrypt_value

    settings.ENVIRONMENT = "development"
    await init_db()
    secret = "orig-text-secret-32-characters!!!!!"
    async with SessionLocal() as session:
        await set_tenant_context(session, settings.BOOTSTRAP_TENANT_ID)
        src = IntegrationSource(
            tenant_id=settings.BOOTSTRAP_TENANT_ID,
            platform="web_form",
            identifier="f1",
            active=True,
            filters={},
            webhook_signing_secret_enc=encrypt_value(secret),
        )
        session.add(src)
        await session.flush()
        source_id = src.id
        await session.commit()

    monkeypatch.setattr("celery_app.process_ingestion_event.delay", lambda _x: None)
    from main import app

    pii = "Reach me leak@corp.example.com"
    payload = {"raw_content": pii, "sender_id": "x@y.com", "metadata": {"form_id": "f1"}}
    body = json.dumps(payload).encode()
    sig = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.post(
            f"/api/v1/webhooks/sources/{source_id}",
            content=body,
            headers={"Content-Type": "application/json", "X-Aura-Webhook-Signature": sig},
        )
    assert res.status_code == 202
    event_id = res.json()["event_id"]
    async with OwnerSessionLocal() as session:
        ev = await session.get(IngestionEvent, event_id)
        assert ev.body_original_enc
        assert_not_plaintext_pii(ev.body_original_enc, ("leak@corp.example.com",))
        assert ev.payload_json["raw_content"] == REDACTION_PLACEHOLDER


@pytest.mark.asyncio
async def test_ticket_original_view_audited_and_isolated(reset_test_schema, monkeypatch):
    import hashlib
    import hmac
    import json

    from models import IntegrationSource
    from services.encryption import encrypt_value
    from services.ingestion_worker import process_ingestion_event_async

    secret = SECRET_A = "orig-view-secret-32-characters!!!!!!"

    async def _seed_one_source() -> str:
        async with SessionLocal() as session:
            await set_tenant_context(session, settings.BOOTSTRAP_TENANT_ID)
            src = IntegrationSource(
                tenant_id=settings.BOOTSTRAP_TENANT_ID,
                platform="web_form",
                identifier="form-a",
                active=True,
                filters={},
                webhook_signing_secret_enc=encrypt_value(secret),
            )
            session.add(src)
            await session.flush()
            sid = src.id
            await session.commit()
            return sid

    def sign_body(body: bytes) -> str:
        return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    from httpx import ASGITransport, AsyncClient
    from models import AuditEvent

    settings.ENVIRONMENT = "development"
    settings.BOOTSTRAP_DEMO_PASSWORD = "DemoPassword12!@#Aa"
    settings.SMTP_TEST_SINK = True
    await init_db()
    monkeypatch.setattr("celery_app.process_ingestion_event.delay", lambda _x: None)
    from main import app

    source_id = await _seed_one_source()
    payload = {
        "raw_content": "Card 4111111111111111",
        "sender_id": "cust@example.com",
        "external_id": "orig-view-1",
        "metadata": {"form_id": "form-a"},
    }
    body = json.dumps(payload).encode()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        acc = await client.post(
            f"/api/v1/webhooks/sources/{source_id}",
            content=body,
            headers={"Content-Type": "application/json", "X-Aura-Webhook-Signature": sign_body(body)},
        )
        event_id = acc.json()["event_id"]
        await process_ingestion_event_async(event_id)
        processed = await process_ingestion_event_async(event_id)
        ticket_id = processed["ticket_id"]
        async with OwnerSessionLocal() as session:
            ticket = await session.get(Ticket, ticket_id)
            assert_not_plaintext_pii(ticket.message or "", ("4111111111111111",))
            assert ticket.message_original_enc
            assert_not_plaintext_pii(ticket.message_original_enc, ("4111111111111111",))

        pwd = settings.BOOTSTRAP_DEMO_PASSWORD or "DemoPassword12!@#Aa"
        await client.post("/api/v1/auth/login", data={"username": "agent@aurabank.test", "password": pwd})
        view = await client.get(f"/api/v1/tickets/{ticket_id}/original-message")
        assert view.status_code == 200
        assert "4111111111111111" in view.json()["text"]

    async with SessionLocal() as session:
        await set_tenant_context(session, settings.BOOTSTRAP_TENANT_ID)
        audits = (
            await session.scalars(select(AuditEvent).where(AuditEvent.action == "ticket.original_viewed"))
        ).all()
        assert audits


@pytest.mark.asyncio
async def test_purge_drops_encrypted_originals(reset_test_schema):
    from celery_app import purge_original_complaints
    from services.original_text import encrypt_original

    await init_db()
    async with OwnerSessionLocal() as session:
        session.add(
            Ticket(
                id="old-ticket",
                tenant_id=settings.BOOTSTRAP_TENANT_ID,
                channel="web_form",
                customer_handle="a@b.com",
                customer_name="A",
                message="scrubbed",
                message_original_enc=encrypt_original("secret old"),
                received_at=datetime.now(timezone.utc) - timedelta(days=120),
            )
        )
        await session.commit()
    from services.ingestion_worker import purge_original_complaints_async

    result = await purge_original_complaints_async()
    assert result["purged_tickets"] >= 1
    async with OwnerSessionLocal() as session:
        ticket = await session.get(Ticket, "old-ticket")
        assert ticket.message_original_enc is None