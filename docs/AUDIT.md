# AURA-CX Repository Audit

**Audit performed:** 2025-12-15 (workspace date)  
**Method:** Read-only inspection of the current tree on `main`; safe shell/git/test commands only.  
**Source of truth:** This repository only.

**Dated claims (not evidence):** `docs/HANDOVER.md` — **NOT FOUND** in the repo. `docs/ENTERPRISE_DELIVERY_REPORT.md` — **NOT FOUND** (a similarly named file exists at repo root: `ENTERPRISE_DELIVERY_REPORT.md`, dated 2026-05-27 in its body). Those documents were not used as proof of implementation.

**Git (safe):**

```text
git status → On branch main, up to date with origin/main, working tree clean
git log -5 --oneline:
  3fb1dde feat: implement core backend services and routing for multi-platform social monitoring...
  9599614 feat: implement ingestion engine with webhook processing...
  550aa6e feat: enhance complaint classification and notification services
  dec0d9e Implement real-world Gmail integration (working); add .env to .gitignore
  e348fd4 feat: Implement dynamic platform API management in settings
```

`.env` / `backend/.env` — **not tracked** (`git ls-files` empty). **UNVERIFIED:** whether historical commits ever contained secrets; rotate any key ever committed locally.

---

## 1. Repo map (ACTIVE vs DEAD)

**Entry points**

| Entry | Path | Role |
|--------|------|------|
| HTTP API | `backend/main.py` → `app` (Uvicorn `main:app` in `backend/Dockerfile`) | FastAPI lifespan `init_db`, routers, `/health`, WebSocket `/ws/live-feed` |
| Workers | `backend/celery_app.py` → `celery_app` | Beat: `tasks.sla.scan_breaches`, `tasks.campaign.evaluate_triggers`, `tasks.social.poll_mentions` |
| Frontend | `frontend/package.json` scripts `dev` / `build` / `start` | Next.js App Router `frontend/app/` |
| Ad-hoc scripts | `scripts/*.ps1`, `scripts/*.sh`, `scripts/simulate_complaints.py`, `backend/debug_mentions.py` | **DEAD** relative to production runtime (manual/operator use only) |

### Backend routers (`backend/main.py` `include_router`)

All listed routers are **ACTIVE** (mounted on the FastAPI app).

| Module | Prefix (tags) | Notes |
|--------|----------------|--------|
| `routers/auth.py` | `/api/v1` | `login`, `refresh`, `logout`, password reset, `me`, `roles` |
| `routers/tenants.py` | `/api/v1` | Tenant listing/creation |
| `routers/integrations.py` | `/api/v1` | Integration sources CRUD, `check_polling_health` |
| `routers/ingestion.py` | `/api/v1` | Webhooks, dev ingest, email verification |
| `routers/tickets.py` | `/api/v1` | Ticket list, KPI, HITL, timeline, draft, approve, edit, lifecycle |
| `routers/profiles.py` | `/api/v1` | Golden profile list/detail |
| `routers/analytics.py` | `/api/v1` | Trends, clusters, SLA, agents, `get_ai_recommendations` |
| `routers/subscriptions.py` | `/api/v1` | Plans, usage, Stripe checkout |
| `routers/ai.py` | `/api/v1` | Standalone draft, RLHF, knowledge upsert |
| `routers/team.py` | `/api/v1` | Members, invites |
| `routers/knowledge.py` | `/api/v1` | KB CRUD, upload, gap **reads** |
| `routers/settings.py` | `/api/v1` | BYOI, platforms, polling connections |
| `routers/voice.py` | `/api/v1` | Call ingest/list (not on v1 email journey) |
| `routers/compliance.py` | `/api/v1` | Audit trail export |
| `routers/social_monitor.py` | `/api/v1` | Monitor configs, mentions, **promote** (alternate ticket path) |
| `routers/resolution.py` | `/api/v1` | Private threads, CSAT, public `resolve/{token}` |

### Backend services

