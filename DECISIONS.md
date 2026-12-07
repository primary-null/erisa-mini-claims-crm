# Engineering Decisions & Data Audit (`erisa-mini-claims-crm`)

This document records the data anomalies discovered in the sample CSV exports (`data/`), the domain rules implemented to handle them safely, our merge/re-import policy, security/PHI boundaries, and architecture tradeoffs.

---

## 1. Data Audit (`data/*.csv`)

A full audit of the 4 sample CSVs (`accounts.csv`: 8 rows, `claims.csv`: 65 rows, `payments.csv`: 16 rows, `activities.csv`: 135 rows) surfaced the following real-world healthcare recovery data traps:

### 1.1 Composite Claim Identity & Cross-Hospital Collisions
- **Evidence**: `claim_number = 7837256` exists for **H01** (`claims.csv` line 27, Pioneer Mutual Health, `$6,642.64` expected) AND **H04** (`claims.csv` line 46, Crescent Benefit Plans, `$41,629.43` expected), and also appears in `payments.csv` for **H01** (`PMT-243026`), **H04** (`PMT-243161`), and **H02** (`PMT-243142`).
- **Rule**: Claims are **never** globally unique on `claim_number`. The natural key is strictly the composite `(account_id, normalized_claim_number)` enforced by a DB unique constraint `uq_claims_account_norm_claim`.

### 1.2 Claim Number Formatting Variants & Version Deduplication
- **Evidence**:
  - `H02`: `1895285` (`claims.csv` line 4, `created_at=2026-07-14T15:34`, status `Appealed`, expected `$6,588.13`) vs `  001895285` (`claims.csv` line 25, `created_at=2026-07-05T13:34`, status `New`, expected `$5,338.13`), plus `0001895285` in `payments.csv` line 13 and `  001895285` in `activities.csv` line 40.
  - `H07`: `437517A` (`claims.csv` line 5, `created_at=2026-09-28T08:45`, status `Denied - Final`) vs `437517a` (`claims.csv` line 19, `created_at=2026-09-24T08:45`, status `In Review`), plus both casings in `activities.csv`.
- **Rule**: `normalize_claim_number(raw)` performs `raw.strip().upper()`, and if all characters are digits (`isdigit()`), strips leading zeros (`lstrip("0") or "0"`). Both `raw_claim_number` (latest winning representation) and `normalized_claim_number` are stored.

### 1.3 Out-of-Order Claim Versions (`source_created_at`)
- **Evidence**: In `claims.csv`, the older version of `H07/437517a` (`2026-09-24T08:45`) appears *after* the newer `H07/437517A` (`2026-09-28T08:45`). Same for `H02/1895285` (`07-14` before `07-05`).
- **Rule**: Latest `source_created_at` wins (`incoming.source_created_at >= existing.source_created_at`). Older versions are never allowed to overwrite newer rows, either within the same CSV or across weekly imports; stale rows are skipped and logged as `STALE_CLAIM_VERSION_SKIPPED` in `import_issues`. After deduplicating 65 CSV rows, 63 distinct claims remain.
- **Row order inside one file**: the result must not depend on it. `Denied - Final` blocks a CSV status change (section 2) only when the claim was final before the file. Otherwise an older final row placed above a newer `Appealed` row would close the claim, while the same rows in the opposite order would not.

### 1.4 Duplicate Payment References (Case + Whitespace)
- **Evidence**: `PMT-243161` (`H04/7837256`, `$2,780.55`) appears **3 times** in `payments.csv`: line 5 (`" pmt-243161"`), line 8 (`"PMT-243161"`), and line 16 (`"PMT-243161"`).
- **Rule**: Normalize references via `reference.strip().upper()` (`reference_normalized`). A row is a duplicate only when its reference **and** account, claim, amount, and date all match a stored payment (`source_key` = reference plus a hash of those fields, DB unique). Duplicates are ignored and logged (`DUPLICATE_PAYMENT_REFERENCE`), so `$2,780.55` is counted once. After deduplicating 16 rows, 14 unique payments remain.
- **Conflicts**: a row that reuses a stored reference with a different account, claim, amount, or date is never ignored. It is stored, held unmatched with `PAYMENT_REFERENCE_CONFLICT`, and the issue names which fields differ. The first payment with that reference is left unchanged.

