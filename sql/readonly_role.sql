-- Optional instance-wide read-only role.
-- Replace CHANGE_ME before running; per-channel roles are managed by the app.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'wechat_archive_reader') THEN
        CREATE ROLE wechat_archive_reader LOGIN PASSWORD 'CHANGE_ME'
            NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
END
$$;

REVOKE ALL ON ALL TABLES IN SCHEMA public FROM wechat_archive_reader;
GRANT USAGE ON SCHEMA public TO wechat_archive_reader;
GRANT SELECT ON
    v_channels,
    v_channel_sources,
    v_conversations,
    v_messages
TO wechat_archive_reader;
