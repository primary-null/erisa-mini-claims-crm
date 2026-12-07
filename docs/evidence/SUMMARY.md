# Test evidence (counts only)

Captured locally. The health check used FastAPI's in-process test client and a migrated in-memory database.

| Check | Result |
|---|---|
| `npm run typecheck` (frontend, `tsc -b --noEmit`) | exit 0 |
| `npx vitest run` (frontend) | 25 files passed, 93 tests passed |
| `python -m pytest --collect-only -q` (backend) | 375 tests collected |
| `python -m pytest -q` (backend) | 375 passed |
| `GET /health` | `{"status":"ok","db_ok":true,"llm_configured":false,"schema_current":true}` |
| `GET /health/ready` | HTTP 200 |

`llm_configured` reports whether `LLM_BASE_URL` and `LLM_MODEL` are set.
