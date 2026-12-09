from __future__ import annotations

from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg.types.json import Jsonb
from sqlalchemy import create_engine
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import Session

from wechat_mobile_office_archive.config import BASE_DIR, get_settings
from wechat_mobile_office_archive.services.channel_db import _role_name

FRESH_PREFIX = "wechat_message_test_fresh_"
PRE_MOBILE_MEDIA_HEAD = "f82a1e8b7301"
HEAD = "4c9d2f6a1b7e"
EXPECTED_TABLES = {
    "accounts",
    "admin_users",
    "alembic_version",
    "app_settings",
    "api_tokens",
    "channel_db_roles",
    "channel_favorites",
    "channel_runs",
    "channel_sources",
    "channels",
    "contacts",
    "conversations",
    "message_raw",
    "media_assets",
    "media_backfills",
    "media_warmup_jobs",
    "message_media",
    "message_sources",
    "messages",
    "notification_events",
    "notification_settings",
    "run_logs",
    "source_shards",
    "sync_cursors",
}


def _urls(db_name: str) -> tuple[URL, URL]:
    settings = get_settings()
    assert settings.test_database_url
    url = make_url(settings.test_database_url).set(drivername="postgresql+psycopg")
    return url.set(database="postgres"), url.set(database=db_name)


def _connect(url: URL, *, autocommit: bool = False):
    dsn = url.set(drivername="postgresql").render_as_string(hide_password=False)
    return psycopg.connect(dsn, autocommit=autocommit)


def _drop_fresh(admin_url: URL, db_name: str) -> None:
    with _connect(admin_url, autocommit=True) as conn:
        conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s",
            (db_name,),
        )
        conn.execute(f'DROP DATABASE IF EXISTS "{db_name}"')


@pytest.fixture()
def fresh_db():
    db_name = f"{FRESH_PREFIX}{uuid4().hex[:12]}"
    admin_url, fresh_url = _urls(db_name)
    created = False
    try:
        with _connect(admin_url, autocommit=True) as conn:
            conn.execute(f'CREATE DATABASE "{db_name}"')
        created = True
        yield fresh_url
    finally:
        if created:
            _drop_fresh(admin_url, db_name)


def _migration_config(fresh_url: URL) -> Config:
    alembic_url = fresh_url.render_as_string(hide_password=False)
    cfg = Config(str(BASE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BASE_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", alembic_url.replace("%", "%%"))
    return cfg


def _upgrade(fresh_url: URL, revision: str = "head") -> None:
    command.upgrade(_migration_config(fresh_url), revision)


def test_role_names_are_database_scoped(fresh_db, db):
    engine = create_engine(fresh_db)
    try:
        with Session(engine) as other:
            assert _role_name(db, 1) != _role_name(other, 1)
            assert _role_name(other, 1) != _role_name(other, 2)
    finally:
        engine.dispose()


def test_fresh_database_upgrade_is_repeatable(fresh_db):
    _upgrade(fresh_db)
    _upgrade(fresh_db)

    with _connect(fresh_db) as conn:
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
            )
        }
        warmup_columns = {
            row[0]
            for row in conn.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'media_warmup_jobs'"
            )
        }
        account_columns = {
            row[0]
            for row in conn.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'accounts'"
            )
        }
        message_columns = {
            row[0]
            for row in conn.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'messages'"
            )
        }
        media_columns = {
            row[0]
            for row in conn.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'message_media'"
            )
        }
    assert version == HEAD
    assert tables == EXPECTED_TABLES
    assert "last_scan_at" in warmup_columns
    assert {"source_type", "source_identity"} <= account_columns
    assert "source_message_id" in message_columns
    assert "source" in media_columns


