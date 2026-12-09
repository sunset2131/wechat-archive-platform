"""Normalize archived Mobile Office images and known system events."""

from alembic import op

revision = "6f144fd17cb8"
down_revision = "f82a1e8b7301"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE messages AS message
        SET local_type = normalized.base_type,
            base_type = normalized.base_type,
            msg_type = normalized.msg_type,
            content_text = normalized.content_text
        FROM accounts AS account,
             (VALUES
                 ('image/jpeg', 3, 'image', '[图片]'),
                 ('image/png', 3, 'image', '[图片]'),
                 ('recalls', 10000, 'system', '[消息已撤回]'),
                 ('notify/groupmemberchangenotify', 10000, 'system', '[群成员变更]')
             ) AS normalized(content_type, base_type, msg_type, content_text)
        WHERE account.id = message.account_id
          AND account.source_type = 'mobile_office'
          AND message.base_type = 0
          AND message.msg_type = 'unknown'
          AND message.content_json->>'content_type' = normalized.content_type
        """
    )


def downgrade() -> None:
    # Keep the normalized metadata and any media linked after this migration.
    pass
