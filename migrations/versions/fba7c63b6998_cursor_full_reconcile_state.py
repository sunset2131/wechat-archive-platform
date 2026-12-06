"""cursor full reconcile state

Revision ID: fba7c63b6998
Revises: d62ff78008a5
Create Date: 2026-12-06 01:10:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "fba7c63b6998"
down_revision: Union[str, None] = "d62ff78008a5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "sync_cursors",
        sa.Column("old_range_count", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "sync_cursors",
        sa.Column("last_full_reconcile_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("sync_cursors", "last_full_reconcile_at")
    op.drop_column("sync_cursors", "old_range_count")
