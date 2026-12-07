"""Tests for the provider-neutral communications port, Twilio adapter, and webhooks.

No test here touches the network: the stub never does HTTP, and the Twilio adapter
is exercised through ``httpx.MockTransport``.
"""

from datetime import timedelta
from urllib.parse import parse_qs

import httpx
import pytest
from sqlalchemy import select

from app.api.comms import get_comms_port_dependency
from app.core.clock import utc_now
from app.core.config import get_settings
from app.models.activity import Activity
from app.models.audit import AuditLog
from app.models.claim import Claim
from app.models.comms import CommsEvent
from app.services.comms import StubPort, TwilioAdapter, get_comms_port, normalize_e164
from app.services.comms.twilio_adapter import build_dial_twiml, compute_twilio_signature, empty_twiml
from app.services.importer import import_directory
from tests.conftest import DATA_DIR

PUBLIC_BASE = "http://127.0.0.1:8000"
WEBHOOK_URL = f"{PUBLIC_BASE}/api/comms/webhooks/twilio"
TEST_AUTH_TOKEN = "test-twilio-auth-token"
PAYER = "+12145550123"
DESK = "+15551210001"


@pytest.fixture()
def no_network(monkeypatch):
    """Fail loudly if anything tries to send an httpx request."""

    def _blocked(*_args, **_kwargs):
        raise AssertionError("network access attempted during test")

    # Block the real network transports (TestClient uses its own in-process transport).
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", _blocked)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", _blocked)


@pytest.fixture()
def stub_settings(app_instance, test_settings):
    """Force COMMS_PROVIDER=stub regardless of any local .env."""
    settings = test_settings.model_copy(
        update={"comms_provider": "stub", "public_base_url": PUBLIC_BASE}
    )
    app_instance.dependency_overrides[get_settings] = lambda: settings
    return settings


@pytest.fixture()
def twilio_settings(app_instance, test_settings):
    """Twilio-flavoured settings with a fake auth token (for signature checks)."""
    settings = test_settings.model_copy(
        update={
            "comms_provider": "twilio",
            "twilio_account_sid": "ACtest000000000000000000000000000",
            "twilio_auth_token": TEST_AUTH_TOKEN,
            "twilio_from_e164": "+15555550100",
            "public_base_url": PUBLIC_BASE,
        }
    )
    app_instance.dependency_overrides[get_settings] = lambda: settings
    return settings


@pytest.fixture()
def claim_id(db) -> int:
    import_directory(db, DATA_DIR, source="cli")
    db.commit()
    first = db.scalar(select(Claim.id).order_by(Claim.id).limit(1))
    assert first is not None
    return first


# -- E.164 ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("+15551210001", "+15551210001"),
        ("2145550123", "+12145550123"),
        ("(214) 555-0123", "+12145550123"),
        ("1-214-555-0123", "+12145550123"),
        ("+442071838750", "+442071838750"),
        ("555-0199", None),
        ("", None),
        ("   ", None),
        (None, None),
        ("+1555CALLNOW", None),
        ("abc", None),
        ("+1214555012", None),
        ("+0123456789", None),
    ],
)
def test_normalize_e164(raw, expected):
    assert normalize_e164(raw) == expected


# -- factory -------------------------------------------------------------------


def test_factory_selects_provider(test_settings):
    assert isinstance(get_comms_port(test_settings.model_copy(update={"comms_provider": ""})), StubPort)
    assert isinstance(get_comms_port(test_settings.model_copy(update={"comms_provider": "stub"})), StubPort)

    with pytest.raises(RuntimeError, match="TWILIO_AUTH_TOKEN"):
        get_comms_port(
            test_settings.model_copy(
                update={
                    "comms_provider": "twilio",
                    "twilio_account_sid": "AC1",
                    "twilio_auth_token": "",
                    "twilio_from_e164": "+15555550100",
                }
            )
        )
    with pytest.raises(RuntimeError, match="Unknown COMMS_PROVIDER"):
        get_comms_port(test_settings.model_copy(update={"comms_provider": "carrier-pigeon"}))

    port = get_comms_port(
        test_settings.model_copy(
            update={
                "comms_provider": "twilio",
                "twilio_account_sid": "AC1",
                "twilio_auth_token": "tok",
                "twilio_from_e164": "+15555550100",
            }
        )
    )
    assert isinstance(port, TwilioAdapter)


