"""Tenant-isolated ticket and HITL endpoints."""

from __future__ import annotations

import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone
from email.utils import parseaddr
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import get_session
from models import CustomerProfile, RLHFSignal, Ticket, TenantConfig, TicketMessage, TicketTimelineEvent, User
from security import assert_tenant, require_roles
from services.ai_providers import tenant_provider_configs
from services import ai_service
from services.ai_service import AIConfigurationError, record_rlhf_signal
from services.dispatch import dispatch_ticket_email
from services.original_text import decrypt_original, enrich_draft_for_reviewer
from services.realtime import manager, ticket_to_dict

router = APIRouter()


class EditRequest(BaseModel):
    ticket_id: str | None = None
    signal_type: str = "corrective"
    original_draft: str = ""
    edited_draft: str = Field(min_length=1)


class ApproveRequest(BaseModel):
    response_text: str | None = Field(default=None, min_length=1, max_length=4000)


class DraftPreviewRequest(BaseModel):
    channel: str
    customer_name: str = Field(max_length=255)
    message: str = Field(min_length=1, max_length=20000)
    product: str = Field(max_length=255)
    tenant_id: str | None = None

    @field_validator("channel")
    @classmethod
    def validate_channel_preview(cls, value: str) -> str:
        value = value.lower().strip()
        if value not in {"x", "reddit", "gmail", "whatsapp", "web_form", "email"}:
            raise ValueError("unsupported channel")
        return value


class RLHFRequest(BaseModel):
    ticket_id: str
    signal_type: str
    original_draft: str
    edited_draft: str | None = None
    tenant_id: str | None = None

    @field_validator("signal_type")
    @classmethod
    def validate_signal_type(cls, value: str) -> str:
        if value not in {"positive", "corrective", "escalated"}:
            raise ValueError("signal_type must be positive, corrective, or escalated")
        return value


class HandoffRequest(BaseModel):
    channel: str

    @field_validator("channel")
    @classmethod
    def validate_channel(cls, value: str) -> str:
        value = value.lower()
        if value not in {"whatsapp", "chatbot"}:
            raise ValueError("channel must be whatsapp or chatbot")
        return value


class AssignRequest(BaseModel):
    user_id: str
    note: str | None = Field(default=None, max_length=1000)


class StatusTransitionRequest(BaseModel):
    status: str
    note: str | None = Field(default=None, max_length=1000)

    @field_validator("status")
    @classmethod
    def validate_status(cls, value: str) -> str:
        value = value.lower().strip()
        allowed = {
            "new",
            "in_progress",
            "awaiting_reply",
            "escalated",
            "approved",
            "sending",
            "sent",
            "failed",
            "not_sent",
            "resolved",
            "reopened",
            "closed",
            "ignored",
            "rejected",
        }
        if value not in allowed:
            raise ValueError(f"status must be one of {sorted(allowed)}")
        return value


def _timeline_item(event: TicketTimelineEvent) -> dict:
    return {
        "id": event.id,
        "ticket_id": event.ticket_id,
        "actor_id": event.actor_id,
        "event_type": event.event_type,
        "previous_status": event.previous_status,
        "new_status": event.new_status,
        "note": event.note,
        "metadata": event.event_metadata,
        "created_at": event.created_at.isoformat(),
    }


def _record_timeline(
    session: AsyncSession,
    *,
    ticket: Ticket,
    actor: User | None,
    event_type: str,
    previous_status: str | None = None,
    new_status: str | None = None,
    note: str | None = None,
    metadata: dict | None = None,
) -> None:
    session.add(
        TicketTimelineEvent(
            ticket_id=ticket.id,
            tenant_id=ticket.tenant_id,
            actor_id=actor.id if actor else None,
            event_type=event_type,
            previous_status=previous_status,
            new_status=new_status,
            note=note,
            event_metadata=metadata or {},
        )
    )


