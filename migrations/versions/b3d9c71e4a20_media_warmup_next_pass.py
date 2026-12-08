"""media warm-up next pass

Revision ID: b3d9c71e4a20
Revises: 7c1f0a9d4b22
Create Date: 2026-12-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b3d9c71e4a20"
down_revision = "7c1f0a9d4b22"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "media_warmup_jobs",
        sa.Column("next_pass_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("media_warmup_jobs", "next_pass_at")