| Module | Status | Reachability |
|--------|--------|----------------|
| `services/ai_service.py` | **ACTIVE** | `ingestion.process_webhook_payload`, `routers/tickets.py` (`draft`), `routers/ai.py`, `routers/knowledge.py` (`embed_text`) |
| `services/ai_providers.py` | **ACTIVE** | `ai_service.gemini_generate`, `generate_draft`, settings health |
| `services/vector_store.py` | **ACTIVE** | `ai_service.resolve_identity`, `retrieve_rag_context`, `knowledge` upsert |
| `services/scrubbing.py` | **ACTIVE** | `ingestion.process_webhook_payload` only (`scrub_text`) |
| `services/sla_engine.py` | **ACTIVE** | `ingestion.assign_sla`, `voice.ingest`, SLA status in analytics |
| `services/deduplication.py` | **ACTIVE** | `ingestion.ingest_webhook` |
| `services/encryption.py` | **ACTIVE** | `settings`, `platform_polling`, `notification`, `ai_providers.tenant_provider_configs` |
| `services/notification.py` | **ACTIVE** | `tickets._dispatch_email_resolution`, `resolution`, `ingestion` verification emails |
| `services/realtime.py` | **ACTIVE** | `main.websocket_endpoint`, ingest/tickets/resolution broadcasts |
| `services/clustering.py` | **ACTIVE** | `analytics.detect_clusters`, `shadow_tickets_from_clusters` |
| `services/complaint_classifier.py` | **ACTIVE** | `platform_polling._classify_safely` → `classify_mention` |
| `services/platform_polling.py` | **ACTIVE** | `celery_app.poll_social_mentions`, `settings` poll-now routes |
| `services/social_monitor.py` | **ACTIVE** | Imported by `platform_polling` (`poll_x_mentions`, `poll_email_inbox`, etc.) — **not** imported by `routers/social_monitor.py` |
| `services/language.py` | **DEAD** | No imports from routers, celery, or other services except self-references |
| `middleware/rate_limiter.py` | **ACTIVE** | `main.py` middleware stack |
| `middleware/security_headers.py` | **ACTIVE** | `main.py` |
| `config.py`, `database.py`, `security.py`, `models.py` | **ACTIVE** | Core |

### Celery tasks (`backend/celery_app.py`)

| Task name | Status | Notes |
|-----------|--------|--------|
| `tasks.sla.scan_breaches` | **ACTIVE** | Beat schedule 60s |
| `tasks.campaign.evaluate_triggers` | **ACTIVE** | Beat schedule 300s |
| `tasks.social.poll_mentions` | **ACTIVE** | Beat schedule `SOCIAL_MONITOR_POLL_INTERVAL` |
| `tasks.kb.reindex_document` | **DEAD** | Defined; **no** `.delay()` / `apply_async` anywhere in repo |
| `tasks.voice.process_transcript` | **DEAD** | Same |
| `tasks.dlq.handle_failed` | **DEAD** | Same |

### Models (`backend/models.py`)

All models are **ACTIVE** as schema definitions. **Writes never observed in app code** for: `KBGapLog` (only `SELECT` in `knowledge.py`), `CampaignTrigger` execution beyond status flip in Celery.

### Frontend pages (`frontend/app/`)

| Route | Status | Primary data source |
|-------|--------|---------------------|
| `/` (`page.tsx`) | **ACTIVE** | Auth redirect only |
| `/login` | **ACTIVE** | `useAuth().login` → `/api/v1/auth/login` |
| `/onboarding` | **ACTIVE** | `fetchOnboardingStatus` |
| `/resolve/[token]` | **ACTIVE** | Public resolution APIs |
| `/dashboard` | **ACTIVE** | `fetchTickets`, `fetchKPIs`, live WS, optional profile |
| `/dashboard/hitl` | **ACTIVE** | HITL queue + approve/edit APIs |
| `/dashboard/qa-review` | **ACTIVE** | `fetchHITLQueue`, RLHF |
| `/dashboard/knowledge` | **ACTIVE** | KB APIs |
| `/dashboard/profiles` | **ACTIVE** | Profile APIs; UI constant `DIMS` is cosmetic |
| `/dashboard/analytics` | **ACTIVE** | Analytics APIs; `Cluster3DScene` uses API cluster coords |
| `/dashboard/executive` | **ACTIVE** | KPI + trends APIs |
| `/dashboard/integrations` | **ACTIVE** | Integrations + platform connections APIs |
| `/dashboard/settings` | **ACTIVE** | Settings/BYOI/platform APIs |
| `/dashboard/team` | **ACTIVE** | Team APIs |
| `/dashboard/subscriptions` | **ACTIVE** | Plans/usage/checkout APIs |
| `/dashboard/compliance` | **ACTIVE** | Audit APIs |
| `/dashboard/admin` | **ACTIVE** | `/health` + `fetchTenants` |
| `/dashboard/voice` | **ACTIVE** (off v1 journey) | Voice APIs |
| `/dashboard/shadow-tickets` | **ACTIVE** (off v1 journey) | `fetchShadowTickets` |
| `dashboard/layout.tsx` | **ACTIVE** | `PipelineTracker` — **local UI state only**, not API-driven |

