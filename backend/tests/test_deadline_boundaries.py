"""Deadline boundary and work-queue ordering tests with a fixed business clock."""

from datetime import date, timedelta

from app.core.clock import get_today
from app.services.importer import CsvInput, import_csv_inputs

FIXED_TODAY = date(2026, 12, 7)

_ACCOUNTS_HEADER = "account_id,hospital_name,city,state\n"
_CLAIMS_HEADER = (
    "account_id,claim_number,patient_ref,payer_name,date_of_service,billed_amount,"
    "expected_amount,denial_date,denial_received_date,denial_reason,status,"
    "next_follow_up,created_at\n"
)
_PAYMENTS_HEADER = "account_id,claim_number,payment_date,amount,reference\n"


def _seed_claims(
    db,
    claims: list[dict[str, str]],
    *,
    payments: list[dict[str, str]] | None = None,
) -> None:
    """Import synthetic claims (and optional payments) through the real CSV importer."""
    accounts_csv = _ACCOUNTS_HEADER + "H10,Boundary Medical Center,Plano,TX\n"
    claim_lines = [_CLAIMS_HEADER]
    for row in claims:
        claim_lines.append(
            ",".join(
                [
                    row.get("account_id", "H10"),
                    row["claim_number"],
                    row.get("patient_ref", f"PT-{row['claim_number']}"),
                    row.get("payer_name", "Pioneer Mutual Health"),
                    row.get("date_of_service", "2026-05-01"),
                    row.get("billed_amount", "100000.00"),
                    row["expected_amount"],
                    row.get("denial_date", "2026-06-01"),
                    row["denial_received_date"],
                    row.get("denial_reason", "Medical necessity"),
                    row.get("status", "In Review"),
                    row.get("next_follow_up", ""),
                    row.get("created_at", "2026-12-01T09:00"),
                ]
            )
            + "\n"
        )

    inputs = [
        CsvInput("accounts", "accounts.csv", accounts_csv.encode("utf-8")),
        CsvInput("claims", "claims.csv", "".join(claim_lines).encode("utf-8")),
    ]
    if payments:
        payment_lines = [_PAYMENTS_HEADER]
        for pmt in payments:
            payment_lines.append(
                ",".join(
                    [
                        pmt.get("account_id", "H10"),
                        pmt["claim_number"],
                        pmt["payment_date"],
                        pmt["amount"],
                        pmt["reference"],
                    ]
                )
                + "\n"
            )
        inputs.append(CsvInput("payments", "payments.csv", "".join(payment_lines).encode("utf-8")))

    import_csv_inputs(db, inputs, source="cli")


