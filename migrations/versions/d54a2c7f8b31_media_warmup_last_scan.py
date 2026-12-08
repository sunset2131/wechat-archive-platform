"""media warm-up last scan time

Revision ID: d54a2c7f8b31
Revises: b3d9c71e4a20
Create Date: 2026-12-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d54a2c7f8b31"
down_revision = "b3d9c71e4a20"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "media_warmup_jobs",
        sa.Column("last_scan_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("media_warmup_jobs", "last_scan_at")