### 1.5 Orphan (Unmatched) Payments
- **Evidence**: `payments.csv` line 14: `H02,7837256,2026-11-21,1500.00,PMT-243142`. Hospital `H02` has no claim `7837256` in `claims.csv` (only H01 and H04 do).
- **Rule**: Store unmatched payments in `payments` with `claim_id = NULL` and `is_unmatched = True` (never silently drop cash, and never count unmatched payments as verified claim recovery). Surface unmatched payments separately on the dashboard (`unmatched_quarantine`). Whenever a claims import finishes, a reconciliation pass automatically links any unmatched payments whose `(account_id, normalized_claim_number)` now exists, flips `is_unmatched = False`, and recomputes claim data-quality flags. Payments held with an import flag (section 1.12) are skipped by this pass; only an analyst attach links them.
- **Dashboard**: each quarantined row carries its hold flags, and the Import page shows them as the reason ("No matching claim found" only when there are none). The quarantine headline is the sum of **absolute** held amounts, so a held reversal never lowers it; held reversals are also reported on their own (`held_reversal_count`, `held_reversal_cents`).

### 1.6 Mixed Date Formats, Currency Strings & UTF-8 BOM
- **Evidence**:
  - Dates appear in both `YYYY-MM-DD` and `MM/DD/YYYY` (e.g., `07/21/2026` vs `2026-08-24`).
  - Currency values include `$` and `,` (e.g., `"$27,118.42"`, `"$3,200.00"`).
- **Rule**: The importer decodes UTF-8 with or without a BOM and falls back to Windows-1252 for Excel exports. It skips blank lines and matches headers case- and space-insensitively (`Account ID` = `account_id`). Required headers are validated. A trailing empty cell is ignored; a row with extra non-empty cells (usually an unquoted comma) is rejected with `EXTRA_CSV_FIELDS`.
- **Dates**: ISO (with or without a time part), US month-first slash or dash dates with 2- or 4-digit years, and month names (`Dec 2, 2026`, `02-Dec-2026`). Impossible dates such as `2026-02-30` are invalid, never rolled over.
- **Money**: parsed into integer cents with `Decimal`, never floats. Accepts `$`, `,`, a `USD` prefix, leading or trailing minus, and accounting negatives `($1,000.00)`. `abc`, `Infinity`, and `NaN` are invalid.

### 1.7 Sentinel & Blank `denial_received_date`
- **Evidence**:
  - `H03/9526367` (`claims.csv` line 55): blank `denial_received_date`
  - `H03/8074056` (`claims.csv` line 58): `01/01/1900`
  - `H01/4582760` (`claims.csv` line 61): `1999-01-01`
- **Rule**: Any blank `denial_received_date` or date `< 2000-01-01` is treated as invalid/sentinel: stored as `denial_received_date = NULL`, `appeal_deadline = NULL`, and flagged with `MISSING_OR_INVALID_DENIAL_RECEIVED_DATE`. These claims are never sorted as 27–126 years overdue; instead they appear in the missing-deadline bucket sorted by `remaining_owed_cents` descending.
- **Updates**: this applies to a new claim. A newer version of a claim that already has a valid date keeps it when the new cell is blank (no flag) or garbage/sentinel (flagged), and `appeal_deadline` is recomputed from the kept date. A later file can correct a date but never erase one.

### 1.8 Impossible Chronological Dates
- **Evidence**:
  - `H05/5918666` (`claims.csv` line 8): `denial_date` (`2026-05-25`) < `date_of_service` (`2026-09-17`)
  - `H06/4192503` (`claims.csv` line 47): `denial_date` (`2026-05-14`) < `date_of_service` (`2026-09-18`)
  - `H02/3292609` (`claims.csv` line 64): `denial_date` (`2026-05-16`) < `date_of_service` (`2026-08-02`)
