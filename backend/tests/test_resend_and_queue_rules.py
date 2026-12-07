"""Re-sent claim rows, in-file row order, and how status shapes the work queue."""

from datetime import date, timedelta

from sqlalchemy import select

from app.models.account import Account
from app.models.claim import Claim
from app.models.payer import Payer
from app.models.payment import Payment
from app.services.importer import CsvInput, import_csv_inputs
from app.services.payment_attach import attach_unmatched_payment
from app.services.work_queue import query_work_queue

TODAY = date(2026, 12, 7)
CLAIMS_HEADER = (
    "account_id,claim_number,patient_ref,payer_name,date_of_service,billed_amount,"
    "expected_amount,denial_date,denial_received_date,denial_reason,status,next_follow_up,created_at"
)
PAYMENTS_HEADER = "account_id,claim_number,payment_date,amount,reference"


def _seed_account(db) -> None:
    db.add(Account(id="H01", hospital_name="Hospital H01", city="Town", state="TX"))
    db.commit()


def _import(db, category: str, text: str):
    return import_csv_inputs(
        db,
        [CsvInput(category=category, filename=f"{category}.csv", content=text.encode("utf-8"))],
        source="cli",
    )


def _claim_row(
    number: str,
    *,
    status: str = "New",
    payer: str = "Payer A",
    patient: str = "PT-1",
    reason: str = "Coding",
    received: str = "2026-10-05",
    created: str = "2026-12-01T00:00:00Z",
) -> str:
    return (
        f"H01,{number},{patient},{payer},2026-09-01,$100,$80,2026-10-01,"
        f"{received},{reason},{status},2026-12-15,{created}"
    )


def _claim(db, number: str) -> Claim:
    db.expire_all()
    return db.scalar(select(Claim).where(Claim.normalized_claim_number == number))


def test_blank_text_cells_on_a_resend_keep_the_stored_values(db):
    _seed_account(db)
    _import(db, "claims", f"{CLAIMS_HEADER}\n{_claim_row('C1')}\n")
    resend = _claim_row("C1", payer="", patient="", reason="", created="2026-12-02T00:00:00Z")
    batch = _import(db, "claims", f"{CLAIMS_HEADER}\n{resend}\n")
    assert batch.status == "completed"

    claim = _claim(db, "C1")
    assert db.get(Payer, claim.payer_id).name == "Payer A"
    assert claim.patient_ref == "PT-1"
    assert claim.denial_reason == "Coding"
    assert "MISSING_PAYER" not in claim.data_quality_flags

    # A filled-in value on a newer version still replaces the stored one.
    newer = _claim_row("C1", payer="Payer B", reason="Eligibility", created="2026-12-03T00:00:00Z")
    _import(db, "claims", f"{CLAIMS_HEADER}\n{newer}\n")
    claim = _claim(db, "C1")
    assert db.get(Payer, claim.payer_id).name == "Payer B"
    assert claim.denial_reason == "Eligibility"


def test_blank_payer_on_a_new_claim_is_still_unknown_payer(db):
    _seed_account(db)
    _import(db, "claims", f"{CLAIMS_HEADER}\n{_claim_row('C1', payer='')}\n")
    claim = _claim(db, "C1")
    assert db.get(Payer, claim.payer_id).is_unknown
    assert "MISSING_PAYER" in claim.data_quality_flags


def test_newest_version_in_one_file_wins_whatever_the_row_order(db):
    _seed_account(db)
    older_final = _claim_row("C1", status="Denied - Final", created="2026-12-01T00:00:00Z")
    newer_appeal = _claim_row("C1", status="Appealed", created="2026-12-02T00:00:00Z")
    older_final_2 = _claim_row("C2", status="Denied - Final", created="2026-12-01T00:00:00Z")
    newer_appeal_2 = _claim_row("C2", status="Appealed", created="2026-12-02T00:00:00Z")
    _import(
        db,
        "claims",
        f"{CLAIMS_HEADER}\n{older_final}\n{newer_appeal}\n{newer_appeal_2}\n{older_final_2}\n",
    )
    assert _claim(db, "C1").status == "Appealed"
    assert _claim(db, "C2").status == "Appealed"


def test_a_claim_final_before_the_file_stays_final(db):
    _seed_account(db)
    _import(db, "claims", f"{CLAIMS_HEADER}\n{_claim_row('C1', status='Denied - Final')}\n")
    newer = _claim_row("C1", status="Appealed", created="2026-12-02T00:00:00Z")
    _import(db, "claims", f"{CLAIMS_HEADER}\n{newer}\n")
    assert _claim(db, "C1").status == "Denied - Final"


def _queue(db, view: str):
    return query_work_queue(db, today=TODAY, view=view, page_size=200)


def test_paid_with_negative_net_cash_is_kept_out_of_work_today(db):
    _seed_account(db)
    _import(db, "claims", f"{CLAIMS_HEADER}\n{_claim_row('C1', status='Paid')}\n")
    _import(
        db,
        "payments",
        f"{PAYMENTS_HEADER}\nH01,C1,2026-11-01,$20.00,PMT-1\nH01,C1,2026-11-02,($50.00),PMT-2\n",
    )
    # A reversal is held on import; an analyst attaches it to the claim.
    reversal = db.scalar(select(Payment).where(Payment.reference_normalized == "PMT-2"))
    attach_unmatched_payment(
        db,
        payment_id=reversal.id,
        claim_id=_claim(db, "C1").id,
        reason="Payer reversal",
        user_id=None,
        confirm_held=True,
    )
    db.commit()
    claim = _claim(db, "C1")
    assert "PAID_WITHOUT_PAYMENT" in claim.data_quality_flags

    today_ids = {item.id for item in _queue(db, "today").items}
    expired_ids = {item.id for item in _queue(db, "expired").items}
    exceptions = {item.id: item for item in _queue(db, "exceptions").items}
    assert claim.id not in today_ids
    assert claim.id not in expired_ids
    assert exceptions[claim.id].paid_amount_cents == -3000


def test_appealed_claims_are_never_expired_and_rank_after_deadline_claims(db):
    _seed_account(db)
    received = lambda days_left: (TODAY - timedelta(days=180 - days_left)).isoformat()  # noqa: E731
    rows = [
        _claim_row("APPEALED-PAST", status="Appealed", received=received(-20)),
        _claim_row("APPEALED-SOON", status="Appealed", received=received(3)),
        _claim_row("NEW-SOON", received=received(5)),
        _claim_row("NEW-LATER", received=received(150)),
        _claim_row("REVIEW-PAST", status="In Review", received=received(-2)),
    ]
    _import(db, "claims", CLAIMS_HEADER + "\n" + "\n".join(rows) + "\n")

    today = _queue(db, "today")
    order = [item.normalized_claim_number for item in today.items]
    assert order[:2] == ["NEW-SOON", "NEW-LATER"]
    assert set(order[2:]) == {"APPEALED-PAST", "APPEALED-SOON"}
    # An Appealed claim inside 14 days is not counted as critical.
    assert today.summary.critical_14d_count == 1

    expired = [item.normalized_claim_number for item in _queue(db, "expired").items]
    assert expired == ["REVIEW-PAST"]


def test_ai_claim_facts_say_an_appealed_claim_met_its_filing_deadline():
    from app.services.ai_service import _deadline_bucket

    assert _deadline_bucket("Appealed", -10) == "appeal_filed_deadline_met"
    assert _deadline_bucket("In Review", -10) == "expired"
    assert _deadline_bucket("New", 12) == "urgent_0_to_30_days"
