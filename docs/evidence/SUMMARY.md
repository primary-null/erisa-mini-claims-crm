# Test evidence (counts only)

Captured from a local clone-and-run. No host paths, cookies, or API keys.

| Check | Result |
|---|---|
| `npx tsc --noEmit` (frontend) | exit 0 |
| `npx vitest run` (frontend) | 20 files passed, 78 tests passed |
| `pytest --collect-only -q` (backend) | 144 tests collected |
| `pytest -q` (backend) | 144 passed |
| `GET /health` | `{"status":"ok","db_ok":true,"llm_configured":true}` |

`llm_configured` is true when `LLM_BASE_URL` and `LLM_MODEL` are set. It does not mean a completion was generated for this capture.
