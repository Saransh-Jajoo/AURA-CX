"""NLP-powered complaint classifier — routes through llm_gateway only."""

from __future__ import annotations

import logging

from config import settings
from services.ai_service import _extract_json
from services.llm_gateway import generate as gateway_generate

logger = logging.getLogger("aura_cx.complaint_classifier")


class ClassificationError(RuntimeError):
    pass


async def classify_mention(content: str, platform: str, author_handle: str = "") -> dict:
    if settings.ENVIRONMENT.lower() == "development" and not (settings.GEMINI_API_KEY or settings.OPENAI_API_KEY):
        return {
            "is_complaint": "refund" in content.lower() or "charged" in content.lower(),
            "confidence": 0.5,
            "category": "billing",
            "sentiment": "frustrated",
            "sentiment_score": -0.4,
            "summary": "[MOCK] heuristic classification",
            "detected_language": "en",
            "suggested_action": None,
            "_mock": True,
        }

    prompt = f"""Analyze this post for CUSTOMER COMPLAINT intent (JSON only).
Platform: {platform}
Author: {author_handle}
Content: {content[:4000]}
"""

    result = await gateway_generate(prompt, operation="classify_mention", response_json=True)
    if result.mock:
        parsed = _extract_json(result.text) if result.text.startswith("{") else {}
    else:
        parsed = _extract_json(result.text)

    return {
        "is_complaint": bool(parsed.get("is_complaint", False)),
        "confidence": max(0.0, min(1.0, float(parsed.get("confidence", 0.0)))),
        "category": parsed.get("category"),
        "sentiment": str(parsed.get("sentiment", "neutral")),
        "sentiment_score": max(-1.0, min(1.0, float(parsed.get("sentiment_score", 0.0)))),
        "summary": str(parsed.get("summary", ""))[:500],
        "detected_language": str(parsed.get("detected_language", "en"))[:8],
        "suggested_action": parsed.get("suggested_action"),
        "_mock": result.mock,
    }