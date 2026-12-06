"""Add per-admin channel favorites."""

import sqlalchemy as sa
from alembic import op

revision = "c23c5d489af1"
down_revision = "b1c7d4e8f2a0"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "channel_favorites",
        sa.Column(
            "admin_user_id", sa.BigInteger(),
            sa.ForeignKey("admin_users.id", ondelete="CASCADE"), primary_key=True,
        ),
        sa.Column(
            "channel_id", sa.BigInteger(),
            sa.ForeignKey("channels.id", ondelete="CASCADE"), primary_key=True,
        ),
    )
    op.create_index("ix_channel_favorites_channel_id", "channel_favorites", ["channel_id"])


def downgrade():
    op.drop_table("channel_favorites")