async def _get_scoped_ticket(session: AsyncSession, user: User, ticket_id: str) -> Ticket:
    ticket = await session.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Ticket not found")
    assert_tenant(user, ticket.tenant_id)
    return ticket


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _extract_email(value: str | None) -> str | None:
    if not value:
        return None
    _, parsed = parseaddr(value.strip())
    candidate = (parsed or value.strip()).lower()
    return candidate if EMAIL_RE.match(candidate) else None


async def _ticket_email_recipient(session: AsyncSession, ticket: Ticket) -> str | None:
    if ticket.private_channel == "email":
        private_email = _extract_email(ticket.private_channel_address)
        if private_email:
            return private_email

    if ticket.profile_id:
        profile = await session.get(CustomerProfile, ticket.profile_id)
        if profile:
            profile_email = _extract_email(profile.email)
            if profile_email:
                return profile_email
            for secondary in profile.secondary_emails or []:
                secondary_email = _extract_email(str(secondary))
                if secondary_email:
                    return secondary_email

    handle_email = _extract_email(ticket.customer_handle)
    if handle_email:
        return handle_email

    metadata = ticket.event_metadata or {}
    provider_metadata = metadata.get("provider_metadata") or {}
    for key in ("email", "sender_email", "from", "reply_to"):
        metadata_email = _extract_email(str(provider_metadata.get(key) or metadata.get(key) or ""))
        if metadata_email:
            return metadata_email
    return None


async def _resolve_recipient_or_400(session: AsyncSession, ticket: Ticket) -> str:
    recipient = await _ticket_email_recipient(session, ticket)
    if not recipient:
        if ticket.channel in {"gmail", "email", "web_form"}:
            raise HTTPException(status_code=400, detail="No customer email address found for this ticket")
        raise HTTPException(status_code=400, detail="No customer email address found for this ticket")
    return recipient


@router.get("/tickets")
async def get_tickets(
    user: Annotated[User, Depends(require_roles("tenant_admin", "manager", "executive", "qa_reviewer", "support_agent", "read_only_analyst"))],
    session: Annotated[AsyncSession, Depends(get_session)],
    tenant_id: str | None = None,
    limit: int = 100,
):
    scoped_tenant = assert_tenant(user, tenant_id)
    rows = (
        await session.scalars(
            select(Ticket)
            .where(Ticket.tenant_id == scoped_tenant)
            .order_by(Ticket.received_at.desc())
            .limit(min(max(limit, 1), 250))
        )
    ).all()
    total = await session.scalar(select(func.count(Ticket.id)).where(Ticket.tenant_id == scoped_tenant))
    return {"tickets": [ticket_to_dict(ticket) for ticket in rows], "total": total or 0}


@router.get("/tickets/kpi")
async def get_kpi_metrics(
    user: Annotated[User, Depends(require_roles("tenant_admin", "manager", "executive", "qa_reviewer", "support_agent", "read_only_analyst"))],
    session: Annotated[AsyncSession, Depends(get_session)],
    tenant_id: str | None = None,
):
    scoped_tenant = assert_tenant(user, tenant_id)
    now = datetime.now(timezone.utc)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    active = await session.scalar(
        select(func.count(Ticket.id)).where(Ticket.tenant_id == scoped_tenant, Ticket.status.notin_(["resolved", "closed"]))
    )
    resolved = await session.scalar(
        select(func.count(Ticket.id)).where(Ticket.tenant_id == scoped_tenant, Ticket.status == "resolved", Ticket.updated_at >= today)
    )
    total = await session.scalar(select(func.count(Ticket.id)).where(Ticket.tenant_id == scoped_tenant))
    drafted = await session.scalar(select(func.count(Ticket.id)).where(Ticket.tenant_id == scoped_tenant, Ticket.ai_draft.is_not(None)))
    confidence = await session.scalar(select(func.avg(Ticket.confidence)).where(Ticket.tenant_id == scoped_tenant))
    critical = await session.scalar(select(func.count(Ticket.id)).where(Ticket.tenant_id == scoped_tenant, Ticket.severity == "critical"))
    return {
        "frt_seconds": 0,
        "automation_rate": float((drafted or 0) / total) if total else 0.0,
        "active_tickets": active or 0,
        "resolved_today": resolved or 0,
        "escalated": await session.scalar(select(func.count(Ticket.id)).where(Ticket.tenant_id == scoped_tenant, Ticket.status == "escalated")) or 0,
        "csat_score": 0.0,
        "channels_active": await session.scalar(select(func.count(func.distinct(Ticket.channel))).where(Ticket.tenant_id == scoped_tenant)) or 0,
        "ai_confidence_avg": float(confidence or 0.0),
        "shadow_tickets_active": 0,
        "high_risk_churn": critical or 0,
        "pipeline_latency_ms": 0,
        "throughput_per_min": 0.0,
    }


