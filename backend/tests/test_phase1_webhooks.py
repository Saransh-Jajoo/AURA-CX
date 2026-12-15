"""Per-source webhook security, 202 queue, dedup, failure visibility."""

from __future__ import annotations

import hashlib
import hmac
import json

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from config import settings
from database import OwnerSessionLocal, SessionLocal, init_db, set_tenant_context
from models import IngestionEvent, IntegrationSource, Ticket
from services.encryption import encrypt_value
from services.ingestion_worker import process_ingestion_event_async

SECRET_A = "source-a-secret-32-characters!!!!"
SECRET_B = "source-b-secret-32-characters!!!!"


def _sign(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


async def _seed_sources() -> tuple[str, str]:
    async with SessionLocal() as session:
        await set_tenant_context(session, settings.BOOTSTRAP_TENANT_ID)
        a = IntegrationSource(
            tenant_id=settings.BOOTSTRAP_TENANT_ID,
            platform="web_form",
            identifier="form-a",
            active=True,
            filters={},
            webhook_signing_secret_enc=encrypt_value(SECRET_A),
        )
        b = IntegrationSource(
            tenant_id=settings.BOOTSTRAP_TENANT_ID,
            platform="web_form",
            identifier="form-b",
            active=True,
            filters={},
            webhook_signing_secret_enc=encrypt_value(SECRET_B),
        )
        session.add(a)
        session.add(b)
        await session.flush()
        ids = a.id, b.id
        await session.commit()
        return ids


@pytest_asyncio.fixture
async def webhook_client(reset_test_schema, monkeypatch):
    settings.ENVIRONMENT = "development"
    settings.BOOTSTRAP_DEMO_PASSWORD = ""
    await init_db()
    llm_calls: list[str] = []

    async def _boom(*_a, **_k):
        llm_calls.append("called")
        raise AssertionError("LLM must not run on HTTP webhook path")

    monkeypatch.setattr("services.ai_service.classify_ticket", _boom)
    monkeypatch.setattr("celery_app.process_ingestion_event.delay", lambda _eid: None)
    from main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        client._llm_calls = llm_calls  # type: ignore[attr-defined]
        yield client


@pytest.mark.asyncio
async def test_webhook_202_does_not_invoke_llm(webhook_client: AsyncClient):
    source_id, _ = await _seed_sources()
    payload = {"raw_content": "help", "sender_id": "u@e.com", "external_id": "ext-1", "metadata": {"form_id": "form-a"}}
    body = json.dumps(payload).encode()
    res = await webhook_client.post(
        f"/api/v1/webhooks/sources/{source_id}",
        content=body,
        headers={"Content-Type": "application/json", "X-Aura-Webhook-Signature": _sign(SECRET_A, body)},
    )
    assert res.status_code == 202
    assert webhook_client._llm_calls == []  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_wrong_source_secret_rejected(webhook_client: AsyncClient):
    source_id, _ = await _seed_sources()
    payload = {"raw_content": "help", "sender_id": "u@e.com", "metadata": {"form_id": "form-a"}}
    body = json.dumps(payload).encode()
    res = await webhook_client.post(
        f"/api/v1/webhooks/sources/{source_id}",
        content=body,
        headers={"Content-Type": "application/json", "X-Aura-Webhook-Signature": _sign(SECRET_B, body)},
    )
    assert res.status_code == 401


@pytest.mark.asyncio
async def test_duplicate_dedup_key_one_event(webhook_client: AsyncClient, monkeypatch):
    source_id, _ = await _seed_sources()
    payload = {"raw_content": "help", "sender_id": "u@e.com", "external_id": "dup-key-1", "metadata": {"form_id": "form-a"}}
    body = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json", "X-Aura-Webhook-Signature": _sign(SECRET_A, body)}
    first = await webhook_client.post(f"/api/v1/webhooks/sources/{source_id}", content=body, headers=headers)
    second = await webhook_client.post(f"/api/v1/webhooks/sources/{source_id}", content=body, headers=headers)
    assert first.status_code == 202
    assert second.status_code == 202
    assert second.json()["status"] == "duplicate"
    async with SessionLocal() as session:
        await set_tenant_context(session, settings.BOOTSTRAP_TENANT_ID)
        count = await session.scalar(select(func.count()).select_from(IngestionEvent))
    assert count == 1


@pytest.mark.asyncio
async def test_duplicate_worker_yields_one_ticket(webhook_client: AsyncClient, monkeypatch):
    source_id, _ = await _seed_sources()
    payload = {
        "raw_content": "UPI failed payer@oksbi",
        "sender_id": "cust@example.com",
        "sender_name": "Cust",
        "external_id": "dedup-ticket-1",
        "metadata": {"form_id": "form-a"},
    }
    body = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json", "X-Aura-Webhook-Signature": _sign(SECRET_A, body)}
    accepted = await webhook_client.post(f"/api/v1/webhooks/sources/{source_id}", content=body, headers=headers)
    event_id = accepted.json()["event_id"]
    await process_ingestion_event_async(event_id)
  # replay worker idempotency on completed event
    again = await process_ingestion_event_async(event_id)
    assert again["status"] == "completed"
    async with OwnerSessionLocal() as session:
        tickets = (await session.scalars(select(Ticket))).all()
    assert len(tickets) == 1


@pytest.mark.asyncio
async def test_failed_event_visible_and_retryable(webhook_client: AsyncClient, monkeypatch):
    source_id, _ = await _seed_sources()
    calls = {"n": 0}

    async def flaky_sla(*_a, **_k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("sla down")
        return None

    monkeypatch.setattr("routers.ingestion.assign_sla", flaky_sla)
    payload = {"raw_content": "help me", "sender_id": "cust@example.com", "external_id": "fail-1", "metadata": {"form_id": "form-a"}}
    body = json.dumps(payload).encode()
    res = await webhook_client.post(
        f"/api/v1/webhooks/sources/{source_id}",
        content=body,
        headers={"Content-Type": "application/json", "X-Aura-Webhook-Signature": _sign(SECRET_A, body)},
    )
    event_id = res.json()["event_id"]
    with pytest.raises(RuntimeError):
        await process_ingestion_event_async(event_id)
    async with OwnerSessionLocal() as session:
        ev = await session.get(IngestionEvent, event_id)
        assert ev.status == "failed"
        assert ev.retry_count >= 1
    await process_ingestion_event_async(event_id)
    async with OwnerSessionLocal() as session:
        ev = await session.get(IngestionEvent, event_id)
        assert ev.status == "completed"