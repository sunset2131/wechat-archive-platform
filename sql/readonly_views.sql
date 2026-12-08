-- Repeatable read-only views for external consumers.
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
