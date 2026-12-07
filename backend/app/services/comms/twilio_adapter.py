"""Twilio communications adapter (plain httpx; no Twilio SDK).

Classic click-to-call: Twilio first rings the analyst's desk phone, and when the
analyst answers, Twilio fetches TwiML that ``<Dial>``s the payer.

Voice example payload::

    POST https://api.twilio.com/2010-04-01/Accounts/{AccountSid}/Calls.json
    From=+15555550100
    To=+15555550199
    Url={PUBLIC_BASE_URL}/api/comms/twilio/voice/twiml?to=%2B12145550123

``From`` is the configured Twilio number (``TWILIO_FROM_E164``), ``To`` is the
analyst leg (``from_e164`` passed to ``originate_call``), and the ``to`` query
parameter on ``Url`` is the payer leg (``to_e164``). A ``StatusCallback`` pointing
at the signed webhook is also sent so call status updates are recorded.

SMS example payload::

    POST https://api.twilio.com/2010-04-01/Accounts/{AccountSid}/Messages.json
    From=+15555550100
    To=+12145550123
    Body=...
    StatusCallback={PUBLIC_BASE_URL}/api/comms/webhooks/twilio

Inbound webhooks are authenticated with ``X-Twilio-Signature``: base64 of
HMAC-SHA1 keyed by the auth token over the full request URL followed by every
POST parameter name+value, sorted by name (see :func:`compute_twilio_signature`).
"""

import base64
import hashlib
import hmac
from collections.abc import Iterable, Mapping
from urllib.parse import quote
from xml.sax.saxutils import escape

import httpx

from app.services.comms.port import CommsResult

TWILIO_API_BASE = "https://api.twilio.com/2010-04-01"
VOICE_TWIML_PATH = "/api/comms/twilio/voice/twiml"
WEBHOOK_PATH = "/api/comms/webhooks/twilio"


def compute_twilio_signature(
    auth_token: str, url: str, params: Mapping[str, str] | Iterable[tuple[str, str]]
) -> str:
    """Compute the X-Twilio-Signature value for ``url`` + POST ``params``."""
    items = list(params.items()) if isinstance(params, Mapping) else list(params)
    payload = url + "".join(f"{key}{value}" for key, value in sorted(items))
    digest = hmac.new(auth_token.encode("utf-8"), payload.encode("utf-8"), hashlib.sha1).digest()
    return base64.b64encode(digest).decode("ascii")


def verify_twilio_signature(
    auth_token: str,
    url: str,
    params: Mapping[str, str] | Iterable[tuple[str, str]],
    signature: str | None,
) -> bool:
    """Constant-time check of an X-Twilio-Signature header."""
    if not auth_token or not signature:
        return False
    expected = compute_twilio_signature(auth_token, url, params)
    return hmac.compare_digest(expected, signature)


def build_dial_twiml(to_e164: str) -> str:
    """Return TwiML that dials ``to_e164`` (already validated E.164)."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<Response><Dial>{escape(to_e164)}</Dial></Response>"
    )


def empty_twiml() -> str:
    """Return an empty TwiML response (acknowledge without action)."""
    return '<?xml version="1.0" encoding="UTF-8"?><Response></Response>'


class TwilioAdapter:
    """CommunicationsPort implementation backed by Twilio's REST API."""

    provider = "twilio"

    def __init__(
        self,
        *,
        account_sid: str,
        auth_token: str,
        from_e164: str,
        public_base_url: str,
        client: httpx.Client | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        self._account_sid = account_sid
        self._auth_token = auth_token
        self._twilio_number = from_e164
        self._public_base_url = public_base_url.rstrip("/")
        self._client = client
        self._timeout = timeout_seconds

    # -- helpers ---------------------------------------------------------------

    def _url(self, resource: str) -> str:
        return f"{TWILIO_API_BASE}/Accounts/{self._account_sid}/{resource}.json"

    def _post(self, resource: str, data: dict[str, str]) -> CommsResult:
        auth = (self._account_sid, self._auth_token)
        try:
            if self._client is not None:
                response = self._client.post(self._url(resource), data=data, auth=auth)
            else:
                with httpx.Client(timeout=self._timeout) as client:
                    response = client.post(self._url(resource), data=data, auth=auth)
        except httpx.HTTPError as exc:
            return CommsResult(
                ok=False,
                provider=self.provider,
                provider_sid=None,
                status="failed",
                error=f"Twilio request failed: {type(exc).__name__}",
            )

        try:
            body = response.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}

        if response.status_code >= 400:
            message = body.get("message") or response.reason_phrase or "error"
            return CommsResult(
                ok=False,
                provider=self.provider,
                provider_sid=None,
                status="failed",
                error=f"Twilio HTTP {response.status_code}: {message}",
            )

        return CommsResult(
            ok=True,
            provider=self.provider,
            provider_sid=body.get("sid"),
            status=str(body.get("status") or "queued"),
            error=None,
        )

    # -- CommunicationsPort ----------------------------------------------------

    def originate_call(
        self, *, from_e164: str, to_e164: str, claim_id: int, user_id: int
    ) -> CommsResult:
        """Ring the analyst (``from_e164``) then dial the payer (``to_e164``) via TwiML."""
        twiml_url = f"{self._public_base_url}{VOICE_TWIML_PATH}?to={quote(to_e164, safe='')}"
        data = {
            "From": self._twilio_number,
            "To": from_e164,
            "Url": twiml_url,
            "StatusCallback": f"{self._public_base_url}{WEBHOOK_PATH}",
        }
        return self._post("Calls", data)

    def send_sms(
        self, *, from_e164: str, to_e164: str, body: str, claim_id: int, user_id: int
    ) -> CommsResult:
        """Send an SMS from ``from_e164`` (a Twilio-owned number) to ``to_e164``."""
        data = {
            "From": from_e164,
            "To": to_e164,
            "Body": body,
            "StatusCallback": f"{self._public_base_url}{WEBHOOK_PATH}",
        }
        return self._post("Messages", data)