@router.get("/tickets/hitl")
async def get_hitl_queue(
    user: Annotated[User, Depends(require_roles("tenant_admin", "manager", "qa_reviewer", "support_agent"))],
    session: Annotated[AsyncSession, Depends(get_session)],
    tenant_id: str | None = None,
):
    scoped_tenant = assert_tenant(user, tenant_id)
    tickets = (
        await session.scalars(
            select(Ticket)
            .where(Ticket.tenant_id == scoped_tenant, Ticket.status.in_(["new", "in_progress", "awaiting_reply"]))
            .order_by(Ticket.received_at.desc())
            .limit(100)
        )
    ).all()
    queue = []
    for ticket in tickets:
        item = ticket_to_dict(ticket)
        item.update(
            {
                "ai_draft": ticket.ai_draft or "",
                "auto_approvable": bool(ticket.ai_draft and ticket.confidence >= settings.DRAFT_CONFIDENCE_THRESHOLD and ticket.severity != "critical"),
                "requires_senior_review": ticket.severity == "critical" or ticket.confidence < 0.7,
            }
        )
        queue.append(item)
    return {"queue": queue, "total": len(queue)}


@router.get("/tickets/{ticket_id}/timeline")
async def get_ticket_timeline(
    ticket_id: str,
    user: Annotated[User, Depends(require_roles("tenant_admin", "manager", "support_agent", "qa_reviewer", "executive", "read_only_analyst"))],
    session: Annotated[AsyncSession, Depends(get_session)],
):
    ticket = await _get_scoped_ticket(session, user, ticket_id)
    events = (
        await session.scalars(
            select(TicketTimelineEvent)
            .where(TicketTimelineEvent.tenant_id == ticket.tenant_id, TicketTimelineEvent.ticket_id == ticket.id)
            .order_by(TicketTimelineEvent.created_at.asc())
        )
    ).all()
    return {"ticket": ticket_to_dict(ticket), "events": [_timeline_item(event) for event in events]}


@router.post("/tickets/preview-draft")
async def preview_draft(
    req: DraftPreviewRequest,
    user: Annotated[User, Depends(require_roles("tenant_admin", "support_agent", "qa_reviewer"))],
    session: Annotated[AsyncSession, Depends(get_session)],
):
    tenant_id = assert_tenant(user, req.tenant_id)
    config = await session.scalar(select(TenantConfig).where(TenantConfig.tenant_id == tenant_id))
    try:
        return await ai_service.generate_draft(
            tenant_id=tenant_id,
            ticket={
                "channel": req.channel,
                "customer_name": req.customer_name,
                "message": req.message,
                "product": req.product,
            },
            provider_configs=tenant_provider_configs(config),
            preferred_provider=config.ai_provider if config else None,
            fallback_order=config.ai_fallback_order if config else None,
            brand_tone=config.brand_tone if config else None,
        )
    except AIConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/tickets/rlhf")
