"""account consistency constraints

Revision ID: fdd43ae6a9a3
Revises: 012551c691d8
Create Date: 2026-12-06 00:40:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "fdd43ae6a9a3"
down_revision: Union[str, None] = "012551c691d8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_channels_id_account", "channels", ["id", "account_id"]
    )
    op.create_unique_constraint(
        "uq_conversations_id_account", "conversations", ["id", "account_id"]
    )
    op.create_unique_constraint(
        "uq_messages_id_account", "messages", ["id", "account_id"]
    )

    op.add_column(
        "channel_sources",
        sa.Column("account_id", sa.BigInteger(), nullable=True),
    )
    op.execute(
        "UPDATE channel_sources cs SET account_id = c.account_id "
        "FROM channels c WHERE c.id = cs.channel_id"
    )
    op.alter_column(
        "channel_sources",
        "account_id",
        existing_type=sa.BigInteger(),
        nullable=False,
    )
    op.create_index("ix_channel_sources_account", "channel_sources", ["account_id"])

    op.drop_constraint(
        "fk_channel_sources_channel_id_channels",
        "channel_sources",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_channel_sources_conversation_id_conversations",
        "channel_sources",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_channel_sources_channel_account",
        "channel_sources",
        "channels",
        ["channel_id", "account_id"],
        ["id", "account_id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_channel_sources_conversation_account",
        "channel_sources",
        "conversations",
        ["conversation_id", "account_id"],
        ["id", "account_id"],
        ondelete="CASCADE",
    )

    op.drop_constraint(
        "fk_messages_conversation_id_conversations",
        "messages",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_messages_conversation_account",
        "messages",
        "conversations",
        ["conversation_id", "account_id"],
        ["id", "account_id"],
        ondelete="CASCADE",
    )

    op.drop_constraint(
        "fk_message_sources_message_id_messages",
        "message_sources",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_message_sources_message_account",
        "message_sources",
        "messages",
        ["message_id", "account_id"],
        ["id", "account_id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_message_sources_message_account",
        "message_sources",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_message_sources_message_id_messages",
        "message_sources",
        "messages",
        ["message_id"],
        ["id"],
        ondelete="CASCADE",
    )

    op.drop_constraint(
        "fk_messages_conversation_account",
        "messages",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_messages_conversation_id_conversations",
        "messages",
        "conversations",
        ["conversation_id"],
        ["id"],
        ondelete="CASCADE",
    )

    op.drop_constraint(
        "fk_channel_sources_conversation_account",
        "channel_sources",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_channel_sources_channel_account",
        "channel_sources",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_channel_sources_conversation_id_conversations",
        "channel_sources",
        "conversations",
        ["conversation_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_channel_sources_channel_id_channels",
        "channel_sources",
        "channels",
        ["channel_id"],
        ["id"],
        ondelete="CASCADE",
    )

    op.drop_index("ix_channel_sources_account", table_name="channel_sources")
    op.drop_column("channel_sources", "account_id")
    op.drop_constraint("uq_messages_id_account", "messages", type_="unique")
    op.drop_constraint(
        "uq_conversations_id_account", "conversations", type_="unique"
    )
    op.drop_constraint("uq_channels_id_account", "channels", type_="unique")
