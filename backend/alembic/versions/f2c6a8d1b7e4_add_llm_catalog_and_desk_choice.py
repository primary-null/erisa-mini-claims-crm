"""Add llm_model_catalog (persisted Ollama/ZDR models) and llm_desk_choice.

The llm_desk_choice singleton row is inserted at app startup by
``seed_demo_users`` (it seeds from LLM_MODEL, which migrations should not read).
"""

import sqlalchemy as sa
from alembic import op

revision = "f2c6a8d1b7e4"
down_revision = "e8b3c1d4f5a6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "llm_model_catalog",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("tier", sa.String(length=16), nullable=False),
        sa.Column("parameter_size", sa.String(length=32), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("family", sa.String(length=64), nullable=True),
        sa.Column("fits_vram_hint", sa.Boolean(), nullable=False),
        sa.Column("icon_hint", sa.String(length=16), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.Column("details_json", sa.Text(), nullable=True),
        sa.UniqueConstraint("source", "name", name="uq_llm_model_catalog_source_name"),
        sa.CheckConstraint("source IN ('local', 'zdr')", name="ck_llm_model_catalog_source"),
        sa.CheckConstraint(
            "tier IN ('compact', 'work', 'bulk')", name="ck_llm_model_catalog_tier"
        ),
        sa.CheckConstraint(
            "icon_hint IN ('cpu', 'gpu', 'cloud')", name="ck_llm_model_catalog_icon_hint"
        ),
    )
    op.create_table(
        "llm_desk_choice",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_llm_desk_choice_singleton"),
        sa.CheckConstraint("provider IN ('local', 'zdr')", name="ck_llm_desk_choice_provider"),
    )


def downgrade() -> None:
    op.drop_table("llm_desk_choice")
    op.drop_table("llm_model_catalog")
