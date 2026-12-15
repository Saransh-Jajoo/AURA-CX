"""enable tenant rls and app role

Revision ID: 2c7efa80794a
Revises: 8c1be3215183
"""

from __future__ import annotations

import os
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "2c7efa80794a"
down_revision: Union[str, Sequence[str], None] = "8c1be3215183"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

APP_ROLE = "aura_app"
# Set AURA_APP_DB_PASSWORD in CI/compose; never committed.
APP_PASSWORD = os.environ.get("AURA_APP_DB_PASSWORD", "aura_app_ci_test")

TENANT_TABLES = (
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
)

TENANT_ISOLATION_EXPR = (
    "current_setting('app.current_tenant', true) <> '' "
    "AND tenant_id = current_setting('app.current_tenant', true)"
)


def _enable_rls(table: str) -> None:
    policy = f"tenant_isolation_{table}"
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP POLICY IF EXISTS {policy} ON {table}")
    op.execute(
        f"CREATE POLICY {policy} ON {table} "
        f"FOR ALL USING ({TENANT_ISOLATION_EXPR}) "
        f"WITH CHECK ({TENANT_ISOLATION_EXPR})"
    )


def upgrade() -> None:
    pwd = APP_PASSWORD.replace("'", "''")
    op.execute(
        f"""
        DO $$
        BEGIN
          IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
            CREATE ROLE {APP_ROLE} LOGIN PASSWORD '{pwd}' NOSUPERUSER NOBYPASSRLS;
          END IF;
        END$$;
        """
    )
    for table in TENANT_TABLES:
        _enable_rls(table)

    bind = op.get_bind()
    dbname = bind.execute(sa.text("SELECT current_database()")).scalar()
    op.execute(sa.text(f'GRANT CONNECT ON DATABASE "{dbname}" TO {APP_ROLE}'))
    op.execute(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")
    op.execute(
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_ROLE}"
    )
    op.execute(
        f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}"
    )
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {APP_ROLE}"
    )


def downgrade() -> None:
    for table in TENANT_TABLES:
        policy = f"tenant_isolation_{table}"
        op.execute(f"DROP POLICY IF EXISTS {policy} ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.execute(f"REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM {APP_ROLE}")
    op.execute(f"DROP ROLE IF EXISTS {APP_ROLE}")