"""payments: remember the import identity a corrected re-send replaced

Revision ID: e5f1b8c3a9d2
Revises: c3e9a5f7b2d4
Create Date: 2026-12-07 22:00:00.000000

When a later file corrects a held payment's unreadable date, the row gets a new import
identity (``source_key``). The identity it replaced is kept here, so replaying the
original malformed row is recognised as a duplicate instead of being imported again.

Rows corrected before this column existed are backfilled from their
``payment.corrected_by_resend`` audit entries, which record ``previous_source_key``.

Plain ADD/DROP COLUMN is used instead of a SQLite batch table rebuild: rebuilding
``payments`` would fire its self-referencing ``ON DELETE SET NULL`` key and silently
clear ``duplicate_of_payment_id`` links.
"""

import json
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e5f1b8c3a9d2"
down_revision: Union[str, Sequence[str], None] = "c3e9a5f7b2d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("payments", sa.Column("superseded_source_key", sa.String(length=200), nullable=True))
    op.create_index(
        "ix_payments_superseded_source_key", "payments", ["superseded_source_key"], unique=True
    )

    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            "SELECT entity_id, details FROM audit_logs "
            "WHERE action = 'payment.corrected_by_resend' ORDER BY id"
        )
    ).all()
    for entity_id, details in rows:
        if isinstance(details, str):
            try:
                details = json.loads(details)
            except ValueError:
                continue
        previous = (details or {}).get("previous_source_key")
        try:
            payment_id = int(entity_id)
        except (TypeError, ValueError):
            continue
        if not previous:
            continue
        taken = conn.execute(
            sa.text(
                "SELECT 1 FROM payments WHERE source_key = :key OR superseded_source_key = :key"
            ),
            {"key": previous},
        ).first()
        if taken is None:
            conn.execute(
                sa.text(
                    "UPDATE payments SET superseded_source_key = :key "
                    "WHERE id = :id AND superseded_source_key IS NULL"
                ),
                {"key": previous, "id": payment_id},
            )


def downgrade() -> None:
    op.drop_index("ix_payments_superseded_source_key", table_name="payments")
    op.drop_column("payments", "superseded_source_key")
