"""Add desk_policy for demo software upgrades."""

import sqlalchemy as sa
from alembic import op

revision = "e8b3c1d4f5a6"
down_revision = "d4a7e2b9c681"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "desk_policy",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("plan", sa.String(length=32), nullable=False),
        sa.Column("upgraded_at", sa.DateTime(), nullable=True),
    )
    op.execute(
        sa.text(
            "INSERT INTO desk_policy (id, plan, upgraded_at) VALUES (1, 'desk', NULL)"
        )
    )


def downgrade() -> None:
    op.drop_table("desk_policy")
