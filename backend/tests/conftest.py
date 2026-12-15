"""Pytest bootstrap: test-only secrets, *_test database guard, CI connectivity."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy.engine.url import make_url

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))


def _is_ci() -> bool:
    return os.environ.get("CI", "").lower() in {"1", "true", "yes"}


def _bootstrap_test_env() -> None:
    """Dummy secrets for tests. CI supplies DATABASE_URL, Redis URLs, and CI=true only."""
    from cryptography.fernet import Fernet

    os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://aura:aura@localhost:5432/aura_cx_test")
    os.environ.setdefault("ENVIRONMENT", "development")
    os.environ.setdefault("USE_MOCK_DATA", "true")
    os.environ.setdefault("SECRET_KEY", "pytest-secret-key-at-least-32-chars-long")
    os.environ.setdefault("WEBHOOK_SIGNING_SECRET", "pytest-webhook-signing-secret-32ch")
    os.environ.setdefault("REDIS_PASSWORD", "pytest-redis-password")
    os.environ.setdefault(
        "REDIS_URL",
        f"redis://:{os.environ['REDIS_PASSWORD']}@localhost:6379/0",
    )
    os.environ.setdefault(
        "CELERY_BROKER_URL",
        f"redis://:{os.environ['REDIS_PASSWORD']}@localhost:6379/1",
    )
    os.environ.setdefault(
        "CELERY_RESULT_BACKEND",
        f"redis://:{os.environ['REDIS_PASSWORD']}@localhost:6379/2",
    )
    if not os.environ.get("ENCRYPTION_KEY"):
        os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()


_bootstrap_test_env()


def _database_name(url: str) -> str:
    name = make_url(url).database
    if not name:
        raise pytest.UsageError("DATABASE_URL must include a database name ending with '_test'")
    return name


def _assert_test_database() -> None:
    db_name = _database_name(os.environ["DATABASE_URL"])
    if not db_name.endswith("_test"):
        raise pytest.UsageError(
            f"Refusing to run tests against database '{db_name}'. "
            "Use a dedicated test database whose name ends with '_test' (e.g. aura_cx_test)."
        )


def _verify_ci_services() -> None:
    import redis
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    async def check_postgres() -> None:
        engine = create_async_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        finally:
            await engine.dispose()

    try:
        asyncio.run(check_postgres())
    except Exception as exc:  # noqa: BLE001
        pytest.exit(f"CI=true: PostgreSQL unreachable ({type(exc).__name__})", returncode=1)

    try:
        client = redis.from_url(os.environ["REDIS_URL"], socket_connect_timeout=5)
        client.ping()
    except Exception as exc:  # noqa: BLE001
        pytest.exit(f"CI=true: Redis unreachable ({type(exc).__name__})", returncode=1)


def pytest_configure(config: pytest.Config) -> None:
    _assert_test_database()
    if _is_ci():
        _verify_ci_services()


async def _drop_all_tables() -> None:
    from database import engine
    from models import Base

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest_asyncio.fixture
async def reset_test_schema():
    """Drop all tables on the *_test database only (never touches non-test DBs)."""
    await _drop_all_tables()
    yield
    await _drop_all_tables()


@pytest.fixture(autouse=True)
def _restore_settings_defaults():
    """Prevent bootstrap tests from leaking settings.ENVIRONMENT into other tests."""
    from config import settings

    snapshot = (
        settings.ENVIRONMENT,
        settings.BOOTSTRAP_DEMO_PASSWORD,
        settings.BOOTSTRAP_ADMIN_EMAIL,
        settings.BOOTSTRAP_ADMIN_PASSWORD,
        settings.BOOTSTRAP_TENANT_ID,
    )
    yield
    (
        settings.ENVIRONMENT,
        settings.BOOTSTRAP_DEMO_PASSWORD,
        settings.BOOTSTRAP_ADMIN_EMAIL,
        settings.BOOTSTRAP_ADMIN_PASSWORD,
        settings.BOOTSTRAP_TENANT_ID,
    ) = snapshot