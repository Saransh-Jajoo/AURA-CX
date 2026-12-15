"""Alembic baseline: empty DB -> upgrade head -> schema matches models."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import inspect

_BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _run_alembic(*args: str) -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=_BACKEND_ROOT,
        check=True,
    )


@pytest.mark.asyncio
async def test_upgrade_head_matches_models_metadata(reset_test_schema):
    from database import engine
    from models import Base

    async with engine.connect() as conn:
        db_tables = set(await conn.run_sync(lambda sync: set(inspect(sync).get_table_names())))
    model_tables = set(Base.metadata.tables.keys())
    missing = model_tables - db_tables
    extra = db_tables - model_tables - {"alembic_version"}
    assert not missing, f"Tables missing after migration: {sorted(missing)}"
    assert not extra, f"Unexpected tables in database: {sorted(extra)}"

    for table_name in model_tables:
        model_cols = {c.name for c in Base.metadata.tables[table_name].columns}
        async with engine.connect() as conn:
            db_cols = set(
                await conn.run_sync(lambda sync, tn=table_name: {c["name"] for c in inspect(sync).get_columns(tn)})
            )
        assert model_cols == db_cols, f"Column drift on {table_name}: model={model_cols}, db={db_cols}"


@pytest.mark.asyncio
async def test_fresh_database_upgrade_head(reset_test_schema):
    """Empty postgres + alembic upgrade head leaves alembic at head."""
    from sqlalchemy import text
    from database import engine

    async with engine.connect() as conn:
        version = await conn.scalar(text("SELECT version_num FROM alembic_version"))
    assert version == "c3d4e5f6a7b8"