"""original text encryption and dispatch metadata

Revision ID: c3d4e5f6a7b8
Revises: a1b2c3d4e5f6
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tickets", sa.Column("message_original_enc", sa.Text(), nullable=True))
    op.add_column("tickets", sa.Column("last_dispatch_message_id", sa.String(255), nullable=True))
    op.add_column("tickets", sa.Column("last_dispatch_error", sa.Text(), nullable=True))
    op.add_column("tickets", sa.Column("send_idempotency_key", sa.String(128), nullable=True))
    op.create_index("ix_tickets_send_idempotency_key", "tickets", ["send_idempotency_key"], unique=True)
    op.add_column("ingestion_events", sa.Column("body_original_enc", sa.Text(), nullable=True))
    op.execute("ALTER TABLE ingestion_events FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_column("ingestion_events", "body_original_enc")
    op.drop_index("ix_tickets_send_idempotency_key", table_name="tickets")
    op.drop_column("tickets", "send_idempotency_key")
    op.drop_column("tickets", "last_dispatch_error")
    op.drop_column("tickets", "last_dispatch_message_id")
    op.drop_column("tickets", "message_original_enc")