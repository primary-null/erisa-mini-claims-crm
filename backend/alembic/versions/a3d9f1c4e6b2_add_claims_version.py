"""add claims.version for optimistic concurrency

Revision ID: a3d9f1c4e6b2
Revises: 7c1e5a9d2b30
Create Date: 2026-12-07 14:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a3d9f1c4e6b2"
down_revision: Union[str, Sequence[str], None] = "7c1e5a9d2b30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("claims") as batch_op:
        batch_op.add_column(
            sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("0"))
        )


def downgrade() -> None:
    with op.batch_alter_table("claims") as batch_op:
        batch_op.drop_column("version")
