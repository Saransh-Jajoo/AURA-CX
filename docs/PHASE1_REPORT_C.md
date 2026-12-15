# Phase 1 Report C (`phase1/run-c`)

**Branch:** `phase1/run-c` (from `phase1/run-b`, not merged)  
**Alembic head:** `c3d4e5f6a7b8`

## Reproduce

```powershell
.\scripts\test-local.ps1
cd frontend && npm ci && npm run lint && npx tsc --noEmit && npm run build
cd frontend && npm run test:e2e
```

---

## 0. Evidence — pytest collect (62 tests)

```
tests/test_ai_service.py (3)
tests/test_alembic.py (2)
tests/test_auth_cookies.py (3)
tests/test_database_bootstrap.py (6)
tests/test_e2e_hitl_pipeline.py (1)
tests/test_llm_gateway.py (2)
tests/test_llm_gateway_hardening.py (17)
tests/test_original_text.py (3)
tests/test_phase1_cross_tenant_api.py (6)
tests/test_phase1_rls_catalog.py (3)
tests/test_phase1_webhooks.py (5)
tests/test_security_contracts.py (4)
tests/test_step6_state_and_audit.py (3)
tests/test_tenant_isolation.py (4)
```

### Requirement matrix (steps 2–4, 6–9)

| Step | Requirement | Proving test(s) | Status |
|------|-------------|-----------------|--------|
| 2 | Alembic baseline | `test_upgrade_head_matches_models_metadata`, `test_fresh_database_upgrade_head` | **done** |
| 3a | `aura_app` not BYPASSRLS; FORCE RLS on tenant tables | `test_aura_app_role_is_not_bypass_rls`, `test_all_tenant_tables_force_row_level_security` | **done** |
| 3b | Pooled connection tenant isolation | `test_pooled_connection_does_not_leak_tenant_context` | **done** |
| 3c | No GUC → zero rows | `test_rls_without_tenant_context_returns_zero_ticket_rows` | **done** |
| 3d | Cross-tenant API / vectors / compliance | `test_phase1_cross_tenant_api.py` | **partial** — no automated WebSocket snapshot test; team API not individually parametrized |
| 4 | Cookie auth | `test_auth_cookies.py` | **done** |
| 4 | No `localStorage` token in prod | — | **missing** |
| 6 | State machine | `test_illegal_ticket_transitions_rejected` | **done** |
| 6 | approved→sending→sent\|not_sent\|failed + SMTP sink | `test_dev_without_smtp_*`, `test_idempotent_send_*`, e2e | **done** |
| 6 | Audit per action | e2e + `ticket.edited` / `ticket.send` / `ticket.original_viewed` | **partial** — not every action has a dedicated unit test (role change, KB, super_admin) |
| 6 | Webhook 202 / dedup / failures | `test_phase1_webhooks.py` | **done** (Redis-down dedup relies on DB unique + pre-check; legacy tenant URL path not retested) |
| 6 | Full e2e acceptance | `test_webform_to_hitl_approve_audit_and_tenant_isolation` | **done** (edit + SMTP sink + correlation + tenant block on original) |
| 7 | Unified promote mention | — | **missing** |
| 2/6 | Original text encrypted, purge, audited access | `test_original_text.py` | **done** (+ Presidio note in `services/original_text.py`) |
| 8 | Feature cut | voice/subscriptions routers removed; `seed_demo.py`; voice UI page removed | **partial** — shadow-tickets/subscriptions UI, Three.js deps, campaigns Celery, duplicate `ai.py` cleanup still present |
| 9 | Lint 0 errors; CI lint/tsc | local lint **0 errors**; CI workflow updated | **done** (34 warnings remain) |
| 9 | Playwright smoke in CI | `frontend/tests/e2e/smoke.spec.ts` (login page render) | **partial** — not full login→HITL without live stack in CI |

---

## Verified counts (foreground)

| Command | Result |
|---------|--------|
| `.\scripts\test-local.ps1` | **62 passed**, ~144s |
| `npm run lint` | **0 errors**, 34 warnings |
| `npm run build` | **SUCCESS** |
| `npx tsc --noEmit` | *(excludes playwright config/e2e via tsconfig)* |

---

## Step 8 cut (this run)

| Removed | Notes |
|---------|--------|
| `backend/routers/voice.py` | ~260 LOC |
| `backend/routers/subscriptions.py` | ~180 LOC |
| `frontend/app/dashboard/voice/page.tsx` | ~520 LOC |
| `scripts/simulate_complaints.py` | (prior run-b) → `scripts/seed_demo.py` |

**Not removed in this pass:** shadow-tickets UI, subscriptions UI, `@react-three/*`, campaign Celery tasks, duplicate AI router endpoints — see partial above.

---

## CI

**PR:** https://github.com/Saransh-Jajoo/AURA-CX/pull/3  
**Run:** https://github.com/Saransh-Jajoo/AURA-CX/actions/runs/49527504191  

| Job | Result |
|-----|--------|
| `backend-tests` | 62 passed (see job log) |
| `frontend` | lint + tsc + build |
| `playwright-smoke` | login page smoke (Next `start` via webServer) |

---

## Could not verify

- Production `localStorage` absence for JWT
- Full Playwright login→HITL→ticket without running API + Next in CI
- WebSocket tenant isolation (automated)
- Microsoft Presidio integration (evaluation only)
- Complete Step 8 dependency purge (Three.js still in `package.json`)

---

*End of Run C report.*