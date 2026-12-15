"""Step 6: ticket state machine, dispatch semantics, audit per action."""

from __future__ import annotations

import pytest

from services.ticket_state import IllegalTicketTransition, assert_transition


def test_illegal_ticket_transitions_rejected():
    with pytest.raises(IllegalTicketTransition):
        assert_transition("sent", "new")
    with pytest.raises(IllegalTicketTransition):
        assert_transition("rejected", "approved")


@pytest.mark.asyncio
async def test_dev_without_smtp_is_not_sent_not_fake_success(reset_test_schema, monkeypatch):
    from config import settings
    from database import SessionLocal, init_db, set_tenant_context
    from httpx import ASGITransport, AsyncClient
    from models import Ticket, User
    from security import hash_password
    from sqlalchemy import select

    settings.ENVIRONMENT = "development"
    settings.BOOTSTRAP_DEMO_PASSWORD = "DemoPassword12!@#Aa"
    settings.SMTP_TEST_SINK = False
    settings.SMTP_HOST = ""
    settings.SMTP_USER = ""
    await init_db()
    async with SessionLocal() as session:
        await set_tenant_context(session, settings.BOOTSTRAP_TENANT_ID)
        agent = await session.scalar(select(User).where(User.email == "agent@aurabank.test"))
        if agent is None:
            session.add(
                User(
                    email="agent@aurabank.test",
                    name="Agent",
                    role="support_agent",
                    tenant_id=settings.BOOTSTRAP_TENANT_ID,
                    hashed_password=hash_password("DemoPassword12!@#Aa"),
                    active=True,
                    avatar="AG",
                )
            )
        session.add(
            Ticket(
                id="tkt-not-sent",
                tenant_id=settings.BOOTSTRAP_TENANT_ID,
                channel="web_form",
                customer_handle="c@example.com",
                customer_name="C",
                message="scrubbed",
                status="new",
                ai_draft="Thanks for writing.",
                event_metadata={"correlation_id": "corr-not-sent"},
            )
        )
        await session.commit()

    from main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        login = await client.post(
            "/api/v1/auth/login",
            data={"username": "agent@aurabank.test", "password": settings.BOOTSTRAP_DEMO_PASSWORD or "DemoPassword12!@#Aa"},
        )
        assert login.status_code == 200
        from services.auth_cookies import CSRF_COOKIE

        csrf = client.cookies[CSRF_COOKIE]
        res = await client.post(
            "/api/v1/tickets/tkt-not-sent/approve",
            headers={"X-CSRF-Token": csrf},
            json={},
        )
    assert res.status_code == 200
    assert res.json()["status"] == "not_sent"
    assert res.json()["notification_sent"] is False


@pytest.mark.asyncio
async def test_idempotent_send_key_prevents_double_dispatch(reset_test_schema, monkeypatch):
    from config import settings
    from database import SessionLocal, init_db, set_tenant_context
    from httpx import ASGITransport, AsyncClient
    from models import Ticket, User
    from services.smtp_test_sink import reset_sink, sink_messages
    from sqlalchemy import select

    settings.ENVIRONMENT = "development"
    settings.BOOTSTRAP_DEMO_PASSWORD = "DemoPassword12!@#Aa"
    settings.SMTP_TEST_SINK = True
    reset_sink()
    await init_db()
    async with SessionLocal() as session:
        await set_tenant_context(session, settings.BOOTSTRAP_TENANT_ID)
        session.add(
            Ticket(
                id="tkt-idem",
                tenant_id=settings.BOOTSTRAP_TENANT_ID,
                channel="web_form",
                customer_handle="c@example.com",
                customer_name="C",
                message="scrubbed",
                status="new",
                ai_draft="Reply text",
                event_metadata={"correlation_id": "corr-idem"},
            )
        )
        await session.commit()

    from main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        pwd = settings.BOOTSTRAP_DEMO_PASSWORD or "DemoPassword12!@#Aa"
        await client.post("/api/v1/auth/login", data={"username": "agent@aurabank.test", "password": pwd})
        from services.auth_cookies import CSRF_COOKIE

        csrf = client.cookies[CSRF_COOKIE]
        first = await client.post("/api/v1/tickets/tkt-idem/approve", headers={"X-CSRF-Token": csrf}, json={})
        second = await client.post("/api/v1/tickets/tkt-idem/approve", headers={"X-CSRF-Token": csrf}, json={})
    assert first.json()["status"] == "sent"
    assert second.json()["action"] == "dispatch_skipped_duplicate"
    assert len(sink_messages()) == 1