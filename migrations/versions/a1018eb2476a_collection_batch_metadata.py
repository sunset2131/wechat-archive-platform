"""Record scheduled times and shared collection batches."""

import sqlalchemy as sa
from alembic import op

revision = "a1018eb2476a"
down_revision = "f30ae27b405b"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("channel_runs", sa.Column("collection_batch_id", sa.String(32)))
    op.add_column("channel_runs", sa.Column("collection_batch_size", sa.SmallInteger()))
    op.add_column("channel_runs", sa.Column("scheduled_for", sa.DateTime(timezone=True)))


def downgrade():
    op.drop_column("channel_runs", "scheduled_for")
    op.drop_column("channel_runs", "collection_batch_size")
    op.drop_column("channel_runs", "collection_batch_id")