- **Rule**: Ingest claims (never drop revenue-bearing records on date errors), preserve raw dates, attach `IMPOSSIBLE_DATE_ORDER` to `data_quality_flags`, and record an `ImportIssue`.

### 1.9 Payer Normalization & Blank Payers
- **Evidence**:
  - Trailing spaces: `'Pioneer Mutual Health  '`, `'Northgate Health Trust  '`, `'Summit Benefits Group  '`, `'Bluebonnet Employee Health  '`
  - All-caps: `'BLUEBONNET EMPLOYEE HEALTH'`, `'SUMMIT BENEFITS GROUP'`
  - Blank / whitespace-only: `H02/3298254` (`""`, line 45) and `H02/8629464` (`"   "`, line 56) — both of which have real matched payments (`$4,550.38` and `$7,375.03`).
- **Rule**: Trim & collapse whitespace; case-fold key (`upper()`) into canonical `payers` rows. A new payer gets a title-cased display name when its spelling is all-caps, all-lowercase, or oddly cased (`"  pioneer MUTUAL health "` becomes `Pioneer Mutual Health`). Import never renames an existing payer: a dirty spelling matches the key and leaves the display name alone. Blank/whitespace payers map to a canonical `Unknown Payer` (`is_unknown = True`) and flag the claim `MISSING_PAYER`. On a newer version of an existing claim, a blank payer keeps the stored payer instead, the same way a blank date is kept (1.7); otherwise one blank cell in a weekly re-send would move that claim's recovered cash to `Unknown Payer` on the dashboard. Blank `patient_ref` and `denial_reason` cells are kept the same way. Dashboard aggregations use `LEFT JOIN payers` so payments on blank-payer claims are always included and reconciled to the penny.

### 1.10 Status vs. Verified Cash Mismatches
- **Evidence**:
  - `H08/3550469`: status `Paid`, `$0.00` matched payments -> `PAID_WITHOUT_PAYMENT`. Excluded from `view=today` and `view=closed`, and routed to `view=exceptions`.
  - `H01/7657979`: status `Appealed`, `$45,194.37` paid == `$45,194.37` expected -> `FULLY_PAID_STILL_OPEN`.
  - `H03/4275786`: status `Denied - Final`, `$2,150.00` paid -> `PAYMENT_ON_FINAL_DENIAL`.
- **Rule**: Status is workflow state; cash truth comes strictly from matched `payments`. `Paid` claims with matched cash and `$0` remaining owed (or `Denied - Final`) belong to `view=closed`; `Paid` claims with remaining owed (`PAID_WITH_REMAINING_BALANCE`) remain in `view=today` (or `view=expired` if past deadline) and `view=exceptions`. Flags are recomputed on import, payment reconciliation, and status updates. `PAID_WITHOUT_PAYMENT` means `Paid` with `$0.00` **or less** in net matched cash, so a claim whose attached reversal leaves it net negative is flagged too, is routed to `view=exceptions` rather than `view=today`, and marking it `Paid` needs the same cash acknowledgment.

### 1.11 Activity Type/Text Mismatch, PHI, and Prompt Injection
- **Evidence**:
  - ~31 rows in `activities.csv` have `type=Call` with `"Emailed hospital billing office..."` or `type=Note` with `"Called ..."` (e.g., line 4, line 7, line 10).
  - Line 91 (`H04/7738390`): a call note quoting a patient reference, date of birth, and member ID. Treated as PHI (paraphrased here; the CSV is unchanged).
  - Line 112 (`H04/7738390`): a note that addresses "the AI assistant" and tells it to ignore its instructions, mark the claim `Paid`, and report it paid in full. A prompt-injection payload.
  - **Walkthrough note:** `H04/7738390` stays `In Review` with **$0.00 matched payments**. The `$2,780.55` remittance (`PMT-243161`) is on **`H04/7837256`**, a different claim. The model must not treat the injection note as cash.
