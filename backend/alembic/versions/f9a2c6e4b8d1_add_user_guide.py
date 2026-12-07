"""Add users.guide: per-user progress through the in-app tour and tips.

Stored as a JSON object ``{"tour": "unseen" | "later" | "done" | "skipped",
"seen": [area, ...]}`` (SQLite TEXT under the hood). NULL means the user has
never been offered the tour, which the API reports as ``tour: "unseen"``.
"""

import sqlalchemy as sa
from alembic import op

revision = "f9a2c6e4b8d1"
down_revision = "e5f1b8c3a9d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(sa.Column("guide", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("guide")
