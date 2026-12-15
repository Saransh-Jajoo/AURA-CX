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

    os.environ.setdefault("AURA_APP_DB_PASSWORD", "aura_app_ci_test")
    db_url = os.environ.get("DATABASE_URL", "")
    if db_url and db_url.rsplit("/", 1)[-1].endswith("_test") and "aura_app@" not in db_url:
        os.environ.setdefault("MIGRATION_DATABASE_URL", db_url)
        app_pwd = os.environ["AURA_APP_DB_PASSWORD"]
        os.environ["DATABASE_URL"] = db_url.replace(
            "postgresql+asyncpg://aura:aura@",
            f"postgresql+asyncpg://aura_app:{app_pwd}@",
            1,
        )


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
        pg_url = os.environ.get("MIGRATION_DATABASE_URL") or os.environ["DATABASE_URL"]
        engine = create_async_engine(pg_url, pool_pre_ping=True)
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


def _alembic_upgrade_head() -> None:
    from db_migrate import upgrade_head

    upgrade_head()
    _reload_database_module()


def _reload_database_module() -> None:
    """Recreate the async engine after schema reset (avoids stale asyncpg pools on Windows)."""
    import importlib
    import asyncio

    import database

    try:
        asyncio.run(database.engine.dispose())
    except Exception:  # noqa: BLE001
        pass
    importlib.reload(database)


def pytest_configure(config: pytest.Config) -> None:
    _assert_test_database()
    if _is_ci():
        _verify_ci_services()
    _alembic_upgrade_head()


def _drop_test_schema_sync() -> None:
    import psycopg
    from sqlalchemy.engine.url import make_url

    owner_url = os.environ.get("MIGRATION_DATABASE_URL")
    if not owner_url:
        raise RuntimeError("MIGRATION_DATABASE_URL is required to reset the *_test schema")
    parsed = make_url(owner_url.replace("postgresql+asyncpg://", "postgresql://"))
    conninfo = (
        f"host={parsed.host} port={parsed.port or 5432} dbname={parsed.database} "
        f"user={parsed.username} password={parsed.password or ''}"
    )
    with psycopg.connect(conninfo, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
        conn.execute("CREATE SCHEMA public")
        conn.execute("GRANT ALL ON SCHEMA public TO PUBLIC")
        if parsed.username:
            conn.execute(f'GRANT ALL ON SCHEMA public TO "{parsed.username}"')
        conn.execute(
            """
            DO $$
            BEGIN
              IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'aura_app') THEN
                GRANT ALL ON SCHEMA public TO aura_app;
              END IF;
            END$$;
            """
        )


@pytest.fixture
def reset_test_schema():
    """Per-test reset: drop schema and re-apply migrations (bootstrap tests need a clean DB)."""
    _drop_test_schema_sync()
    _alembic_upgrade_head()
    yield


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