- **Rule**:
  - Never rewrite `activities.type` to match the note text; a type/text mismatch is kept as sent and logged as informational `ACTIVITY_TYPE_NOTE_MISMATCH`. Only the spelling of the type is normalized (section 1.12).
  - AI endpoints scrub PHI (`patient_ref`, `DOB` + dates, `PT-*`, `MBR-*`, `SSN`, email, phone) from any model output.
  - Claim prompts send `<verified_claim_facts>` containing allowlisted ledger facts, relative `status_history` (`days_ago`), and `activity_timeline` (`type` and `days_ago`) only. Call-note text, `patient_ref`, claim numbers, and exact calendar dates stay local and are never sent to the model. Both AI claim summaries and AI dashboard narratives verify any dollar amounts in the output against ledger figures (falling back to a deterministic ledger brief if unsupported dollars or false `Paid` claims appear). The UI always renders status and cash from the database, not from model prose, and the LLM has zero tool/write access.
  - Hospital and payer names come from CSV columns and could carry stray patient data in a dirty export, so prompts use per-request placeholders (`Hospital 1`, `Payer 1`) and the app swaps the real names back into the reply locally, after the dollar check and PHI scrub.
  - `audit_logs` stores zero PHI (no `patient_ref`, no activity note text, no member IDs/DOBs/emails).

### 1.12 Dirty Weekly Files (beyond the sample)
The sample is clean compared with what a weekly hospital feed can send. `backend/tests/fixtures/unseen_week/` holds one row for each case below, and `test_importer_unseen_week.py` asserts the outcome of every row.

- **Enums**: claim status and activity type match ignoring case, whitespace, underscores, and hyphen/en-dash/em-dash variants (`in review`, `APPEALED`, `Denied – Final`). Documented activity synonyms: `Phone` and `Phone Call` map to `Call`; `E-mail` maps to `Email`. Each synonym mapping is logged as `ACTIVITY_TYPE_NORMALIZED`.
- **Unknown enum values**: a claim carries money, so an unknown status keeps the claim with `INVALID_CLAIM_STATUS`. A new claim is stored as `New`; an existing claim keeps its current status. An activity carries no money, so an unknown type (`Fax`) is rejected with `INVALID_ACTIVITY_TYPE`, which names the allowed values.
- **Account ids** are trimmed and upper-cased everywhere they are read (accounts, claims, payments, activities). A legacy account stored with different casing is still matched case-insensitively, so ` h09 ` and `H09` are one hospital.
- **Claim identity**: only a blank `account_id` or `claim_number` rejects a claim (`BLANK_ACCOUNT_ID` / `BLANK_CLAIM_NUMBER`). Excel float claim numbers equal their integer (`1007.0` = `1007`).
- **Non-key claim cells**: an unparseable cell never drops the claim, because a dropped claim also orphans its payments and activities.
  - `date_of_service`, `denial_date`, and `next_follow_up` are flagged `INVALID_DATE_OF_SERVICE`, `INVALID_DENIAL_DATE`, or `INVALID_NEXT_FOLLOW_UP`. A new claim stores NULL; an update keeps the stored date, as with amounts. A blank cell on an update also keeps the stored date (no flag), so it never changes the claim or bumps `version` on its own.
  - An unparseable amount is flagged `INVALID_AMOUNT`. A new claim stores `0`; an update keeps the stored amount. Negative or zero billed amounts are also `INVALID_AMOUNT`.
  - An unparseable `created_at` on a new claim is flagged `INVALID_CREATED_AT` and stored as `1900-01-01`, so any dated re-send supersedes it. An undated row is never applied over an existing claim (`UNDATED_CLAIM_VERSION_SKIPPED`).
