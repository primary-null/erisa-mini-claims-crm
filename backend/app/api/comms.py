"""Click-to-call / SMS endpoints and signature-verified Twilio webhooks.

Outbound actions go through the provider-neutral ``CommunicationsPort`` (default:
offline stub). Each successful action writes a ``CommsEvent`` plus an Activity
(``Call`` for voice, ``Chat`` for SMS) with ``source="comms"``. Message bodies live
only on ``activities.note``; logs and audit rows never carry notes or numbers.
"""

import logging
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.clock import get_today, utc_now
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.activity import Activity
from app.models.claim import Claim
from app.models.comms import CommsEvent
from app.models.user import User
from app.services.audit import record_audit_log
from app.services.comms.e164 import normalize_e164
from app.services.comms.factory import get_comms_port
from app.services.comms.port import CommsResult, CommunicationsPort
from app.services.comms.stub import STUB_FROM_E164
from app.services.comms.twilio_adapter import (
    build_dial_twiml,
    empty_twiml,
    verify_twilio_signature,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["comms"])

SMS_MAX_LENGTH = 1600
INBOUND_SMS_LOOKBACK = timedelta(days=14)
SMS_FAILED_STATUSES = ("failed", "undelivered", "canceled")
XML_MEDIA_TYPE = "application/xml"


# -- schemas -------------------------------------------------------------------


def _validate_e164(value: str | None, *, required: bool) -> str | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise ValueError("phone number must be E.164, e.g. +12145550123")
        return None
    normalized = normalize_e164(value)
    if normalized is None:
        raise ValueError("phone number must be E.164, e.g. +12145550123")
    return normalized


class CallRequest(BaseModel):
    """Start a click-to-call: ring ``from_e164`` (analyst desk), then dial ``to_e164``.

    ``from_e164`` is the analyst's own phone (the first leg), not the caller ID; the
    number the provider shows is always ``TWILIO_FROM_E164``.
    """

    to_e164: str
    from_e164: str | None = None

    @field_validator("to_e164", mode="before")
    @classmethod
    def _to(cls, value):
        return _validate_e164(value, required=True)

    @field_validator("from_e164", mode="before")
    @classmethod
    def _from(cls, value):
        return _validate_e164(value, required=False)


