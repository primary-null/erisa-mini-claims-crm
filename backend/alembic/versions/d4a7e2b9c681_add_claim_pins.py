"""Add per-user claim pins."""

import sqlalchemy as sa
from alembic import op

revision = "d4a7e2b9c681"
down_revision = "a3d9f1c4e6b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "claim_pins",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("claim_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["claim_id"], ["claims.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("user_id", "claim_id", name="uq_claim_pins_user_claim"),
    )
    op.create_index("ix_claim_pins_user_id", "claim_pins", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_claim_pins_user_id", table_name="claim_pins")
    op.drop_table("claim_pins")