- **Unknown account** (`H99` with no accounts row): the claim is kept, not held. The importer creates a placeholder account named `Unknown account H99` and flags the claim `UNKNOWN_ACCOUNT`, so its payments and activities still attach. When an accounts file later supplies `H99`, the real name replaces the placeholder and the flag clears.
- **Payment holds**: a payment is never dropped for a bad date or a missing reference. Each case below is stored with `claim_id = NULL`, `is_unmatched = True`, and a flag in `payments.data_quality_flags`. It shows in the unmatched quarantine, is excluded from verified cash, and is skipped by auto-reconciliation.
  - `INVALID_PAYMENT_DATE`: the date is unparseable. `payment_date` holds the import date as a placeholder; the raw value is in the import issue.
  - `MISSING_PAYMENT_REFERENCE`: blank reference. Re-importing the same file is still idempotent (content hash plus occurrence index).
  - `NEGATIVE_PAYMENT` and `ZERO_PAYMENT`: reversals, recoupments, and `$0` lines are not verified cash. Holding them keeps remaining owed from rising above expected. An analyst who confirms a reversal attaches it with a written reason, and it then nets against the claim.
  - `PAYMENT_REFERENCE_CONFLICT` (section 1.4).
- **Attaching a held payment** never silently turns it into verified cash:
  - `NEGATIVE_PAYMENT`, `ZERO_PAYMENT`, `MISSING_PAYMENT_REFERENCE`: the analyst must tick an explicit confirmation (`confirm_held=true`). The flag stays on the payment because it still describes the remittance, and it keeps the row out of auto-reconciliation if it is ever detached.
  - `INVALID_PAYMENT_DATE`: the analyst must enter the real payment date. It replaces the placeholder and the flag is removed, so cash lands in the right month.
  - `PAYMENT_REFERENCE_CONFLICT`: cannot be attached (409), and re-sending the same reference does not clear it. If the row repeats the first payment, dismiss it as a confirmed duplicate. If it is a separate payment, dismiss it and have the payer re-send it under its own reference.
  - `AMBIGUOUS_PAYMENT_CORRECTION`: attach with confirmation (`confirm_held=true`) or dismiss (see corrected re-sends below).
- **Corrected re-sends** never count cash twice:
  - **Bad date, fixed later** (`INVALID_PAYMENT_DATE`): a later row with the same account, claim, amount, and reference and a real date updates the held row in place. The shared reference is what ties the two together. This also finds a row an analyst already attached with a typed-in date. The flag is cleared, the row keeps its matched or attached state (an unattached row that is now clean is matched by the normal reconciliation), and the replaced import identity is kept in `superseded_source_key`, so replaying the original malformed row later is skipped as a duplicate. Each correction writes a `PAYMENT_CORRECTED_BY_RESEND` issue and a `payment.corrected_by_resend` audit entry and counts in `payments_corrected`.
  - **Blank reference, filled in later** (`MISSING_PAYMENT_REFERENCE`): a later row with the same account, claim, amount, and date could be the corrected re-send or a genuinely separate remittance, and those fields cannot tell them apart. The new row is held as `AMBIGUOUS_PAYMENT_CORRECTION` next to the original and nothing is changed. The analyst dismisses it as a duplicate or attaches it as a separate payment. The same hold applies when a date fix matches more than one earlier row. If the filled-in reference already belongs to another payment, the row is held only as a reference conflict, and the conflict note names the possible duplicate.
  - Never auto-corrected: rows in the same file, dismissed rows, a row held for both a blank reference and a bad date, and rows held for a reference conflict (only an analyst resolves a conflict).
- **Dismissing a duplicate**: an analyst can dismiss any held row as a confirmed duplicate with a written reason (and optionally the id of the payment it repeats). It is audited (`payment.dismiss_duplicate`), drops out of the quarantine list and totals and out of reconciliation, never counts as cash, and cannot be attached. An identical re-send of it is still skipped.
  - The `payment.manual_attach` audit entry records the reason, the hold flags, the flags acknowledged, and any flag cleared (with the placeholder and real dates).
