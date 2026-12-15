"""Ticket lifecycle transitions (HITL dispatch)."""

from __future__ import annotations

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "new": {"in_progress", "escalated", "approved", "rejected", "ignored"},
    "in_progress": {"awaiting_reply", "escalated", "approved", "rejected", "ignored"},
    "awaiting_reply": {"in_progress", "approved", "rejected", "ignored"},
    "approved": {"sending"},
    "sending": {"sent", "failed", "not_sent"},
    "failed": {"sending"},
    "not_sent": {"sending"},
    "escalated": {"in_progress", "approved"},
    "rejected": set(),
    "resolved": set(),
    "closed": set(),
    "sent": {"resolved"},
}


class IllegalTicketTransition(RuntimeError):
    pass


def assert_transition(current: str, new_status: str) -> None:
    allowed = ALLOWED_TRANSITIONS.get(current, set())
    if new_status not in allowed and new_status != current:
        raise IllegalTicketTransition(f"Cannot transition from {current} to {new_status}")