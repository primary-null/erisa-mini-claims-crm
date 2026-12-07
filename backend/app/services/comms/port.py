"""Provider-neutral communications port (click-to-call and SMS)."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class CommsResult:
    """Outcome of an outbound call/SMS request to a communications provider."""

    ok: bool
    provider: str
    provider_sid: str | None
    status: str
    error: str | None = None


class CommunicationsPort(Protocol):
    """Interface every communications provider adapter implements.

    ``from_e164`` / ``to_e164`` are already-normalized E.164 strings. For calls,
    ``from_e164`` is the analyst's desk leg (rung first) and ``to_e164`` is the
    payer leg (dialed once the analyst answers).
    """

    def originate_call(
        self, *, from_e164: str, to_e164: str, claim_id: int, user_id: int
    ) -> CommsResult: ...

    def send_sms(
        self, *, from_e164: str, to_e164: str, body: str, claim_id: int, user_id: int
    ) -> CommsResult: ...
