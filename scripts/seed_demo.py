#!/usr/bin/env python3
"""Seed demo workspace users (reads BOOTSTRAP_DEMO_PASSWORD from env)."""

from __future__ import annotations

import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))


async def main() -> None:
    from database import init_db

    if not os.environ.get("BOOTSTRAP_DEMO_PASSWORD"):
        raise SystemExit("Set BOOTSTRAP_DEMO_PASSWORD before running seed_demo.py")
    os.environ.setdefault("ENVIRONMENT", "development")
    await init_db()
    print("Demo seed complete.")


if __name__ == "__main__":
    asyncio.run(main())