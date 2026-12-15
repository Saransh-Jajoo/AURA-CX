"""Per-integration-source webhook signing secrets (encrypted at rest)."""

from __future__ import annotations

from models import IntegrationSource
from services.encryption import decrypt_value


def signing_secret_for_source(source: IntegrationSource) -> str | None:
    if source.webhook_signing_secret_enc:
        return decrypt_value(source.webhook_signing_secret_enc)
    return None