async def submit_rlhf_signal(
    req: RLHFRequest,
    user: Annotated[User, Depends(require_roles("tenant_admin", "qa_reviewer", "support_agent"))],
    session: Annotated[AsyncSession, Depends(get_session)],
):
    tenant_id = assert_tenant(user, req.tenant_id)
    session.add(
        RLHFSignal(
            tenant_id=tenant_id,
            ticket_id=req.ticket_id,
            user_id=user.id,
            signal_type=req.signal_type,
            original_draft=req.original_draft,
            edited_draft=req.edited_draft,
        )
    )
    await session.commit()
    return await record_rlhf_signal(
        tenant_id=tenant_id,
        ticket_id=req.ticket_id,
        signal_type=req.signal_type,
        original_draft=req.original_draft,
        edited_draft=req.edited_draft,
    )


@router.post("/tickets/{ticket_id}/draft")
async def draft_for_ticket(
    ticket_id: str,
    user: Annotated[User, Depends(require_roles("tenant_admin", "manager", "support_agent", "qa_reviewer"))],
    session: Annotated[AsyncSession, Depends(get_session)],
):
    ticket = await _get_scoped_ticket(session, user, ticket_id)
    config = await session.scalar(select(TenantConfig).where(TenantConfig.tenant_id == ticket.tenant_id))
    result = await ai_service.generate_draft(
        tenant_id=ticket.tenant_id,
        ticket=ticket_to_dict(ticket),
        provider_configs=tenant_provider_configs(config),
        preferred_provider=config.ai_provider if config else None,
        fallback_order=config.ai_fallback_order if config else None,
        brand_tone=config.brand_tone if config else None,
    )
    ticket.ai_draft = result["draft"]
    ticket.confidence = max(ticket.confidence, result["confidence"])
    ticket.rag_sources = result["rag_sources"]
    _record_timeline(session, ticket=ticket, actor=user, event_type="ai_draft.generated", metadata={"confidence": result["confidence"], "source_count": len(result["rag_sources"])})
    await session.commit()
    await manager.broadcast(ticket.tenant_id, {"type": "ticket_updated", "ticket": ticket_to_dict(ticket)})
    return result