### Shared frontend lib

| Module | Status |
|--------|--------|
| `frontend/lib/api.ts` | **ACTIVE** — central HTTP client |
| `frontend/lib/websocket.ts`, `live-feed-store.ts` | **ACTIVE** on dashboard |
| `frontend/lib/auth-context.tsx` | **ACTIVE** |
| `frontend/middleware.ts` | **ACTIVE** route guard |

### Unused / dead symbols

| Symbol | Location | Note |
|--------|----------|------|
| `verify_webhook_source` | `routers/integrations.py` | Imported in `ingestion.py` but **never called** |
| `require_scopes` | `security.py` | **Never used** on routes |
| `integrations.py` import of `verify_webhook_source` | `ingestion.py:18` | Dead import |

---

## 2. Feature matrix

Legend: **Impl** = wired and persists real data when configured; **Partial** = gaps/mocks; **Mocked** = `USE_MOCK_DATA` or heuristic substitutes; **Broken** = fails under stated conditions; **Absent** = not in code.

| Capability | Status | `USE_MOCK_DATA` impact | Evidence |
|------------|--------|-------------------------|----------|
| Web/email/web_form intake | **Partial** | Hides LLM classify/draft failure | `ingestion.ingest_webhook` → `process_webhook_payload` |
| PII redaction at intake | **Partial** (regex) | No change | `scrubbing.scrub_text` in `process_webhook_payload` |
| Classification | **Mocked** when `USE_MOCK_DATA` or no provider keys | **Yes** — keyword rules, fake confidence | `ai_service.classify_ticket` lines 94–151 |
| Embeddings | **Mocked** without Gemini / `"mock"` key | **Yes** — deterministic random 768-d | `ai_service.embed_text` lines 77–81 |
| Identity resolution | **Partial** | Mock embeddings → meaningless cosine match | `ai_service.resolve_identity`, `ingestion._get_or_create_profile` |
| RAG retrieval | **Partial** | Works only if KB embedded with real vectors | `ai_service.retrieve_rag_context`, `vector_store.query_vectors` |
| Draft generation | **Mocked** when `USE_MOCK_DATA` or no providers | **Yes** — template draft | `ai_service.generate_draft` lines 254–276 |
| HITL approve → send | **Partial** | Dev SMTP skip returns “success” | `tickets.approve_ticket`, `_dispatch_email_resolution` |
| Audit trail (compliance) | **Partial** | N/A | `TicketTimelineEvent` on HITL; **no** `AuditEvent` on approve in `tickets.py` |
| Omnichannel X/Reddit/WhatsApp | **Partial / Absent** outbound | N/A | Ingest via webhook/poll; approve does not post back to X |
| Social mention promote | **Broken** for v1 pipeline | Bypasses scrub/classify/RAG/draft | `social_monitor.promote_to_ticket` |
| KB gap detection | **Absent** (writes) | N/A | `KBGapLog` model only; no `session.add(KBGapLog)` |
| Alembic migrations | **Absent** | N/A | No `alembic/` directory |
| LangChain / LlamaIndex | **Absent** | N/A | No matches in repo |
| Hybrid keyword + vector RAG | **Absent** | N/A | Semantic-only `query_vectors` |
| Multilingual pipeline | **Absent** (wired) | N/A | `language.py` **DEAD** |
| Stripe billing lifecycle | **Partial** | N/A | Checkout only `subscriptions.create_checkout_session` |
| Voice agent / Twilio inbound | **Absent** | N/A | `voice.ingest` manual API only |
| CI backend tests | **Broken** as configured | N/A | See §7 |

