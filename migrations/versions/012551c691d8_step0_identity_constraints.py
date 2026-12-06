"""step0 identity constraints

Revision ID: 012551c691d8
Revises: 8baf08deea9f
Create Date: 2026-12-06 00:30:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "012551c691d8"
down_revision: Union[str, None] = "8baf08deea9f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_check_constraint(
        "ck_messages_server_id_non_negative",
        "messages",
        "server_id IS NULL OR server_id >= 0",
    )
    op.create_check_constraint(
        "ck_messages_source_generation_required",
        "messages",
        "(server_id IS NOT NULL AND server_id > 0) OR "
        "(source_generation IS NOT NULL AND source_generation <> '')",
    )
    op.create_check_constraint(
        "ck_message_sources_source_generation_not_empty",
        "message_sources",
        "source_generation <> ''",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_message_sources_source_generation_not_empty",
        "message_sources",
        type_="check",
    )
    op.drop_constraint(
        "ck_messages_source_generation_required",
        "messages",
        type_="check",
    )
    op.drop_constraint(
        "ck_messages_server_id_non_negative",
        "messages",
        type_="check",
    )
