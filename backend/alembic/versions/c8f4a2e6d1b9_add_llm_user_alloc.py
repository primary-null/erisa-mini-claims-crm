"""Add llm_user_alloc: per-user LLM horsepower grant and primary/secondary slots.

No row = desk default (inherit llm_desk_choice). Rows hold provider/model
names only, never keys or URLs.
"""

import sqlalchemy as sa
from alembic import op

revision = "c8f4a2e6d1b9"
down_revision = "b5e1d7a3c9f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "llm_user_alloc",
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("horsepower", sa.String(length=16), nullable=False, server_default="desk"),
        sa.Column("primary_provider", sa.String(length=16), nullable=True),
        sa.Column("primary_model", sa.String(length=200), nullable=True),
        sa.Column("secondary_provider", sa.String(length=16), nullable=True),
        sa.Column("secondary_model", sa.String(length=200), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "horsepower IN ('desk', 'work', 'bulk', 'zdr')", name="ck_llm_user_alloc_horsepower"
        ),
        sa.CheckConstraint(
            "primary_provider IS NULL OR primary_provider IN ('local', 'zdr')",
            name="ck_llm_user_alloc_primary_provider",
        ),
        sa.CheckConstraint(
            "secondary_provider IS NULL OR secondary_provider IN ('local', 'zdr')",
            name="ck_llm_user_alloc_secondary_provider",
        ),
    )


def downgrade() -> None:
    op.drop_table("llm_user_alloc")