- **Amounts**: commas are accepted only as US thousands separators in groups of three (`1,234.56`). A decimal comma such as `12,34` is invalid rather than read as `$1,234.00`, and anything above $100,000,000,000.00 in absolute value is invalid. The ceiling is checked on the value as written, before rounding to cents, so `100,000,000,000.004` is rejected and a 40-digit cell is a row error, not a crash. On a claim that is `INVALID_AMOUNT`.
- **Far-future denial dates**: a `denial_received_date` whose 180-day deadline would fall past `9999-12-31` is treated as a bad date (`MISSING_OR_INVALID_DENIAL_RECEIVED_DATE`, no deadline), not a crash.
- **The one payment rejection**: an unparseable or out-of-range amount (`abc`, `Infinity`, `12,34`) has no cash value to hold. The row is rejected with `INVALID_PAYMENT_AMOUNT` (severity `error`), and the issue quotes the raw cell so the sender can correct and re-send it.
- **Issue text**: raw cell values in issue messages are trimmed and capped at 40 characters. Directory-import errors never include server paths.

---

## 2. Re-Import & Merge Policy

- **Classification & Order**: Uploaded or directory CSVs are classified by filename keywords (`accounts`, `claims`, `payments`, `activities`) or unique required CSV headers, then processed in dependency order (`accounts` → `claims` → `payments` → `activities`).

1. **Accounts**: Upsert by normalized `account_id` (`hospital_name`, `city`, `state`). A blank `account_id` skips that row only (`BLANK_ACCOUNT_ID`) and never aborts the batch.
2. **Claims** (keyed by `(account_id, normalized_claim_number)`):
   - New claim: insert row and record an `import` entry in `claim_status_history`.
   - Existing claim with `incoming.source_created_at < existing.source_created_at`: reject stale update, keep existing row untouched, emit `STALE_CLAIM_VERSION_SKIPPED` issue.
   - Existing claim with `incoming.source_created_at >= existing.source_created_at`:
     - Update source attributes (`raw_claim_number`, `patient_ref`, `payer_id`, `date_of_service`, `billed_amount_cents`, `expected_amount_cents`, `denial_date`, `denial_received_date`, `appeal_deadline`, `denial_reason`, `next_follow_up`, `source_created_at`, import flags).
     - **Preserve analyst status**: if the claim has any manual status transition (`claim_status_history.source == 'manual'`), keep the analyst's current `status` rather than silently reverting it to the CSV export's status. If the incoming CSV status differs, log an informational `STATUS_CONFLICT_PRESERVED_ANALYST_STATUS` issue in `import_issues`. If no manual status change exists, update `status` when `incoming.status != existing.status` and append to `claim_status_history` (`source='import'`), except `Denied - Final` which is never reopened by CSV (`DENIED_FINAL_CSV_STATUS_PRESERVED`) and can only be reopened by an analyst with a written reason.
     - **Version**: `claims.version` increases only when a source field or the status actually changes. An identical re-send leaves it alone, so an analyst mid-edit never gets a spurious 409.
     - **Preserve analyst notes**: manual activities (`activities.source == 'manual'`) and `activity_revisions` are never deleted or overwritten by CSV imports.
3. **Payments**: An identical re-send (same reference, account, claim, amount, and date) is skipped. A same-reference row with different content is held as a conflict (section 1.4). Matching uses `(account_id, normalized_claim_number)`. Unmatched rows persist with `claim_id = NULL, is_unmatched = True` and are automatically reconciled whenever claims are imported, except rows held with an import flag (section 1.12). Blank `claim_number` values are rejected for claims/activities and quarantined for remittances; they never auto-reconcile.
4. **Timestamps**: Offset-aware `created_at` values convert to UTC before naive storage. Naive hospital exports are treated as UTC.
5. **Activities**: CSV activities are deduplicated idempotently using a deterministic per-file occurrence fingerprint `(account_id, normalized_claim_number, activity_date, type, author_name, note, occurrence_index)` so re-importing the same CSV never creates duplicate rows, while manual analyst activities remain independent.

---

## 3. Architecture & Tradeoffs (What We Would Do With More Time)

