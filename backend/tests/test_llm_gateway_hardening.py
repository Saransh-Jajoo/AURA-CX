"""Step 5 hardening: scrub at HTTP boundary, provider behaviour, logging, mock policy, embeddings."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import httpx
import pytest

from config import Settings, settings
from services.ai_providers import ProviderConfig, ProviderConfigurationError
from services.ai_service import AIConfigurationError, classify_ticket, embed_for_index, generate_draft
from services.complaint_classifier import classify_mention
from services.embedding_meta import VectorDimensionError
from services.llm_gateway import LLMGatewayError, generate as gateway_generate
from services.vector_store import query_vectors, upsert_vector

PII_TEXT = (
    "Contact leak@corp.example.com phone +91 9876543210 "
    "Aadhaar 2345 6789 1234 PAN ABCDE1234F UPI payer@oksbi "
    "card 4111111111111111"
)
PII_LITERALS = (
    "leak@corp.example.com",
    "9876543210",
    "ABCDE1234F",
    "payer@oksbi",
    "4111111111111111",
)
SAFE_JSON = json.dumps(
    {
        "intent": "Other",
        "severity": "low",
        "sentiment": "neutral",
        "sentiment_score": 0.0,
        "confidence": 0.9,
        "product": "test",
        "draft": "Thank you for your message.",
        "needs_human_detail": True,
    }
)


@pytest.fixture
def production_llm(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "USE_MOCK_DATA", False)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "unit-test-gemini-key-not-a-mock-value")


@pytest.fixture
def capture_http(monkeypatch):
    captured: dict[str, Any] = {}

    async def fake_generate_text(prompt: str, **kwargs):
        captured["generate_prompt"] = prompt
        captured["generate_kwargs"] = kwargs
        prov = "gemini"
        cfgs = kwargs.get("provider_configs") or {}
        if cfgs:
            prov = next(iter(cfgs.keys()))
        return SAFE_JSON, prov

    async def fake_embed(text: str, *, api_key: str, model: str):
        captured["embed_text"] = text
        captured["embed_api_key"] = api_key
        captured["embed_model"] = model
        return [0.01] * 768

    monkeypatch.setattr("services.llm_gateway.generate_text", fake_generate_text)
    monkeypatch.setattr("services.ai_providers.embed_with_gemini", fake_embed)
    return captured


def assert_no_pii_in_payload(payload: str) -> None:
    lower = payload.lower()
    for literal in PII_LITERALS:
        assert literal.lower() not in lower, f"PII leaked to provider: {literal}"


def test_startup_rejects_mock_in_staging():
    with pytest.raises(ValueError, match="USE_MOCK_DATA"):
        Settings(ENVIRONMENT="staging", USE_MOCK_DATA=True)


def test_startup_rejects_mock_api_key_in_production():
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        Settings(ENVIRONMENT="production", GEMINI_API_KEY="mock", USE_MOCK_DATA=False)


@pytest.mark.asyncio
async def test_dev_mock_requires_use_mock_data(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "USE_MOCK_DATA", False)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    with pytest.raises(LLMGatewayError):
        await gateway_generate("hello", operation="test")


@pytest.mark.asyncio
async def test_dev_mock_provider_mock_marked(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "USE_MOCK_DATA", True)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    result = await gateway_generate("hello", operation="test")
    assert result.provider == "mock"
    assert result.mock is True


@pytest.mark.parametrize(
    "runner",
    [
        lambda: classify_ticket(PII_TEXT, "email"),
        lambda: classify_mention(PII_TEXT, "x", "handle"),
        lambda: generate_draft(
            tenant_id="t1",
            ticket={"intent": "Bug", "customer_name": "A", "message": PII_TEXT, "channel": "email"},
        ),
        lambda: gateway_generate(f"Draft for: {PII_TEXT}", operation="ai_draft", response_json=True),
        lambda: embed_for_index(PII_TEXT),
        lambda: gateway_generate(
            f"Recommendations for metrics and {PII_TEXT}",
            operation="analytics_recommendations",
            response_json=True,
        ),
    ],
    ids=[
        "classify_ticket",
        "classify_mention",
        "generate_draft",
        "routers_ai_draft",
        "knowledge_embed",
        "analytics_recommendations",
    ],
)
@pytest.mark.asyncio
async def test_call_sites_scrub_at_http_boundary(production_llm, capture_http, runner):
    await runner()
    if "embed_text" in capture_http:
        assert_no_pii_in_payload(capture_http["embed_text"])
    if "generate_prompt" in capture_http:
        assert_no_pii_in_payload(capture_http["generate_prompt"])


@pytest.mark.asyncio
async def test_provider_timeout_then_fallback(monkeypatch, production_llm):
    calls: list[str] = []

    async def fake_retries(config, prompt, *, response_json: bool):
        calls.append(config.provider)
        if config.provider == "gemini":
            raise httpx.TimeoutException("simulated timeout")
        if config.provider == "openai":
            return SAFE_JSON
        raise ProviderConfigurationError(f"{config.provider} unavailable")

    monkeypatch.setattr(settings, "OPENAI_API_KEY", "unit-test-openai-key-not-mock!!!!!")
    monkeypatch.setattr("services.ai_providers._generate_with_retries", fake_retries)
    result = await gateway_generate("hello", operation="test", response_json=True)
    assert result.provider == "openai"
    assert "gemini" in calls and "openai" in calls


@pytest.mark.asyncio
async def test_all_providers_fail_raises_llm_gateway_error(monkeypatch, production_llm):
    async def always_fail(prompt: str, **kwargs):
        raise ProviderConfigurationError("all down")

    monkeypatch.setattr("services.llm_gateway.generate_text", always_fail)
    with pytest.raises(LLMGatewayError):
        await gateway_generate("hello", operation="test")


@pytest.mark.asyncio
async def test_generate_draft_does_not_return_empty_fake_on_llm_failure(production_llm, monkeypatch):
    async def always_fail(prompt: str, **kwargs):
        raise ProviderConfigurationError("all down")

    async def fake_embed_record(text, **kwargs):
        from services.embedding_meta import EmbeddingRecord

        return EmbeddingRecord(vector=[0.0] * 768, model="mock", dimensions=768, provider="mock")

    monkeypatch.setattr("services.llm_gateway.embed_record", fake_embed_record)

    async def embed_for_index_stub(text, **kwargs):
        return await fake_embed_record(text, **kwargs)

    monkeypatch.setattr("services.ai_service.embed_for_index", embed_for_index_stub)
    monkeypatch.setattr("services.llm_gateway.generate_text", always_fail)
    with pytest.raises(AIConfigurationError):
        await generate_draft(
            tenant_id="t1",
            ticket={
                "intent": "Bug",
                "customer_name": "A",
                "message": "real issue",
                "channel": "email",
                "product": "p",
            },
        )


@pytest.mark.asyncio
async def test_byok_tenant_isolation_on_embed(monkeypatch, production_llm, capture_http):
    cfg_a = {"gemini": ProviderConfig("gemini", "tenant-a-byok-key-0123456789abcd", "", settings.GEMINI_MODEL)}
    cfg_b = {"gemini": ProviderConfig("gemini", "tenant-b-byok-key-0123456789abcde", "", settings.GEMINI_MODEL)}
    await embed_for_index("tenant a text", provider_configs=cfg_a)
    key_a = capture_http["embed_api_key"]
    capture_http.clear()
    await embed_for_index("tenant b text", provider_configs=cfg_b)
    key_b = capture_http["embed_api_key"]
    assert key_a != key_b
    assert "tenant-a" in key_a
    assert "tenant-b" in key_b


@pytest.mark.asyncio
async def test_logging_excludes_raw_content_and_keys(production_llm, capture_http, caplog):
    caplog.set_level(logging.INFO, logger="aura_cx.llm_gateway")
    caplog.set_level(logging.INFO, logger="aura_cx.ai_providers")
    await gateway_generate(PII_TEXT, operation="logging_test", correlation_id="corr_log_test_1")
    blob = "\n".join(r.getMessage() for r in caplog.records)
    for literal in PII_LITERALS:
        assert literal.lower() not in blob.lower()
    assert "corr_log_test_1" in blob
    assert "provider=" in blob or "provider" in blob
    assert settings.GEMINI_API_KEY not in blob


@pytest.mark.asyncio
async def test_embedding_dimension_mismatch_rejected(monkeypatch):
    monkeypatch.setattr(settings, "VECTOR_PROVIDER", "local-file-fallback")
    await upsert_vector(
        tenant_id="tenant_test",
        bucket="knowledge",
        vector_id="kb1",
        vector=[0.1] * 768,
        metadata={"title": "t"},
        embedding_model="text-embedding-004",
        embedding_dimensions=768,
    )
    with pytest.raises(VectorDimensionError):
        await query_vectors(tenant_id="tenant_test", bucket="knowledge", vector=[0.1] * 512, top_k=3)


@pytest.mark.asyncio
async def test_embed_record_stores_model_and_dimensions(production_llm, capture_http):
    rec = await embed_for_index("index me")
    assert rec.model
    assert rec.dimensions == 768
    assert len(rec.vector) == 768