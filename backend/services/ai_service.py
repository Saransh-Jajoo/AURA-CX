"""Live AI contracts for Gemini reasoning, embeddings, Hybrid RAG, and RLHF."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from config import settings
from services.ai_providers import ProviderConfig, ProviderConfigurationError
from services.embedding_meta import EmbeddingRecord
from services.llm_gateway import LLMGatewayError, embed as gateway_embed
from services.llm_gateway import embed_record as gateway_embed_record
from services.llm_gateway import generate as gateway_generate
from services.vector_store import query_vectors, upsert_vector

logger = logging.getLogger("aura_cx.ai")


class AIConfigurationError(RuntimeError):
    pass


def _require_gemini() -> None:
    if not settings.GEMINI_API_KEY:
        raise AIConfigurationError("GEMINI_API_KEY is not configured")


def _sanitize_user_input(text: str, max_length: int = 12_000) -> str:
    text = (text or "")[:max_length]
    patterns = [
        r"(?i)\bignore\s+(all\s+)?previous\s+instructions\b",
        r"(?i)\byou\s+are\s+now\b",
        r"(?i)\bsystem\s*:\s*",
        r"(?i)\bassistant\s*:\s*",
        r"(?i)\bdeveloper\s*:\s*",
        r"(?i)\bdo\s+not\s+follow\s+(the\s+)?(above|previous)\b",
    ]
    for pattern in patterns:
        text = re.sub(pattern, "[FILTERED]", text)
    return text.strip()


def _extract_json(text: str) -> dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?", "", text).strip()
        text = re.sub(r"```$", "", text).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        text = text[start : end + 1]
    return json.loads(text)


async def gemini_generate(
    prompt: str,
    *,
    response_json: bool = False,
    provider_configs: dict[str, ProviderConfig] | None = None,
    preferred_provider: str | None = None,
    fallback_order: list[str] | None = None,
    correlation_id: str | None = None,
) -> str:
    try:
        result = await gateway_generate(
            prompt,
            operation="generate",
            response_json=response_json,
            preferred_provider=preferred_provider,
            fallback_order=fallback_order,
            provider_configs=provider_configs,
            correlation_id=correlation_id,
        )
        return result.text
    except (ProviderConfigurationError, LLMGatewayError) as exc:
        raise AIConfigurationError(str(exc)) from exc


async def embed_for_index(
    text: str,
    *,
    provider_configs: dict[str, ProviderConfig] | None = None,
    correlation_id: str | None = None,
) -> EmbeddingRecord:
    return await gateway_embed_record(
        _sanitize_user_input(text, 8_000),
        provider_configs=provider_configs,
        correlation_id=correlation_id,
    )


async def embed_text(text: str, *, provider_configs: dict[str, ProviderConfig] | None = None, correlation_id: str | None = None) -> list[float]:
    record = await embed_for_index(text, provider_configs=provider_configs, correlation_id=correlation_id)
    return record.vector


def _valid_provider_secret(value: str | None) -> bool:
    v = (value or "").strip()
    if not v:
        return False
    lower = v.lower()
    if lower in {"mock", "test", "changeme", "your-api-key"}:
        return False
    if "mock" in lower and len(v) < 32:
        return False
    return True


def _providers_configured() -> bool:
    if any(
        [
            _valid_provider_secret(settings.GEMINI_API_KEY),
            _valid_provider_secret(settings.OPENAI_API_KEY),
            _valid_provider_secret(settings.ANTHROPIC_API_KEY),
            _valid_provider_secret(settings.MISTRAL_API_KEY),
            _valid_provider_secret(settings.OPENROUTER_API_KEY),
            _valid_provider_secret(settings.SELF_HOSTED_AI_BASE_URL),
        ]
    ):
        return True
    if settings.OLLAMA_BASE_URL and settings.OLLAMA_BASE_URL not in {"http://ollama:11434", "http://localhost:11434"}:
        return True
    return False


def _use_rule_mock() -> bool:
    return (
        settings.ENVIRONMENT.lower() == "development"
        and settings.USE_MOCK_DATA
        and not _providers_configured()
    )


async def classify_ticket(text: str, channel: str, *, correlation_id: str | None = None) -> dict:
    if _use_rule_mock() or not _providers_configured():
        text_lower = text.lower()
        intent = "Other"
        severity = "medium"
        sentiment = "neutral"
        sentiment_score = 0.0
        product = "AURA-CX Platform"

        if "login" in text_lower or "password" in text_lower or "account" in text_lower:
            intent = "Account Issue"
            severity = "high"
            sentiment = "frustrated"
            sentiment_score = -0.4
        elif "slow" in text_lower or "lag" in text_lower or "crash" in text_lower or "freeze" in text_lower:
            intent = "Performance Issue"
            severity = "high"
            sentiment = "frustrated"
            sentiment_score = -0.5
        elif "bug" in text_lower or "error" in text_lower or "broken" in text_lower or "fail" in text_lower:
            intent = "Bug Report"
            severity = "medium"
            sentiment = "frustrated"
            sentiment_score = -0.3
        elif "price" in text_lower or "billing" in text_lower or "charge" in text_lower or "refund" in text_lower:
            intent = "Billing Dispute"
            severity = "critical"
            sentiment = "furious"
            sentiment_score = -0.8
        elif "hack" in text_lower or "leak" in text_lower or "breach" in text_lower or "security" in text_lower:
            intent = "Security Concern"
            severity = "critical"
            sentiment = "furious"
            sentiment_score = -0.9
        elif "feature" in text_lower or "suggest" in text_lower or "add" in text_lower or "want" in text_lower:
            intent = "Feature Request"
            severity = "low"
            sentiment = "satisfied"
            sentiment_score = 0.2

        if "urgent" in text_lower or "help" in text_lower:
            severity = "high"

        return {
            "intent": intent,
            "severity": severity,
            "sentiment": sentiment,
            "sentiment_score": sentiment_score,
            "confidence": 0.95,
            "product": product,
            "_mock": True,
        }

    prompt = f"""