@router.post("/tickets/{ticket_id}/approve")
async def approve_ticket(
    ticket_id: str,
    user: Annotated[User, Depends(require_roles("tenant_admin", "manager", "support_agent", "qa_reviewer"))],
    session: Annotated[AsyncSession, Depends(get_session)],
    body: ApproveRequest | None = None,
):
    ticket = await _get_scoped_ticket(session, user, ticket_id)
    response_text = (body.response_text if body and body.response_text else ticket.ai_draft or "").strip()
    if not response_text:
        raise HTTPException(status_code=400, detail="No AI draft or response text available to send")
    from services.audit_log import write_audit
    from services.dispatch import compute_send_idempotency_key
    from services.ticket_state import IllegalTicketTransition, assert_transition

    corr = (ticket.event_metadata or {}).get("correlation_id")
    idem = compute_send_idempotency_key(ticket.id, response_text)
    if ticket.send_idempotency_key == idem and ticket.status in {"sent", "not_sent", "failed"}:
        return {
            "ticket_id": ticket.id,
            "status": ticket.status,
            "action": "dispatch_skipped_duplicate",
            "notification_sent": ticket.status == "sent",
            "provider_message_id": ticket.last_dispatch_message_id,
            "correlation_id": corr,
        }

    previous = ticket.status
    try:
        assert_transition(previous, "approved")
    except IllegalTicketTransition as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    ticket.ai_draft = enrich_draft_for_reviewer(response_text, ticket.pii_report or [])
    ticket.status = "approved"
    await write_audit(
        session,
        tenant_id=ticket.tenant_id,
        user_id=user.id,
        action="ticket.approved",
        resource_type="ticket",
        resource_id=ticket.id,
        correlation_id=corr,
        previous_state={"status": previous},
        new_state={"status": "approved"},
    )
    try:
        assert_transition("approved", "sending")
    except IllegalTicketTransition as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    ticket.status = "sending"
    recipient = await _resolve_recipient_or_400(session, ticket)
    config = await session.scalar(select(TenantConfig).where(TenantConfig.tenant_id == ticket.tenant_id))
    outcome = await dispatch_ticket_email(
        session, ticket=ticket, user=user, response_text=response_text, recipient=recipient, tenant_config=config
    )
    if outcome.skipped_duplicate:
        await session.commit()
        return {
            "ticket_id": ticket.id,
            "status": ticket.status,
            "action": "dispatch_skipped_duplicate",
            "notification_sent": ticket.status == "sent",
            "correlation_id": corr,
        }
    try:
        assert_transition("sending", outcome.status)
    except IllegalTicketTransition as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    ticket.status = outcome.status
    notification_sent = outcome.status == "sent"
    if notification_sent:
        ticket.resolved_at = datetime.now(timezone.utc)
        ticket.resolved_by = user.id
        session.add(
            RLHFSignal(
                tenant_id=ticket.tenant_id,
                ticket_id=ticket.id,
                user_id=user.id,
                signal_type="positive",
                original_draft=response_text,
            )
        )
    _record_timeline(
        session,
        ticket=ticket,
        actor=user,
        event_type="hitl.approved",
        previous_status=previous,
        new_status=ticket.status,
        metadata={
            "notification_channel": "email",
            "notification_sent": notification_sent,
            "dispatch_status": ticket.status,
            "provider_message_id": outcome.message_id,
        },
    )
    await write_audit(
        session,
        tenant_id=ticket.tenant_id,
        user_id=user.id,
        action="ticket.send",
        resource_type="ticket",
        resource_id=ticket.id,
        correlation_id=corr,
        new_state={
            "status": ticket.status,
            "sent": notification_sent,
            "provider_message_id": outcome.message_id,
            "error": outcome.error,
        },
    )
    await session.commit()
    await manager.broadcast(ticket.tenant_id, {"type": "ticket_updated", "ticket": ticket_to_dict(ticket)})
    return {
        "ticket_id": ticket.id,
        "status": ticket.status,
        "action": "dispatched",
        "rlhf_signal": "positive" if notification_sent else None,
        "notification_sent": notification_sent,
        "provider_message_id": outcome.message_id,
        "correlation_id": corr,
    }


@router.post("/tickets/{ticket_id}/edit")
async def edit_ticket(
    ticket_id: str,
    body: EditRequest,
    user: Annotated[User, Depends(require_roles("tenant_admin", "manager", "support_agent", "qa_reviewer"))],
    session: Annotated[AsyncSession, Depends(get_session)],
):
    ticket = await _get_scoped_ticket(session, user, ticket_id)
    original = body.original_draft or ticket.ai_draft or ""
    previous = ticket.status
    ticket.ai_draft = enrich_draft_for_reviewer(body.edited_draft, ticket.pii_report or [])
    from services.audit_log import write_audit

    corr = (ticket.event_metadata or {}).get("correlation_id")
    await write_audit(
        session,
        tenant_id=ticket.tenant_id,
        user_id=user.id,
        action="ticket.edited",
        resource_type="ticket",
        resource_id=ticket.id,
        correlation_id=corr,
        previous_state={"draft": original[:200]},
        new_state={"draft": body.edited_draft[:200]},
    )
    session.add(
        RLHFSignal(
            tenant_id=ticket.tenant_id,
            ticket_id=ticket.id,
            user_id=user.id,
            signal_type="corrective",
            original_draft=original,
            edited_draft=body.edited_draft,
        )
    )
    _record_timeline(
        session,
        ticket=ticket,
        actor=user,
        event_type="hitl.edited",
        previous_status=previous,
        new_status=ticket.status,
        metadata={"signal_type": body.signal_type},
    )
    await session.commit()
    await manager.broadcast(ticket.tenant_id, {"type": "ticket_updated", "ticket": ticket_to_dict(ticket)})
    return await ai_service.record_rlhf_signal(
        tenant_id=ticket.tenant_id,
        ticket_id=ticket.id,
        signal_type="corrective",
        original_draft=original,
        edited_draft=body.edited_draft,
    )


