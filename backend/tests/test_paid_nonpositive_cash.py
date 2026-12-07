"""Marking a claim Paid needs an acknowledgment when net matched cash is $0.00 or less."""

from datetime import date, datetime

import pytest

from app.models.account import Account
from app.models.claim import Claim
from app.models.payment import Payment
from app.services.normalization import compute_cash_flags


@pytest.mark.parametrize(
    ("paid", "expected"),
    [
        (0, ["PAID_WITHOUT_PAYMENT"]),
        (-125000, ["PAID_WITHOUT_PAYMENT"]),
        (-1, ["PAID_WITHOUT_PAYMENT"]),
        (1, ["PAID_WITH_REMAINING_BALANCE"]),
        (200000, []),
    ],
)
def test_paid_cash_flags_treat_negative_net_like_zero(paid, expected):
    assert (
        compute_cash_flags(status="Paid", expected_amount_cents=200000, matched_paid_cents=paid)
        == expected
    )


def test_negative_net_on_final_denial_is_not_payment_on_final_denial():
    assert compute_cash_flags(
        status="Denied - Final", expected_amount_cents=200000, matched_paid_cents=-500
    ) == []


def _claim_with_held_reversal(db) -> tuple[int, int]:
    db.add(Account(id="H01", hospital_name="Hospital H01", city="Town", state="TX"))
    claim = Claim(
        account_id="H01",
        raw_claim_number="555",
        normalized_claim_number="555",
        patient_ref="PT-NEG",
        payer_id=None,
        billed_amount_cents=300000,
        expected_amount_cents=200000,
        denial_reason="Fixture",
        status="In Review",
        appeal_deadline=date(2026, 12, 30),
        source_created_at=datetime(2026, 11, 1),
        data_quality_flags=[],
    )
    db.add(claim)
    db.flush()
    reversal = Payment(
        claim_id=None,
        account_id="H01",
        raw_claim_number="555",
        normalized_claim_number="555",
        payment_date=date(2026, 11, 20),
        amount_cents=-125000,
        reference_raw="REV-1",
        reference_normalized="REV-1",
        source_key="REV-1|x",
        data_quality_flags=["NEGATIVE_PAYMENT"],
        is_unmatched=True,
    )
    db.add(reversal)
    db.commit()
    return claim.id, reversal.id


def test_paid_with_negative_net_cash_requires_acknowledgment(auth_client, db):
    claim_id, reversal_id = _claim_with_held_reversal(db)
    attach = auth_client.post(
        f"/api/payments/{reversal_id}/attach",
        json={"claim_id": claim_id, "reason": "Payer recoupment", "confirm_held": True},
    )
    assert attach.status_code == 200, attach.text

    refused = auth_client.post(f"/api/claims/{claim_id}/status", json={"status": "Paid"})
    assert refused.status_code == 422
    assert "$0.00 or less" in refused.json()["detail"]
    assert "-$1,250.00" in refused.json()["detail"]
    db.expire_all()
    assert db.get(Claim, claim_id).status == "In Review"

    accepted = auth_client.post(
        f"/api/claims/{claim_id}/status", json={"status": "Paid", "confirm_zero_cash": True}
    )
    assert accepted.status_code == 200, accepted.text
    body = accepted.json()
    assert body["status"] == "Paid"
    assert body["paid_amount_cents"] == -125000
    db.expire_all()
    assert "PAID_WITHOUT_PAYMENT" in db.get(Claim, claim_id).data_quality_flags
