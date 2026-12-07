"""Track whether llm_desk_choice was pinned by an admin (else follow LLM_MODEL)."""

import sqlalchemy as sa
from alembic import op

revision = "a9c3e7f1b246"
down_revision = "c8f4a2e6d1b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "llm_desk_choice",
        sa.Column("admin_set", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("llm_desk_choice", "admin_set")
