"""Run Alembic migrations (used by Docker entrypoint and tests)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

_BACKEND_ROOT = Path(__file__).resolve().parent


def upgrade_head() -> None:
    env = os.environ.copy()
    migration_url = env.get("MIGRATION_DATABASE_URL") or env.get("DATABASE_URL", "")
    if not migration_url:
        raise RuntimeError("DATABASE_URL is required to run migrations")
    env["DATABASE_URL"] = migration_url
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=_BACKEND_ROOT,
        env=env,
        check=True,
    )


if __name__ == "__main__":
    upgrade_head()