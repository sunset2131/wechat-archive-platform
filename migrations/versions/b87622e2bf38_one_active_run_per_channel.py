"""one active run per channel

Revision ID: b87622e2bf38
Revises: ab51f5f74217
Create Date: 2026-12-06 01:30:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "b87622e2bf38"
down_revision: Union[str, None] = "ab51f5f74217"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ux_channel_runs_active",
        "channel_runs",
        ["channel_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending', 'running')"),
    )


def downgrade() -> None:
    op.drop_index(
        "ux_channel_runs_active",
        table_name="channel_runs",
        postgresql_where=sa.text("status IN ('pending', 'running')"),
    )
