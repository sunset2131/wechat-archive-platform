"""snapshot channel whitelist version for media backfill jobs

Revision ID: a92edb7f4410
Revises: 90e8a5134d21
Create Date: 2026-12-06 14:15:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "a92edb7f4410"
down_revision: Union[str, None] = "90e8a5134d21"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "media_backfills",
        sa.Column("whitelist_version", sa.Integer(), server_default="1", nullable=False),
    )
    op.alter_column("media_backfills", "whitelist_version", server_default=None)


def downgrade() -> None:
    op.drop_column("media_backfills", "whitelist_version")
