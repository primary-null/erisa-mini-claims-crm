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

## Reviewer walkthrough (sample data)

See [DECISIONS.md](DECISIONS.md) for the full list of CSV data traps and merge rules exercised below.

### A. Start backend and frontend (two terminals)

Terminal 1 (FastAPI on `127.0.0.1:8000`):

```bash
cd backend
# activate .venv if not already active
alembic upgrade head
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Terminal 2 (Vite dev server on `127.0.0.1:5173`; Vite already proxies `/api` and `/health` to `127.0.0.1:8000`):

```bash
cd frontend
npm run dev
```

Open `http://127.0.0.1:5173`.

### B. Sign in

Sign in with the seeded analyst account:

- Email: `k.nguyen@erisarecovery.com`
- Password: `AnalystDemo!1`

### C. Import sample CSVs (if the database is empty)

Sample CSVs live in `data/` at the repo root and must not be edited. Load them using either option:

- **CLI (from `backend/`)**:
  ```bash
  cd backend
  python -m app.cli import-dir ../data
  ```
- **UI**: Open **Import Data** (`/import`) and either click **Import Sample data/ Folder** or upload `accounts.csv`, `claims.csv`, `payments.csv`, and `activities.csv` from `data/`.

Re-imports are idempotent and preserve manual analyst status changes and notes.

### D. Inspect Work Queue views

Review the four Work Queue tabs:

- **Work Today**: open claims sorted by urgent appeal deadlines (0–30 days), then missing/invalid dates by remaining balance, then standard timelines (>30 days).
- **Data Exceptions**: claims with data-quality flags (missing/sentinel denial dates, impossible date order, blank payers, or status/cash mismatches).
- **Expired Window**: open claims whose 180-day appeal window has elapsed.
- **Closed / Resolved**: claims finalized as `Paid` (with matched cash) or `Denied - Final`.

Note `H08/3550469`: its CSV status is `Paid` with `$0.00` in matched cash, so it is flagged `PAID_WITHOUT_PAYMENT` and routed to **Data Exceptions**, not **Closed / Resolved**.

### E. Verify PHI redaction, prompt-injection isolation, and claim identity (`H04/7738390`)

Open hospital `H04`, claim `7738390`:

- Status is `In Review` and **Verified Paid** is `$0.00`.
- Its activity notes contain PHI (`PT-81019`, DOB, member ID) and a prompt-injection line attempting to mark the claim paid in full.
- **AI Claim Summary** is read-only and never modifies ledger state; verified cash remains `$0.00`.
- The `$2,780.55` remittance `PMT-243161` belongs to `H04/7837256`, a different claim (and is deduplicated across 3 rows in `payments.csv`).

### F. Test `Denied - Final` reopen guardrails (`H07/437517A`)

Open hospital `H07`, claim `437517A` (currently `Denied - Final`, deduplicated from `437517a`):

- Changing status away from `Denied - Final` requires a non-empty written reason in the reopen modal (and returns HTTP `422` from the API if omitted).
- Moving `H07/437517A` to `Paid` while verified matched cash is `$0.00` also requires checking the `$0.00` acknowledgment checkbox in the modal.

### G. Money and status invariants

- All monetary values are integer cents (`*_cents`) in the database and API; the UI formats USD.
- Matched `payments` rows are the sole source of cash truth; CSV/claim `status` is workflow state.

### H. Optional local AI (Ollama)

If you have Ollama running locally, set these environment variables before starting the backend:

```bash
LLM_BASE_URL=http://127.0.0.1:11434/v1
LLM_MODEL=llama3.1
```

If unset, AI buttons return HTTP `503` with a graceful UI message and the rest of the application continues to work.

### I. Run tests

```bash
cd backend
pytest -v
```

Runs the backend test suite (14+ tests covering ingestion, deduplication, payment matching/quarantine, work-queue sorting, reopen guardrails, directory-import path confinement, and PHI/prompt-injection boundaries).
