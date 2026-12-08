"""Channel message visibility rules and existing read-only view refresh."""

import sqlalchemy as sa
from alembic import op

revision = "e83b4a29c610"
down_revision = "d54a2c7f8b31"
branch_labels = None
depends_on = None

CHANNEL_VIEWS = [
"""CREATE OR REPLACE VIEW {schema}.v_messages AS
            SELECT
                cs.channel_id,
                cs.conversation_id,
                conv.username,
                COALESCE(NULLIF(conv.display_name, ''), cs.last_known_name, conv.username) AS conversation_display_name,
                m.id AS message_id,
                m.server_id,
                m.create_time,
                m.sender_username,
                m.sender_display_name,
                m.is_self,
                m.msg_type,
                m.content_text,
                m.content_json,
                m.source_db
            FROM public.messages m
            JOIN public.conversations conv
              ON conv.id = m.conversation_id AND conv.account_id = m.account_id
            JOIN public.channel_sources cs
              ON cs.conversation_id = m.conversation_id AND cs.account_id = m.account_id
            JOIN public.channels c ON c.id = cs.channel_id
            WHERE cs.channel_id = {channel_id}
              AND (NOT c.content_regex_enabled OR m.content_text ~* c.content_regex)
""",
"""CREATE OR REPLACE VIEW {schema}.v_message_media AS
            SELECT
                cs.channel_id,
                m.conversation_id,
                m.id AS message_id,
                mm.id AS media_id,
                mm.variant,
                mm.status,
                mm.error_summary,
                mm.recovery_hint,
                ma.mime_type,
                ma.size_bytes,
                ma.width,
                ma.height,
                ma.sha256,
                ma.relative_path
            FROM public.message_media mm
            JOIN public.messages m ON m.id = mm.message_id
            JOIN public.channel_sources cs
              ON cs.conversation_id = m.conversation_id AND cs.account_id = m.account_id
            LEFT JOIN public.media_assets ma ON ma.id = mm.asset_id
            JOIN public.channels c ON c.id = cs.channel_id
            WHERE cs.channel_id = {channel_id}
              AND (NOT c.content_regex_enabled OR m.content_text ~* c.content_regex)
""",
]

GLOBAL_VIEWS = """-- Repeatable read-only views for external consumers.
-- These views never expose message_raw, source_meta, credentials or tokens.

CREATE OR REPLACE VIEW v_channels AS
SELECT
    c.id,
    c.name,
    c.slug,
    c.account_id,
    c.enabled,
    c.interval_minutes,
    c.last_status,
    c.last_run_at,
    c.next_run_at,
    c.api_port,
    c.created_at,
    c.updated_at
FROM channels c;

CREATE OR REPLACE VIEW v_channel_sources AS
SELECT
    cs.channel_id,
    c.name AS channel_name,
    cs.conversation_id,
    conv.username,
    COALESCE(NULLIF(conv.display_name, ''), cs.last_known_name, conv.username) AS display_name,
    conv.kind,
    conv.is_group,
    cs.last_known_name,
    cs.added_at,
    cs.missing_at
FROM channel_sources cs
JOIN channels c ON c.id = cs.channel_id AND c.account_id = cs.account_id
JOIN conversations conv ON conv.id = cs.conversation_id AND conv.account_id = cs.account_id;

CREATE OR REPLACE VIEW v_conversations AS
SELECT
    cs.channel_id,
    c.name AS channel_name,
    cs.conversation_id,
    conv.username,
    COALESCE(NULLIF(conv.display_name, ''), cs.last_known_name, conv.username) AS display_name,
    conv.kind,
    conv.is_group,
    CASE WHEN c.content_regex_enabled THEN recent.create_time ELSE conv.last_message_at END AS last_message_at,
    CASE WHEN c.content_regex_enabled THEN COALESCE(left(recent.content_text, 200), '') ELSE conv.last_message_preview END AS last_message_preview,
    CASE WHEN c.content_regex_enabled THEN 0 ELSE conv.unread_count END AS unread_count,
    (SELECT COUNT(*) FROM messages m
     WHERE m.conversation_id = conv.id AND m.account_id = cs.account_id
       AND (NOT c.content_regex_enabled OR m.content_text ~* c.content_regex)) AS archived_count
FROM channel_sources cs
JOIN channels c ON c.id = cs.channel_id AND c.account_id = cs.account_id
JOIN conversations conv ON conv.id = cs.conversation_id AND conv.account_id = cs.account_id
LEFT JOIN LATERAL (
    SELECT m.create_time, m.content_text FROM messages m
    WHERE c.content_regex_enabled AND m.conversation_id = conv.id AND m.account_id = cs.account_id
      AND m.content_text ~* c.content_regex
    ORDER BY m.create_time DESC, m.id DESC LIMIT 1
) recent ON true;

CREATE OR REPLACE VIEW v_messages AS
SELECT
    cs.channel_id,
    c.name AS channel_name,
    cs.conversation_id,
    conv.username,
    COALESCE(NULLIF(conv.display_name, ''), cs.last_known_name, conv.username) AS conversation_display_name,
    m.id AS message_id,
    m.server_id,
    m.create_time,
    m.sender_username,
    m.sender_display_name,
    m.is_self,
    m.msg_type,
    m.content_text,
    m.content_json,
    m.source_db
FROM messages m
JOIN conversations conv ON conv.id = m.conversation_id AND conv.account_id = m.account_id
JOIN channel_sources cs ON cs.conversation_id = m.conversation_id AND cs.account_id = m.account_id
JOIN channels c ON c.id = cs.channel_id AND c.account_id = cs.account_id
WHERE NOT c.content_regex_enabled OR m.content_text ~* c.content_regex;

COMMENT ON VIEW v_channels IS 'Channel metadata without credentials';
COMMENT ON VIEW v_channel_sources IS 'Current channel whitelist';
COMMENT ON VIEW v_conversations IS 'Conversations visible through channel whitelists';
COMMENT ON VIEW v_messages IS 'Readable messages; raw XML and credentials excluded';
"""

