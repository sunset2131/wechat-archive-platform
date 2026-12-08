"""Add Mobile Office source identities and external message IDs.

Revision ID: d31b7fc42a10
Revises: b1c7d4e8f2a0
Create Date: 2026-12-08 00:00:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "d31b7fc42a10"
down_revision = "b1c7d4e8f2a0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "accounts",
        sa.Column("source_type", sa.String(length=32), server_default="wechat", nullable=False),
    )
    op.add_column(
        "accounts",
        sa.Column("source_identity", sa.String(length=255), server_default="", nullable=False),
    )
    op.execute("UPDATE accounts SET source_identity = 'wechat:' || wxid")
    op.create_index(
        "ux_accounts_source_identity",
        "accounts",
        ["source_type", "source_identity"],
        unique=True,
        postgresql_where=sa.text("source_identity <> ''"),
    )
    op.add_column("messages", sa.Column("source_message_id", sa.String(length=255), nullable=True))
    op.create_index(
        "ux_messages_source_message_id",
        "messages",
        ["account_id", "conversation_id", "source_message_id"],
        unique=True,
        postgresql_where=sa.text("source_message_id IS NOT NULL AND source_message_id <> ''"),
    )
    op.add_column("sync_cursors", sa.Column("last_source_message_id", sa.String(length=255), nullable=True))


def downgrade() -> None:
    op.drop_column("sync_cursors", "last_source_message_id")
    op.drop_index("ux_messages_source_message_id", table_name="messages")
    op.drop_column("messages", "source_message_id")
    op.drop_index("ux_accounts_source_identity", table_name="accounts")
    op.drop_column("accounts", "source_identity")
    op.drop_column("accounts", "source_type")
