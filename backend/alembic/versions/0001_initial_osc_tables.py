"""Initial OS Claims tables (public.osc_*) and idempotent shared public.users

Revision ID: 0001_initial_osc_tables
Revises:
Create Date: 2026-11-27 14:20:00.000000

Catatan:
- public.users dibuat hanya jika belum ada (shared dengan Portal Utama / indonesiareETL).
- Tabel eksternal (clickhouse.oscln, rekonsiliasi.*, hasil_rekonsiliasi.*, public.ru_*)
  TIDAK diinisiasi dan TIDAK disentuh oleh migrasi ini.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial_osc_tables"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _table_exists(inspector: sa.Inspector, table_name: str, schema: str = "public") -> bool:
    return inspector.has_table(table_name, schema=schema)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    # Catatan: public.users sudah dikelola oleh Portal Utama di fsi_db dan TIDAK dibuat/diubah di sini.

    # 1. public.osc_upload_jobs
    if not _table_exists(inspector, "osc_upload_jobs", "public"):
        op.create_table(
            "osc_upload_jobs",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("session_id", sa.String(length=36), nullable=True),
            sa.Column("bulan", sa.String(length=2), nullable=False),
            sa.Column("tahun", sa.String(length=4), nullable=False),
            sa.Column("tipe_data", sa.String(length=50), nullable=False),
            sa.Column("primary_key_col", sa.String(length=255), nullable=False),
            sa.Column("file_name", sa.String(length=255), nullable=False),
            sa.Column("sheet_name", sa.String(length=255), nullable=True),
            sa.Column("cedant", sa.String(length=255), nullable=True),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
            sa.Column("total_rows", sa.Integer(), nullable=True),
            sa.Column("rows_appended", sa.Integer(), nullable=True),
            sa.Column("rows_skipped", sa.Integer(), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            schema="public",
        )
        op.create_index("ix_osc_upload_jobs_session_id", "osc_upload_jobs", ["session_id"], schema="public")

    # 3. public.osc_comparison_jobs
    if not _table_exists(inspector, "osc_comparison_jobs", "public"):
        op.create_table(
            "osc_comparison_jobs",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("session_id", sa.String(length=36), nullable=True),
            sa.Column("bulan", sa.String(length=2), nullable=False),
            sa.Column("tahun", sa.String(length=4), nullable=False),
            sa.Column("tipe_data", sa.String(length=50), nullable=False),
            sa.Column("primary_key_col", sa.String(length=255), nullable=False),
            sa.Column("file_a_name", sa.String(length=255), nullable=False),
            sa.Column("file_b_name", sa.String(length=255), nullable=False),
            sa.Column("sheet_a", sa.String(length=255), nullable=True),
            sa.Column("sheet_b", sa.String(length=255), nullable=True),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
            sa.Column("total_rows_a", sa.Integer(), nullable=True),
            sa.Column("total_rows_b", sa.Integer(), nullable=True),
            sa.Column("total_matched", sa.Integer(), nullable=True),
            sa.Column("total_only_in_a", sa.Integer(), nullable=True),
            sa.Column("total_only_in_b", sa.Integer(), nullable=True),
            sa.Column("total_changed", sa.Integer(), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            schema="public",
        )
        op.create_index("ix_osc_comparison_jobs_session_id", "osc_comparison_jobs", ["session_id"], schema="public")

    # 4. public.osc_comparison_results
    if not _table_exists(inspector, "osc_comparison_results", "public"):
        op.create_table(
            "osc_comparison_results",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("job_id", sa.Integer(), nullable=False),
            sa.Column("primary_key_value", sa.String(length=500), nullable=False),
            sa.Column("diff_type", sa.String(length=20), nullable=False),
            sa.Column("row_data_a", sa.Text(), nullable=True),
            sa.Column("row_data_b", sa.Text(), nullable=True),
            sa.Column("changed_columns", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            schema="public",
        )
        op.create_index("ix_osc_comparison_results_job_id", "osc_comparison_results", ["job_id"], schema="public")

    # 5. public.osc_oscln_snapshots
    if not _table_exists(inspector, "osc_oscln_snapshots", "public"):
        op.create_table(
            "osc_oscln_snapshots",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("session_id", sa.String(length=36), nullable=True),
            sa.Column("bulan", sa.String(length=2), nullable=False),
            sa.Column("tahun", sa.String(length=4), nullable=False),
            sa.Column("file_name", sa.String(length=255), nullable=False),
            sa.Column("primary_key_col", sa.String(length=255), nullable=False),
            sa.Column("total_rows", sa.Integer(), nullable=True),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="active"),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            schema="public",
        )
        op.create_index("ix_osc_oscln_snapshots_session_id", "osc_oscln_snapshots", ["session_id"], schema="public")

    # 6. public.osc_oscln_rows
    if not _table_exists(inspector, "osc_oscln_rows", "public"):
        op.create_table(
            "osc_oscln_rows",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("snapshot_id", sa.Integer(), nullable=False),
            sa.Column("primary_key_value", sa.String(length=500), nullable=False),
            sa.Column("row_data", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            schema="public",
        )
        op.create_index("ix_osc_oscln_rows_snapshot_id", "osc_oscln_rows", ["snapshot_id"], schema="public")


def downgrade() -> None:
    # Sengaja TIDAK menghapus public.users karena shared dengan Portal Utama.
    for tbl in (
        "osc_oscln_rows",
        "osc_oscln_snapshots",
        "osc_comparison_results",
        "osc_comparison_jobs",
        "osc_upload_jobs",
    ):
        op.drop_table(tbl, schema="public")
