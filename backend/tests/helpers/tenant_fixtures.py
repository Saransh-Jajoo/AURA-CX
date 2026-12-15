"""Shared tenant + user seeding for API isolation tests."""

from __future__ import annotations

from config import settings
from database import OwnerSessionLocal, SessionLocal, init_db, set_tenant_context
from sqlalchemy import select

from models import KnowledgeDocument, Tenant, Ticket, User
from security import hash_password


async def seed_two_tenant_workspace(*, password: str = "TestPassword12!@#Aa") -> dict:
    await init_db()
    async with OwnerSessionLocal() as session:
        for tid, name in (("tenant-alpha", "Alpha"), ("tenant-beta", "Beta")):
            if await session.get(Tenant, tid) is None:
                session.add(Tenant(id=tid, name=name, plan="starter"))
        await session.flush()
        for email, tid in (("alpha@test.local", "tenant-alpha"), ("beta@test.local", "tenant-beta")):
            if await session.scalar(select(User).where(User.email == email)) is None:
                session.add(
                    User(
                        email=email,
                        name=email.split("@")[0],
                        role="support_agent" if tid == "tenant-beta" else "tenant_admin",
                        tenant_id=tid,
                        hashed_password=hash_password(password),
                        active=True,
                        avatar="AG",
                    )
                )
        await session.commit()

    async with SessionLocal() as session:
        await set_tenant_context(session, "tenant-alpha")
        session.add(
            Ticket(
                id="tkt-alpha-only",
                tenant_id="tenant-alpha",
                channel="web_form",
                customer_handle="a@c.test",
                customer_name="Alpha Cust",
                message="alpha secret",
            )
        )
        session.add(
            KnowledgeDocument(
                tenant_id="tenant-alpha",
                title="Alpha KB",
                body="alpha kb body",
                status="active",
            )
        )
        await session.commit()

    async with SessionLocal() as session:
        await set_tenant_context(session, "tenant-beta")
        session.add(
            Ticket(
                id="tkt-beta-only",
                tenant_id="tenant-beta",
                channel="web_form",
                customer_handle="b@c.test",
                customer_name="Beta Cust",
                message="beta secret",
            )
        )
        await session.commit()

    return {"password": password, "alpha": "tenant-alpha", "beta": "tenant-beta"}