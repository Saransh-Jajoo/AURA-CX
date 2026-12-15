# Phase 1 Report B (`phase1/run-b`)

**Branch:** `phase1/run-b` (from `phase1/run-a`, not merged to `main`)  
**Tag:** `pre-cut`  
**Audit source:** `docs/AUDIT.md`

## Reproduce

```powershell
.\scripts\test-local.ps1
cd frontend && npm ci && npm run build && npm run lint
```

---

## Step 5 — LLM gateway (hardened)

**Status:** Complete for scoped call sites + tests below.

| Area | Implementation |
|------|----------------|
| Gateway | `backend/services/llm_gateway.py` — scrub → `generate_text` / `embed_with_gemini`; `LLMGatewayError` on total provider failure |
| India PII | `backend/services/scrubbing.py` |
| Mock policy | `ENVIRONMENT=development` **and** `USE_MOCK_DATA=true` only; `provider="mock"` in logs/results; no `GEMINI_API_KEY=="mock"` switch |
| Startup guard | `Settings.validate_llm_environment()` — production/staging rejects `USE_MOCK_DATA` and `GEMINI_API_KEY=mock` (`main.py` lifespan) |
| Import guard | `services/llm_import_guard.py` scans `git ls-files backend` (excludes tests/, alembic/, .venv); negative probe test |
| Embeddings metadata | `embedding_model` / `embedding_dimensions` on tickets + KB (`a1b2c3d4e5f6`); vector metadata; `VectorDimensionError` on mismatch |
| Re-index note | `services/embedding_meta.py` docstring + error message when dimensions differ |

**Test files:** `test_llm_gateway.py`, `test_llm_gateway_hardening.py` (matrix per call site, BYOK, fallback, logging caplog, mock policy, dimension guard).

**Call sites covered in scrub matrix:** `classify_ticket`, `classify_mention`, `generate_draft`, `gateway_generate` (ai draft + analytics), `embed_for_index` (knowledge).

---

## Verified test counts (local, foreground)

| Suite | Result |
|-------|--------|
| `.\scripts\test-local.ps1` | **42 passed**, 6 warnings, ~92s |
| `pytest tests/test_llm_gateway*.py tests/test_ai_service.py` | **22 passed**, ~16s |
| `npm ci` | success (540 packages) |
| `npm run build` | **SUCCESS** (~39s, Next.js static/dynamic routes listed) |
| `npm run lint` | **FAILED** — **38 problems (9 errors, 29 warnings)** |

### Frontend lint (real output summary)

9× `react-hooks/set-state-in-effect` errors: `compliance/page.tsx:60`, `integrations/page.tsx:343`, `team/page.tsx:43`, `voice/page.tsx:39`, and 5 more dashboard pages; 29 warnings (mostly `@typescript-eslint/no-unused-vars`, one `@next/next/no-page-custom-font`).

### Step 5 gaps (not verified in tests)

- **Ingest webhook path:** scrub matrix exercises `classify_ticket` only; no assertion that `IngestionEvent` / raw payload in DB keeps original PII while outbound LLM payload is scrubbed.
- **Knowledge upload HTTP:** covered via `embed_for_index`; full multipart upload route not separately matrix-tested.

---

## Other steps (summary)

| Step | Status |
|------|--------|
| 6 Dispatch / audit | Partial (worker, approve, e2e) |
| 7 Auth cookies | Implemented + `test_auth_cookies.py` |
| 8 Cut | Partial (`pre-cut` tag, dead scripts) |
| 9 Frontend CI | CI `continue-on-error` removed; build/lint not green |
| E2E | `test_e2e_hitl_pipeline.py` in full suite |

---

## CI (GitHub Actions)

**PR:** https://github.com/Saransh-Jajoo/AURA-CX/pull/2  
**Run (success):** https://github.com/Saransh-Jajoo/AURA-CX/actions/runs/49520386054  

| Job | Result | Duration |
|-----|--------|----------|
| `backend-tests` | ✓ | ~1m57s — **42 passed** (same as local) |
| `frontend-build` | ✓ | ~1m19s — `npm ci` + `npm run build` |

**Not in CI:** `npm run lint` (workflow has no lint step; local lint **9 errors, 29 warnings**).

---

## Alembic head

`a1b2c3d4e5f6` (embedding model metadata columns)

---

*End of Run B report.*