---

## 3. Lifecycle trace (v1: email or `web_form` → dispatch)

**Path:** Signed webhook (production) or JWT dev ingest → HITL approve → email dispatch.

| Step | File | Function | Sync? | Mock / break |
|------|------|----------|-------|----------------|
| 1. HTTP intake | `routers/ingestion.py` | `ingest_webhook` | Sync request | `tenant_id` from **URL path** (unauthenticated except HMAC) |
| 2. Signature | `security.py` | `verify_webhook_signature` | Sync | Fails closed if secret/signature missing |
| 3. Dedup | `services/deduplication.py` | `DeduplicationService.check_and_mark_processed` | Sync Redis | **Fail-open** on Redis error (treats as new) |
| 4. Source gate | `ingestion.py` | `process_webhook_payload` + `_source_matches` | Sync | 403 if no `IntegrationSource` match |
| 5. PII scrub | `services/scrubbing.py` | `scrub_text` | Sync | Regex only; not all LLM paths use output |
| 6. Classify | `services/ai_service.py` | `classify_ticket` | Sync HTTP | **Mocked** if `USE_MOCK_DATA` or no keys; else `gemini_generate` → `ai_providers.generate_text` |
| 7. Embed | `ai_service.py` | `embed_text` | Sync HTTP | **Mock** vectors without Gemini |
| 8. Profile | `ingestion.py` | `_get_or_create_profile` | Sync DB + vector | Email exact match; else `resolve_identity` (threshold `settings.COSINE_THRESHOLD` 0.92) |
| 9. Vector upsert | `ai_service.py` | `upsert_identity_vector` | Sync | Tenant namespace `tenant_id:identities` |
| 10. Persist ticket | `ingestion.py` | `process_webhook_payload` | Sync | `models.Ticket` |
| 11. SLA | `services/sla_engine.py` | `assign_sla` | Sync | |
| 12. Draft + RAG | `ai_service.py` | `generate_draft` | Sync | **Mock** or LLM; `retrieve_rag_context` → `ticket.rag_sources` |
| 13. Commit + WS | `ingestion.py` / `realtime.py` | `manager.broadcast` | Sync | In-process WebSocket only |
| 14. Agent queue | `frontend` → `routers/tickets.py` | `get_hitl` (route `GET /tickets/hitl`) | — | Real DB |
| 15. Approve | `tickets.py` | `approve_ticket` | Sync | Sets `status=resolved` immediately |
| 16. Dispatch | `tickets.py` | `_dispatch_email_resolution` → `notification.send_private_channel_message` | Sync SMTP | **No-op “success”** in dev without SMTP (`notification._send_email` lines 74–78) |
| 17. Timeline | `tickets.py` | `_record_timeline` | Sync | `event_type=hitl.approved`; **not** `AuditEvent` |

**Alternate path (not v1-complete):** `routers/social_monitor.py` `promote_to_ticket` creates `Ticket` **without** `scrub_text`, `classify_ticket`, `embed_text`, `generate_draft`, or SLA assignment — **breaks** the advertised pipeline.

**Polling path:** `celery_app.poll_social_mentions` → `platform_polling.poll_due_platform_connections` → may call `process_webhook_payload` via `_promote_mention_to_ticket` (full pipeline) when auto-promoted — **UNVERIFIED** without runtime; promotion logic is in `platform_polling.py` `_promote_mention_to_ticket`.

---

## 4. Tenant isolation

### Query paths and tenant filtering

