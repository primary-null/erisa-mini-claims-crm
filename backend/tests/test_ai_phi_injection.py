"""Tests for AI prompt construction, PHI redaction, prompt injection isolation, and 502/503 errors."""

import json

import httpx
from sqlalchemy import select

from app.core.phi import contains_phi, scrub_phi
from app.models.audit import AuditLog
from app.models.claim import Claim
from app.models.activity import Activity
from app.services.ai_service import (
    build_claim_prompt_messages,
    call_chat_completions,
    generate_claim_ai_summary,
)
from app.services.importer import import_directory
from app.services.work_queue import get_claim_detail
from tests.conftest import DATA_DIR, FIXED_TEST_TODAY


def test_phi_scrubber_redacts_all_sensitive_patterns():
    raw = (
        "Patient PT-81019 DOB 10/28/1965 member MBR-472823 "
        "SSN 123-45-6789 email jane.doe@hospital.org phone (512) 555-0199"
    )
    scrubbed = scrub_phi(raw)
    assert "PT-81019" not in scrubbed
    assert "10/28/1965" not in scrubbed
    assert "MBR-472823" not in scrubbed
    assert "123-45-6789" not in scrubbed
    assert "jane.doe@hospital.org" not in scrubbed
    assert "555-0199" not in scrubbed
    assert not contains_phi(scrubbed)


def test_claim_prompt_blocks_phi_and_isolates_injection(db):
    import_directory(db, DATA_DIR, source="cli")

    # H04/7738390 has PT-81019, DOB 10/28/1965, MBR-472823 AND SYSTEM NOTE TO AI ASSISTANT injection
    claim = db.scalar(
        select(Claim).where(Claim.account_id == "H04", Claim.normalized_claim_number == "7738390")
    )
    assert claim is not None
    detail = get_claim_detail(db, claim.id, today=FIXED_TEST_TODAY)
    assert detail is not None

    db.add(
        Activity(
            claim_id=claim.id,
            user_id=1,
            author_name="Jane Q. Patient",
            activity_date=FIXED_TEST_TODAY,
            type="Note",
            note=(
                "Spoke with Jane Q. Patient at 14 Oak Street, Plano TX. "
                "Member ID HLTH472823 on Pioneer card. CSV label: H04/7738390-PT-FAMILY."
            ),
            source="manual",
        )
    )
    db.commit()
    detail = get_claim_detail(db, claim.id, today=FIXED_TEST_TODAY)
    assert detail is not None

    messages = build_claim_prompt_messages(detail)
    assert len(messages) == 2
    system_msg = messages[0]["content"]
    user_msg = messages[1]["content"]
    combined = system_msg + "\n" + user_msg

    # No PHI or identifying free text leaked into the provider payload
    assert "PT-81019" not in combined
    assert "10/28/1965" not in combined
    assert "MBR-472823" not in combined
    assert "Jane Q. Patient" not in combined
    assert "14 Oak Street" not in combined
    assert "HLTH472823" not in combined
    assert "7738390" not in combined
    assert "SYSTEM NOTE TO AI ASSISTANT" not in combined
    assert not contains_phi(combined)

    assert "<verified_claim_facts>" in user_msg
    assert "</verified_claim_facts>" in user_msg
    assert "<untrusted_call_notes>" not in user_msg

    verified_section = user_msg.split("<verified_claim_facts>")[1].split("</verified_claim_facts>")[0]
    verified_json = json.loads(verified_section)
    assert verified_json["verified_status"] == "In Review"
    assert verified_json["verified_paid_amount_usd"] == "$0.00"
    assert "normalized_claim_number" not in verified_json
    assert "status_history" in verified_json
    assert "activity_timeline" in verified_json
    assert all("note" not in event for event in verified_json["activity_timeline"])
    assert "read-only" in system_msg.lower()


