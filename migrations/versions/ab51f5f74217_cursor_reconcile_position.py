"""cursor reconcile position

Revision ID: ab51f5f74217
Revises: fba7c63b6998
Create Date: 2026-12-06 01:20:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "ab51f5f74217"
down_revision: Union[str, None] = "fba7c63b6998"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "sync_cursors",
        sa.Column("reconcile_local_id", sa.BigInteger(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("sync_cursors", "reconcile_local_id")
