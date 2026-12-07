# ERISA Recovery Mini Claims CRM

FastAPI + SQLite + React CRM for tracking denied/underpaid healthcare claims, reconciling payer remittances, managing analyst follow-up workflows, and generating read-only PHI-scrubbed AI summaries.

See [DECISIONS.md](DECISIONS.md) for the full CSV data audit, merge policy, and architectural notes, and [API_CONTRACT.md](API_CONTRACT.md) for the shared API contract.

## Quickstart (Backend from Empty DB)

```bash
cd backend
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"

# Initialize SQLite schema via Alembic
alembic upgrade head

# Import sample CSVs from ../data/ (also seeds demo users idempotently)
python -m app.cli import-dir ../data

# Start API server on http://127.0.0.1:8000
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### Demo Credentials (Seeded)
- **Analyst**: `k.nguyen@erisarecovery.com` / `AnalystDemo!1`
- **Analyst**: `m.chen@erisarecovery.com` / `AnalystDemo!1`
- **Admin**: `admin@erisarecovery.com` / `AdminDemo!1`

### Environment Variables
Copy `.env.example` (or `backend/.env.example`) to `.env` if customizing settings:
- `DATABASE_URL` (default `sqlite:///./erisa_crm.db`)
- `JWT_SECRET_KEY`
- `LLM_BASE_URL` (e.g. `http://localhost:11434/v1` for Ollama)
- `LLM_MODEL` (e.g. `llama3.1`)
- `LLM_API_KEY` (never returned by `/health` or any API endpoint)

### Frontend (second terminal)

```bash
cd frontend
npm install
npm run dev
```

Open http://127.0.0.1:5173. Vite proxies `/api` and `/health` to the FastAPI process above. Sign-in uses an HttpOnly `SameSite=Lax` cookie (`credentials: 'include'`); the JWT is never stored in `localStorage`.

### Frontend / Vite Proxy Note
If you change ports, keep the proxy (or `VITE_API_BASE_URL`) pointed at the FastAPI host so cookies still flow on the same browser origin.

## Running Tests

```bash
cd backend
pytest -v
```
