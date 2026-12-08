from __future__ import annotations

from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from wechat_mobile_office_archive.config import BASE_DIR, get_settings
from wechat_mobile_office_archive.services.channel_db import _role_name

FRESH_PREFIX = "wechat_message_test_fresh_"
HEAD = "f82a1e8b7301"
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


def _urls(db_name: str) -> tuple[str, str]:
    settings = get_settings()
    assert settings.test_database_url
    url = make_url(settings.test_database_url)
    admin = url.set(database="postgres").render_as_string(hide_password=False)
    fresh = url.set(database=db_name).render_as_string(hide_password=False)
    return admin.replace("+psycopg", ""), fresh.replace("+psycopg", "")


def _drop_fresh(admin_url: str, db_name: str) -> None:
    with psycopg.connect(admin_url, autocommit=True) as conn:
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
        with psycopg.connect(admin_url, autocommit=True) as conn:
            conn.execute(f'CREATE DATABASE "{db_name}"')
        created = True
        yield fresh_url
    finally:
        if created:
            _drop_fresh(admin_url, db_name)


def _upgrade(fresh_url: str) -> None:
    alembic_url = fresh_url.replace("postgresql://", "postgresql+psycopg://", 1)
    cfg = Config(str(BASE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BASE_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", alembic_url.replace("%", "%%"))
    command.upgrade(cfg, "head")


def test_role_names_are_database_scoped(fresh_db, db):
    url = fresh_db.replace("postgresql://", "postgresql+psycopg://", 1)
    engine = create_engine(url)
    try:
        with Session(engine) as other:
            assert _role_name(db, 1) != _role_name(other, 1)
            assert _role_name(other, 1) != _role_name(other, 2)
    finally:
        engine.dispose()


def test_fresh_database_upgrade_is_repeatable(fresh_db):
    _upgrade(fresh_db)
    _upgrade(fresh_db)

    with psycopg.connect(fresh_db) as conn:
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
    assert version == HEAD
    assert tables == EXPECTED_TABLES
    assert "last_scan_at" in warmup_columns
    assert {"source_type", "source_identity"} <= account_columns
    assert "source_message_id" in message_columns


def test_duplicate_and_identity_constraints(fresh_db):
    _upgrade(fresh_db)
    with psycopg.connect(fresh_db) as conn:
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
    with psycopg.connect(fresh_db, autocommit=True) as conn:
        for statement in script.split(";\n"):
            statement = statement.strip()
            if statement:
                conn.execute(statement)
        count = conn.execute("SELECT COUNT(*) FROM v_messages").fetchone()[0]
    assert count == 0
