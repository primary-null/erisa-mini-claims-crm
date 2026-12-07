"""Select the configured CommunicationsPort implementation."""

from app.core.config import Settings, get_settings
from app.services.comms.port import CommunicationsPort
from app.services.comms.stub import StubPort
from app.services.comms.twilio_adapter import TwilioAdapter


def get_comms_port(settings: Settings | None = None) -> CommunicationsPort:
    """Return the provider named by ``COMMS_PROVIDER`` (default: offline stub).

    Raises RuntimeError for an unknown provider or incomplete Twilio settings.
    """
    settings = settings or get_settings()
    provider = (settings.comms_provider or "").strip().lower()

    if provider in ("", "stub"):
        return StubPort()

    if provider == "twilio":
        missing = [
            name
            for name, value in (
                ("TWILIO_ACCOUNT_SID", settings.twilio_account_sid),
                ("TWILIO_AUTH_TOKEN", settings.twilio_auth_token),
                ("TWILIO_FROM_E164", settings.twilio_from_e164),
            )
            if not (value or "").strip()
        ]
        if missing:
            raise RuntimeError(
                "COMMS_PROVIDER=twilio requires non-empty " + ", ".join(missing)
            )
        return TwilioAdapter(
            account_sid=settings.twilio_account_sid.strip(),
            auth_token=settings.twilio_auth_token.strip(),
            from_e164=settings.twilio_from_e164.strip(),
            public_base_url=settings.public_base_url,
        )

    raise RuntimeError("Unknown COMMS_PROVIDER")
