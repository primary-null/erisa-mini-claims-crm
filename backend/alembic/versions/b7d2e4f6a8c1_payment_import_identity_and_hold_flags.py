"""payments: import identity key and hold flags; reference no longer unique

Revision ID: b7d2e4f6a8c1
Revises: a9c3e7f1b246
Create Date: 2026-12-07 18:00:00.000000

A re-sent remittance with the same reference but a different amount, account,
claim, or date is now kept as a held conflict instead of being dropped, so the
reference can repeat. Import identity moves to ``source_key``.
"""

import hashlib
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b7d2e4f6a8c1"
down_revision: Union[str, Sequence[str], None] = "a9c3e7f1b246"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _source_key(reference: str, account_id: str, claim_number: str, amount_cents: int, date_key: str) -> str:
    """Frozen copy of normalization.payment_source_key for rows that have a reference."""
    account = " ".join((account_id or "").split()).upper()
    content = "|".join([account, claim_number or "", str(amount_cents), date_key])
    return f"{reference}|{hashlib.sha256(content.encode('utf-8')).hexdigest()[:16]}"


def upgrade() -> None:
    with op.batch_alter_table("payments") as batch_op:
        batch_op.add_column(sa.Column("source_key", sa.String(length=200), nullable=True))
        batch_op.add_column(
            sa.Column(
                "data_quality_flags",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'[]'"),
            )
        )

    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            "SELECT id, account_id, normalized_claim_number, amount_cents, payment_date, "
            "reference_normalized FROM payments"
        )
    ).all()
    for row in rows:
        payment_date = row.payment_date
        date_key = payment_date.isoformat() if hasattr(payment_date, "isoformat") else str(payment_date)
        key = _source_key(
            row.reference_normalized,
            row.account_id,
            row.normalized_claim_number,
            int(row.amount_cents),
            date_key,
        )
        conn.execute(
            sa.text("UPDATE payments SET source_key = :key WHERE id = :id"),
            {"key": key, "id": row.id},
        )

    with op.batch_alter_table("payments") as batch_op:
        batch_op.drop_index("ix_payments_reference_normalized")
        batch_op.create_index(
            "ix_payments_reference_normalized", ["reference_normalized"], unique=False
        )
        batch_op.create_index("ix_payments_source_key", ["source_key"], unique=True)


def downgrade() -> None:
    with op.batch_alter_table("payments") as batch_op:
        batch_op.drop_index("ix_payments_source_key")
        batch_op.drop_index("ix_payments_reference_normalized")
        batch_op.create_index(
            "ix_payments_reference_normalized", ["reference_normalized"], unique=True
        )
        batch_op.drop_column("data_quality_flags")
        batch_op.drop_column("source_key")