def test_mobile_media_migration_normalizes_only_known_legacy_messages(fresh_db):
    _upgrade(fresh_db, PRE_MOBILE_MEDIA_HEAD)
    archived_types = (
        ("mobile_office", "image/jpeg", 0, "unknown", "旧占位", 3, "image", "[图片]"),
        ("mobile_office", "image/png", 0, "unknown", "旧占位", 3, "image", "[图片]"),
        ("mobile_office", "recalls", 0, "unknown", "旧占位", 10000, "system", "[消息已撤回]"),
        ("mobile_office", "notify/groupmemberchangenotify", 0, "unknown", "旧占位", 10000, "system", "[群成员变更]"),
        ("mobile_office", "notify/different", 0, "unknown", "保留未知事件", 0, "unknown", "保留未知事件"),
        ("mobile_office", "image/jpeg", 3, "image", "保留已规范化正文", 3, "image", "保留已规范化正文"),
        ("wechat", "image/jpeg", 0, "unknown", "保留微信", 0, "unknown", "保留微信"),
    )
    with _connect(fresh_db) as conn:
        sources = {}
        for source in ("mobile_office", "wechat"):
            account_id = conn.execute(
                "INSERT INTO accounts (wxid, source_type, source_identity, display_name, enabled) "
                "VALUES (%s, %s, %s, 'Synthetic account', true) RETURNING id",
                (source, source, f"{source}:synthetic"),
            ).fetchone()[0]
            conversation_id = conn.execute(
                "INSERT INTO conversations "
                "(account_id, username, display_name, kind, is_group, last_message_preview, unread_count) "
                "VALUES (%s, 'synthetic', 'Synthetic conversation', 'group', true, '', 0) RETURNING id",
                (account_id,),
            ).fetchone()[0]
            sources[source] = account_id, conversation_id

        expected = []
        for local_id, case in enumerate(archived_types, start=1):
            source, content_type, old_base, old_type, old_text, new_base, new_type, new_text = case
            account_id, conversation_id = sources[source]
            source_id = f"synthetic-{local_id}"
            metadata = {"source": source, "content_type": content_type}
            row_id = conn.execute(
                "INSERT INTO messages (account_id, conversation_id, source_db, source_table, "
                "source_generation, local_id, source_message_id, local_type, base_type, sub_type, create_time, "
                "sender_username, sender_display_name, is_self, msg_type, content_text, content_json) "
                "VALUES (%s, %s, 'synthetic.db', 'synthetic_table', 'gen-1', %s, %s, %s, %s, 0, now(), "
                "'', '', false, %s, %s, %s) RETURNING id",
                (account_id, conversation_id, local_id, source_id, old_base, old_base, old_type, old_text, Jsonb(metadata)),
            ).fetchone()[0]
            expected.append((row_id, source_id, local_id, new_base, new_base, new_type, new_text, metadata))

        row_id = expected[0][0]
        account_id, conversation_id = sources["mobile_office"]
        conn.execute(
            "INSERT INTO message_sources (message_id, account_id, source_db, source_table, local_id, source_generation) "
            "VALUES (%s, %s, 'synthetic.db', 'synthetic_table', 1, 'gen-1')",
            (row_id, account_id),
        )
        conn.execute(
            "INSERT INTO message_raw (message_id, content_raw, content_encoding, source_meta, source_encoding) "
            "VALUES (%s, %s, 'text', '', 'text')",
            (row_id, '{"private_reference":"synthetic"}'),
        )
        conn.execute(
            "INSERT INTO sync_cursors (account_id, conversation_id, source_db, source_table, last_local_id, "
            "last_source_message_id, source_generation, table_generation, reconcile_status) "
            "VALUES (%s, %s, 'synthetic.db', 'synthetic_table', 6, 'synthetic-6', 'gen-1', 1, 'idle')",
            (account_id, conversation_id),
        )
        asset_id = conn.execute(
            "INSERT INTO media_assets (sha256, relative_path, mime_type, size_bytes) "
            "VALUES (%s, 'synthetic.jpg', 'image/jpeg', 1) RETURNING id",
            ("a" * 64,),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO message_media (message_id, asset_id, variant, status) VALUES (%s, %s, 'original', 'available')",
            (row_id, asset_id),
        )
        related_queries = (
            "SELECT * FROM message_sources",
            "SELECT * FROM message_raw",
            "SELECT * FROM sync_cursors",
            "SELECT id, message_id, asset_id, variant, status FROM message_media",
            "SELECT * FROM media_assets",
        )
        related_before = [conn.execute(query).fetchall() for query in related_queries]

    for operation, revision in (
        (command.upgrade, HEAD),
        (command.downgrade, PRE_MOBILE_MEDIA_HEAD),
        (command.upgrade, HEAD),
    ):
        operation(_migration_config(fresh_db), revision)
        with _connect(fresh_db) as conn:
            assert conn.execute(
                "SELECT id, source_message_id, local_id, local_type, base_type, msg_type, content_text, content_json "
                "FROM messages ORDER BY id"
            ).fetchall() == expected
            assert [conn.execute(query).fetchall() for query in related_queries] == related_before
    with _connect(fresh_db) as conn:
        # Existing rows keep their archived bytes and are backfilled as local.
        assert conn.execute("SELECT source FROM message_media").fetchall() == [("local",)]


