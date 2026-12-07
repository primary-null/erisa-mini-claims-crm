"""payments: dismiss a quarantined row as a confirmed duplicate

Revision ID: c3e9a5f7b2d4
Revises: b7d2e4f6a8c1
Create Date: 2026-12-07 20:00:00.000000

Adds the columns that record an analyst's "dismiss as duplicate" decision. Existing
rows are left undismissed. Downgrade drops the columns; it refuses while any payment
is dismissed, because the older schema would put those rows back into the quarantine
totals.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c3e9a5f7b2d4"
down_revision: Union[str, Sequence[str], None] = "b7d2e4f6a8c1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("payments") as batch_op:
        batch_op.add_column(sa.Column("dismissed_at", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("dismissed_by_user_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("dismissal_reason", sa.String(length=512), nullable=True))
        batch_op.add_column(sa.Column("duplicate_of_payment_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_payments_dismissed_by_user_id_users",
            "users",
            ["dismissed_by_user_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_foreign_key(
            "fk_payments_duplicate_of_payment_id_payments",
            "payments",
            ["duplicate_of_payment_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    conn = op.get_bind()
    dismissed = [
        int(row[0])
        for row in conn.execute(
            sa.text("SELECT id FROM payments WHERE dismissed_at IS NOT NULL ORDER BY id")
        )
    ]
    if dismissed:
        raise RuntimeError(
            "Cannot downgrade c3e9a5f7b2d4: payments dismissed as duplicates would return to "
            f"the unmatched quarantine (payment ids {', '.join(map(str, dismissed))}). "
            "No data was changed."
        )
    with op.batch_alter_table("payments") as batch_op:
        batch_op.drop_constraint("fk_payments_duplicate_of_payment_id_payments", type_="foreignkey")
        batch_op.drop_constraint("fk_payments_dismissed_by_user_id_users", type_="foreignkey")
        batch_op.drop_column("duplicate_of_payment_id")
        batch_op.drop_column("dismissal_reason")
        batch_op.drop_column("dismissed_by_user_id")
        batch_op.drop_column("dismissed_at")
