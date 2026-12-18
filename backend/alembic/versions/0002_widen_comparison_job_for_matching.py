"""Widen osc_comparison_jobs.tipe_data to 255 and add summary_json for OSCLN field matching

Revision ID: 0002_widen_comparison_job_for_matching
Revises: 0001_initial_osc_tables
Create Date: 2026-12-18 18:45:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_widen_comparison_job_for_matching"
down_revision: Union[str, None] = "0001_initial_osc_tables"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("osc_comparison_jobs", schema="public"):
        return

    existing_cols = {
        col["name"]: col
        for col in inspector.get_columns("osc_comparison_jobs", schema="public")
    }

    if "tipe_data" in existing_cols:
        op.alter_column(
            "osc_comparison_jobs",
            "tipe_data",
            existing_type=sa.String(length=50),
            type_=sa.String(length=255),
            existing_nullable=False,
            schema="public",
        )

    if "summary_json" not in existing_cols:
        op.add_column(
            "osc_comparison_jobs",
            sa.Column("summary_json", sa.Text(), nullable=True),
            schema="public",
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("osc_comparison_jobs", schema="public"):
        return

    existing_cols = {
        col["name"]
        for col in inspector.get_columns("osc_comparison_jobs", schema="public")
    }
    if "summary_json" in existing_cols:
        op.drop_column("osc_comparison_jobs", "summary_json", schema="public")
