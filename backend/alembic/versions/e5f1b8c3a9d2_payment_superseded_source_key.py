"""payments: remember the import identity a corrected re-send replaced

Revision ID: e5f1b8c3a9d2
Revises: c3e9a5f7b2d4
Create Date: 2026-12-07 22:00:00.000000

When a later file corrects a held payment's unreadable date, the row gets a new import
identity (``source_key``). The identity it replaced is kept here, so replaying the
original malformed row is recognised as a duplicate instead of being imported again.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e5f1b8c3a9d2"
down_revision: Union[str, Sequence[str], None] = "c3e9a5f7b2d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("payments") as batch_op:
        batch_op.add_column(sa.Column("superseded_source_key", sa.String(length=200), nullable=True))
        batch_op.create_index(
            "ix_payments_superseded_source_key", ["superseded_source_key"], unique=True
        )


def downgrade() -> None:
    with op.batch_alter_table("payments") as batch_op:
        batch_op.drop_index("ix_payments_superseded_source_key")
        batch_op.drop_column("superseded_source_key")
