"""Encrypt original complaint text at rest; reviewer draft placeholders.

Regex scrubbing does not detect personal names, street addresses, or free-text
identifiers. For higher recall on CPU-only small VMs, Microsoft Presidio (spaCy
+ optional transformer NER) is a reasonable optional add-on at roughly 1–2 GB RAM
for the EN model — only justified when regulatory SLA requires name/location
redaction; default path stays regex for latency and dependency weight.
"""

from __future__ import annotations

from services.encryption import decrypt_value, encrypt_value

REDACTION_PLACEHOLDER = "[COMPLAINT_REDACTED]"


def encrypt_original(text: str) -> str:
    return encrypt_value(text)


def decrypt_original(ciphertext: str) -> str:
    return decrypt_value(ciphertext)


def enrich_draft_for_reviewer(draft: str, pii_report: list[dict]) -> str:
    """Surface scrub labels in the draft for HITL (no decrypted PII in draft body)."""
    if not draft or not pii_report:
        return draft
    labels = ", ".join(f"{item['type']}×{item['count']}" for item in pii_report if item.get("count"))
    if not labels:
        return draft
    return f"{draft}\n\n<!-- scrubbed: {labels} -->"


def assert_not_plaintext_pii(stored: str, needles: tuple[str, ...]) -> None:
    lower = (stored or "").lower()
    for needle in needles:
        if needle.lower() in lower:
            raise AssertionError(f"plaintext PII leaked in storage: {needle}")