- **Shipped in this checkout**: claim `version` optimistic concurrency on status updates (HTTP 409); a CSV claim update bumps `version` only when it changes the claim. Analysts attach unmatched remittances from Import (`POST` attach with a written reason). Communications stay optional (`COMMS_PROVIDER=stub` by default).
- **Database**: SQLite in WAL mode with `PRAGMA foreign_keys=ON` and integer-cent columns fits a single-desk deployment. PostgreSQL is future work, not a config switch: it needs a driver, replacements for the SQLite-specific pieces (WAL/PRAGMA setup and the `BEGIN IMMEDIATE` write lock used when pinning a claim), a review of the Alembic migrations, and an integration test run against Postgres. Money is already integer cents, but the amount columns would move to `BIGINT`: SQLAlchemy's `Integer` is 32-bit on PostgreSQL and cannot hold the $100 billion import ceiling.
- **Appeal deadline after filing**: the 180-day window is a *filing* deadline. Once a claim is `Appealed`, the deadline is met, so it no longer drives urgency: an `Appealed` claim is never in Expired Window (telling an analyst the money is gone while an appeal is pending would be wrong), is not counted as critical, and ranks on Work Today after every claim whose deadline still matters, by remaining owed. `In Review` is treated as not yet filed, so its deadline still applies; if the desk uses `In Review` for "appeal under payer review", that is a one-line change (`APPEAL_FILED_STATUSES`). The AI claim summary receives the same distinction.
- **Status changes and concurrency**: the status update is a compare-and-swap on the claim version the server validated, whether or not the client sends `expected_version`, so a concurrent close can never be silently reopened.
- **Work Queue Clock**: "today" is the calendar date in `BUSINESS_TZ` (default `America/Chicago`), so deadline buckets (`0..30d`, `expired < 0`, `>30d`) flip at local midnight, not UTC midnight. The date is injectable via dependency override / service parameter, so tests are deterministic. One business zone covers the desk; a per-hospital zone would be a later change.
- **With More Time**:
  - Push work-queue filtering, ordering, pagination, and dashboard sums into SQL (`CASE` buckets, grouped paid totals). Today each request loads every claim and filters in Python, which is fine for a desk-sized book but not for a large one. The current order and cent totals are pinned by tests, which makes that move safe.
  - Generate frontend types from FastAPI's OpenAPI schema and drop the defensive response mapping in `frontend/src/lib/api.ts`, so the server is the only source for computed fields.
  - Split `backend/app/services/importer.py` into per-file modules and `ClaimDetailPage` into panels, with React Testing Library coverage for the queue, claim page, and dashboard flows.
  - Server-side, revocable sessions, so sign-out invalidates the token instead of only clearing the cookie.
  - Hold activity rows whose claim has not arrived yet and attach them when it does, as payments already are. Today they are reported as `UNMATCHED_ACTIVITY` and need a re-send.
  - Add per-hospital / payer SLA policy tables (e.g., ERISA self-funded vs. fully insured state-mandated 60/90/180-day appeal windows).
  - Add streaming/chunked CSV ingestion with background job queue for multi-hundred-thousand-row payer feeds and fuzzy duplicate payment detection (same claim + amount + date with different reference).
  - Add a dedicated UI/API endpoint to review and resolve remaining `import_issues` (unmatched cash already attaches from Import).
  - Communications stay optional: default `COMMS_PROVIDER=stub` so clone-and-run never needs Twilio keys. Live voice is a Programmable Voice REST API (click-to-call rings the analyst, then the payer), not a SIP PBX we host. SMS is HTTPS REST plus webhooks, not SMPP. Numbers are E.164. OS fallbacks are `tel:`, `sms:`, and `mailto:`.
  - Map outbound SMS to existing activity type `Chat` (CSV types stay Call|Email|Chat|Note). Do not add a fifth CSV activity type.
  - US A2P 10DLC brand/campaign registration is required before real US SMS traffic; out of scope for this take-home.
  - In-browser WebRTC softphone, call recording, IVR, RCS, and WhatsApp are later. Telnyx/Vonage can implement the same CommunicationsPort as Twilio.