@router.post("/tickets/{ticket_id}/escalate")
async def escalate_ticket(
    ticket_id: str,
    user: Annotated[User, Depends(require_roles("tenant_admin", "manager", "support_agent", "qa_reviewer"))],
    session: Annotated[AsyncSession, Depends(get_session)],
):
    ticket = await _get_scoped_ticket(session, user, ticket_id)
    previous = ticket.status
    ticket.status = "escalated"
    ticket.sla_escalation_level += 1
    _record_timeline(session, ticket=ticket, actor=user, event_type="ticket.escalated", previous_status=previous, new_status=ticket.status)
    await session.commit()
    await manager.broadcast(ticket.tenant_id, {"type": "ticket_updated", "ticket": ticket_to_dict(ticket)})
    return {"ticket_id": ticket.id, "status": "escalated", "action": "routed_to_senior"}


@router.post("/tickets/{ticket_id}/assign")
async def assign_ticket(
    ticket_id: str,
    body: AssignRequest,
    user: Annotated[User, Depends(require_roles("tenant_admin", "manager"))],
    session: Annotated[AsyncSession, Depends(get_session)],
):
    ticket = await _get_scoped_ticket(session, user, ticket_id)
    assignee = await session.get(User, body.user_id)
    if assignee is None or assignee.tenant_id != ticket.tenant_id or not assignee.active:
        raise HTTPException(status_code=400, detail="Assignee is not an active user in this tenant")
    ticket.assigned_to = assignee.id
    if ticket.status == "new":
        previous = ticket.status
        ticket.status = "in_progress"
    else:
        previous = ticket.status
    _record_timeline(
        session,
        ticket=ticket,
        actor=user,
        event_type="ticket.assigned",
        previous_status=previous,
        new_status=ticket.status,
        note=body.note,
        metadata={"assigned_to": assignee.id, "assigned_to_name": assignee.name},
    )
    await session.commit()
    await manager.broadcast(ticket.tenant_id, {"type": "ticket_updated", "ticket": ticket_to_dict(ticket)})
    return {"status": "assigned", "ticket": ticket_to_dict(ticket)}


@router.post("/tickets/{ticket_id}/status")
async def transition_ticket_status(
    ticket_id: str,
    body: StatusTransitionRequest,
    user: Annotated[User, Depends(require_roles("tenant_admin", "manager", "support_agent", "qa_reviewer"))],
    session: Annotated[AsyncSession, Depends(get_session)],
):
    ticket = await _get_scoped_ticket(session, user, ticket_id)
    previous = ticket.status
    if previous == "resolved" and body.status not in {"reopened", "closed"}:
        raise HTTPException(status_code=400, detail="Resolved tickets can only be reopened or closed")
    ticket.status = "in_progress" if body.status == "reopened" else body.status
    if body.status == "reopened":
        ticket.resolved_at = None
        ticket.resolved_by = None
    if body.status in {"resolved", "closed"}:
        ticket.resolved_at = ticket.resolved_at or datetime.now(timezone.utc)
        ticket.resolved_by = ticket.resolved_by or user.id
    _record_timeline(session, ticket=ticket, actor=user, event_type=f"ticket.{body.status}", previous_status=previous, new_status=ticket.status, note=body.note)
    await session.commit()
    await manager.broadcast(ticket.tenant_id, {"type": "ticket_updated", "ticket": ticket_to_dict(ticket)})
    return {"status": "updated", "ticket": ticket_to_dict(ticket)}


