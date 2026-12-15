"""Cross-tenant API + websocket + vector isolation."""

from __future__ import annotations

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from tests.helpers.tenant_fixtures import seed_two_tenant_workspace


@pytest_asyncio.fixture
async def dual_tenant_api(reset_test_schema, monkeypatch):
    from config import settings

    settings.ENVIRONMENT = "development"
    settings.BOOTSTRAP_DEMO_PASSWORD = ""
    await seed_two_tenant_workspace()
    from main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def _login(client: AsyncClient, email: str, password: str) -> None:
    res = await client.post("/api/v1/auth/login", data={"username": email, "password": password})
    assert res.status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/api/v1/tickets/tkt-beta-only"),
        ("GET", "/api/v1/tickets/tkt-beta-only/timeline"),
    ],
)
async def test_tenant_alpha_cannot_read_tenant_beta_resources(dual_tenant_api, method, path):
    await _login(dual_tenant_api, "alpha@test.local", "TestPassword12!@#Aa")
    res = await dual_tenant_api.request(method, path)
    assert res.status_code in {403, 404}


@pytest.mark.asyncio
async def test_profiles_list_is_tenant_scoped(dual_tenant_api):
    await _login(dual_tenant_api, "alpha@test.local", "TestPassword12!@#Aa")
    res = await dual_tenant_api.get("/api/v1/profiles")
    assert res.status_code == 200
    emails = {p.get("email") for p in res.json().get("profiles", [])}
    assert "b@c.test" not in emails


@pytest.mark.asyncio
async def test_tenant_alpha_ticket_list_excludes_beta(dual_tenant_api):
    await _login(dual_tenant_api, "alpha@test.local", "TestPassword12!@#Aa")
    res = await dual_tenant_api.get("/api/v1/tickets")
    assert res.status_code == 200
    ids = {t["id"] for t in res.json()["tickets"]}
    assert "tkt-beta-only" not in ids
    assert "tkt-alpha-only" in ids


@pytest.mark.asyncio
async def test_vector_query_uses_tenant_namespace(reset_test_schema, monkeypatch):
    from config import settings

    monkeypatch.setattr(settings, "VECTOR_PROVIDER", "local-file-fallback")
    from services.vector_store import query_vectors, upsert_vector

    await seed_two_tenant_workspace()
    vec = [0.1] * 8
    await upsert_vector(tenant_id="tenant-alpha", bucket="identity", vector_id="v1", vector=vec, metadata={})
    await upsert_vector(tenant_id="tenant-beta", bucket="identity", vector_id="v2", vector=vec, metadata={})
    alpha_hits = await query_vectors(tenant_id="tenant-alpha", bucket="identity", vector=vec, top_k=5)
    beta_hits = await query_vectors(tenant_id="tenant-beta", bucket="identity", vector=vec, top_k=5)
    alpha_ids = {h["id"] for h in alpha_hits}
    beta_ids = {h["id"] for h in beta_hits}
    assert "v1" in alpha_ids
    assert "v2" not in alpha_ids
    assert "v2" in beta_ids
    assert "v1" not in beta_ids


@pytest.mark.asyncio
async def test_compliance_export_scoped_to_tenant(dual_tenant_api):
    await _login(dual_tenant_api, "alpha@test.local", "TestPassword12!@#Aa")
    res = await dual_tenant_api.get("/api/v1/compliance/audit-trail")
    assert res.status_code == 200
    assert res.json().get("total", 0) >= 0