| Path | Tenant enforcement | Critical gaps |
|------|-------------------|---------------|
| Authenticated API routes | `security.assert_tenant(user, tenant_id)` + `Ticket.tenant_id` / model `tenant_id` filters | `super_admin` may pass `tenant_id` query/body to scope another tenant (`security.assert_tenant` lines 209–216) — by design |
| `security.get_current_user` | `set_tenant_context(session, user.tenant_id)` for RLS GUC | RLS policies in `scripts/enable_rls.sql` **not** applied by app bootstrap |
| `POST /webhooks/{tenant_id}/{channel}` | DB queries use path `tenant_id`; integration sources filtered by that id | **Unauthenticated**; tenant from **client-controlled path**; protection = global HMAC + integration match |
| WebSocket `/ws/live-feed` | JWT `tenant` claim vs `User.tenant_id`; snapshot `Ticket.tenant_id == tenant_id` | No cross-tenant WS without token forgery |
| Vector `query_vectors` / `upsert_vector` | `vector_store.tenant_namespace(tenant_id, bucket)` | Pinecone namespace / Chroma `where.namespace` |
| `platform_polling` | `PlatformAPIConnection.tenant_id`, `process_webhook_payload(..., tenant_id=connection.tenant_id)` | **Env IMAP** grafted onto `BOOTSTRAP_TENANT_ID` only (`platform_polling.py` ~324–355) — other tenants cannot use env mailbox |
| `social_monitor` CRUD | `assert_tenant` on configs/mentions | `promote_to_ticket` uses `mention.tenant_id` after load — OK |
| Rate limiting | JWT `tenant` in production; webhook path segment; dev `x-tenant-id` header | **Not a security boundary** |
| Celery `scan_sla_breaches` | **None** — `select(Ticket)` all tenants | **CRITICAL** cross-tenant scan/update |
| Celery `evaluate_campaign_triggers` | **None** — all `CampaignTrigger` pending | **CRITICAL** |
| Celery `poll_social_mentions` | Per-connection `tenant_id` in polling code | OK at connection level |
| KB reindex / voice tasks | Filter by `tenant_id` arg | Tasks **DEAD** (never enqueued) |

### Client-controlled `tenant_id` inputs

| Source | Location | Who can set |
|--------|----------|-------------|
| URL path | `ingestion.ingest_webhook(tenant_id, ...)` | Any caller with valid **global** `WEBHOOK_SIGNING_SECRET` |
| URL path | `integrations.check_polling_health(tenant_id, ...)` | Authenticated user; `assert_tenant` |
| Query/body optional | Most routers: `tenant_id: str \| None = None` | JWT user; **`super_admin`** may override |
| Body | `ai.DraftRequest.tenant_id`, `RLHFRequest.tenant_id`, `KnowledgeDocumentIn.tenant_id` | Same |
| Dev header | `RateLimiterMiddleware` `x-tenant-id` | Non-production only |

**Cross-tenant gap (critical):** Celery SLA scanner updates `sla_breached` across **all** tenants without scoping (`celery_app.scan_sla_breaches`).

---

## 5. Auth and security

### Token storage

- **Backend:** JWT access (`security.create_access_token`) + refresh stored as hash in `RefreshTokenSession` (`routers/auth.py` `_issue_refresh_session`).
- **Frontend:** `frontend/lib/api.ts` — `localStorage` `aura_token`, `aura_refresh_token`, `aura_user`; cookie `aura_token` for middleware (not HttpOnly).
- **WebSocket:** Query param `token` (`main.websocket_endpoint`).

### RBAC gaps

- Enforcement: `security.require_roles` on routes; role metadata in `security.ROLES` / `ROLE_SCOPES`.
- **Gap:** `require_scopes` defined but **unused** — permissions in `ROLES[].permissions` are not enforced.
- **Frontend-only RBAC:** `frontend/middleware.ts` `ROLE_ROUTES` — bypass if middleware `SECRET_KEY` unset (allows through line 72).

### Secrets

- Tenant BYOK: Fernet via `services/encryption.py`, fields on `models.TenantConfig`.
- **Env-level credentials shared across tenants:** `settings.X_BEARER_TOKEN`, `IMAP_*`, `THREADS_ACCESS_TOKEN`, `GEMINI_API_KEY`, etc., used as fallbacks in `social_monitor.poll_x_mentions`, `poll_email_inbox`, `platform_polling` env bootstrap — **one mailbox/token can feed `BOOTSTRAP_TENANT_ID` only** but still violates strict per-tenant isolation expectations.
- **Demo users:** `database.init_db` seeds/resets passwords with hardcoded `DEMO_LOGIN_PASSWORD = "AuraBank@2026"` for `DEMO_USERS` — known creds in any env that runs `init_db`.
- **Webhook:** Single `WEBHOOK_SIGNING_SECRET` for all tenants (`ingestion.ingest_webhook`).