# -- stub endpoints --------------------------------------------------------------


def test_stub_call_writes_event_and_call_activity(
    auth_client, db, claim_id, stub_settings, no_network
):
    resp = auth_client.post(
        f"/api/claims/{claim_id}/comms/call",
        json={"to_e164": "(214) 555-0123", "from_e164": DESK},
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["ok"] is True
    assert data["provider"] == "stub"
    assert data["status"] == "logged"
    assert data["provider_sid"].startswith("stub-call-")
    assert data["activity_id"]

    db.expire_all()
    event = db.scalar(select(CommsEvent).where(CommsEvent.provider_sid == data["provider_sid"]))
    assert event is not None
    assert event.claim_id == claim_id
    assert event.channel == "voice"
    assert event.direction == "out"
    assert event.e164_from == DESK
    assert event.e164_to == PAYER
    assert event.activity_id == data["activity_id"]

    activity = db.get(Activity, data["activity_id"])
    assert activity.type == "Call"
    assert activity.source == "comms"
    assert activity.note == f"Outbound call initiated (stub) to {PAYER}"
    assert activity.author_name  # stamped from current_user

    audit = db.scalar(select(AuditLog).where(AuditLog.action == "comms.voice"))
    assert audit is not None
    assert audit.details["claim_id"] == claim_id
    assert PAYER not in str(audit.details) and DESK not in str(audit.details)

    # Shows up on claim detail like any other activity.
    detail = auth_client.get(f"/api/claims/{claim_id}").json()
    assert any(a["id"] == data["activity_id"] and a["source"] == "comms" for a in detail["activities"])

    listing = auth_client.get(f"/api/claims/{claim_id}/comms")
    assert listing.status_code == 200
    assert [row["provider_sid"] for row in listing.json()] == [data["provider_sid"]]


def test_stub_call_without_from_uses_default(auth_client, claim_id, stub_settings, no_network):
    resp = auth_client.post(f"/api/claims/{claim_id}/comms/call", json={"to_e164": PAYER})
    assert resp.status_code == 201, resp.text


def test_stub_sms_maps_to_chat_activity(auth_client, db, claim_id, stub_settings, no_network):
    resp = auth_client.post(
        f"/api/claims/{claim_id}/comms/sms",
        json={"to_e164": PAYER, "body": "  Following up on appeal status.  "},
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["provider_sid"].startswith("stub-sms-")

    db.expire_all()
    activity = db.get(Activity, data["activity_id"])
    assert activity.type == "Chat"
    assert activity.source == "comms"
    assert activity.note.endswith("Following up on appeal status.")

    event = db.scalar(select(CommsEvent).where(CommsEvent.provider_sid == data["provider_sid"]))
    assert event.channel == "sms"
    assert not hasattr(event, "body")


def test_invalid_e164_and_empty_body_422(auth_client, claim_id, stub_settings, no_network):
    bad_call = auth_client.post(f"/api/claims/{claim_id}/comms/call", json={"to_e164": "555-0199"})
    assert bad_call.status_code == 422

    bad_from = auth_client.post(
        f"/api/claims/{claim_id}/comms/call", json={"to_e164": PAYER, "from_e164": "desk"}
    )
    assert bad_from.status_code == 422

    bad_sms = auth_client.post(
        f"/api/claims/{claim_id}/comms/sms", json={"to_e164": "555-0199", "body": "hi"}
    )
    assert bad_sms.status_code == 422

    empty_body = auth_client.post(
        f"/api/claims/{claim_id}/comms/sms", json={"to_e164": PAYER, "body": "   "}
    )
    assert empty_body.status_code == 422


def test_comms_requires_auth_and_claim(client, auth_client, stub_settings, no_network):
    assert client.post("/api/claims/1/comms/call", json={"to_e164": PAYER}).status_code == 401
    assert (
        client.post("/api/claims/1/comms/sms", json={"to_e164": PAYER, "body": "x"}).status_code
        == 401
    )
    assert client.get("/api/claims/1/comms").status_code == 401
    assert (
        auth_client.post("/api/claims/999999/comms/call", json={"to_e164": PAYER}).status_code
        == 404
    )


def test_misconfigured_provider_returns_503(auth_client, app_instance, test_settings, claim_id):
    broken = test_settings.model_copy(update={"comms_provider": "twilio", "twilio_auth_token": ""})
    app_instance.dependency_overrides[get_settings] = lambda: broken
    resp = auth_client.post(f"/api/claims/{claim_id}/comms/call", json={"to_e164": PAYER, "from_e164": DESK})
    assert resp.status_code == 503
    assert "TWILIO" in resp.json()["detail"]


# -- Twilio adapter (mocked transport) -----------------------------------------


def _mock_twilio(captured: list[httpx.Request], status_code: int = 201, payload: dict | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(status_code, json=payload or {})

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_twilio_adapter_call_and_sms_payloads():
    captured: list[httpx.Request] = []
    client = _mock_twilio(captured, 201, {"sid": "CA123", "status": "queued"})
    adapter = TwilioAdapter(
        account_sid="ACabc",
        auth_token="tok",
        from_e164="+15555550100",
        public_base_url=PUBLIC_BASE + "/",
        client=client,
    )

    result = adapter.originate_call(from_e164="+15555550199", to_e164=PAYER, claim_id=1, user_id=1)
    assert result.ok and result.provider == "twilio"
    assert result.provider_sid == "CA123" and result.status == "queued"

    req = captured[-1]
    assert req.method == "POST"
    assert str(req.url) == "https://api.twilio.com/2010-04-01/Accounts/ACabc/Calls.json"
    assert req.headers["Authorization"].startswith("Basic ")
    form = parse_qs(req.content.decode())
    assert form["From"] == ["+15555550100"]  # Twilio number as caller ID
    assert form["To"] == ["+15555550199"]  # analyst desk rung first
    assert form["Url"] == [f"{PUBLIC_BASE}/api/comms/twilio/voice/twiml?to=%2B12145550123"]
    assert form["StatusCallback"] == [WEBHOOK_URL]

    captured.clear()
    client2 = _mock_twilio(captured, 201, {"sid": "SM456", "status": "accepted"})
    adapter2 = TwilioAdapter(
        account_sid="ACabc",
        auth_token="tok",
        from_e164="+15555550100",
        public_base_url=PUBLIC_BASE,
        client=client2,
    )
    sms = adapter2.send_sms(
        from_e164="+15555550100", to_e164=PAYER, body="Hello", claim_id=1, user_id=1
    )
    assert sms.ok and sms.provider_sid == "SM456"
    req = captured[-1]
    assert str(req.url).endswith("/Accounts/ACabc/Messages.json")
    form = parse_qs(req.content.decode())
    assert form == {
        "From": ["+15555550100"],
        "To": [PAYER],
        "Body": ["Hello"],
        "StatusCallback": [WEBHOOK_URL],
    }


def test_twilio_adapter_error_does_not_leak_token():
    captured: list[httpx.Request] = []
    client = _mock_twilio(captured, 400, {"code": 21211, "message": "Invalid 'To' Phone Number"})
    adapter = TwilioAdapter(
        account_sid="ACabc",
        auth_token="very-secret-token",
        from_e164="+15555550100",
        public_base_url=PUBLIC_BASE,
        client=client,
    )
    result = adapter.send_sms(from_e164="+15555550100", to_e164=PAYER, body="x", claim_id=1, user_id=1)
    assert result.ok is False
    assert result.status == "failed"
    assert "Invalid 'To' Phone Number" in result.error
    assert "very-secret-token" not in result.error


def test_api_call_through_mocked_twilio(auth_client, app_instance, db, claim_id, twilio_settings):
    captured: list[httpx.Request] = []
    adapter = TwilioAdapter(
        account_sid=twilio_settings.twilio_account_sid,
        auth_token=TEST_AUTH_TOKEN,
        from_e164=twilio_settings.twilio_from_e164,
        public_base_url=PUBLIC_BASE,
        client=_mock_twilio(captured, 201, {"sid": "CAapi1", "status": "queued"}),
    )
    app_instance.dependency_overrides[get_comms_port_dependency] = lambda: adapter

    # Live calls need the analyst desk leg.
    missing_desk = auth_client.post(f"/api/claims/{claim_id}/comms/call", json={"to_e164": PAYER})
    assert missing_desk.status_code == 422
    assert captured == []

    resp = auth_client.post(
        f"/api/claims/{claim_id}/comms/call", json={"to_e164": PAYER, "from_e164": DESK}
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["provider"] == "twilio" and data["provider_sid"] == "CAapi1"
    assert len(captured) == 1
    assert captured[0].url.host == "api.twilio.com"  # mocked; never left the process

    db.expire_all()
    activity = db.get(Activity, data["activity_id"])
    assert activity.note == f"Outbound call initiated (twilio) to {PAYER}"
    assert TEST_AUTH_TOKEN not in activity.note


def test_api_provider_failure_returns_502_without_activity(
    auth_client, app_instance, db, claim_id, twilio_settings
):
    adapter = TwilioAdapter(
        account_sid=twilio_settings.twilio_account_sid,
        auth_token=TEST_AUTH_TOKEN,
        from_e164=twilio_settings.twilio_from_e164,
        public_base_url=PUBLIC_BASE,
        client=_mock_twilio([], 401, {"message": "Authenticate"}),
    )
    app_instance.dependency_overrides[get_comms_port_dependency] = lambda: adapter
    before = db.scalar(select(Activity.id).order_by(Activity.id.desc()).limit(1))
    resp = auth_client.post(
        f"/api/claims/{claim_id}/comms/sms", json={"to_e164": PAYER, "body": "hi"}
    )
    assert resp.status_code == 502
    assert resp.json()["detail"]["ok"] is False
    db.expire_all()
    after = db.scalar(select(Activity.id).order_by(Activity.id.desc()).limit(1))
    assert before == after
    failed = db.scalar(select(CommsEvent).where(CommsEvent.status == "failed"))
    assert failed is not None and failed.activity_id is None


# -- signatures, webhooks, TwiML -------------------------------------------------


@pytest.mark.parametrize(
    ("caller", "expected"),
    [
        # Twilio webhook-security docs example.
        ("+12349013030", "0/KCTR6DLpKmkAf8muzZqo1nDgQ="),
        # twilio-python RequestValidator test vector.
        ("+14158675309", "RSOYDt4T1cUTdK1PDd93/VVr8B8="),
    ],
)
def test_signature_matches_twilio_reference_vectors(caller, expected):
    url = "https://mycompany.com/myapp.php?foo=1&bar=2"
    params = {
        "CallSid": "CA1234567890ABCDE",
        "Caller": caller,
        "Digits": "1234",
        "From": caller,
        "To": "+18005551212",
    }
    assert compute_twilio_signature("12345", url, params) == expected


def test_build_dial_twiml():
    xml = build_dial_twiml(PAYER)
    assert xml.endswith(f"<Response><Dial>{PAYER}</Dial></Response>")
    assert build_dial_twiml("<x>&").count("&lt;x&gt;&amp;") == 1


def _signed_post(client, url: str, params: dict[str, str], token: str = TEST_AUTH_TOKEN):
    signature = compute_twilio_signature(token, url, params)
    path = url[len(PUBLIC_BASE):]
    return client.post(path, data=params, headers={"X-Twilio-Signature": signature})


def test_webhook_bad_signature_403(client, twilio_settings):
    params = {"MessageSid": "SMbad", "MessageStatus": "delivered"}
    resp = client.post(
        "/api/comms/webhooks/twilio", data=params, headers={"X-Twilio-Signature": "bogus"}
    )
    assert resp.status_code == 403
    missing = client.post("/api/comms/webhooks/twilio", data=params)
    assert missing.status_code == 403
    wrong_token = _signed_post(client, WEBHOOK_URL, params, token="not-the-token")
    assert wrong_token.status_code == 403


def test_webhook_rejected_when_no_auth_token(client, stub_settings):
    params = {"MessageSid": "SMx", "MessageStatus": "delivered"}
    resp = _signed_post(client, WEBHOOK_URL, params, token="")
    assert resp.status_code == 403


def test_webhook_status_and_inbound_sms_idempotent(auth_client, client, db, claim_id, twilio_settings):
    # Seed an outbound SMS event as if Twilio had accepted it.
    db.add(
        CommsEvent(
            claim_id=claim_id,
            user_id=None,
            activity_id=None,
            channel="sms",
            direction="out",
            e164_from="+15555550100",
            e164_to=PAYER,
            provider="twilio",
            provider_sid="SMout1",
            status="queued",
        )
    )
    db.commit()

    status_cb = {"MessageSid": "SMout1", "MessageStatus": "delivered", "To": PAYER}
    for _ in range(2):
        resp = _signed_post(client, WEBHOOK_URL, status_cb)
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("application/xml")
    db.expire_all()
    assert db.scalar(select(CommsEvent.status).where(CommsEvent.provider_sid == "SMout1")) == "delivered"

    inbound = {
        "MessageSid": "SMin1",
        "SmsStatus": "received",
        "From": PAYER,
        "To": "+15555550100",
        "Body": "Appeal received, reviewing.",
    }
    for _ in range(3):
        assert _signed_post(client, WEBHOOK_URL, inbound).status_code == 200

    db.expire_all()
    events = db.scalars(select(CommsEvent).where(CommsEvent.provider_sid == "SMin1")).all()
    assert len(events) == 1
    assert events[0].direction == "in" and events[0].claim_id == claim_id
    activity = db.get(Activity, events[0].activity_id)
    assert activity.type == "Chat" and activity.source == "comms"
    assert "Appeal received" in activity.note

    # Inbound from an unknown number is acknowledged but not attributed to any claim.
    stranger = dict(inbound, MessageSid="SMin2", From="+13125550111")
    assert _signed_post(client, WEBHOOK_URL, stranger).status_code == 200
    db.expire_all()
    assert db.scalar(select(CommsEvent).where(CommsEvent.provider_sid == "SMin2")) is None


@pytest.mark.parametrize(
    ("channel", "status", "age_days", "other_claim", "attached"),
    [
        ("sms", "delivered", 0, True, False),
        ("sms", "delivered", 0, False, True),
        ("voice", "completed", 0, True, True),
        ("sms", "failed", 0, True, True),
        # A queued message stays queued without delivery callbacks; it still counts.
        ("sms", "queued", 0, True, False),
        ("sms", "undelivered", 0, True, True),
        ("sms", "sent", 15, True, True),
    ],
)
def test_inbound_sms_matches_only_one_recent_sent_claim(
    client, db, claim_id, twilio_settings, caplog,
    channel, status, age_days, other_claim, attached,
):
    from_number = twilio_settings.twilio_from_e164
    second_claim = db.scalar(select(Claim.id).where(Claim.id != claim_id).limit(1))
    now = utc_now()
    db.add_all([
        CommsEvent(
            claim_id=claim_id, channel="sms", direction="out", status="sent",
            e164_from=from_number, e164_to=PAYER, provider="twilio",
            created_at=now - timedelta(days=1),
        ),
        CommsEvent(
            claim_id=second_claim if other_claim else claim_id,
            channel=channel, direction="out", status=status,
            e164_from=DESK, e164_to=PAYER, provider="twilio",
            created_at=now - timedelta(days=age_days),
        ),
    ])
    db.commit()

    body = "private-reply"
    response = _signed_post(client, WEBHOOK_URL, {
        "MessageSid": "SMreply",
        "SmsStatus": "received",
        "From": PAYER,
        "To": from_number,
        "Body": body,
    })

    assert response.status_code == 200
    assert response.text == empty_twiml()
    event = db.scalar(select(CommsEvent).where(CommsEvent.provider_sid == "SMreply"))
    if attached:
        assert event is not None and event.claim_id == claim_id
    else:
        assert event is None
        assert db.scalar(select(Activity).where(Activity.note.contains(body))) is None
        assert "comms inbound sms ignored: ambiguous" in caplog.text
    assert PAYER not in caplog.text
    assert body not in caplog.text


def test_voice_twiml_requires_signature(client, twilio_settings):
    url = f"{PUBLIC_BASE}/api/comms/twilio/voice/twiml?to=%2B12145550123"
    params = {"CallSid": "CAx", "CallStatus": "in-progress"}

    ok = _signed_post(client, url, params)
    assert ok.status_code == 200
    assert ok.headers["content-type"].startswith("application/xml")
    assert f"<Response><Dial>{PAYER}</Dial></Response>" in ok.text

    bad = client.post(
        "/api/comms/twilio/voice/twiml?to=%2B12145550123",
        data=params,
        headers={"X-Twilio-Signature": "nope"},
    )
    assert bad.status_code == 403

    get_sig = compute_twilio_signature(TEST_AUTH_TOKEN, url, {})
    got = client.get(
        "/api/comms/twilio/voice/twiml?to=%2B12145550123",
        headers={"X-Twilio-Signature": get_sig},
    )
    assert got.status_code == 200

    bad_to_url = f"{PUBLIC_BASE}/api/comms/twilio/voice/twiml?to=555-0199"
    bad_to = _signed_post(client, bad_to_url, params)
    assert bad_to.status_code == 422


# -- SMS sender is server-config only ----------------------------------------------


def test_sms_ignores_client_supplied_sender_with_twilio(
    auth_client, app_instance, db, claim_id, twilio_settings
):
    captured: list[httpx.Request] = []
    adapter = TwilioAdapter(
        account_sid=twilio_settings.twilio_account_sid,
        auth_token=TEST_AUTH_TOKEN,
        from_e164=twilio_settings.twilio_from_e164,
        public_base_url=PUBLIC_BASE,
        client=_mock_twilio(captured, 201, {"sid": "SMsender1", "status": "queued"}),
    )
    app_instance.dependency_overrides[get_comms_port_dependency] = lambda: adapter

    resp = auth_client.post(
        f"/api/claims/{claim_id}/comms/sms",
        json={"to_e164": PAYER, "body": "hi", "from_e164": "+19995550123"},
    )
    assert resp.status_code == 201, resp.text
    sent = parse_qs(captured[0].content.decode())
    assert sent["From"] == [twilio_settings.twilio_from_e164]
    assert "+19995550123" not in captured[0].content.decode().replace("%2B", "+")

    db.expire_all()
    event = db.scalar(select(CommsEvent).where(CommsEvent.provider_sid == "SMsender1"))
    assert event.e164_from == twilio_settings.twilio_from_e164


def test_stub_sms_uses_configured_sender_not_client_value(
    auth_client, db, claim_id, stub_settings, no_network
):
    configured = stub_settings.model_copy(update={"twilio_from_e164": "+15555550177"})
    auth_client.app.dependency_overrides[get_settings] = lambda: configured
    resp = auth_client.post(
        f"/api/claims/{claim_id}/comms/sms",
        json={"to_e164": PAYER, "body": "hello", "from_e164": DESK},
    )
    assert resp.status_code == 201, resp.text
    db.expire_all()
    event = db.get(CommsEvent, resp.json()["comms_event_id"])
    assert event.e164_from == "+15555550177"


def test_voice_twiml_openapi_has_distinct_operation_ids(client):
    import warnings

    client.app.openapi_schema = None
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        schema = client.app.openapi()
    assert not [w for w in caught if "Duplicate Operation ID" in str(w.message)]
    path = schema["paths"]["/api/comms/twilio/voice/twiml"]
    assert path["get"]["operationId"] == "voice_twiml_get"
    assert path["post"]["operationId"] == "voice_twiml_post"