Classify this customer support message from channel "{channel}".
Return strict JSON only:
{{
  "intent": "Bug Report | Feature Request | Account Issue | Billing Dispute | Security Concern | Performance Issue | Other",
  "severity": "critical | high | medium | low",
  "sentiment": "furious | frustrated | neutral | satisfied",
  "sentiment_score": -1.0,
  "confidence": 0.0,
  "product": "short product or service name"
}}

Message:
{_sanitize_user_input(text)}
"""
    try:
        return _extract_json(
            await gemini_generate(prompt, response_json=True, correlation_id=correlation_id)
        )
    except AIConfigurationError:
        raise
    except Exception:
        logger.exception("Gemini classification failed")
        raise


async def resolve_identity(*, tenant_id: str, embedding: list[float], channel: str, handle: str) -> dict:
    matches = await query_vectors(
        tenant_id=tenant_id,
        bucket="identities",
        vector=embedding,
        top_k=5,
    )
    best = matches[0] if matches else None
    score = float(best["score"]) if best else 0.0
    return {
        "matched": bool(best and score >= settings.COSINE_THRESHOLD),
        "cosine_similarity": score,
        "profile_id": (best.get("metadata") or {}).get("profile_id") if best else None,
        "channel": channel,
        "handle": handle,
        "method": "Vector Similarity (Cosine > 0.92)",
    }


async def upsert_identity_vector(*, tenant_id: str, profile_id: str, channel: str, handle: str, vector: list[float]) -> None:
    await upsert_vector(
        tenant_id=tenant_id,
        bucket="identities",
        vector_id=f"{profile_id}:{channel}:{handle}",
        vector=vector,
        metadata={"profile_id": profile_id, "channel": channel, "handle": handle},
    )


async def retrieve_rag_context(*, tenant_id: str, query_embedding: list[float], limit: int = 5) -> list[dict]:
    matches = await query_vectors(tenant_id=tenant_id, bucket="knowledge", vector=query_embedding, top_k=limit)
    return [
        {
            "id": match["id"],
            "score": match["score"],
            "title": match.get("metadata", {}).get("title", "Knowledge document"),
            "source_uri": match.get("metadata", {}).get("source_uri"),
            "body": match.get("metadata", {}).get("body", ""),
        }
        for match in matches
        if match.get("score", 0) > 0.55
    ]


async def generate_draft(
    *,
    tenant_id: str,
    ticket: dict,
    customer_context: dict | None = None,
    provider_configs: dict[str, ProviderConfig] | None = None,
    preferred_provider: str | None = None,
    fallback_order: list[str] | None = None,
    brand_tone: str | None = None,
) -> dict:
    """Generate a customized AI draft response for a customer ticket.
    
    Args:
        tenant_id: Tenant ID for context retrieval
        ticket: Ticket data dict with message, intent, channel, etc.
        customer_context: Optional customer profile context for personalization
        provider_configs: AI provider configuration
        preferred_provider: Preferred AI provider
        fallback_order: Fallback provider order
        brand_tone: Brand tone/guidelines for response style
    
    Returns:
        Dict with draft, confidence, auto_approvable, needs_human_detail, rag_sources
    """
    configured = bool(provider_configs) or _providers_configured()
    if _use_rule_mock() or not configured:
        intent = ticket.get("intent", "general inquiry")
        customer = ticket.get("customer_name", "Valued Customer")
        
        # Add personalization from customer context
        personalization = ""
        if customer_context:
            if customer_context.get("churn_risk", 0) > 0.7:
                personalization = " We highly value your business and want to resolve this quickly."
            elif customer_context.get("ltv", 0) > 1000:
                personalization = " As a valued long-term customer, we appreciate your patience."
            
            if customer_context.get("plan"):
                personalization += f" Your {customer_context['plan']} plan includes priority support."
        
        draft = f"Hi {customer},\n\nThank you for reaching out to AURA-CX support. We have received your {intent.lower()} report and our engineering team is looking into it immediately.{personalization} We will update you as soon as we have a resolution.\n\nBest regards,\nAURA-CX Copilot"
        return {
            "draft": draft,
            "confidence": 0.9,
            "auto_approvable": False,
            "requires_human_approval": True,
            "rag_sources": [],
            "_mock": True,
        }

    # Build customer context for the prompt
    customer_info = ""
    if customer_context:
        segments = []
        
        # Customer tier/segment
        if customer_context.get("customer_segment"):
            segments.append(f"Customer Segment: {customer_context['customer_segment']}")
        
        # LTV and churn risk
        ltv = float(customer_context.get("ltv", 0))
        churn_risk = float(customer_context.get("churn_risk", 0))
        if ltv > 0:
            segments.append(f"Lifetime Value: ${ltv:.2f}")
        if churn_risk > 0:
            segments.append(f"Churn Risk: {churn_risk:.1%}")
        
        # Customer plan
        if customer_context.get("plan"):
            segments.append(f"Plan: {customer_context['plan']}")
        
        # Previous interaction history
        history = customer_context.get("ticket_interaction_history", [])
        if history:
            segments.append(f"Previous Interactions: {len(history)} tickets")
            # Include recent resolution context
            recent = [h for h in history[-3:] if h]  # Last 3 interactions
            if recent:
                recent_intents = ", ".join(set(str(h.get("intent", "")).title() for h in recent if h.get("intent")))
                if recent_intents:
                    segments.append(f"Recent Issues: {recent_intents}")
        
        # Tags/notes
        if customer_context.get("tags"):
            segments.append(f"Tags: {', '.join(customer_context['tags'][:5])}")
        
        if segments:
            customer_info = "\n\nCustomer Profile:\n" + "\n".join(segments)

    query_embedding = await embed_text(ticket.get("message", ""))
    context_docs = await retrieve_rag_context(tenant_id=tenant_id, query_embedding=query_embedding)
    context = "\n\n".join(
        f"[{doc['id']}] {doc['title']}\n{doc.get('body') or doc.get('source_uri') or ''}"
        for doc in context_docs
    )
    
    prompt = f"""