### Logging

- Ingest errors truncated into `event_metadata` (500 chars) — may include exception text; **UNVERIFIED** log redaction in production logging config (none in repo).

### Uploads

- `knowledge.upload_document`: extension allow-list, 8MB max, text extraction — **no** AV, magic-byte validation, or async scan (`routers/knowledge.py`).

### PII redaction vs external LLM calls

| Call site | `scrub_text` before LLM? | Notes |
|-----------|-------------------------|--------|
| `process_webhook_payload` → `classify_ticket` | **Yes** (on `raw_content`) | Stored ticket message is scrubbed |
| `classify_ticket` / `generate_draft` prompts | **Partial** | `ai_service._sanitize_user_input` — prompt-injection patterns only, **not** PII |
| `embed_text` | **Partial** | `_sanitize_user_input` on text, not PII-specific |
| `complaint_classifier.classify_mention` | **No** | Raw `content` in Gemini prompt (`platform_polling._classify_safely`) |
| `routers/ai.create_ai_draft` | **No** | `req.message` straight into `generate_draft` |
| `knowledge` create/upload embed | **No** | Full body/title to `embed_text` |
| `analytics.get_ai_recommendations` | N/A (aggregates) | Uses `google.generativeai` — **not** in `requirements.txt` |

**Conclusion:** PII redaction does **not** run before **every** external LLM call.

---

## 6. AI/ML reality

### Models actually invoked (when configured)

| Use case | Implementation | Provider selection |
|----------|----------------|-------------------|
| Ticket classification (ingest) | `ai_service.classify_ticket` → `gemini_generate` → `ai_providers.generate_text` | `AI_PROVIDER` + `AI_FALLBACK_ORDER` + tenant `TenantConfig` via ingest draft path |
| Social mention classification | `complaint_classifier.classify_mention` | **Gemini HTTP only** (direct `httpx`, not `generate_text` fallback) |
| Embeddings | `ai_service.embed_text` | **Gemini embedding API only** (or mock) — tenant BYOK **not** applied |
| Draft + JSON | `ai_service.generate_draft` | `generate_text` with tenant `tenant_provider_configs` |
| Recommendations | `analytics.get_ai_recommendations` | `google.generativeai.GenerativeModel` — dependency **Absent** from `requirements.txt` |
| Provider dispatch | `ai_providers._dispatch` | gemini, anthropic, ollama, openai-compatible (openai/mistral/openrouter/self_hosted) |

### Classification: real vs mocked

- **Mocked:** `settings.USE_MOCK_DATA` **or** no provider env keys → heuristic intents (`classify_ticket` lines 94–151).
- **Real:** JSON from LLM when keys present.

### Identity matching

- Embeddings: `embed_text` (Gemini or mock).
- Search: `vector_store.query_vectors` with cosine in local fallback (`_cosine_similarity`); Pinecone/Chroma return scores.
- Decision: `ai_service.resolve_identity` — `matched` if top score ≥ `settings.COSINE_THRESHOLD` (0.92).
- Persistence: `upsert_identity_vector`; profile `identity_vectors` stores only **first 8** dims preview (`ingestion._get_or_create_profile`).

### RAG

- Retrieval: `retrieve_rag_context` — vector top-k, score filter > 0.55.
- Sources on ticket: `generate_draft` returns `rag_sources` with `id`, `score`, `title`, `source_uri`, `body` → persisted `Ticket.rag_sources`.

### Fallbacks

- `ai_providers.generate_text` — loops providers with retries (`_generate_with_retries`).
- `classify_mention` — on failure returns non-complaint dict; `platform_polling._banking_complaint_fallback` may override.
- `get_ai_recommendations` — rule-based fallback if Gemini/import fails.

