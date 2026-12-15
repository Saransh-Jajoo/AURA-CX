"""Idempotent outbound ticket dispatch (email) with explicit delivery states."""

from __future__ import annotations

import hashlib
import logging
import uuid
from dataclasses import dataclass

from config import settings
from models import Ticket, TicketMessage, User
from services.notification import (
    build_resolution_email_html,
    delivery_config_from_tenant,
    send_private_channel_message,
)
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger("aura_cx.dispatch")


@dataclass
class DispatchOutcome:
    status: str  # sent | failed | not_sent
    message_id: str | None = None
    error: str | None = None
    skipped_duplicate: bool = False


def compute_send_idempotency_key(ticket_id: str, response_text: str) -> str:
    digest = hashlib.sha256(f"{ticket_id}:{response_text}".encode()).hexdigest()[:32]
    return f"send:{ticket_id}:{digest}"


async def dispatch_ticket_email(
    session: AsyncSession,
    *,
    ticket: Ticket,
    user: User,
    response_text: str,
    recipient: str,
    tenant_config,
) -> DispatchOutcome:
    idem = compute_send_idempotency_key(ticket.id, response_text)
    if ticket.send_idempotency_key == idem and ticket.status in {"sent", "sending"}:
        return DispatchOutcome(
            status=ticket.status if ticket.status in {"sent", "failed", "not_sent"} else "sent",
            message_id=ticket.last_dispatch_message_id,
            skipped_duplicate=True,
        )

    if not ticket.private_channel_token:
        import secrets

        ticket.private_channel_token = secrets.token_urlsafe(48)

    delivery_config = delivery_config_from_tenant(tenant_config)
    smtp_configured = bool(delivery_config.get("smtp_host") and delivery_config.get("smtp_user"))

    if settings.SMTP_TEST_SINK:
        smtp_configured = True

    if settings.ENVIRONMENT.lower() == "development" and not smtp_configured and not settings.SMTP_TEST_SINK:
        ticket.send_idempotency_key = idem
        ticket.last_dispatch_error = "SMTP not configured in development"
        ticket.last_dispatch_message_id = None
        return DispatchOutcome(status="not_sent", error=ticket.last_dispatch_error)

    try:
        sent = await send_private_channel_message(
            channel="email",
            address=recipient,
            subject=f"Re: Your support request {ticket.id}",
            text_body=response_text,
            html_body=build_resolution_email_html(
                customer_name=ticket.customer_name,
                ticket_summary=ticket.message,
                resolution_note=response_text,
                csat_url=f"{settings.FRONTEND_URL.rstrip('/')}/resolve/{ticket.private_channel_token}",
            ),
            delivery_config=delivery_config,
        )
    except Exception as exc:  # noqa: BLE001
        ticket.send_idempotency_key = idem
        ticket.last_dispatch_error = str(exc)[:1000]
        ticket.last_dispatch_message_id = None
        return DispatchOutcome(status="failed", error=ticket.last_dispatch_error)

    if settings.SMTP_TEST_SINK:
        from services.smtp_test_sink import sink_messages

        msgs = sink_messages()
        msg_id = msgs[-1]["message_id"] if msgs else f"sink-{uuid.uuid4().hex[:8]}"
    else:
        msg_id = f"smtp-{uuid.uuid4().hex[:16]}"
    ticket.send_idempotency_key = idem
    if not sent:
        ticket.last_dispatch_error = "Email delivery failed"
        ticket.last_dispatch_message_id = None
        return DispatchOutcome(status="failed", error=ticket.last_dispatch_error)

    ticket.last_dispatch_message_id = msg_id
    ticket.last_dispatch_error = None
    session.add(
        TicketMessage(
            ticket_id=ticket.id,
            tenant_id=ticket.tenant_id,
            sender_role="agent",
            sender_name=user.name,
            content=response_text,
            is_internal=False,
        )
    )
    ticket.private_channel = ticket.private_channel or "email"
    ticket.private_channel_address = ticket.private_channel_address or recipient
    return DispatchOutcome(status="sent", message_id=msg_id)