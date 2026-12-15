#!/usr/bin/env python3
"""Seed dev tenants Acme Bank + Beta Finance (reads secrets from env / .env.dev)."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO / "backend"))

SECRETS_PATH = _REPO / "scripts" / ".dev-secrets.json"

TENANT_A = ("tenant-acme", "Acme Bank")
TENANT_B = ("tenant-beta", "Beta Finance")

ROLES = (
    ("admin", "tenant_admin"),
    ("agent", "support_agent"),
    ("reviewer", "qa_reviewer"),
)

KB_DOCS_A = [
    ("ACME-ONLY: Card dispute SLA", "Acme Bank dispute resolution within 7 days for Tenant A."),
    ("ACME-ONLY: UPI reversal policy", "Acme UPI failed payment escalation — never share with Beta Finance."),
    ("ACME-ONLY: Branch locator", "Acme branches in Mumbai only."),
    ("ACME-ONLY: KYC update", "Acme KYC via acme.bank portal."),
    ("ACME-ONLY: Credit line", "Acme premium credit line FAQ."),
    ("ACME-ONLY: Fraud hotline", "Call 1800-ACME-ONLY for fraud."),
]
KB_DOCS_B = [
    ("BETA-ONLY: Loan prepayment", "Beta Finance loan prepayment — Tenant B exclusive."),
    ("BETA-ONLY: NBFC compliance", "Beta regulatory disclosure text."),
    ("BETA-ONLY: EMI holiday", "Beta EMI moratorium policy."),
    ("BETA-ONLY: Collections", "Beta collections gentle reminder script."),
    ("BETA-ONLY: App login", "Beta mobile app reset password flow."),
    ("BETA-ONLY: Partner merchants", "Beta merchant onboarding checklist."),
]


def _rand_password() -> str:
    return secrets.token_urlsafe(16) + "Aa1!"


def _load_env_dev() -> None:
    env_file = _REPO / ".env.dev"
    if not env_file.is_file():
        raise SystemExit("Missing .env.dev — copy .env.dev.example and rerun seed-dev.ps1")
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        os.environ.setdefault(key.strip(), val.strip())


async def main() -> None:
    _load_env_dev()
    os.environ.setdefault("ENVIRONMENT", "development")

    from database import OwnerSessionLocal, SessionLocal, set_tenant_context
    from models import IntegrationSource, KnowledgeDocument, Tenant, User
    from security import hash_password
    from services.encryption import encrypt_value
    from sqlalchemy import select

    creds: dict = {"tenants": {}, "webhooks": {}, "passwords_printed_once": True}

    async with OwnerSessionLocal() as owner:
        for tid, name in (TENANT_A, TENANT_B):
            if await owner.get(Tenant, tid) is None:
                owner.add(Tenant(id=tid, name=name, plan="enterprise"))
        await owner.commit()

    async with OwnerSessionLocal() as owner:
        for tid, slug in ((TENANT_A[0], "a"), (TENANT_B[0], "b")):
            tenant_creds: dict[str, str] = {}
            for short, role in ROLES:
                email = f"{short}@{slug}.dev"
                user = await owner.scalar(select(User).where(User.email == email))
                pwd = _rand_password()
                if user is None:
                    owner.add(
                        User(
                            email=email,
                            name=f"{slug.upper()} {short}",
                            role=role,
                            tenant_id=tid,
                            hashed_password=hash_password(pwd),
                            active=True,
                            avatar=short[:2].upper(),
                        )
                    )
                else:
                    user.hashed_password = hash_password(pwd)
                    user.active = True
                tenant_creds[email] = pwd
            creds["tenants"][tid] = tenant_creds

            wh_secret = secrets.token_urlsafe(32)
            source = await owner.scalar(
                select(IntegrationSource).where(
                    IntegrationSource.tenant_id == tid,
                    IntegrationSource.platform == "web_form",
                    IntegrationSource.identifier == f"{slug}-public-form",
                )
            )
            if source is None:
                source = IntegrationSource(
                    tenant_id=tid,
                    platform="web_form",
                    identifier=f"{slug}-public-form",
                    label=f"{slug.upper()} public complaint form",
                    active=True,
                    filters={},
                    webhook_signing_secret_enc=encrypt_value(wh_secret),
                )
                owner.add(source)
                await owner.flush()
            else:
                source.webhook_signing_secret_enc = encrypt_value(wh_secret)
            creds["webhooks"][tid] = {"source_id": source.id, "secret": wh_secret}
        await owner.commit()

    kb_sets = {TENANT_A[0]: KB_DOCS_A, TENANT_B[0]: KB_DOCS_B}
    async with SessionLocal() as session:
        for tid, docs in kb_sets.items():
            await set_tenant_context(session, tid)
            for title, body in docs:
                exists = await session.scalar(
                    select(KnowledgeDocument).where(
                        KnowledgeDocument.tenant_id == tid,
                        KnowledgeDocument.title == title,
                    )
                )
                if exists is None:
                    session.add(
                        KnowledgeDocument(
                            tenant_id=tid,
                            title=title,
                            body=body,
                            status="active",
                            category="general",
                        )
                    )
            await session.commit()

    SECRETS_PATH.write_text(json.dumps(creds, indent=2), encoding="utf-8")
    print("=== DEV SEED COMPLETE (save these passwords — shown once) ===")
    print(json.dumps(creds, indent=2))
    print(f"Webhook secrets persisted for send-test-complaint.ps1: {SECRETS_PATH}")


if __name__ == "__main__":
    asyncio.run(main())