def test_duplicate_and_identity_constraints(fresh_db):
    _upgrade(fresh_db)
    with _connect(fresh_db) as conn:
        account_id = conn.execute(
            "INSERT INTO accounts (wxid, display_name, enabled) "
            "VALUES ('test', 'Test', true) RETURNING id"
        ).fetchone()[0]
        conversation_id = conn.execute(
            "INSERT INTO conversations "
            "(account_id, username, display_name, kind, is_group, last_message_preview, unread_count) "
            "VALUES (%s, 'test-user', 'Test User', 'private', false, '', 0) RETURNING id",
            (account_id,),
        ).fetchone()[0]
        conn.commit()

        base_values = (
            account_id,
            conversation_id,
            "message/message_0.db",
            "Msg_00000000000000000000000000000000",
        )
        conn.execute(
            "INSERT INTO messages (account_id, conversation_id, server_id, source_db, source_table, "
            "source_generation, local_id, local_type, base_type, sub_type, create_time, "
            "sender_username, sender_display_name, is_self, msg_type, content_text, content_json) "
            "VALUES (%s, %s, 123, %s, %s, 'gen-1', 1, 1, 1, 0, now(), '', '', false, '文本', 'hello', '{}')",
            base_values,
        )
        conn.commit()

        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute(
                "INSERT INTO messages (account_id, conversation_id, server_id, source_db, source_table, "
                "source_generation, local_id, local_type, base_type, sub_type, create_time, "
                "sender_username, sender_display_name, is_self, msg_type, content_text, content_json) "
                "VALUES (%s, %s, 123, %s, %s, 'gen-1', 2, 1, 1, 0, now(), '', '', false, '文本', 'dup', '{}')",
                base_values,
            )
        conn.rollback()

        conn.execute(
            "INSERT INTO messages (account_id, conversation_id, server_id, source_db, source_table, "
            "source_generation, local_id, local_type, base_type, sub_type, create_time, "
            "sender_username, sender_display_name, is_self, msg_type, content_text, content_json) "
            "VALUES (%s, %s, 0, %s, %s, 'gen-1', 3, 1, 1, 0, now(), '', '', false, '文本', 'zero', '{}')",
            base_values,
        )
        conn.commit()

        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute(
                "INSERT INTO messages (account_id, conversation_id, server_id, source_db, source_table, "
                "source_generation, local_id, local_type, base_type, sub_type, create_time, "
                "sender_username, sender_display_name, is_self, msg_type, content_text, content_json) "
                "VALUES (%s, %s, 0, %s, %s, 'gen-1', 3, 1, 1, 0, now(), '', '', false, '文本', 'zero-dup', '{}')",
                base_values,
            )
        conn.rollback()

        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "INSERT INTO messages (account_id, conversation_id, server_id, source_db, source_table, "
                "source_generation, local_id, local_type, base_type, sub_type, create_time, "
                "sender_username, sender_display_name, is_self, msg_type, content_text, content_json) "
                "VALUES (%s, %s, 0, %s, %s, '', 4, 1, 1, 0, now(), '', '', false, '文本', 'missing-gen', '{}')",
                base_values,
            )
        conn.rollback()

        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "INSERT INTO messages (account_id, conversation_id, server_id, source_db, source_table, "
                "source_generation, local_id, local_type, base_type, sub_type, create_time, "
                "sender_username, sender_display_name, is_self, msg_type, content_text, content_json) "
                "VALUES (%s, %s, -1, %s, %s, 'gen-1', 5, 1, 1, 0, now(), '', '', false, '文本', 'negative', '{}')",
                base_values,
            )
        conn.rollback()


def test_readonly_views_script(fresh_db):
    _upgrade(fresh_db)
    script = (BASE_DIR / "sql" / "readonly_views.sql").read_text(encoding="utf-8")
    with _connect(fresh_db, autocommit=True) as conn:
        for statement in script.split(";\n"):
            statement = statement.strip()
            if statement:
                conn.execute(statement)
        count = conn.execute("SELECT COUNT(*) FROM v_messages").fetchone()[0]
    assert count == 0
