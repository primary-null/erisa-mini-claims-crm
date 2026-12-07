"""Payment request schemas."""

from datetime import date

from pydantic import BaseModel, Field, field_validator


class PaymentAttachRequest(BaseModel):
    """Manual attach of a quarantined (unmatched) payment to a claim."""

    claim_id: int
    reason: str = Field(max_length=512)
    # Required to attach a row held as a reversal, a $0.00 payment, or a blank reference.
    confirm_held: bool = False
    # Required (and only allowed) for a row held for an unreadable payment date.
    payment_date: date | None = None

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Reason is required.")
        return stripped


class PaymentDismissRequest(BaseModel):
    """Dismiss a quarantined payment as a confirmed duplicate."""

    reason: str = Field(max_length=512)
    # Optional: the payment this row repeats.
    duplicate_of_payment_id: int | None = None

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Reason is required.")
        return stripped