---

## 7. Tests and runtime

### Commands run (this audit)

**1) Pytest — default / CI-like (`DATABASE_URL` only):**

```text
cd backend && python -m pytest -q --collect-only
```

**Result:** ERROR — `Settings` validation: `Missing required production security settings: SECRET_KEY` (`config.py` `validate_production_security`); `test_security_contracts.py` → `ModuleNotFoundError: No module named 'jose'` on host without `pip install -r requirements.txt`.

**2) Pytest — development env (explicit vars), ignore security tests:**

```text
ENVIRONMENT=development USE_MOCK_DATA=true SECRET_KEY=... WEBHOOK_SIGNING_SECRET=... ENCRYPTION_KEY=... REDIS_PASSWORD=... DATABASE_URL=...
cd backend && python -m pytest -q --ignore=tests/test_security_contracts.py
```

**Result:** `3 passed in 0.38s` — `tests/test_ai_service.py` only.

**3) Pytest — full suite with development env:**

```text
Same env; python -m pytest -q
```

**Result:** ERROR — `jose` missing on system Python (**UNVERIFIED** in CI after `pip install -r backend/requirements.txt`**).

**4) Frontend:**

```text
cd frontend && npm run lint / npm run build
```

**Result:** `SKIP: node_modules absent — npm ci not run`

**5) Git:** status + log (clean `main`).

### What tests cover / miss

| File | Covers | Misses |
|------|--------|--------|
| `test_ai_service.py` | Mock embed length; mock classify intent; mock draft shape | Real APIs, ingest, tenant isolation, RAG, webhooks |
| `test_security_contracts.py` | Roles registered; password hash; JWT claims | Routes, webhooks, Celery, RLS |

**CI (`.github/workflows/ci.yml`):** Sets only `DATABASE_URL` for pytest — **expected to fail** settings validation unless `.env` present on runner (should not be). Frontend job runs `npm ci` + build — **UNVERIFIED** pass; repo has `frontend/tsc_errors.txt` suggesting TS failures.

---

## 8. Frontend: real API vs static UI

| Screen | Real API | Static / decorative |
|--------|----------|---------------------|
| Login / auth | Yes — `auth-context` + `/api/v1/auth/*` | — |
| Dashboard Kanban / HITL slide-over | Yes — tickets, KPIs, WS, profile | Comments reference “mockup” layout only |
| HITL / QA | Yes | — |
| Knowledge | Yes | — |
| Profiles | Yes — `fetchProfiles` / `fetchProfile` | `DIMS` array labels in `profiles/page.tsx` (cosmetic radar) |
| Analytics | Yes | `COLORS`, tab config; 3D cluster view uses API `x,y,z` from backend clustering |
| Executive | Yes | — |
| Integrations / Settings | Yes | `PLATFORM_TEMPLATES` / `SERVICE_CONFIG` are form templates |
| Team / Compliance / Subscriptions | Yes | — |
| Admin | Yes — `/health`, tenants | Pipeline stage labels from health JSON |
| Voice / Shadow tickets | Yes (off v1) | — |
| Layout `PipelineTracker` | **No** | Local `pipelineStage` state only |
| Onboarding | Partial | `STEPS` constant + API status |
| Resolve token page | Yes | — |

No frontend page was found using entirely hardcoded ticket lists; failures generally `catch` → empty state.

---

## 9. Delete list (not required for v1: email/web_form → redaction → classify → retrieve → draft → HITL → send → audit)

**Suggested removals or deferral** (evaluate product before deleting):

