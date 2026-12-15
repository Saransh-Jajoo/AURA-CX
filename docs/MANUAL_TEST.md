# Manual test checklist (local full stack)

## Start stack

1. Copy `scripts/env.dev.example` → `.env.dev` (repo root). Set unique passwords; **never commit** `.env.dev`.
2. `.\scripts\dev-up.ps1` — Docker: Postgres `:5433`, Redis `:6380`, Mailpit UI `:8025`; starts API (migrations as owner, runtime as `aura_app`), Celery worker + beat.
3. `.\scripts\seed-dev.ps1` — Tenants **Acme Bank** (`tenant-acme`) and **Beta Finance** (`tenant-beta`); prints passwords once; writes `scripts/.dev-secrets.json`.
4. `cd frontend && npm run dev` — UI on `:3000`.

### LLM switch (`.env.dev`)

| Mode | Settings |
|------|----------|
| **Mock / rules** (default) | `USE_MOCK_DATA=true` — classification and drafts use rule-based mock; no API key required. |
| **Real provider** | `USE_MOCK_DATA=false` and set e.g. `GEMINI_API_KEY` (or another configured provider). Restart API + worker. |

Verify DB role: `curl http://127.0.0.1:8000/health/db-identity` → `current_user` should be `aura_app`, `rolbypassrls` false.

## Main journey

- [ ] Login as `agent@a.dev` (Acme) / `agent@b.dev` (Beta) using passwords from seed output.
- [ ] `.\scripts\send-test-complaint.ps1 -Tenant A -Text "UPI failed at Acme ATM"` — expect `202` / `accepted`.
- [ ] Worker running: ticket appears in Worker Queue within ~30s; scrubbed message, draft, SLA set.
- [ ] Open ticket → edit draft → approve → message in Mailpit (`http://127.0.0.1:8025`).
- [ ] Reviewer desk / timeline shows audit entries.

## Failure cases

- [ ] Duplicate `external_id`: second POST returns `duplicate`.
- [ ] Wrong webhook secret → `401`.
- [ ] Stop Celery worker, POST complaint → event `pending`; restart worker → ticket created.
- [ ] Stop Mailpit / set `SMTP_TEST_SINK=false` without SMTP → approve returns `not_sent`, ticket not `sent`.
- [ ] Complaint topic with **no KB match** (mock): note gap flag / low-confidence behavior.

## Tenant isolation

- [ ] Acme agent cannot open Beta ticket URL (403/404).
- [ ] Acme KB titles contain `ACME-ONLY`; Beta lists `BETA-ONLY` only.
- [ ] Webhook secret for tenant A cannot post to tenant B source id.

## Permissions

- [ ] `read_only_analyst` cannot approve (if seeded).
- [ ] `qa_reviewer` can access reviewer desk; agent cannot access admin-only routes.

## UI sweep

- [ ] Sidebar has no dead links (subscriptions, shadow tickets, voice removed in phase 1 cut).
- [ ] Integrations: **web_form** + email only when `LEGACY_SOCIAL_CONNECTORS_ENABLED=false`.
- [ ] Logout clears session; DevTools → Application: **no** access/refresh token in `localStorage` / `sessionStorage`; auth cookies **HttpOnly**.

## Security smoke

- [ ] Legacy `POST /api/v1/webhooks/{tenant}/{channel}` → `410 Gone`.
- [ ] Global `WEBHOOK_SIGNING_SECRET` does not authenticate any route.