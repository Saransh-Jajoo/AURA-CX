"""Postgres RLS + API tenant isolation (real DB, no mocking)."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select, text


@pytest.mark.asyncio
async def test_rls_without_tenant_context_returns_zero_ticket_rows(reset_test_schema):
    from database import SessionLocal, set_tenant_context
    from models import Tenant, Ticket

    async with SessionLocal() as session:
        session.add(Tenant(id="tenant_rls_a", name="RLS A", plan="starter"))
        session.add(Tenant(id="tenant_rls_b", name="RLS B", plan="starter"))
        await session.commit()

    async with SessionLocal() as session:
        await set_tenant_context(session, "tenant_rls_a")
        session.add(
            Ticket(
                tenant_id="tenant_rls_a",
                channel="web_form",
                customer_handle="a@example.com",
                customer_name="A",
                message="tenant a ticket",
            )
        )
        await session.commit()

    async with SessionLocal() as session:
        await set_tenant_context(session, "tenant_rls_b")
        session.add(
            Ticket(
                tenant_id="tenant_rls_b",
                channel="web_form",
                customer_handle="b@example.com",
                customer_name="B",
                message="tenant b ticket",
            )
        )
        await session.commit()

    async with SessionLocal() as session:
        count = await session.scalar(select(func.count()).select_from(Ticket))
        assert count == 0


@pytest.mark.asyncio
async def test_rls_scoped_tenant_sees_only_own_tickets(reset_test_schema):
    from database import SessionLocal, set_tenant_context
    from models import Tenant, Ticket

    async with SessionLocal() as session:
        session.add(Tenant(id="tenant_rls_a", name="RLS A", plan="starter"))
        session.add(Tenant(id="tenant_rls_b", name="RLS B", plan="starter"))
        await session.commit()

    async with SessionLocal() as session:
        await set_tenant_context(session, "tenant_rls_a")
        session.add(
            Ticket(
                tenant_id="tenant_rls_a",
                channel="web_form",
                customer_handle="a@example.com",
                customer_name="A",
                message="tenant a ticket",
            )
        )
        await session.commit()

    async with SessionLocal() as session:
        await set_tenant_context(session, "tenant_rls_b")
        session.add(
            Ticket(
                tenant_id="tenant_rls_b",
                channel="web_form",
                customer_handle="b@example.com",
                customer_name="B",
                message="tenant b ticket",
            )
        )
        await session.commit()

    async with SessionLocal() as session:
        await set_tenant_context(session, "tenant_rls_a")
        rows = (await session.scalars(select(Ticket))).all()
        assert len(rows) == 1
        assert rows[0].tenant_id == "tenant_rls_a"


@pytest.mark.asyncio
async def test_pooled_connection_does_not_leak_tenant_context(reset_test_schema):
    from database import engine, set_tenant_context
    from models import Tenant, Ticket

    from database import SessionLocal

    async with SessionLocal() as session:
        session.add(Tenant(id="tenant_pool_a", name="Pool A", plan="starter"))
        session.add(Tenant(id="tenant_pool_b", name="Pool B", plan="starter"))
        await session.commit()

    async with SessionLocal() as session:
        await set_tenant_context(session, "tenant_pool_a")
        session.add(
            Ticket(
                id="tkt_pool_a",
                tenant_id="tenant_pool_a",
                channel="web_form",
                customer_handle="a@t.com",
                customer_name="A",
                message="msg a",
            )
        )
        await session.commit()

    async with SessionLocal() as session:
        await set_tenant_context(session, "tenant_pool_b")
        session.add(
            Ticket(
                id="tkt_pool_b",
                tenant_id="tenant_pool_b",
                channel="web_form",
                customer_handle="b@t.com",
                customer_name="B",
                message="msg b",
            )
        )
        await session.commit()

    async with engine.connect() as conn:
        from sqlalchemy.ext.asyncio import AsyncSession

        async def count_for(tenant_id: str) -> int:
            async with AsyncSession(bind=conn, expire_on_commit=False) as session:
                await set_tenant_context(session, tenant_id)
                result = await session.scalars(select(Ticket))
                return len(result.all())

        assert await count_for("tenant_pool_a") == 1
        assert await count_for("tenant_pool_b") == 1


def test_sla_scanner_iterates_tenants(reset_test_schema):
    from celery_app import scan_sla_breaches

    result = scan_sla_breaches()
    assert "tenants" in result