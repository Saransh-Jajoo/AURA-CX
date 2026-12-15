# Phase 1 — Run D Report

Branch: `phase1/run-d` (from `phase1/run-c`). **Not merged to `main`.**

## Suite counts (after each part)

| Checkpoint | Backend `pytest` | Notes |
|------------|------------------|--------|
| Post–Part 1 (scripts/docs only, no app change) | 62 | Baseline from Run C |
| Post–Part 2 + 3 (security + cut) | 71 → **72** | +10 tests; websocket RLS fix on `/ws/live-feed` |
| **Final (Part 4)** | **72 passed**, 5 warnings, ~193s | `.\scripts\test-local.ps1` |

Frontend: `npm run lint` (0 errors, warnings only), `tsc --noEmit` OK after `.next` clean, `npm run build` OK.

---

## Part 1 — Local full stack for manual testing

| Deliverable | Status |
|-------------|--------|
| `docker-compose.dev.yml` | Postgres `:5433`, Redis `:6380`, Mailpit `:8025`/`:1025` |
| `scripts/dev-up.ps1` | Compose up, `alembic upgrade head`, starts API + Celery worker/beat (separate windows) |
| `scripts/seed-dev.ps1` + `scripts/seed_dev.py` | Tenants Acme/Beta, roles, web_form secrets → `scripts/.dev-secrets.json` |
| `scripts/send-test-complaint.ps1` | HMAC POST to per-source webhook; PII examples in script help |
| `scripts/env.dev.example` | Template for root `.env.dev` (copy manually; file is gitignored) |
| `docs/MANUAL_TEST.md` | Checklist + `USE_MOCK_DATA` vs real LLM keys |
| `GET /health/db-identity` | Dev-only `current_user`, `rolbypassrls`, `rolsuper` |

**Verify locally (operator):** copy `scripts/env.dev.example` → `.env.dev`, run `dev-up.ps1`, `seed-dev.ps1`, curl `http://127.0.0.1:8000/health/db-identity` → expect `aura_app`. *Not run in this agent session (no `.env.dev` on disk).*

---

## Part 2 — Security gaps

| Item | Change | Tests |
|------|--------|-------|
| Campaigns | Removed `tasks.campaign.evaluate_triggers` and campaign queue route | `test_campaign_celery_task_removed` |
| Auto approve/send | No code path sets `approved`/`sent` except `tickets.approve` (unchanged) | Celery + ingestion tests |
| Legacy webhooks | `POST /webhooks/{tenant}/{channel}` → **410 Gone** | Legacy + global secret tests in `test_phase1_run_d_security.py` |
| Per-source only | Unchanged `/webhooks/sources/{id}` | Cross-tenant secret test |
| `promote_to_ticket` | Endpoint removed | 404/403 test |
| Ticket creation | Ingestion worker: scrub, classify, embed, SLA, draft, `correlation_id` | `test_ingestion_ticket_has_pipeline_metadata` |
| WebSocket | `set_tenant_context` before snapshot; reject missing cookie | `test_websocket_tenant_isolation_and_auth` |
| DB role | `assert_limited_db_role()` at startup; `/health/db-identity` | `test_db_role_is_aura_app` |
| Audits | Login failure audit; integration create + rotate secret audits | `test_phase1_audit_actions.py` (login/logout/failure, team update/suspend) |

**Playwright real stack:** `frontend/tests/e2e/hitl-mailpit.spec.ts` (skips unless `E2E_FULL_STACK=1`); workflow `.github/workflows/e2e-nightly.yml` (dispatch/schedule — **not wired to full API+worker start in CI yet**).

---

## Part 3 — Finish the cut

| Removed / hidden | Detail |
|------------------|--------|
| `backend/routers/ai.py` | Draft → `POST /tickets/preview-draft`, RLHF → `POST /tickets/rlhf` |
| Shadow tickets | UI pages, sidebar, `/analytics/shadow-tickets` API |
| Subscriptions UI | `dashboard/subscriptions` page |
| Three.js | `@react-three/*`, `three`, `@types/three`; `cluster-3d.tsx` → `cluster-viz.tsx` (2D only) |
| Stripe settings | Removed from `config.py` and health payload |
| Social connectors | Hidden unless `NEXT_PUBLIC_LEGACY_SOCIAL_CONNECTORS=true` / backend `LEGACY_SOCIAL_CONNECTORS_ENABLED` |
| Sidebar | No shadow/subscription/voice links |

**Diff stat (tracked files):** 23 files, **+240 / −984** lines (net **−744**).  
**npm deps removed:** `three`, `@react-three/fiber`, `@react-three/drei`, `@types/three` (4 packages).

---

## Part 4 — Finish

### Backend
```
72 passed, 5 warnings in ~193s
```
Command: `powershell -File scripts/test-local.ps1`

### Frontend
- Lint: 0 errors  
- Build: success after removing stale `.next` types for deleted routes  

### CI job URLs
Push `phase1/run-d` and open a PR to populate Actions URLs (not executed in this session).

### Could not verify here
- Full `dev-up.ps1` + `seed-dev.ps1` run with pasted `SELECT current_user` from live API  
- End-to-end Playwright: login → signed webhook → approve → Mailpit message (nightly workflow stub only)  
- Complete audit matrix (KB create/update/delete, integration rotate, super_admin cross-tenant, purge audit) — partial coverage in `test_phase1_audit_actions.py` + existing `test_original_text.py` / e2e HITL  
- Revoked-session WebSocket disconnect (logout invalidates cookie but explicit WS kick not implemented)

---

## New / key files
- `docker-compose.dev.yml`, `scripts/dev-up.ps1`, `scripts/seed-dev.ps1`, `scripts/seed_dev.py`, `scripts/send-test-complaint.ps1`
- `docs/MANUAL_TEST.md`
- `backend/tests/test_phase1_run_d_security.py`, `backend/tests/test_phase1_audit_actions.py`
- `.github/workflows/e2e-nightly.yml`