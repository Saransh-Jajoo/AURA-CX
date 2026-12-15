"""Structured audit rows (no raw message bodies)."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from models import AuditEvent


async def write_audit(
    session: AsyncSession,
    *,
    tenant_id: str | None,
    user_id: str | None,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    correlation_id: str | None = None,
    previous_state: dict | None = None,
    new_state: dict | None = None,
    details: dict | None = None,
) -> None:
    payload = dict(details or {})
    if correlation_id:
        payload["correlation_id"] = correlation_id
    session.add(
        AuditEvent(
            tenant_id=tenant_id,
            user_id=user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            previous_state=previous_state,
            new_state=new_state,
            details=payload,
        )
    )