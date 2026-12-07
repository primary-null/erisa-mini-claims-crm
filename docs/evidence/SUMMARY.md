# Test evidence (counts only)

Captured from a local clone-and-run. No host paths, cookies, or API keys.

| Check | Result |
|---|---|
| `npm run typecheck` (frontend, `tsc -b --noEmit`) | exit 0 |
| `npx vitest run` (frontend) | 23 files passed, 82 tests passed |
| `pytest --collect-only -q` (backend) | 282 tests collected |
| `pytest -q` (backend) | 282 passed |
| `GET /health` | `{"status":"ok","db_ok":true,"llm_configured":true}` |

`llm_configured` is true when `LLM_BASE_URL` and `LLM_MODEL` are set. It does not mean a completion was generated for this capture.
