# ERISA Recovery Mini Claims CRM

[![CI](https://github.com/primary-null/erisa-mini-claims-crm/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/primary-null/erisa-mini-claims-crm/actions/workflows/ci.yml)

A claims desk for denied and underpaid hospital accounts: integer-cent ledger, work-queue views, CSV import traps, and optional PHI-scrubbed local AI.

See [DECISIONS.md](DECISIONS.md) for the sample CSV audit and merge rules, and [API_CONTRACT.md](API_CONTRACT.md) for the HTTP contract.

## Features

- **Work queue** — Work Today, Data Exceptions, Expired Window, Closed / Resolved. Closed is `Denied - Final` or `Paid` with matched cash and `$0.00` remaining.
- **Cash is remittance** — Verified paid comes only from matched `payments` rows, not from claim status or call notes.
- **Import traps** — Composite claim identity, sentinel dates, unmatched remittances held on Import until an analyst attaches them. Details in [DECISIONS.md](DECISIONS.md).
- **Reopen guardrails** — Leaving `Denied - Final` requires a written reason; marking `Paid` at `$0.00` cash needs an extra acknowledgment.
- **Dashboard** — Period filter (for example **Nov 2026**), hospital/payer breakdowns, **Quarantined** KPI for unmatched cash.
- **Optional AI** — Read-only summaries from allowlisted ledger facts. Activity-note text is not sent to the model.
- **Auth** — HttpOnly `SameSite=Lax` cookie JWT. Communications default to an offline stub (`COMMS_PROVIDER=stub`).

<p>
<img src="docs/screenshots/01-login.png" alt="Sign-in with seeded demo accounts" width="48%" />
<img src="docs/screenshots/02-work-today.png" alt="Work Today queue" width="48%" />
</p>
<p>
<img src="docs/screenshots/03-data-exceptions.png" alt="Data Exceptions including Paid with $0 cash" width="48%" />
<img src="docs/screenshots/04-claim-detail.png" alt="Claim detail cash bar on H08/3550469" width="48%" />
</p>
<p>
<img src="docs/screenshots/05-reopen-modal.png" alt="Reopen Denied-Final reason modal (dark mode)" width="48%" />
<img src="docs/screenshots/07-dashboard-nov-2026.png" alt="Recovery dashboard filtered to Nov 2026 (dark mode)" width="48%" />
</p>
<p>
<img src="docs/screenshots/06-dashboard-all.png" alt="Recovery dashboard all months" width="48%" />
<img src="docs/screenshots/08-import-unmatched.png" alt="Unmatched remittance PMT-243142 on Import" width="48%" />
</p>
<p>
<img src="docs/screenshots/12-guided-tour.png" alt="Guided tour spotlighting the queue summary" width="48%" />
<img src="docs/screenshots/13-help-tip.png" alt="Help tip on the Work Queue with the live claim count" width="48%" />
</p>

More captures (command palette, dark Work Today): [docs/screenshots](docs/screenshots/). Test counts: [docs/evidence](docs/evidence/SUMMARY.md).

## Stack

FastAPI, SQLAlchemy, Alembic, SQLite WAL, integer cents. React, Vite, TypeScript, TanStack Query. pytest and Vitest. Optional AI through any OpenAI-compatible Chat Completions server (`LLM_TIMEOUT_SECONDS=120`). Cookie session, not `localStorage` tokens.

## Beyond the brief

Optional extras on top of the required workflow. A fresh install works without configuring any of them.

- **AI model management for admins.** Admins pick the shared model from whatever the configured server lists, and can give an individual analyst a different one (Admin → AI model access). Nobody has an assignment by default; everyone uses `LLM_MODEL`.
- **Hosted zero-data-retention AI.** A second OpenAI-compatible endpoint (`LLM_ZDR_*`) for teams without a local GPU. Off unless all three variables are set, and HTTPS only.
- **Reach the payer from a claim.** Click-to-call and SMS behind a small provider interface. The default `stub` provider makes no network calls and only logs the Call or Chat activity; Twilio is opt-in with `COMMS_PROVIDER=twilio`.
- **Analyst shortcuts.** A command palette (`Ctrl/Cmd+K`) and `g` shortcuts, pinned claims, an optional split view (two pages side by side, off by default), and idle sign-out after 30 minutes that returns you to the same page without keeping notes or patient names in the browser.
- **In-app guide.** On first sign-in the desk offers a two-minute guided tour; take it, postpone it to the next sign-in, or skip it. Each page opens one tip the first time you visit, and `?` icons explain the rest on demand. The **Help** menu replays the tour, reopens the page's tip and lists tips & tricks. Progress is saved per user, so it follows you to another browser.

## How it was built

I owned the product rules: cash is remittance, claims are `(hospital, claim number)`, CSV traps stay in the ledger, `Denied - Final` does not reopen without a written reason, and call-note text never goes to a model. I reviewed the desk in the browser and gated what ships. Models drafted and iterated under that direction; they did not get to redefine the invariants.

Work was split by job:

- **Grok** — architecture, contracts, and review
- **Claude** — backend (importer, integer-cent ledger, auth, API)
- **GPT** — analyst desk (queue, claim workspace, keyboard)
- **Gemini** (via Antigravity) — tightly scoped tasks from written briefs

The desk also **uses** AI: any OpenAI-compatible Chat Completions server (for example, a local Ollama or LM Studio server) for read-only claim and dashboard briefs. Prompts are allowlisted ledger facts. Identifiers, exact calendar dates, and activity notes stay on the machine.

## Quickstart (Backend from Empty DB)

Requires Python 3.12+ and Node.js 22.12+ (tested on Node 24).

Create and activate the virtual environment for your shell:

```bash
# macOS / Linux
cd backend
python3 -m venv .venv
source .venv/bin/activate
```

```powershell
# Windows PowerShell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Then, with the venv active (`python` now points at it on every platform):

```bash
pip install -e ".[dev]"

# Initialize SQLite schema via Alembic
alembic upgrade head

# Import sample CSVs from ../data/ and create the demo accounts
python -m app.cli import-dir ../data --with-demo-users

# Start API server on http://127.0.0.1:8000
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

A plain `python -m app.cli import-dir <dir>` (no flag) imports files only and never creates
accounts, so routine weekly imports cannot add the publicly documented demo logins.
`python -m app.cli seed-demo-users` creates the demo accounts on their own (idempotent).

### Demo Credentials (Seeded)
The API does not create accounts at startup and has no public sign-up. These three
accounts exist after `python -m app.cli import-dir ../data --with-demo-users` or `python -m app.cli seed-demo-users`.
Sign-in is limited to 5 failed attempts per email and address per 15 minutes (then HTTP 429).

- **Analyst**: `k.nguyen@erisarecovery.com` / `AnalystDemo!1`
- **Analyst**: `m.chen@erisarecovery.com` / `AnalystDemo!1`
- **Admin**: `admin@erisarecovery.com` / `AdminDemo!1`

### Environment Variables
Copy `.env.example` (or `backend/.env.example`) to `.env` if customizing settings:
- `DATABASE_URL` (default `sqlite:///./erisa_crm.db`)
- `LOG_LEVEL` (default `INFO`, controls application logs including request IDs, access timing, and import and model call outcomes)
- `JWT_SECRET_KEY` (leave blank for local demo: the API generates a random per-process key and logs a warning, so sessions reset on restart. Set your own with `python -c "import secrets; print(secrets.token_urlsafe(48))"` to keep sessions across restarts)
- `BUSINESS_TZ` (default `America/Chicago`; the zone that decides "today" and whether an appeal deadline has passed)
- `LLM_BASE_URL` (e.g. `http://localhost:11434/v1` for Ollama)
- `LLM_MODEL` is the name of any model your OpenAI-compatible Chat Completions server serves. For example, run `ollama pull llama3.1` before using `LLM_MODEL=llama3.1` with Ollama.
- `LLM_API_KEY` (never returned by `/health` or any API endpoint)
- `LLM_TIMEOUT_SECONDS=120` (cold local models can take ~90s; a 15s timeout will HTTP 503)

### Frontend (second terminal)

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173 (Vite typically binds `localhost`, not `127.0.0.1`). Vite proxies `/api` and `/health` to the FastAPI process above. Sign-in uses an HttpOnly `SameSite=Lax` cookie (`credentials: 'include'`); the JWT is never stored in `localStorage`.

`GET /health` returns HTTP 200 with database connectivity, migration status (`schema_current`), and whether a local model is configured. Use `GET /health/ready` to check whether the database is reachable and at the Alembic head. It returns HTTP 503 until both checks pass.

### Frontend / Vite Proxy Note
If you change ports, edit the `/api` and `/health` proxy targets in `frontend/vite.config.ts` to the new FastAPI address and keep using the Vite URL in the browser. The proxy keeps the API on the same origin as the page, so the sign-in cookie flows without CORS. Leave `VITE_API_BASE_URL` unset for local runs.

## Running Tests

```bash
cd backend
pytest -v
```

The suite uses throwaway databases and points `DATABASE_URL` at a scratch path that it
asserts is never created, so running it does not touch your `erisa_crm.db`.

```bash
cd frontend
npm test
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

Terminal 2 (Vite dev server; open http://localhost:5173 — Vite binds localhost / [::1], not 127.0.0.1. Vite already proxies `/api` and `/health` to `127.0.0.1:8000`):

```bash
cd frontend
npm run dev
```

Open `http://localhost:5173`.

Keyboard shortcuts in the signed-in app: press `g` then `q` for Work Queue, `g` then `d` for Dashboard, `g` then `i` for Import, `g` then `s` for Settings, `Ctrl/Cmd+K` for the command palette, and `/` to focus the work-queue search (opens Filters if they were collapsed).

### B. Import sample CSVs (if the database is empty)

Sample CSVs live in `data/` at the repo root and must not be edited. Load them using either option:

- **CLI (from `backend/`, before sign-in)**:
  ```bash
  cd backend
  python -m app.cli import-dir ../data --with-demo-users
  ```
- **UI (after sign-in)**. Open **Import** (`/import`) and upload `accounts.csv`, `claims.csv`, `payments.csv`, and `activities.csv` from `data/`. Admins can also click **Import Sample Data** to read the server's sample folder. Files are classified by filename keywords (`accounts`, `claims`, `payments`, `activities`) or unique required CSV headers.

Re-imports are idempotent. They preserve manual analyst status changes, never reopen `Denied - Final` from CSV (`DENIED_FINAL_CSV_STATUS_PRESERVED`), never overwrite analyst notes, and bump a claim's `version` only when its data changes. Weekly files with dirty rows import row by row. Odd casing, en dashes, and new date or money formats are normalized. A bad non-key cell is stored blank and flagged instead of dropping the claim. Payments with a bad date, blank reference, negative or `$0` amount, or a conflicting reference are held in the unmatched list rather than dropped or counted as cash. A later re-send that fixes a bad date updates the held row in place; one that fills in a blank reference is held next to it for an analyst, because it could also be a separate payment. Either way the cash is never counted twice, and an analyst can dismiss a confirmed duplicate from **Import** with a written reason. Amounts like `12,34` (decimal comma) are rejected, not read as `$1,234.00`. `backend/tests/fixtures/unseen_week/` shows each case; rules are in [DECISIONS.md](DECISIONS.md) §1.12. Existing databases need `alembic upgrade head` from `backend/` for the payment hold columns.

### C. Sign in

Sign in with the seeded analyst account:

- Email: `k.nguyen@erisarecovery.com`
- Password: `AnalystDemo!1`

The first sign-in offers a short guided tour. Skip it if you'd rather follow this walkthrough; it stays in the **Help** menu.

### D. Inspect Work Queue views

Review the four Work Queue tabs:

- **Work Today**: open claims and `Paid` claims with remaining owed (when not past deadline), sorted by urgent appeal deadlines (0–30 days), then missing/invalid dates by remaining balance, then standard timelines (>30 days), then `Appealed` claims by remaining balance. Once the appeal is filed its filing deadline is met, so an `Appealed` claim is never urgent or expired.
- **Data Exceptions**: claims with data-quality flags (missing/sentinel denial dates, impossible date order, blank payers, or status/cash mismatches).
- **Expired Window**: open (or `Paid` with remaining owed) claims whose 180-day appeal window elapsed before an appeal was filed. `In Review` counts as not yet filed.
- **Closed / Resolved**: claims finalized as `Paid` with matched cash and `$0.00` remaining owed, or `Denied - Final`. `Paid` with remaining owed stays on **Work Today** (or **Expired Window** if past deadline) and **Data Exceptions**.

Note `H08/3550469`: its CSV status is `Paid` with `$0.00` in matched cash (a net negative after a reversal is treated the same way), so it is flagged `PAID_WITHOUT_PAYMENT` and routed to **Data Exceptions**, not **Work Today** or **Closed / Resolved**.

### E. Verify PHI redaction, prompt-injection isolation, and claim identity (`H04/7738390`)

Open hospital `H04`, claim `7738390`:

- Status is `In Review` and **Verified Paid** is `$0.00`.
- Its activity notes contain synthetic PHI (a patient reference, date of birth, and member ID) and a prompt-injection line attempting to mark the claim paid in full.
- **AI Claim Summary** is a read-only history brief built from allowlisted ledger facts, relative `status_history`, and activity types. Hospital and payer names are sent as placeholders and restored on screen. Call-note text, claim numbers, patient identifiers, and exact calendar dates are not sent to the model. The page always shows status and cash from the database; verified cash remains `$0.00`.
- The `$2,780.55` remittance `PMT-243161` belongs to `H04/7837256`, a different claim (and is deduplicated across 3 rows in `payments.csv`).

### F. Test `Denied - Final` reopen guardrails (`H07/437517A`)

Open hospital `H07`, claim `437517A` (currently `Denied - Final`, deduplicated from `437517a`):

- Changing status away from `Denied - Final` requires a non-empty written reason in the reopen modal (and returns HTTP `422` from the API if omitted).
- Moving `H07/437517A` to `Paid` while verified matched cash is `$0.00` first asks for an explicit cash confirmation, then still requires the written reopen reason (and a `$0.00` acknowledgment in the modal). The API also requires `confirm_zero_cash=true`.

### G. Verify Recovery Dashboard (All Months vs. November 2026)

Open **Dashboard** (`/dashboard`):

- **All Months** (default, no `month` query param or `month=all`): shows all-time matched recoveries (**$104,782.69** across **13** matched payments; `PMT-243161` deduplicated across 3 CSV rows), **This calendar month** using the current calendar month (`$0.00` in December 2026 for the sample CSVs), a **Quarantined** KPI (**$1,500.00**, `1 unmatched held`). Click that KPI to open **Import**, where unmatched remittance `PMT-243142` for `H02/7837256` is listed. `Unknown Payer` is **$11,925.41** across `H02/3298254` and `H02/8629464`.
- Select **Nov 2026** (`2026-11`) in the month dropdown: filters **Verified Recovered**, matched payment count, and hospital/payer recovered breakdowns to November 2026 (**$99,078.19** across **12** matched payments, excluding October's `$5,704.50` payment `PMT-242983`) and highlights `$99,078.19` in the period KPI card, while **Verified Recovery Over Time** still shows both `2026-10` and `2026-11`.
- **Recovery brief** (badge **PHI redacted**, button **Generate Summary**) is read-only and checks any dollar amounts in the output against dashboard ledger totals (falling back to a deterministic ledger summary if unsupported amounts appear).

### H. Money and status invariants

- All monetary values are integer cents (`*_cents`) in the database and API; the UI formats USD.
- Matched `payments` rows are the sole source of cash truth; CSV/claim `status` is workflow state.

### I. Optional local AI

Put these lines in a `.env` file (repo root or `backend/`; start from `.env.example`) before starting the backend to enable the claim summary and dashboard narrative. The example uses a local Ollama server.

```dotenv
LLM_BASE_URL=http://localhost:11434/v1
LLM_MODEL=llama3.1
LLM_API_KEY=not-needed-for-local
LLM_TIMEOUT_SECONDS=120
```

For this example, install the model with `ollama pull llama3.1`. Point `LLM_BASE_URL` at the API base of any OpenAI-compatible Chat Completions server, set `LLM_MODEL` to a model it serves, and supply the server's API key if required. In Settings, an admin can choose a model from the server's `/models` catalog. Servers that omit `/models` can still generate summaries with the configured model.

Both AI actions send a minimal Chat Completions request (`model` and `messages` only) with `LLM_TIMEOUT_SECONDS`. If a reply is unusable, the brief falls back to a plain ledger summary instead of failing. A one-time Ollama check enables optional preloading after sign-in, the admin's **Start model** control, and catalog size and tier information.

If the base URL or model is unset and no admin selection supplies a model, the AI endpoints return a graceful HTTP `503` and the rest of the application continues to work.

### Communications (optional)

Outbound Call/SMS from a claim is optional. Default `COMMS_PROVIDER=stub` records a Call or Chat activity and never calls a carrier. Live Twilio is configured only through `COMMS_PROVIDER`, `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_E164`, and `PUBLIC_BASE_URL` (see `.env.example`). After pulling this code, existing local SQLite databases need `alembic upgrade head` from `backend/` so the `comms_events` table exists. Sample CSVs have no phone numbers; the desk UI uses paste-in E.164 and fictional `+1555` demo numbers.

An inbound Twilio SMS is saved to a claim only when the texts sent to the replying number in the past 14 days (any that did not fail) all belong to one claim. With zero or multiple matching claims, the webhook acknowledges the reply and discards it.

### J. Run tests

```bash
cd backend
pytest -v
```

Runs the backend test suite (current counts in [docs/evidence](docs/evidence/SUMMARY.md)). Coverage includes ingestion, deduplication, payment matching/quarantine, dashboard month filtering and exact cents, work-queue sorting, reopen guardrails, directory-import path confinement, an unseen weekly batch of dirty files (case, dash and date variants, held payments, reference conflicts), PHI/prompt-injection boundaries, click-to-call/SMS stub, E.164 validation, Twilio signature checks, `X-Request-ID`, claim status `version` / 409, unmatched-payment attach, local Ollama runtime/warmup, direct Chat Completions generation, login throttling, and business-time-zone deadlines.

```bash
cd frontend
npm test
```

Vitest covers flag labels and field stamps, DeadlineBadge Closed parity, theme helpers, the Denied-Final reopen modal, Reach payer, command palette, idle timeout, session restore, pins, Local AI chip/notify, Settings, AI error display, the sign-in page, and direct AI generation (`npm test`; counts in [docs/evidence](docs/evidence/SUMMARY.md)).
