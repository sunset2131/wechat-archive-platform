"""sessions and main port sharing

Revision ID: 6d84bf6d107b
Revises: b87622e2bf38
Create Date: 2026-12-06 01:45:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "6d84bf6d107b"
down_revision: Union[str, None] = "b87622e2bf38"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "admin_users",
        sa.Column("session_version", sa.Integer(), nullable=False, server_default="0"),
    )
    op.alter_column("admin_users", "session_version", server_default=None)
    op.add_column(
        "channels",
        sa.Column(
            "share_main_port",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.alter_column("channels", "share_main_port", server_default=None)


def downgrade() -> None:
    op.drop_column("channels", "share_main_port")
    op.drop_column("admin_users", "session_version")
