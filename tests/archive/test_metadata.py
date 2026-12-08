from __future__ import annotations

import sqlite3
import uuid
from contextlib import closing

from sqlalchemy import select

from wechat_mobile_office_archive.archive.metadata import sync_metadata
from wechat_mobile_office_archive.db.models import Account, Contact, Conversation


def _make_meta_dbs(tmp_path):
    contact_db = tmp_path / "contact.db"
    with closing(sqlite3.connect(contact_db)) as conn:
        conn.execute(
            "CREATE TABLE contact "
            "(id INTEGER PRIMARY KEY, username TEXT, nick_name TEXT, remark TEXT, "
            "local_type INTEGER, verify_flag INTEGER)"
        )
        conn.executemany(
            "INSERT INTO contact VALUES (?, ?, ?, ?, ?, ?)",
            [
                (1, "wxid_alice", "AliceNick", "Alice", 1, 0),
                (2, "123@chatroom", "GroupNick", "Group", 2, 0),
                (3, "gh_news", "News", "", 3, 1),
                (4, "filehelper", "File Helper", "", 4, 0),
            ],
        )
        conn.commit()

    session_db = tmp_path / "session.db"
    with closing(sqlite3.connect(session_db)) as conn:
        conn.execute(
            "CREATE TABLE SessionTable "
            "(username TEXT, unread_count INTEGER, summary TEXT, last_timestamp INTEGER, "
            "last_msg_locald_id INTEGER)"
        )
        conn.executemany(
            "INSERT INTO SessionTable VALUES (?, ?, ?, ?, ?)",
            [
                ("wxid_alice", 2, "Alice:\nhello", 1700000000, 11),
                ("123@chatroom", 0, "Group:\nworld", 1700000100, 22),
                ("gh_news", 1, "news", 1700000200, 33),
                ("filehelper", 0, "file", 1700000300, 44),
            ],
        )
        conn.commit()
    return str(session_db), str(contact_db)


def test_sync_metadata_upserts_contacts_and_conversations(db, tmp_path):
    session_db, contact_db = _make_meta_dbs(tmp_path)
    suffix = uuid.uuid4().hex[:8]
    account = Account(wxid=f"wxid_{suffix}", display_name="Test")
    db.add(account)
    db.flush()

    stats = sync_metadata(db, account.id, session_db, contact_db)
    db.flush()

    assert stats.contact_source_ok is True
    assert stats.session_source_ok is True
    assert stats.contacts == 4
    assert stats.conversations == 4

    alice = db.scalar(
        select(Contact).where(
            Contact.account_id == account.id, Contact.username == "wxid_alice"
        )
    )
    assert alice.display_name == "Alice"
    assert alice.kind == "private"
    assert alice.missing_at is None

    group = db.scalar(
        select(Conversation).where(
            Conversation.account_id == account.id, Conversation.username == "123@chatroom"
        )
    )
    assert group.is_group is True
    assert group.kind == "group"
    assert group.last_message_preview == "world"
    assert group.last_message_at is not None

    official = db.scalar(
        select(Contact).where(
            Contact.account_id == account.id, Contact.username == "gh_news"
        )
    )
    assert official.kind == "official"


def test_sync_metadata_marks_missing_only_when_source_ok(db, tmp_path):
    session_db, contact_db = _make_meta_dbs(tmp_path)
    suffix = uuid.uuid4().hex[:8]
    account = Account(wxid=f"wxid_{suffix}", display_name="Test")
    db.add(account)
    db.flush()
    sync_metadata(db, account.id, session_db, contact_db)
    db.flush()

    # Remove one contact from contact.db and sync again.
    with closing(sqlite3.connect(contact_db)) as conn:
        conn.execute("DELETE FROM contact WHERE username = 'wxid_alice'")
        conn.commit()
    sync_metadata(db, account.id, session_db, contact_db)
    db.flush()

    alice = db.scalar(
        select(Contact).where(
            Contact.account_id == account.id, Contact.username == "wxid_alice"
        )
    )
    assert alice.missing_at is not None



def test_contact_db_failure_preserves_last_known_display_name(db, tmp_path):
    session_db = tmp_path / "session.db"
    with closing(sqlite3.connect(session_db)) as conn:
        conn.execute(
            "CREATE TABLE SessionTable "
            "(username TEXT, unread_count INTEGER, summary TEXT, last_timestamp INTEGER, "
            "last_msg_locald_id INTEGER)"
        )
        conn.execute(
            "INSERT INTO SessionTable VALUES ('wxid_keep', 0, 'hello', 1700000000, 1)"
        )
        conn.commit()

    suffix = uuid.uuid4().hex[:8]
    account = Account(wxid=f"wxid_{suffix}", display_name="Test")
    db.add(account)
    db.flush()
    conversation = Conversation(
        account_id=account.id,
        username="wxid_keep",
        display_name="Last Known Name",
        kind="private",
        is_group=False,
        last_message_preview="",
        unread_count=0,
    )
    db.add(conversation)
    db.flush()

    stats = sync_metadata(
        db, account.id, str(session_db), str(tmp_path / "missing-contact.db")
    )
    db.flush()
    assert stats.contact_source_ok is False
    db.refresh(conversation)
    assert conversation.display_name == "Last Known Name"
