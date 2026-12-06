"""sync cursor account fk

Revision ID: 1ad23638b024
Revises: fdd43ae6a9a3
Create Date: 2026-12-06 00:50:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "1ad23638b024"
down_revision: Union[str, None] = "fdd43ae6a9a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_foreign_key(
        "fk_sync_cursors_account",
        "sync_cursors",
        "accounts",
        ["account_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_sync_cursors_conversation_account",
        "sync_cursors",
        "conversations",
        ["conversation_id", "account_id"],
        ["id", "account_id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_sync_cursors_conversation_account",
        "sync_cursors",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_sync_cursors_account",
        "sync_cursors",
        type_="foreignkey",
    )
