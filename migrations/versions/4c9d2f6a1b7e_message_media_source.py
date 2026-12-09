"""Track local vs vendor CDN provenance for archived message media.

Revision ID: 4c9d2f6a1b7e
Revises: 6f144fd17cb8
Create Date: 2026-12-09 00:00:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "4c9d2f6a1b7e"
down_revision = "6f144fd17cb8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "message_media",
        sa.Column("source", sa.String(length=16), server_default="local", nullable=False),
    )
    op.create_check_constraint(
        "message_media_source", "message_media", "source IN ('local', 'cdn')"
    )


def downgrade() -> None:
    op.drop_constraint("message_media_source", "message_media", type_="check")
    op.drop_column("message_media", "source")
