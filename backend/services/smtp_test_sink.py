"""In-memory SMTP capture for tests and CI (never used in production)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

_sent: list[dict[str, Any]] = []


@dataclass
class SmtpSinkState:
    messages: list[dict[str, Any]] = field(default_factory=list)


def reset_sink() -> None:
    _sent.clear()


def record_send(*, address: str, subject: str, text_body: str, html_body: str | None = None) -> str:
    msg_id = f"sink-{len(_sent) + 1}"
    _sent.append(
        {
            "message_id": msg_id,
            "to": address,
            "subject": subject,
            "text_body": text_body,
            "html_body": html_body,
        }
    )
    return msg_id


def sink_messages() -> list[dict[str, Any]]:
    return list(_sent)