"""Provider-neutral communications (click-to-call, SMS) for claim outreach."""

from app.services.comms.e164 import normalize_e164
from app.services.comms.factory import get_comms_port
from app.services.comms.port import CommsResult, CommunicationsPort
from app.services.comms.stub import StubPort
from app.services.comms.twilio_adapter import TwilioAdapter

__all__ = [
    "CommsResult",
    "CommunicationsPort",
    "StubPort",
    "TwilioAdapter",
    "get_comms_port",
    "normalize_e164",
]