OLD_GLOBAL_VIEWS = """-- Repeatable read-only views for external consumers.
-- These views never expose message_raw, source_meta, credentials or tokens.

CREATE OR REPLACE VIEW v_channels AS
SELECT
    c.id,
    c.name,
    c.slug,
    c.account_id,
    c.enabled,
    c.interval_minutes,
    c.last_status,
    c.last_run_at,
    c.next_run_at,
    c.api_port,
    c.created_at,
    c.updated_at
FROM channels c;

CREATE OR REPLACE VIEW v_channel_sources AS
SELECT
    cs.channel_id,
    c.name AS channel_name,
    cs.conversation_id,
    conv.username,
    COALESCE(NULLIF(conv.display_name, ''), cs.last_known_name, conv.username) AS display_name,
    conv.kind,
    conv.is_group,
    cs.last_known_name,
    cs.added_at,
    cs.missing_at
FROM channel_sources cs
JOIN channels c ON c.id = cs.channel_id AND c.account_id = cs.account_id
JOIN conversations conv ON conv.id = cs.conversation_id AND conv.account_id = cs.account_id;

CREATE OR REPLACE VIEW v_conversations AS
SELECT
    cs.channel_id,
    c.name AS channel_name,
    cs.conversation_id,
    conv.username,
    COALESCE(NULLIF(conv.display_name, ''), cs.last_known_name, conv.username) AS display_name,
    conv.kind,
    conv.is_group,
    conv.last_message_at,
    conv.last_message_preview,
    conv.unread_count,
    (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = conv.id) AS archived_count
FROM channel_sources cs
JOIN channels c ON c.id = cs.channel_id AND c.account_id = cs.account_id
JOIN conversations conv ON conv.id = cs.conversation_id AND conv.account_id = cs.account_id;

CREATE OR REPLACE VIEW v_messages AS
SELECT
    cs.channel_id,
    c.name AS channel_name,
    cs.conversation_id,
    conv.username,
    COALESCE(NULLIF(conv.display_name, ''), cs.last_known_name, conv.username) AS conversation_display_name,
    m.id AS message_id,
    m.server_id,
    m.create_time,
    m.sender_username,
    m.sender_display_name,
    m.is_self,
    m.msg_type,
    m.content_text,
    m.content_json,
    m.source_db
FROM messages m
JOIN conversations conv ON conv.id = m.conversation_id AND conv.account_id = m.account_id
JOIN channel_sources cs ON cs.conversation_id = m.conversation_id AND cs.account_id = m.account_id
JOIN channels c ON c.id = cs.channel_id AND c.account_id = cs.account_id;

COMMENT ON VIEW v_channels IS 'Channel metadata without credentials';
COMMENT ON VIEW v_channel_sources IS 'Current channel whitelist';
COMMENT ON VIEW v_conversations IS 'Conversations visible through channel whitelists';
COMMENT ON VIEW v_messages IS 'Readable messages; raw XML and credentials excluded';
"""

def _refresh_views(enabled):
    connection = op.get_bind()
    for row in connection.execute(sa.text("SELECT channel_id, schema_name FROM public.channel_db_roles")):
        schema = '"' + row.schema_name.replace('"', '""') + '"'
        for template in CHANNEL_VIEWS:
            statement = template.format(schema=schema, channel_id=int(row.channel_id))
            if not enabled:
                statement = statement.replace("AND (NOT c.content_regex_enabled OR m.content_text ~* c.content_regex)", "")
            connection.exec_driver_sql(statement)
    script = GLOBAL_VIEWS if enabled else OLD_GLOBAL_VIEWS
    for statement in script.split(";\n"):
        if statement.strip():
            connection.exec_driver_sql(statement)


def upgrade():
    op.add_column("channels", sa.Column("content_regex_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("channels", sa.Column("content_regex", sa.String(512), nullable=True))
    op.add_column("channels", sa.Column("visibility_version", sa.Integer(), nullable=False, server_default="1"))
    op.create_check_constraint("channel_regex_enabled_requires_pattern", "channels", "NOT content_regex_enabled OR (content_regex IS NOT NULL AND btrim(content_regex) <> '')")
    _refresh_views(True)


def downgrade():
    _refresh_views(False)
    op.drop_constraint("channel_regex_enabled_requires_pattern", "channels", type_="check")
    op.drop_column("channels", "visibility_version")
    op.drop_column("channels", "content_regex")
    op.drop_column("channels", "content_regex_enabled")
