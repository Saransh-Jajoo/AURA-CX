"""Postgres RLS catalog checks (real DB, aura_app role)."""

from __future__ import annotations

import os

import pytest
from sqlalchemy import text

EXPECTED_FORCE_RLS = {
    "tickets",
    "customer_profiles",
    "integration_sources",
    "knowledge_documents",
    "tenant_configs",
    "platform_api_connections",
    "team_invitations",
    "refresh_token_sessions",
    "rlhf_signals",
    "sla_events",
    "campaign_triggers",
    "audit_events",
    "social_monitor_configs",
    "social_mentions",
    "ticket_timeline_events",
    "ticket_messages",
    "kb_gap_logs",
    "call_recordings",
    "ingestion_events",
}


@pytest.mark.asyncio
async def test_aura_app_role_is_not_bypass_rls(reset_test_schema):
    from database import SessionLocal

    async with SessionLocal() as session:
        row = (
            await session.execute(
                text("SELECT rolname, rolbypassrls, rolsuper FROM pg_roles WHERE rolname = 'aura_app'")
            )
        ).one()
        assert row.rolbypassrls is False
        assert row.rolsuper is False


@pytest.mark.asyncio
async def test_all_tenant_tables_force_row_level_security(reset_test_schema):
    from database import SessionLocal

    async with SessionLocal() as session:
        rows = (
            await session.execute(
                text(
                    """
                    SELECT c.relname, c.relforcerowsecurity, c.relrowsecurity
                    FROM pg_class c
                    JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = 'public' AND c.relkind = 'r'
                    """
                )
            )
        ).all()
    by_name = {r.relname: r for r in rows}
    missing = EXPECTED_FORCE_RLS - set(by_name)
    assert not missing, f"tables missing from catalog: {missing}"
    for table in EXPECTED_FORCE_RLS:
        info = by_name[table]
        assert info.relrowsecurity, f"{table} RLS not enabled"
        assert info.relforcerowsecurity, f"{table} FORCE RLS not set"


def test_migrations_run_as_non_owner_app_url():
    url = os.environ["DATABASE_URL"]
    assert "//aura_app:" in url