| Item | Rationale |
|------|-----------|
| `backend/services/language.py` | **DEAD** — not wired |
| `backend/debug_mentions.py` | Operator debug only |
| `scripts/simulate_complaints.py` | Out-of-band |
| `routers/voice.py` + `frontend/app/dashboard/voice` | Not in v1 telephony path |
| `celery_app.process_voice_transcript`, `reindex_kb_document`, `handle_failed_task` | Never enqueued |
| `CampaignTrigger` Celery evaluator / campaign models UI | Shallow auto-approve only |
| `routers/subscriptions.py` + subscriptions UI | Not needed for core HITL MVP |
| `analytics.get_ai_recommendations` + `google.generativeai` path | Extra dependency not declared; rule fallback sufficient |
| `frontend/components/cluster-3d.tsx` + Three.js deps | Optional viz |
| Social monitor **promote** shortcut (`promote_to_ticket`) **or** fix to call `process_webhook_payload` | Breaks v1 pipeline |
| `routers/ai.py` duplicate KB/draft endpoints | Overlap with `knowledge` / `tickets` |
| `integrations.verify_webhook_source` + dead import | Unused |
| `security.require_scopes` | Unused until enforced |
| `.embedder/` (encrypted bootstrap) | **UNVERIFIED** purpose; not referenced in Python entry points |
| Env-global IMAP/X bootstrap in `platform_polling.bootstrap_env_imap_connections` | Cross-tenant config smell for v1 |

**Keep for v1:** `ingestion`, `tickets`, `knowledge`, `scrubbing`, `ai_service`, `vector_store`, `notification`, `compliance`, core `auth`, `integrations` (source matching), `profiles` (optional), `realtime`, `deduplication`.

---

## 10. Phase 1 task list (ordered, with acceptance tests)

1. **Fix CI and test bootstrap**  
   - Files: `.github/workflows/ci.yml`, `backend/tests/conftest.py`, `config.py`  
   - Set `ENVIRONMENT=development` (or test profile) + dummy secrets in CI job env.  
   - **Acceptance:** `pip install -r backend/requirements.txt && cd backend && pytest -q` exits 0 on clean checkout.

2. **Alembic baseline**  
   - Files: new `backend/alembic/`, stop adding columns only in `database.init_db`.  
   - **Acceptance:** Empty Postgres → `alembic upgrade head` → API starts; schema matches `models.py`.

3. **RLS enforced in runtime**  
   - Files: `scripts/enable_rls.sql`, `database.init_db` or deploy docs, ensure `set_tenant_context` on all DB sessions including Celery.  
   - **Acceptance:** Integration test — tenant A token cannot `SELECT` tenant B ticket when RLS enabled.

4. **Cookie-based auth (HttpOnly)**  
   - Files: `routers/auth.py`, `frontend/lib/api.ts`, `frontend/middleware.ts`  
   - **Acceptance:** No `aura_token` in `localStorage` in production build; login + refresh + WS still work.

5. **Tenant isolation tests**  
   - Files: new `backend/tests/test_tenant_isolation.py`  
   - Cover: ticket list, webhook ingest scoping, vector namespace, Celery SLA job **after** fix tenant filter.  
   - **Acceptance:** Negative tests for cross-tenant IDs fail with 403/404.

6. **Celery SLA / campaign tenant scoping**  
   - Files: `celery_app.py`  
   - **Acceptance:** Scanner SQL includes `tenant_id` partition or per-tenant worker context; test with two tenants.

7. **Unify ticket creation paths**  
   - Files: `social_monitor.promote_to_ticket` → delegate to `process_webhook_payload` or deprecate.  
   - **Acceptance:** Promoted mention has `pii_report`, `ai_draft`, `embedding`, SLA fields populated.

8. **PII before all LLM calls**  
   - Files: `complaint_classifier.py`, `routers/ai.py`, `knowledge.py`  
   - **Acceptance:** Unit test asserts `scrub_text` called before outbound provider mock.

9. **HITL audit completeness**  
   - Files: `tickets.approve_ticket`, `edit_ticket`  
   - **Acceptance:** `AuditEvent` rows written with `action` hitl.* and tenant_id.

10. **Frontend CI**  
    - Files: fix `frontend/tsc_errors.txt` issues  
    - **Acceptance:** `npm ci && npm run build` in CI succeeds.

---

## Appendix: reference documents (claims only)

- Root `ENTERPRISE_DELIVERY_REPORT.md` (2026-05-27): asserted “7 backend tests passed”, partial frontend build — **superseded by §7** where results differ.
- `docs/HANDOVER.md`: **missing** — content **UNVERIFIED**.

---

*End of audit. No code changes were made except creating this file. Awaiting approval before Phase 1 implementation.*