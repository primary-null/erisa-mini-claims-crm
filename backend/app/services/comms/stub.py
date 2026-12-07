"""Offline stub communications provider: never performs network I/O."""

import uuid

from app.services.comms.port import CommsResult

# Fictional 555-01xx number used as the "from" leg when nothing else is configured.
STUB_FROM_E164 = "+15555550100"


class StubPort:
    """Records intent only so clone-and-run works without provider credentials."""

    provider = "stub"

    def originate_call(
        self, *, from_e164: str, to_e164: str, claim_id: int, user_id: int
    ) -> CommsResult:
        return CommsResult(
            ok=True,
            provider=self.provider,
            provider_sid=f"stub-call-{uuid.uuid4()}",
            status="logged",
            error=None,
        )

    def send_sms(
        self, *, from_e164: str, to_e164: str, body: str, claim_id: int, user_id: int
    ) -> CommsResult:
        return CommsResult(
            ok=True,
            provider=self.provider,
            provider_sid=f"stub-sms-{uuid.uuid4()}",
            status="logged",
            error=None,
        )
