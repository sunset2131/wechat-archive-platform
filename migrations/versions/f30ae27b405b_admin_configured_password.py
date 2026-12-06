"""Track the last administrator password applied from startup configuration."""

import sqlalchemy as sa
from alembic import op

revision = "f30ae27b405b"
down_revision = "c23c5d489af1"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("admin_users", sa.Column("configured_password_hash", sa.String(255)))


def downgrade():
    op.drop_column("admin_users", "configured_password_hash")
