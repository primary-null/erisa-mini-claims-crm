"""add comms_events

Revision ID: 7c1e5a9d2b30
Revises: 40419cbf5fd9
Create Date: 2026-12-07 12:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "7c1e5a9d2b30"
down_revision: Union[str, Sequence[str], None] = "40419cbf5fd9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "comms_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("claim_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("activity_id", sa.Integer(), nullable=True),
        sa.Column("channel", sa.String(length=8), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("e164_from", sa.String(length=20), nullable=False),
        sa.Column("e164_to", sa.String(length=20), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("provider_sid", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("channel IN ('voice', 'sms')", name="ck_comms_events_channel"),
        sa.CheckConstraint("direction IN ('out', 'in')", name="ck_comms_events_direction"),
        sa.ForeignKeyConstraint(["activity_id"], ["activities.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["claim_id"], ["claims.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("comms_events", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_comms_events_claim_id"), ["claim_id"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_comms_events_provider_sid"), ["provider_sid"], unique=True
        )


def downgrade() -> None:
    with op.batch_alter_table("comms_events", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_comms_events_provider_sid"))
        batch_op.drop_index(batch_op.f("ix_comms_events_claim_id"))

    op.drop_table("comms_events")
