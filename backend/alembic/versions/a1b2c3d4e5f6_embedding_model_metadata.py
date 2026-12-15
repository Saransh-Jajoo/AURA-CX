"""embedding model metadata columns

Revision ID: a1b2c3d4e5f6
Revises: 9f5883a73c7e
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "9f5883a73c7e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tickets", sa.Column("embedding_model", sa.String(length=128), nullable=True))
    op.add_column("tickets", sa.Column("embedding_dimensions", sa.Integer(), nullable=True))
    op.add_column("knowledge_documents", sa.Column("embedding_model", sa.String(length=128), nullable=True))
    op.add_column("knowledge_documents", sa.Column("embedding_dimensions", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("knowledge_documents", "embedding_dimensions")
    op.drop_column("knowledge_documents", "embedding_model")
    op.drop_column("tickets", "embedding_dimensions")
    op.drop_column("tickets", "embedding_model")