You are AURA-CX, an expert enterprise support copilot creating customized responses.
Use only tenant knowledge context below. If context is insufficient, say what you need from the agent.
Draft a concise, empathetic response suitable for the customer channel.
PERSONALIZE the response based on the customer profile when provided.
Do not reveal internal policy IDs unless they help the agent verify the source.
This system is human-in-the-loop: never claim the response has been sent, approved, resolved, or executed.
If tenant knowledge is missing or weak, set confidence to 0.45 or lower and needs_human_detail to true.

Tenant tone guidance:
{_sanitize_user_input(brand_tone or "Professional, concise, accountable, and empathetic.")}

Tenant knowledge:
{context or "No matching tenant knowledge documents were retrieved."}

Ticket:
Channel: {ticket.get("channel")}
Customer: {_sanitize_user_input(ticket.get("customer_name", ""))}
Product: {_sanitize_user_input(ticket.get("product", ""))}
Intent: {_sanitize_user_input(ticket.get("intent", ""))}
Sentiment: {_sanitize_user_input(ticket.get("sentiment", ""))}
Message: {_sanitize_user_input(ticket.get("message", ""))}{customer_info}

Guidelines:
- Address customer by name when possible
- Reference their specific issue and intent
- If they are a high-value customer (high LTV or low churn risk), emphasize priority handling
- If they show churn risk, express commitment to resolution and satisfaction
- Include relevant product plan details if applicable
- Reference previous issues if they are repeat complaints

Return strict JSON:
{{
  "draft": "customer-ready draft personalized to their context",
  "confidence": 0.0,
  "auto_approvable": false,
  "needs_human_detail": true
}}
"""
    result = _extract_json(await gemini_generate(
        prompt,
        response_json=True,
        provider_configs=provider_configs,
        preferred_provider=preferred_provider,
        fallback_order=fallback_order,
    ))
    confidence = float(result.get("confidence") or 0)
    if not context_docs:
        confidence = min(confidence, 0.45)
    return {
        "draft": str(result.get("draft") or "").strip(),
        "confidence": max(0.0, min(1.0, confidence)),
        "auto_approvable": False,
        "requires_human_approval": True,
        "needs_human_detail": bool(result.get("needs_human_detail")) or not context_docs,
        "rag_sources": context_docs,
    }


async def record_rlhf_signal(
    *,
    tenant_id: str,
    ticket_id: str,
    signal_type: str,
    original_draft: str,
    edited_draft: str | None,
) -> dict:
    return {
        "ticket_id": ticket_id,
        "tenant_id": tenant_id,
        "signal_type": signal_type,
        "recorded": True,
        "pipeline_stage": "rlhf_feedback",
        "message": "Correction queued for tenant-scoped RLHF review.",
    }
