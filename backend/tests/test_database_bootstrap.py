"""Regression tests for init_db bootstrap and demo user seeding (Step 0)."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from config import settings
from database import DEMO_USERS, init_db
from models import User
from security import verify_password


DEMO_EMAILS = [row[0] for row in DEMO_USERS]

STRONG_DEMO_PASSWORD_A = "DemoPassword12!@#Aa"
STRONG_DEMO_PASSWORD_B = "DifferentDemo12!@#Bb"
STRONG_ADMIN_PASSWORD_A = "BootstrapAdmin12!@#"
STRONG_ADMIN_PASSWORD_B = "BootstrapAdmin99!@#"


async def _demo_users(session):
    return (
        await session.scalars(select(User).where(User.email.in_(DEMO_EMAILS)))
    ).all()


@pytest.mark.asyncio
async def test_demo_users_not_seeded_in_production(reset_test_schema):
    from database import SessionLocal

    settings.ENVIRONMENT = "production"
    settings.BOOTSTRAP_DEMO_PASSWORD = STRONG_DEMO_PASSWORD_A
    settings.BOOTSTRAP_ADMIN_EMAIL = ""
    settings.BOOTSTRAP_ADMIN_PASSWORD = ""

    await init_db()

    async with SessionLocal() as session:
        assert len(await _demo_users(session)) == 0


@pytest.mark.asyncio
async def test_demo_users_not_seeded_when_demo_password_empty(reset_test_schema):
    from database import SessionLocal

    settings.ENVIRONMENT = "development"
    settings.BOOTSTRAP_DEMO_PASSWORD = ""
    settings.BOOTSTRAP_ADMIN_EMAIL = ""
    settings.BOOTSTRAP_ADMIN_PASSWORD = ""

    await init_db()

    async with SessionLocal() as session:
        assert len(await _demo_users(session)) == 0


@pytest.mark.asyncio
async def test_demo_users_created_once_in_development(reset_test_schema):
    from database import SessionLocal

    settings.ENVIRONMENT = "development"
    settings.BOOTSTRAP_DEMO_PASSWORD = STRONG_DEMO_PASSWORD_A
    settings.BOOTSTRAP_ADMIN_EMAIL = ""
    settings.BOOTSTRAP_ADMIN_PASSWORD = ""

    await init_db()

    async with SessionLocal() as session:
        users = await _demo_users(session)
        assert len(users) == len(DEMO_EMAILS)
        emails = {u.email for u in users}
        assert emails == set(DEMO_EMAILS)


@pytest.mark.asyncio
async def test_second_init_db_does_not_rotate_demo_password(reset_test_schema):
    from database import SessionLocal

    settings.ENVIRONMENT = "development"
    settings.BOOTSTRAP_DEMO_PASSWORD = STRONG_DEMO_PASSWORD_A
    settings.BOOTSTRAP_ADMIN_EMAIL = ""
    settings.BOOTSTRAP_ADMIN_PASSWORD = ""

    await init_db()

    async with SessionLocal() as session:
        before = await session.scalar(select(User).where(User.email == DEMO_EMAILS[0]))
        assert before is not None
        first_hash = before.hashed_password

    settings.BOOTSTRAP_DEMO_PASSWORD = STRONG_DEMO_PASSWORD_B
    await init_db()

    async with SessionLocal() as session:
        after = await session.scalar(select(User).where(User.email == DEMO_EMAILS[0]))
        assert after is not None
        assert after.hashed_password == first_hash
        assert verify_password(STRONG_DEMO_PASSWORD_A, after.hashed_password)
        assert not verify_password(STRONG_DEMO_PASSWORD_B, after.hashed_password)


@pytest.mark.asyncio
async def test_bootstrap_admin_created_once(reset_test_schema):
    from database import SessionLocal

    admin_email = "pytest-bootstrap-admin@aurabank.test"
    settings.ENVIRONMENT = "development"
    settings.BOOTSTRAP_ADMIN_EMAIL = admin_email
    settings.BOOTSTRAP_ADMIN_PASSWORD = STRONG_ADMIN_PASSWORD_A
    settings.BOOTSTRAP_DEMO_PASSWORD = ""

    await init_db()

    async with SessionLocal() as session:
        user = await session.scalar(select(User).where(User.email == admin_email))
        assert user is not None
        assert user.role == "tenant_admin"
        assert verify_password(STRONG_ADMIN_PASSWORD_A, user.hashed_password)


@pytest.mark.asyncio
async def test_second_init_db_does_not_rotate_bootstrap_admin_password(reset_test_schema):
    from database import SessionLocal

    admin_email = "pytest-bootstrap-admin-rotate@aurabank.test"
    settings.ENVIRONMENT = "development"
    settings.BOOTSTRAP_ADMIN_EMAIL = admin_email
    settings.BOOTSTRAP_ADMIN_PASSWORD = STRONG_ADMIN_PASSWORD_A
    settings.BOOTSTRAP_DEMO_PASSWORD = ""

    await init_db()

    async with SessionLocal() as session:
        before = await session.scalar(select(User).where(User.email == admin_email))
        first_hash = before.hashed_password

    settings.BOOTSTRAP_ADMIN_PASSWORD = STRONG_ADMIN_PASSWORD_B
    await init_db()

    async with SessionLocal() as session:
        after = await session.scalar(select(User).where(User.email == admin_email))
        assert after.hashed_password == first_hash
        assert verify_password(STRONG_ADMIN_PASSWORD_A, after.hashed_password)
        assert not verify_password(STRONG_ADMIN_PASSWORD_B, after.hashed_password)