@router.post("/tickets/{ticket_id}/handoff")
async def create_handoff_link(
    ticket_id: str,
    body: HandoffRequest,
    user: Annotated[User, Depends(require_roles("tenant_admin", "manager", "support_agent", "qa_reviewer"))],
    session: Annotated[AsyncSession, Depends(get_session)],
):
    ticket = await _get_scoped_ticket(session, user, ticket_id)
    nonce = secrets.token_urlsafe(16)
    expires = int((datetime.now(timezone.utc) + timedelta(hours=2)).timestamp())
    payload = f"{ticket.tenant_id}:{ticket.id}:{body.channel}:{expires}:{nonce}"
    signature = hmac.new(settings.SECRET_KEY.encode("utf-8"), payload.encode("utf-8"), "sha256").hexdigest()
    token = f"{expires}.{nonce}.{signature}"
    if body.channel == "whatsapp":
        link = f"https://wa.me/?text=AURA-CX%20handoff%20{ticket.id}%20{token}"
    else:
        link = f"{settings.FRONTEND_URL.rstrip('/')}/chat/{ticket.id}?handoff={token}"
    return {"ticket_id": ticket.id, "channel": body.channel, "expires_at": expires, "deep_link": link}


@router.get("/tickets/{ticket_id}/original-message")
async def view_original_complaint(
    ticket_id: str,
    user: Annotated[User, Depends(require_roles("tenant_admin", "manager", "support_agent", "qa_reviewer"))],
    session: Annotated[AsyncSession, Depends(get_session)],
):
    ticket = await _get_scoped_ticket(session, user, ticket_id)
    if not ticket.message_original_enc:
        raise HTTPException(status_code=404, detail="Original message not retained")
    from services.audit_log import write_audit

    corr = (ticket.event_metadata or {}).get("correlation_id")
    await write_audit(
        session,
        tenant_id=ticket.tenant_id,
        user_id=user.id,
        action="ticket.original_viewed",
        resource_type="ticket",
        resource_id=ticket.id,
        correlation_id=corr,
    )
    await session.commit()
    return {"ticket_id": ticket.id, "text": decrypt_original(ticket.message_original_enc)}


@router.post("/tickets/{ticket_id}/reject")
async def reject_ticket(
    ticket_id: str,
    user: Annotated[User, Depends(require_roles("tenant_admin", "manager", "support_agent", "qa_reviewer"))],
    session: Annotated[AsyncSession, Depends(get_session)],
):
    ticket = await _get_scoped_ticket(session, user, ticket_id)
    from services.audit_log import write_audit
    from services.ticket_state import IllegalTicketTransition, assert_transition

    previous = ticket.status
    try:
        assert_transition(previous, "rejected")
    except IllegalTicketTransition as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    ticket.status = "rejected"
    corr = (ticket.event_metadata or {}).get("correlation_id")
    await write_audit(
        session,
        tenant_id=ticket.tenant_id,
        user_id=user.id,
        action="ticket.rejected",
        resource_type="ticket",
        resource_id=ticket.id,
        correlation_id=corr,
        previous_state={"status": previous},
        new_state={"status": "rejected"},
    )
    _record_timeline(
        session,
        ticket=ticket,
        actor=user,
        event_type="hitl.rejected",
        previous_status=previous,
        new_status=ticket.status,
    )
    await session.commit()
    await manager.broadcast(ticket.tenant_id, {"type": "ticket_updated", "ticket": ticket_to_dict(ticket)})
    return {"ticket_id": ticket.id, "status": "rejected"}


@router.post("/tickets/{ticket_id}/ignore")
async def ignore_ticket(
    ticket_id: str,
    user: Annotated[User, Depends(require_roles("tenant_admin", "manager", "support_agent", "qa_reviewer"))],
    session: Annotated[AsyncSession, Depends(get_session)],
):
    """Mark a ticket as ignored (not a complaint / duplicate) and record timeline."""
    ticket = await _get_scoped_ticket(session, user, ticket_id)
    previous = ticket.status
    ticket.status = "ignored"
    _record_timeline(session, ticket=ticket, actor=user, event_type="ticket.ignored", previous_status=previous, new_status=ticket.status, note="Ignored by reviewer")
    await session.commit()
    await manager.broadcast(ticket.tenant_id, {"type": "ticket_updated", "ticket": ticket_to_dict(ticket)})
    return {"status": "ignored", "ticket": ticket_to_dict(ticket)}

