# Mini Claims CRM — shared API contract (Phase 3)

Base URL: `http://127.0.0.1:8000`

Auth: JWT in HttpOnly `SameSite=Lax` cookie. Stamp writes from `current_user`. Do not trust `author` / `user_id` from JSON.

Demo users (seed, document in README):
- `k.nguyen@erisarecovery.com` / `AnalystDemo!1` (analyst)
- `m.chen@erisarecovery.com` / `AnalystDemo!1` (analyst)
- `admin@erisarecovery.com` / `AdminDemo!1` (admin)

## Endpoints

- `GET /health` — DB ok; LLM configured boolean; never leak `LLM_API_KEY`
- `POST /api/auth/login` `{email, password}` → `{user}` + set cookie
- `POST /api/auth/logout`
- `GET /api/auth/me`
- `POST /api/imports` multipart 1–4 CSVs (`accounts`, `claims`, `payments`, `activities` by filename). Process `accounts → claims → payments → activities`. Then auto-link unmatched payments.
- `POST /api/imports/dir` body `{path}` optional for CLI parity — prefer CLI `python -m app.cli import-dir data/`
- `GET /api/claims` work queue. Query: `view=today|exceptions|expired|closed`, `account_id`, `payer_id`, `status`, `q`, `has_flags`, `page`, `page_size`. Response includes paginated `items` (no `patient_ref`), plus unfiltered `summary` KPIs/facets (`accounts`, `payers`). Open-balance KPI is remaining owed on Work Today claims.
- `GET /api/claims/{id}`
  - `status_history` includes `changed_by_name` (display), never a raw `"User #<id>"` string.
- `POST /api/claims/{id}/activities` `{type: Call|Email|Chat|Note, note, activity_date?}`
- `PATCH /api/activities/{id}` `{type?, note?, activity_date?, edit_reason?}` — writes `activity_revisions`
- `POST /api/claims/{id}/status` `{status, reason?}`. Reopening `Denied - Final` requires non-empty `reason` → else 422
- `GET /api/dashboard/recovery?month=YYYY-MM`
- `POST /api/claims/{id}/ai-summary`
- `POST /api/dashboard/ai-narrative`

Money is integer cents in JSON (`*_cents`). Frontend formats USD.

## Business rules (non-negotiable)

- Natural key `(account_id, normalized_claim_number)`
- Normalize claim numbers: `strip().upper()`; if all digits, `lstrip('0') or '0'`
- Payment `reference_normalized` unique
- Paid money = matched payments only
- Appeal deadline = `denial_received_date + 180 days`; sentinel dates `< 2000-01-01` or blank → NULL + flag
- Work Today sort: urgent (0–30d) → missing deadline (by remaining owed) → standard (>30d). Expired window is a separate view
- AI is read-only. Claim prompts send allowlisted ledger facts only (no claim numbers, exact dates, patient identifiers, or call notes). The UI must render status and cash from the database, not from model prose.
