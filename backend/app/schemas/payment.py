"""Payment request schemas."""

from pydantic import BaseModel, Field, field_validator


class PaymentAttachRequest(BaseModel):
    """Manual attach of a quarantined (unmatched) payment to a claim."""

    claim_id: int
    reason: str = Field(max_length=512)

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Reason is required.")
        return stripped
