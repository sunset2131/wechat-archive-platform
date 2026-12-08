"""media warm-up jobs

Revision ID: 7c1f0a9d4b22
Revises: a1018eb2476a
Create Date: 2026-12-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "7c1f0a9d4b22"
down_revision = "a1018eb2476a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "media_warmup_jobs",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("channel_id", sa.BigInteger(), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False, server_default="sweep"),
        sa.Column("minutes", sa.Integer(), nullable=False, server_default="15"),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("pending_total", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("pending_remaining", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("matched", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("scanned", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("decoded", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("stop_requested", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("worker_id", sa.String(length=128), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["channel_id"], ["channels.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_media_warmup_jobs_channel", "media_warmup_jobs", ["channel_id", "created_at"]
    )
    op.create_index(
        "ux_media_warmup_jobs_one_active",
        "media_warmup_jobs",
        [sa.text("(true)")],
        unique=True,
        postgresql_where=sa.text("status IN ('pending', 'running')"),
    )


def downgrade() -> None:
    op.drop_index("ux_media_warmup_jobs_one_active", table_name="media_warmup_jobs")
    op.drop_index("ix_media_warmup_jobs_channel", table_name="media_warmup_jobs")
    op.drop_table("media_warmup_jobs")
