"""Add users.desk_layout: per-user default split-desk pairing.

Stored as a JSON object ``{"left": surface, "right": surface}`` (SQLite TEXT
under the hood) or NULL when the user has not saved a pairing. Surfaces are
``work-queue``, ``dashboard``, ``import``; the API enforces left != right.
"""

import sqlalchemy as sa
from alembic import op

revision = "b5e1d7a3c9f2"
down_revision = "f2c6a8d1b7e4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(sa.Column("desk_layout", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("desk_layout")
