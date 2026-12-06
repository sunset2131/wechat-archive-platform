"""message raw encodings

Revision ID: d62ff78008a5
Revises: 1ad23638b024
Create Date: 2026-12-06 01:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d62ff78008a5"
down_revision: Union[str, None] = "1ad23638b024"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "message_raw",
        sa.Column(
            "content_encoding",
            sa.String(length=16),
            nullable=False,
            server_default="text",
        ),
    )
    op.add_column(
        "message_raw",
        sa.Column(
            "source_encoding",
            sa.String(length=16),
            nullable=False,
            server_default="text",
        ),
    )
    op.alter_column("message_raw", "content_encoding", server_default=None)
    op.alter_column("message_raw", "source_encoding", server_default=None)


def downgrade() -> None:
    op.drop_column("message_raw", "source_encoding")
    op.drop_column("message_raw", "content_encoding")
