from __future__ import annotations

from sqlalchemy import text

from wechat_mobile_office_archive.services.bootstrap import ensure_bootstrap_data


def test_core_tables_exist(db):
    count = db.execute(
        text(
            "SELECT COUNT(*) FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
        )
    ).scalar_one()
    assert count >= 19


def test_message_identity_columns_exist(db):
    rows = db.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = 'messages'"
        )
    ).scalars()
    columns = set(rows)
    assert {"source_generation", "content_hash", "edited_at"}.issubset(columns)


def test_partial_unique_indexes_exist(db):
    rows = db.execute(
        text(
            "SELECT indexname FROM pg_indexes "
            "WHERE schemaname = 'public' AND tablename = 'messages'"
        )
    ).scalars()
    indexes = set(rows)
    assert {"ux_messages_server", "ux_messages_source"}.issubset(indexes)


def test_bootstrap_is_idempotent(db):
    ensure_bootstrap_data()
    admins = db.execute(text("SELECT id, username FROM admin_users ORDER BY id")).all()
    assert admins
    ensure_bootstrap_data()
    assert db.execute(text("SELECT id, username FROM admin_users ORDER BY id")).all() == admins
    notification_count = db.execute(
        text("SELECT COUNT(*) FROM notification_settings")
    ).scalar_one()
    assert notification_count == 1