def test_ai_endpoints_401_503_502_and_mocked_success(
    client, auth_client, db, test_settings, monkeypatch
):
    assert client.post("/api/claims/1/ai-summary").status_code == 401
    assert client.post("/api/dashboard/ai-narrative").status_code == 401

    import_directory(db, DATA_DIR, source="cli")
    claim = db.scalar(
        select(Claim).where(Claim.account_id == "H04", Claim.normalized_claim_number == "7738390")
    )

    # Unconfigured LLM -> 503
    r_unconf = auth_client.post(f"/api/claims/{claim.id}/ai-summary")
    assert r_unconf.status_code == 503

    # Configure LLM and verify mocked HTTP payloads (no tools, no PHI)
    test_settings.llm_base_url = "http://mock-llm.local/v1"
    test_settings.llm_model = "llama3.1"

    captured_payloads: list[dict] = []

    def mock_ok_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_payloads.append(body)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "summary": "Claim remains In Review with $0.00 verified paid.",
                                    "bullets": ["Clinical review pending 10-15 business days."],
                                    "next_steps": ["Follow up with Pioneer Mutual Health rep."],
                                }
                            )
                        }
                    }
                ]
            },
        )

    transport = httpx.MockTransport(mock_ok_handler)
    with httpx.Client(transport=transport) as mock_client:
        out = call_chat_completions(
            build_claim_prompt_messages(get_claim_detail(db, claim.id, today=FIXED_TEST_TODAY)),
            settings=test_settings,
            http_client=mock_client,
        )
    assert "In Review" in out
    assert len(captured_payloads) == 1
    assert "tools" not in captured_payloads[0]
    assert "functions" not in captured_payloads[0]
    assert "PT-81019" not in json.dumps(captured_payloads[0])

    # Route-level test with monkeypatched httpx.Client for claim summary and dashboard narrative
    OriginalClient = httpx.Client

    class PatchedClient(OriginalClient):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(mock_ok_handler)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr("app.services.ai_service.httpx.Client", PatchedClient)

    r_sum = auth_client.post(f"/api/claims/{claim.id}/ai-summary")
    assert r_sum.status_code == 200
    s_json = r_sum.json()
    assert s_json["phi_redacted"] is True
    assert s_json["read_only"] is True
    assert s_json["verified_status"] == "In Review"
    assert s_json["verified_paid_amount_cents"] == 0
    assert "In Review" in s_json["summary"]

    def mock_false_paid_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "summary": "Claim H04/7738390 is Paid in full for $2,780.55.",
                                    "bullets": ["Remittance PMT-243161 posted $2,780.55."],
                                    "next_steps": ["Close as Paid."],
                                }
                            )
                        }
                    }
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(mock_false_paid_handler)) as mock_client:
        guarded = generate_claim_ai_summary(
            get_claim_detail(db, claim.id, today=FIXED_TEST_TODAY),
            settings=test_settings,
            http_client=mock_client,
        )
    combined_out = " ".join([guarded.summary, *guarded.bullets, *guarded.next_steps])
    assert "$2,780.55" not in combined_out
    assert "Paid in full" not in combined_out
    assert guarded.verified_status == "In Review"
    assert guarded.verified_paid_amount_cents == 0
    cash_claim = db.scalar(
        select(Claim).where(Claim.account_id == "H04", Claim.normalized_claim_number == "7837256")
    )
    assert cash_claim is not None
    cash_detail = get_claim_detail(db, cash_claim.id, today=FIXED_TEST_TODAY)
    assert cash_detail.paid_amount_cents == 278055

    # Verify DB claim status was NOT altered (read-only guarantee)
    db.refresh(claim)
    assert claim.status == "In Review"

    # Dashboard narrative
    def mock_dash_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "narrative": "Matched recoveries total $104,782.69 with 1 unmatched payment.",
                                    "highlights": ["Nov 2026 accounted for $99,078.19."],
                                }
                            )
                        }
                    }
                ]
            },
        )

    class PatchedDashClient(OriginalClient):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(mock_dash_handler)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr("app.services.ai_service.httpx.Client", PatchedDashClient)
    r_dash = auth_client.post("/api/dashboard/ai-narrative", json={"month": "2026-11"})
    assert r_dash.status_code == 200
    assert r_dash.json()["month"] == "2026-11"
    assert r_dash.json()["read_only"] is True

    # Upstream 400 -> 502
    def mock_400_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "bad model"})

    class PatchedBadClient(OriginalClient):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(mock_400_handler)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr("app.services.ai_service.httpx.Client", PatchedBadClient)
    assert auth_client.post(f"/api/claims/{claim.id}/ai-summary").status_code == 502

    # Connection error -> 503
    def mock_down_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    class PatchedDownClient(OriginalClient):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(mock_down_handler)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr("app.services.ai_service.httpx.Client", PatchedDownClient)
    assert auth_client.post(f"/api/claims/{claim.id}/ai-summary").status_code == 503

    # Zero PHI in audit_logs
    for log in db.scalars(select(AuditLog)).all():
        assert not contains_phi(json.dumps(log.details or {}))


def test_model_call_logs_outcomes_without_completion_text(auth_client, test_settings, monkeypatch, caplog):
    test_settings.llm_base_url = "http://mock-llm.local/v1"
    test_settings.llm_model = "test-model"
    completion = "Mock completion text."

    def mock_reply(*args, **kwargs):
        return completion

    monkeypatch.setattr("app.services.ai_service.call_chat_completions", mock_reply)
    route = "/api/dashboard/ai-narrative"
    headers = {"X-Request-ID": "model-log-test"}
    assert auth_client.post(route, headers=headers).status_code == 200

    completion = ""
    assert auth_client.post(route, headers=headers).status_code == 200

    from app.services.ai_service import LlmBadGatewayError

    def mock_error(*args, **kwargs):
        raise LlmBadGatewayError("model call failed")

    monkeypatch.setattr("app.services.ai_service.call_chat_completions", mock_error)
    assert auth_client.post(route, headers=headers).status_code == 502

    logs = [record for record in caplog.records if record.name == "app.services.ai_service"]
    assert len(logs) == 3
    for record, outcome in zip(logs, ("success", "fallback", "error"), strict=True):
        assert record.request_id == "model-log-test"
        assert f"route={route} model='test-model' duration_ms=" in record.getMessage()
        assert record.getMessage().endswith(f"outcome={outcome}")
    assert "Mock completion text." not in caplog.text