def test_received_180_days_ago_is_due_today_in_urgent_band_not_expired(
    auth_client, app_instance, db
):
    app_instance.dependency_overrides[get_today] = lambda: FIXED_TODAY
    received_180_ago = FIXED_TODAY - timedelta(days=180)  # 2026-06-10 -> deadline 2026-12-07

    _seed_claims(
        db,
        [
            # Large-balance missing-date pivot separates urgent (bucket 0) from standard (bucket 2).
            {
                "claim_number": "NO-DATE",
                "expected_amount": "90000.00",
                "denial_received_date": "",
            },
            {
                "claim_number": "DUE-TODAY",
                "expected_amount": "500.00",
                "denial_received_date": received_180_ago.isoformat(),
            },
        ],
    )

    today_resp = auth_client.get("/api/claims?view=today&page_size=50")
    assert today_resp.status_code == 200
    today_body = today_resp.json()
    today_items = today_body["items"]

    # DUE-TODAY outranks NO-DATE despite a tiny balance -> proves it is in bucket 0 (urgent band).
    assert [it["normalized_claim_number"] for it in today_items] == ["DUE-TODAY", "NO-DATE"]
    due_today = today_items[0]
    assert due_today["appeal_deadline"] == FIXED_TODAY.isoformat()
    assert due_today["days_until_deadline"] == 0
    assert today_body["summary"]["critical_14d_count"] == 1
    assert today_body["summary"]["view_counts"]["today"] == 2
    assert today_body["summary"]["view_counts"]["expired"] == 0

    expired_resp = auth_client.get("/api/claims?view=expired&page_size=50")
    assert expired_resp.status_code == 200
    assert expired_resp.json()["total"] == 0
    assert expired_resp.json()["items"] == []

    detail_resp = auth_client.get(f"/api/claims/{due_today['id']}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["appeal_deadline"] == FIXED_TODAY.isoformat()
    assert detail_resp.json()["days_until_deadline"] == 0


def test_received_181_days_ago_is_in_expired_window(auth_client, app_instance, db):
    app_instance.dependency_overrides[get_today] = lambda: FIXED_TODAY
    received_181_ago = FIXED_TODAY - timedelta(days=181)  # 2026-06-09 -> deadline 2026-12-06
    received_180_ago = FIXED_TODAY - timedelta(days=180)  # 2026-06-10 -> deadline 2026-12-07

    _seed_claims(
        db,
        [
            {
                "claim_number": "EXPIRED-1D",
                "expected_amount": "5000.00",
                "denial_received_date": received_181_ago.isoformat(),
            },
            {
                "claim_number": "DUE-TODAY",
                "expected_amount": "2000.00",
                "denial_received_date": received_180_ago.isoformat(),
            },
        ],
    )

    today_items = auth_client.get("/api/claims?view=today&page_size=50").json()["items"]
    assert [it["normalized_claim_number"] for it in today_items] == ["DUE-TODAY"]

    expired_body = auth_client.get("/api/claims?view=expired&page_size=50").json()
    assert expired_body["total"] == 1
    expired_item = expired_body["items"][0]
    assert expired_item["normalized_claim_number"] == "EXPIRED-1D"
    assert expired_item["appeal_deadline"] == (FIXED_TODAY - timedelta(days=1)).isoformat()
    assert expired_item["days_until_deadline"] == -1
    assert expired_body["summary"]["view_counts"]["expired"] == 1
    assert expired_body["summary"]["view_counts"]["today"] == 1

    # Advancing the business clock by 1 day moves DUE-TODAY into Expired Window with -1 days.
    app_instance.dependency_overrides[get_today] = lambda: FIXED_TODAY + timedelta(days=1)
    assert auth_client.get("/api/claims?view=today&page_size=50").json()["items"] == []
    expired_next = auth_client.get("/api/claims?view=expired&page_size=50").json()["items"]
    assert [(it["normalized_claim_number"], it["days_until_deadline"]) for it in expired_next] == [
        ("EXPIRED-1D", -2),
        ("DUE-TODAY", -1),
    ]


def test_deadline_30_days_is_urgent_and_31_days_is_standard(auth_client, app_instance, db):
    app_instance.dependency_overrides[get_today] = lambda: FIXED_TODAY
    received_for_30d = FIXED_TODAY - timedelta(days=150)  # deadline = today + 30
    received_for_31d = FIXED_TODAY - timedelta(days=149)  # deadline = today + 31

    _seed_claims(
        db,
        [
            # Insert in reverse priority order so DB id cannot mask sorting rules.
            {
                "claim_number": "DUE-31D",
                "expected_amount": "99000.00",
                "denial_received_date": received_for_31d.isoformat(),
            },
            {
                "claim_number": "NO-DATE",
                "expected_amount": "10000.00",
                "denial_received_date": "",
            },
            {
                "claim_number": "DUE-30D",
                "expected_amount": "250.00",
                "denial_received_date": received_for_30d.isoformat(),
            },
        ],
    )

    items = auth_client.get("/api/claims?view=today&page_size=50").json()["items"]
    # Bucket 0 (urgent: 0..30d) -> Bucket 1 (NULL deadline) -> Bucket 2 (standard: >30d)
    assert [(it["normalized_claim_number"], it["days_until_deadline"]) for it in items] == [
        ("DUE-30D", 30),
        ("NO-DATE", None),
        ("DUE-31D", 31),
    ]

    # One day later, DUE-31D reaches 30 days and crosses from standard into the urgent band.
    app_instance.dependency_overrides[get_today] = lambda: FIXED_TODAY + timedelta(days=1)
    next_items = auth_client.get("/api/claims?view=today&page_size=50").json()["items"]
    assert [(it["normalized_claim_number"], it["days_until_deadline"]) for it in next_items] == [
        ("DUE-30D", 29),
        ("DUE-31D", 30),
        ("NO-DATE", None),
    ]


def test_earlier_deadline_small_balance_sorts_before_later_deadline_large_balance(
    auth_client, app_instance, db
):
    app_instance.dependency_overrides[get_today] = lambda: FIXED_TODAY

    _seed_claims(
        db,
        [
            # Insert later/larger claims first so DB id order opposes the required sort order.
            {
                "claim_number": "DUE-40D-LARGE",
                "expected_amount": "80000.00",
                "denial_received_date": (FIXED_TODAY - timedelta(days=140)).isoformat(),
            },
            {
                "claim_number": "DUE-35D-SMALL",
                "expected_amount": "200.00",
                "denial_received_date": (FIXED_TODAY - timedelta(days=145)).isoformat(),
            },
            {
                "claim_number": "DUE-10D-LARGE",
                "expected_amount": "95000.00",
                "denial_received_date": (FIXED_TODAY - timedelta(days=170)).isoformat(),
            },
            {
                "claim_number": "DUE-5D-SMALL",
                "expected_amount": "150.00",
                "denial_received_date": (FIXED_TODAY - timedelta(days=175)).isoformat(),
            },
        ],
    )

    items = auth_client.get("/api/claims?view=today&page_size=50").json()["items"]
    assert [(it["normalized_claim_number"], it["days_until_deadline"]) for it in items] == [
        ("DUE-5D-SMALL", 5),
        ("DUE-10D-LARGE", 10),
        ("DUE-35D-SMALL", 35),
        ("DUE-40D-LARGE", 40),
    ]


def test_equal_deadlines_tie_break_by_remaining_balance_desc_then_id_asc(
    auth_client, app_instance, db
):
    app_instance.dependency_overrides[get_today] = lambda: FIXED_TODAY
    received_12d = (FIXED_TODAY - timedelta(days=168)).isoformat()  # days_until_deadline == 12
    received_45d = (FIXED_TODAY - timedelta(days=135)).isoformat()  # days_until_deadline == 45

    _seed_claims(
        db,
        [
            # Highest expected ($20,000) and lowest id, but $15,000 paid leaves only $5,000 owed.
            {
                "claim_number": "URG-PARTIAL",
                "expected_amount": "20000.00",
                "denial_received_date": received_12d,
            },
            # Equal deadline AND equal remaining balance ($8,000): lower id sorts first.
            {
                "claim_number": "URG-TIE-FIRST",
                "expected_amount": "8000.00",
                "denial_received_date": received_12d,
            },
            {
                "claim_number": "URG-TIE-SECOND",
                "expected_amount": "8000.00",
                "denial_received_date": received_12d,
            },
            # Largest remaining balance ($12,000) inserted last -> must still sort first.
            {
                "claim_number": "URG-LARGEST",
                "expected_amount": "12000.00",
                "denial_received_date": received_12d,
            },
            # Standard band equal deadline tie-break.
            {
                "claim_number": "STD-SMALL",
                "expected_amount": "3000.00",
                "denial_received_date": received_45d,
            },
            {
                "claim_number": "STD-LARGE",
                "expected_amount": "9000.00",
                "denial_received_date": received_45d,
            },
        ],
        payments=[
            {
                "claim_number": "URG-PARTIAL",
                "payment_date": "2026-11-15",
                "amount": "15000.00",
                "reference": "PMT-TIE-1",
            }
        ],
    )

    items = auth_client.get("/api/claims?view=today&page_size=50").json()["items"]
    assert [
        (it["normalized_claim_number"], it["days_until_deadline"], it["remaining_owed_cents"])
        for it in items
    ] == [
        ("URG-LARGEST", 12, 1200000),
        ("URG-TIE-FIRST", 12, 800000),
        ("URG-TIE-SECOND", 12, 800000),
        ("URG-PARTIAL", 12, 500000),
        ("STD-LARGE", 45, 900000),
        ("STD-SMALL", 45, 300000),
    ]

    by_cn = {it["normalized_claim_number"]: it for it in items}
    assert by_cn["URG-TIE-FIRST"]["id"] < by_cn["URG-TIE-SECOND"]["id"]
    assert by_cn["URG-PARTIAL"]["id"] < by_cn["URG-LARGEST"]["id"]
