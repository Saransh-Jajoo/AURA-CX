"""Async database engine, sessions, and startup bootstrap."""

from __future__ import annotations

import os

import bcrypt

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from starlette.requests import Request

from config import settings
from models import Tenant, User


engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True)
SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

_owner_url = os.environ.get("MIGRATION_DATABASE_URL") or settings.DATABASE_URL
owner_engine = create_async_engine(_owner_url, pool_pre_ping=True)
OwnerSessionLocal = async_sessionmaker(owner_engine, class_=AsyncSession, expire_on_commit=False)

DEMO_USERS = [
    ("superadmin@aurabank.test", "Platform Super Admin", "super_admin", "SA", "Platform Operations"),
    ("admin@aurabank.test", "Bank Tenant Admin", "tenant_admin", "TA", "Bank Administration"),
    ("executive@aurabank.test", "Executive Leader", "executive", "EL", "Executive Office"),
    ("manager@aurabank.test", "Operations Manager", "manager", "OM", "Customer Operations"),
    ("agent@aurabank.test", "Bank Support Agent", "support_agent", "BA", "Complaint Desk"),
    ("reviewer@aurabank.test", "QA Reviewer", "qa_reviewer", "QR", "Quality Review"),
    ("analyst@aurabank.test", "Read Only Analyst", "read_only_analyst", "RA", "Risk Analytics"),
]


def _hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


async def get_session(request: Request):
    async with SessionLocal() as session:
        tenant_id = getattr(request.state, "tenant_id", None)
        if tenant_id:
            await set_tenant_context(session, tenant_id)
        yield session


async def set_tenant_context(session: AsyncSession, tenant_id: str) -> None:
    """Set the current tenant for Row-Level Security policies.
    
    Call this at the start of request handlers that need RLS enforcement.
    The tenant_id is parameterized to prevent SQL injection.
    """
    from sqlalchemy import text
    # Use parameterized query to prevent SQL injection
    await session.execute(text("SELECT set_config('app.current_tenant', :tid, true)"), {"tid": tenant_id})


async def init_db() -> None:
    """Seed bootstrap tenant/users. Schema must already exist (Alembic upgrade head)."""
    async with SessionLocal() as session:
        tenant = await session.get(Tenant, settings.BOOTSTRAP_TENANT_ID)
        if tenant is None:
            tenant = Tenant(
                id=settings.BOOTSTRAP_TENANT_ID,
                name=settings.BOOTSTRAP_TENANT_NAME,
                plan="enterprise",
            )
            session.add(tenant)

        if settings.BOOTSTRAP_ADMIN_EMAIL and settings.BOOTSTRAP_ADMIN_PASSWORD:
            existing = await session.scalar(select(User).where(User.email == settings.BOOTSTRAP_ADMIN_EMAIL.lower()))
            if existing is None:
                initials = "".join(part[:1].upper() for part in settings.BOOTSTRAP_ADMIN_EMAIL.split("@")[0].split("."))
                session.add(
                    User(
                        tenant_id=settings.BOOTSTRAP_TENANT_ID,
                        email=settings.BOOTSTRAP_ADMIN_EMAIL.lower(),
                        name="Tenant Administrator",
                        hashed_password=_hash_password(settings.BOOTSTRAP_ADMIN_PASSWORD),
                        role="tenant_admin",
                        avatar=(initials or "TA")[:4],
                    )
                )

        if settings.ENVIRONMENT.lower() == "development" and settings.BOOTSTRAP_DEMO_PASSWORD:
            demo_password = settings.BOOTSTRAP_DEMO_PASSWORD
            for email, name, role, avatar, department in DEMO_USERS:
                existing = await session.scalar(select(User).where(User.email == email))
                if existing is not None:
                    continue
                session.add(
                    User(
                        tenant_id=settings.BOOTSTRAP_TENANT_ID,
                        email=email,
                        name=name,
                        hashed_password=_hash_password(demo_password),
                        role=role,
                        avatar=avatar,
                        department=department,
                        active=True,
                    )
                )

        await session.commit()


async def assert_limited_db_role() -> dict:
    """Ensure the API pool uses the restricted aura_app role (not owner / BYPASSRLS)."""
    import os

    from sqlalchemy import text

    if os.environ.get("SKIP_DB_ROLE_CHECK", "").lower() in {"1", "true", "yes"}:
        return {"skipped": True}
    async with SessionLocal() as session:
        row = (
            await session.execute(
                text(
                    "SELECT current_user, "
                    "(SELECT rolbypassrls FROM pg_roles WHERE rolname = current_user), "
                    "(SELECT rolsuper FROM pg_roles WHERE rolname = current_user)"
                )
            )
        ).one()
        user, bypass, superuser = row[0], bool(row[1]), bool(row[2])
        if user != "aura_app" or bypass or superuser:
            raise RuntimeError(
                f"DATABASE_URL must use limited role aura_app (current_user={user!r}, "
                f"rolbypassrls={bypass}, rolsuper={superuser})"
            )
        return {"current_user": user, "rolbypassrls": bypass, "rolsuper": superuser}
