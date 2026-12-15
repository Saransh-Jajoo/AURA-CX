import asyncio

import pytest

from config import settings
from services.ai_service import embed_text, classify_ticket, generate_draft


@pytest.fixture(autouse=True)
def enable_dev_mock_mode():
    settings.USE_MOCK_DATA = True
    settings.ENVIRONMENT = "development"
    yield


@pytest.fixture(autouse=True)
def clear_provider_keys():
    saved = {
        "GEMINI_API_KEY": settings.GEMINI_API_KEY,
        "OPENAI_API_KEY": settings.OPENAI_API_KEY,
        "ANTHROPIC_API_KEY": settings.ANTHROPIC_API_KEY,
        "OLLAMA_BASE_URL": settings.OLLAMA_BASE_URL,
    }
    settings.GEMINI_API_KEY = ""
    settings.OPENAI_API_KEY = ""
    settings.ANTHROPIC_API_KEY = ""
    settings.OLLAMA_BASE_URL = "http://localhost:11434"
    yield
    for key, val in saved.items():
        setattr(settings, key, val)


def test_embed_text_mock_returns_vector_of_length_768():
    vec = asyncio.run(embed_text("hello world"))
    assert isinstance(vec, list)
    assert len(vec) == 768
    assert all(isinstance(v, float) for v in vec)


def test_classify_ticket_dev_mock_rules():
    assert settings.ENVIRONMENT.lower() == "development"
    result = asyncio.run(classify_ticket("I cannot login to my account, please help", "email"))
    assert isinstance(result, dict)
    assert result.get("intent") in {"Account Issue", "Other"}
    assert result.get("severity") in {"high", "medium", "low", "critical"}
    assert result.get("_mock") is True


def test_generate_draft_returns_template_in_dev_mock():
    ticket = {"intent": "Bug Report", "customer_name": "Alice", "message": "It crashes"}
    out = asyncio.run(generate_draft(tenant_id="tenant_test", ticket=ticket))
    assert isinstance(out, dict)
    assert "draft" in out and "Alice" in out["draft"]
    assert "confidence" in out
    assert out["auto_approvable"] is False
    assert out["requires_human_approval"] is True
    assert out.get("_mock") is True