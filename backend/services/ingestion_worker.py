"""Async ingestion event processing (shared by Celery worker and tests)."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database import OwnerSessionLocal, SessionLocal, set_tenant_context
from models import IngestionEvent, IntegrationSource
from routers.ingestion import WebhookPayload, process_webhook_payload


async def _set_event_status(event_id: str, **fields) -> IngestionEvent | None:
    async with OwnerSessionLocal() as session:
        event = await session.get(IngestionEvent, event_id)
        if event is None:
            return None
        for key, value in fields.items():
            setattr(event, key, value)
        await session.commit()
        return event


async def process_ingestion_event_async(event_id: str, *, max_retries: int = 5) -> dict:
    async with OwnerSessionLocal() as session:
        event_head = await session.get(IngestionEvent, event_id)
        if event_head is None:
            return {"error": "event_not_found"}
        if event_head.status in {"completed", "processing"}:
            return {"status": event_head.status, "event_id": event_id, "ticket_id": event_head.ticket_id}
        event_head.status = "processing"
        await session.commit()

    async with SessionLocal() as session:
        await set_tenant_context(session, event_head.tenant_id)
        return await _process_ticket(session, event_head, event_id, max_retries=max_retries)


async def _process_ticket(
    session: AsyncSession,
    event_head: IngestionEvent,
    event_id: str,
    *,
    max_retries: int,
) -> dict:
    source = await session.get(IntegrationSource, event_head.source_id)
    if source is None:
        await _set_event_status(event_id, status="failed", error_message="source_missing")
        return {"status": "failed", "event_id": event_id}

    import json

    from services.original_text import decrypt_original

    if event_head.body_original_enc:
        payload = WebhookPayload(**json.loads(decrypt_original(event_head.body_original_enc)))
    else:
        payload = WebhookPayload(**event_head.payload_json)
    try:
        ticket = await process_webhook_payload(
            session=session,
            tenant_id=event_head.tenant_id,
            channel=event_head.channel,
            payload=payload,
            sources=[source],
        )
        await _set_event_status(
            event_id,
            status="completed",
            ticket_id=ticket.id,
            processed_at=datetime.now(timezone.utc),
        )
        return {"status": "completed", "event_id": event_id, "ticket_id": ticket.id}
    except Exception as exc:  # noqa: BLE001
        fresh = await session.scalar(select(IngestionEvent.retry_count).where(IngestionEvent.id == event_id))
        retry_count = int(fresh or 0) + 1
        if retry_count >= max_retries:
            await _set_event_status(
                event_id,
                status="dead_letter",
                retry_count=retry_count,
                error_message=str(exc)[:1000],
            )
            return {"status": "dead_letter", "event_id": event_id}
        await _set_event_status(
            event_id,
            status="failed",
            retry_count=retry_count,
            error_message=str(exc)[:1000],
        )
        raise exc


async def purge_original_complaints_async() -> dict:
    """Drop encrypted originals past retention (async; used by tests and Celery)."""
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import select

    from config import settings
    from models import IngestionEvent, Ticket

    cutoff = datetime.now(timezone.utc) - timedelta(days=settings.ORIGINAL_COMPLAINT_RETENTION_DAYS)
    purged_tickets = 0
    purged_events = 0
    async with OwnerSessionLocal() as session:
        tickets = (
            await session.scalars(
                select(Ticket).where(
                    Ticket.message_original_enc.is_not(None),
                    Ticket.received_at < cutoff,
                )
            )
        ).all()
        for ticket in tickets:
            ticket.message_original_enc = None
            purged_tickets += 1
        events = (
            await session.scalars(
                select(IngestionEvent).where(
                    IngestionEvent.body_original_enc.is_not(None),
                    IngestionEvent.created_at < cutoff,
                )
            )
        ).all()
        for event in events:
            event.body_original_enc = None
            purged_events += 1
        await session.commit()
    return {"purged_tickets": purged_tickets, "purged_events": purged_events}