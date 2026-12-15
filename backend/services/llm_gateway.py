"""Single outbound gateway for all LLM / embedding calls.

PII is scrubbed before any provider request. Provider HTTP lives in ai_providers.py only.
Changing the embedding model requires re-indexing tenant knowledge (see embedding_meta.py).
"""

from __future__ import annotations

import logging
import random
import secrets
import time
from dataclasses import dataclass

from config import settings
from services.ai_providers import ProviderConfig, ProviderConfigurationError, generate_text
from services.embedding_meta import DEFAULT_EMBEDDING_DIMENSIONS, EmbeddingRecord
from services.scrubbing import scrub_text

logger = logging.getLogger("aura_cx.llm_gateway")


class LLMGatewayError(RuntimeError):
    """All configured providers failed or LLM is unavailable (no silent fake drafts)."""


@dataclass
class GatewayResult:
    text: str
    provider: str
    model: str
    correlation_id: str
    mock: bool
    token_estimate: int
    embedding_dimensions: int | None = None


def new_correlation_id(prefix: str = "corr") -> str:
    return f"{prefix}_{secrets.token_hex(8)}"


def _mock_allowed() -> bool:
    return settings.ENVIRONMENT.lower() == "development" and settings.USE_MOCK_DATA


def _valid_key(value: str | None) -> bool:
    v = (value or "").strip()
    if not v:
        return False
    lower = v.lower()
    if lower in {"mock", "test", "changeme", "your-api-key"}:
        return False
    if "mock" in lower and len(v) < 32:
        return False
    return True


def _configured_for_generate(provider_configs: dict[str, ProviderConfig] | None) -> bool:
    if provider_configs:
        return any(_valid_key(c.api_key) or c.provider in {"ollama", "self_hosted"} and c.base_url for c in provider_configs.values())
    return any(
        _valid_key(k)
        for k in (
            settings.GEMINI_API_KEY,
            settings.OPENAI_API_KEY,
            settings.ANTHROPIC_API_KEY,
        )
    )


def _resolve_embed_key(provider_configs: dict[str, ProviderConfig] | None) -> tuple[str, str, str]:
    gemini_cfg = (provider_configs or {}).get("gemini")
    api_key = gemini_cfg.api_key if gemini_cfg else settings.GEMINI_API_KEY
    model = settings.GEMINI_EMBEDDING_MODEL
    provider = "gemini" if _valid_key(api_key) else ""
    return api_key or "", model, provider


def _scrub_for_provider(text: str) -> tuple[str, dict]:
    report = scrub_text(text or "")
    return report["cleaned_text"], report


def _log_call(
    *,
    correlation_id: str,
    operation: str,
    provider: str,
    model: str,
    token_estimate: int,
    mock: bool,
    latency_ms: float,
) -> None:
    logger.info(
        "llm_gateway op=%s provider=%s model=%s corr=%s tokens~%s mock=%s latency_ms=%.1f",
        operation,
        provider,
        model,
        correlation_id,
        token_estimate,
        mock,
        latency_ms,
    )


async def generate(
    prompt: str,
    *,
    operation: str = "generate",
    response_json: bool = False,
    provider_configs: dict[str, ProviderConfig] | None = None,
    preferred_provider: str | None = None,
    fallback_order: list[str] | None = None,
    correlation_id: str | None = None,
) -> GatewayResult:
    corr = correlation_id or new_correlation_id()
    cleaned, _ = _scrub_for_provider(prompt)
    if _mock_allowed() and not _configured_for_generate(provider_configs):
        body = f'{{"_mock":true,"operation":"{operation}","summary":"deterministic development response"}}'
        text = body if response_json else "[MOCK] " + cleaned[:200]
        _log_call(
            correlation_id=corr,
            operation=operation,
            provider="mock",
            model="mock",
            token_estimate=len(cleaned.split()),
            mock=True,
            latency_ms=0.0,
        )
        return GatewayResult(text, "mock", "mock", corr, True, len(cleaned.split()))

    started = time.perf_counter()
    try:
        text, provider = await generate_text(
            cleaned,
            response_json=response_json,
            preferred_provider=preferred_provider,
            fallback_order=fallback_order,
            provider_configs=provider_configs,
        )
    except ProviderConfigurationError as exc:
        raise LLMGatewayError(str(exc)) from exc
    model = (provider_configs or {}).get(provider, ProviderConfig(provider, "", "", "")).model or getattr(
        settings, f"{provider.upper()}_MODEL", provider
    )
    if isinstance(model, str) and len(model) > 64:
        model = model[:64]
    latency = (time.perf_counter() - started) * 1000
    est = max(1, len(cleaned.split()) + len(text.split()))
    _log_call(
        correlation_id=corr,
        operation=operation,
        provider=provider,
        model=str(model),
        token_estimate=est,
        mock=False,
        latency_ms=latency,
    )
    return GatewayResult(text, provider, str(model), corr, False, est)


async def embed(
    text: str,
    *,
    operation: str = "embed",
    provider_configs: dict[str, ProviderConfig] | None = None,
    correlation_id: str | None = None,
) -> tuple[list[float], GatewayResult]:
    corr = correlation_id or new_correlation_id()
    cleaned, _ = _scrub_for_provider(text)
    api_key, model, provider_name = _resolve_embed_key(provider_configs)

    if _mock_allowed() and not provider_name:
        rng = random.Random(hash(cleaned))
        dims = DEFAULT_EMBEDDING_DIMENSIONS
        vector = [rng.uniform(-0.1, 0.1) for _ in range(dims)]
        _log_call(
            correlation_id=corr,
            operation=operation,
            provider="mock",
            model=model,
            token_estimate=len(cleaned.split()),
            mock=True,
            latency_ms=0.0,
        )
        meta = GatewayResult("", "mock", model, corr, True, len(cleaned.split()), embedding_dimensions=dims)
        return vector, meta

    if not _valid_key(api_key):
        raise LLMGatewayError("No embedding provider API key configured")

    from services import ai_providers as _providers  # gateway-only embed HTTP

    started = time.perf_counter()
    try:
        vector = await _providers.embed_with_gemini(cleaned, api_key=api_key, model=model)
    except ProviderConfigurationError as exc:
        raise LLMGatewayError(str(exc)) from exc
    latency = (time.perf_counter() - started) * 1000
    dims = len(vector)
    _log_call(
        correlation_id=corr,
        operation=operation,
        provider="gemini",
        model=model,
        token_estimate=len(cleaned.split()),
        mock=False,
        latency_ms=latency,
    )
    meta = GatewayResult("", "gemini", model, corr, False, len(cleaned.split()), embedding_dimensions=dims)
    return vector, meta


async def embed_record(
    text: str,
    *,
    provider_configs: dict[str, ProviderConfig] | None = None,
    correlation_id: str | None = None,
    operation: str = "embed",
) -> EmbeddingRecord:
    vector, meta = await embed(
        text,
        operation=operation,
        provider_configs=provider_configs,
        correlation_id=correlation_id,
    )
    return EmbeddingRecord(
        vector=vector,
        model=meta.model,
        dimensions=meta.embedding_dimensions or len(vector),
        provider=meta.provider,
    )