class SmsRequest(BaseModel):
    """Send an SMS to ``to_e164``; the body is stored on the Chat activity note.

    There is deliberately no sender field. The sender is always ``TWILIO_FROM_E164``
    (or the stub default); a ``from_e164`` in the request body is ignored.
    """

    to_e164: str
    body: str = Field(max_length=SMS_MAX_LENGTH)

    @field_validator("to_e164", mode="before")
    @classmethod
    def _to(cls, value):
        return _validate_e164(value, required=True)

    @field_validator("body")
    @classmethod
    def _body(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("SMS body must not be empty")
        return stripped


class CommsActionOut(BaseModel):
    """Result of an outbound call/SMS request."""

    ok: bool
    provider: str
    provider_sid: str | None
    status: str
    activity_id: int | None
    comms_event_id: int


class CommsEventOut(BaseModel):
    """Stored call/SMS leg (no message body)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    claim_id: int
    user_id: int | None
    activity_id: int | None
    channel: str
    direction: str
    e164_from: str
    e164_to: str
    provider: str
    provider_sid: str | None
    status: str
    created_at: datetime


# -- dependencies / helpers ----------------------------------------------------


def get_comms_port_dependency(settings: Settings = Depends(get_settings)) -> CommunicationsPort:
    """Resolve the configured provider; misconfiguration surfaces as 503."""
    try:
        return get_comms_port(settings)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def _provider_name(port: CommunicationsPort) -> str:
    return str(getattr(port, "provider", type(port).__name__))


def _default_from(settings: Settings) -> str:
    return normalize_e164(settings.twilio_from_e164) or STUB_FROM_E164


def _require_claim(db: Session, claim_id: int) -> Claim:
    claim = db.get(Claim, claim_id)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found")
    return claim


def _record_outbound(
    db: Session,
    *,
    claim: Claim,
    user: User,
    channel: str,
    from_e164: str,
    to_e164: str,
    result: CommsResult,
    activity_type: str,
    note: str,
    today: date,
) -> CommsActionOut:
    """Persist CommsEvent (+ Activity on success) and audit without PHI or numbers."""
    activity: Activity | None = None
    if result.ok:
        activity = Activity(
            claim_id=claim.id,
            user_id=user.id,
            author_name=user.full_name,
            activity_date=today,
            type=activity_type,
            note=note,
            source="comms",
            source_fingerprint=None,
        )
        db.add(activity)
        db.flush()

    event = CommsEvent(
        claim_id=claim.id,
        user_id=user.id,
        activity_id=activity.id if activity else None,
        channel=channel,
        direction="out",
        e164_from=from_e164,
        e164_to=to_e164,
        provider=result.provider,
        provider_sid=result.provider_sid,
        status=result.status,
    )
    db.add(event)
    db.flush()

    record_audit_log(
        db,
        user_id=user.id,
        action=f"comms.{channel}",
        entity_type="comms_event",
        entity_id=event.id,
        details={
            "claim_id": claim.id,
            "provider": result.provider,
            "status": result.status,
            "ok": result.ok,
            "activity_id": event.activity_id,
        },
    )
    db.commit()
    logger.info(
        "comms %s claim_id=%s provider=%s ok=%s status=%s",
        channel,
        claim.id,
        result.provider,
        result.ok,
        result.status,
    )

    if not result.ok:
        raise HTTPException(
            status_code=502,
            detail={
                "ok": False,
                "provider": result.provider,
                "status": result.status,
                "error": result.error,
                "comms_event_id": event.id,
            },
        )

    return CommsActionOut(
        ok=True,
        provider=result.provider,
        provider_sid=result.provider_sid,
        status=result.status,
        activity_id=activity.id if activity else None,
        comms_event_id=event.id,
    )


# -- authenticated outbound endpoints ------------------------------------------


@router.post("/api/claims/{claim_id}/comms/call", response_model=CommsActionOut, status_code=201)
def start_call(
    claim_id: int,
    payload: CallRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    port: CommunicationsPort = Depends(get_comms_port_dependency),
    today: date = Depends(get_today),
) -> CommsActionOut:
    """Originate a click-to-call and log a ``Call`` activity."""
    claim = _require_claim(db, claim_id)
    provider = _provider_name(port)
    if payload.from_e164 is None and provider != "stub":
        raise HTTPException(
            status_code=422,
            detail="from_e164 (analyst desk phone) is required for live calls",
        )
    from_e164 = payload.from_e164 or _default_from(settings)

    result = port.originate_call(
        from_e164=from_e164,
        to_e164=payload.to_e164,
        claim_id=claim.id,
        user_id=current_user.id,
    )
    note = f"Outbound call initiated ({result.provider}) to {payload.to_e164}"
    return _record_outbound(
        db,
        claim=claim,
        user=current_user,
        channel="voice",
        from_e164=from_e164,
        to_e164=payload.to_e164,
        result=result,
        activity_type="Call",
        note=note,
        today=today,
    )


@router.post("/api/claims/{claim_id}/comms/sms", response_model=CommsActionOut, status_code=201)
def send_sms(
    claim_id: int,
    payload: SmsRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    port: CommunicationsPort = Depends(get_comms_port_dependency),
    today: date = Depends(get_today),
) -> CommsActionOut:
    """Send an SMS and log a ``Chat`` activity whose note holds the body."""
    claim = _require_claim(db, claim_id)
    # Sender comes from server config only, never from the client.
    from_e164 = _default_from(settings)

    result = port.send_sms(
        from_e164=from_e164,
        to_e164=payload.to_e164,
        body=payload.body,
        claim_id=claim.id,
        user_id=current_user.id,
    )
    note = f"SMS sent ({result.provider}) to {payload.to_e164}: {payload.body}"
    return _record_outbound(
        db,
        claim=claim,
        user=current_user,
        channel="sms",
        from_e164=from_e164,
        to_e164=payload.to_e164,
        result=result,
        activity_type="Chat",
        note=note,
        today=today,
    )


@router.get("/api/claims/{claim_id}/comms", response_model=list[CommsEventOut])
def list_claim_comms(
    claim_id: int,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[CommsEventOut]:
    """Newest-first call/SMS legs for a claim (bodies are on the linked activities)."""
    _require_claim(db, claim_id)
    rows = db.scalars(
        select(CommsEvent)
        .where(CommsEvent.claim_id == claim_id)
        .order_by(CommsEvent.created_at.desc(), CommsEvent.id.desc())
    ).all()
    return [CommsEventOut.model_validate(row) for row in rows]


# -- unauthenticated, signature-verified provider callbacks --------------------


def _signed_url(request: Request, settings: Settings) -> str:
    """The URL Twilio signed: PUBLIC_BASE_URL + path + raw query string."""
    url = settings.public_base_url.rstrip("/") + request.url.path
    if request.url.query:
        url += "?" + request.url.query
    return url


async def _verified_params(request: Request, settings: Settings) -> dict[str, str]:
    """Return POST params after verifying X-Twilio-Signature, else raise 403."""
    params: list[tuple[str, str]] = []
    if request.method == "POST":
        form = await request.form()
        params = [(key, str(value)) for key, value in form.multi_items()]
    if not verify_twilio_signature(
        settings.twilio_auth_token.strip(),
        _signed_url(request, settings),
        params,
        request.headers.get("X-Twilio-Signature"),
    ):
        raise HTTPException(status_code=403, detail="Invalid Twilio signature")
    return dict(params)


def _xml(content: str) -> Response:
    return Response(content=content, media_type=XML_MEDIA_TYPE)


# Twilio may fetch TwiML with GET or POST. Two registrations with distinct operation ids
# keep the OpenAPI schema free of a duplicate-id warning.
@router.get("/api/comms/twilio/voice/twiml", operation_id="voice_twiml_get")
@router.post("/api/comms/twilio/voice/twiml", operation_id="voice_twiml_post")
async def voice_twiml(
    request: Request,
    to: str,
    settings: Settings = Depends(get_settings),
) -> Response:
    """TwiML fetched by Twilio once the analyst answers: dial the payer leg."""
    await _verified_params(request, settings)
    to_e164 = normalize_e164(to)
    if to_e164 is None:
        raise HTTPException(status_code=422, detail="to must be E.164")
    return _xml(build_dial_twiml(to_e164))


@router.post("/api/comms/webhooks/twilio")
async def twilio_webhook(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    today: date = Depends(get_today),
) -> Response:
    """Status callbacks and inbound SMS. Idempotent on MessageSid/CallSid."""
    params = await _verified_params(request, settings)

    sid = params.get("MessageSid") or params.get("SmsSid") or params.get("CallSid")
    if not sid:
        return _xml(empty_twiml())
    status = (
        params.get("MessageStatus")
        or params.get("SmsStatus")
        or params.get("CallStatus")
        or ""
    ).strip()

    existing = db.scalar(select(CommsEvent).where(CommsEvent.provider_sid == sid))
    if existing is not None:
        if status and status != existing.status:
            existing.status = status[:32]
            db.commit()
        return _xml(empty_twiml())

    is_inbound_sms = "MessageSid" in params or "SmsSid" in params
    is_inbound_sms = is_inbound_sms and (status in ("", "received") or "Body" in params)
    if not is_inbound_sms:
        # Unknown call leg or status for a message we never sent: acknowledge only.
        return _xml(empty_twiml())

    from_e164 = normalize_e164(params.get("From"))
    to_e164 = normalize_e164(params.get("To"))
    if from_e164 is None or to_e164 is None:
        return _xml(empty_twiml())

    matching_claims = db.scalars(
        select(CommsEvent.claim_id)
        .where(
            CommsEvent.direction == "out",
            CommsEvent.channel == "sms",
            CommsEvent.e164_to == from_e164,
            # Twilio records a new message as "queued" and only moves it on with delivery
            # callbacks, so anything that did not fail counts as sent.
            CommsEvent.status.not_in(SMS_FAILED_STATUSES),
            CommsEvent.created_at >= utc_now() - INBOUND_SMS_LOOKBACK,
        )
        .distinct()
        .limit(2)
    ).all()
    if len(matching_claims) != 1:
        logger.info("comms inbound sms ignored: ambiguous")
        return _xml(empty_twiml())

    claim_id = matching_claims[0]
    body = (params.get("Body") or "").strip()
    activity = Activity(
        claim_id=claim_id,
        user_id=None,
        author_name="Inbound SMS",
        activity_date=today,
        type="Chat",
        note=f"Inbound SMS from {from_e164}: {body}" if body else f"Inbound SMS from {from_e164}",
        source="comms",
        source_fingerprint=None,
    )
    try:
        db.add(activity)
        db.flush()
        db.add(
            CommsEvent(
                claim_id=claim_id,
                user_id=None,
                activity_id=activity.id,
                channel="sms",
                direction="in",
                e164_from=from_e164,
                e164_to=to_e164,
                provider="twilio",
                provider_sid=sid,
                status=(status or "received")[:32],
            )
        )
        db.commit()
    except IntegrityError:
        # Concurrent delivery of the same MessageSid: first writer wins.
        db.rollback()
    return _xml(empty_twiml())
